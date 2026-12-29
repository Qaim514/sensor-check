"""One message for each machine alarm, to the person on duty. If nobody answers, the next person gets it."""
from __future__ import annotations

import logging
import os
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage

import sqlalchemy as sa

from . import common, db

log = logging.getLogger("sensor_check")
t = db.alarms


def ready():
    return bool(os.environ.get("SMTP_HOST"))


def base_url():
    return os.environ.get("SENSOR_CHECK_URL", "http://127.0.0.1:8000").rstrip("/")


def send(to, subject, body):
    env = os.environ
    msg = EmailMessage()
    msg["From"] = env.get("SMTP_FROM") or env.get("SMTP_USER") or "sensor-check@localhost"
    msg["To"] = to
    msg["Subject"] = " ".join(subject.split())[:180]
    msg.set_content(body)
    how = env.get("SMTP_SECURITY", "starttls").lower()
    port = int(env.get("SMTP_PORT") or {"ssl": 465, "none": 25}.get(how, 587))
    if how == "ssl":
        s = smtplib.SMTP_SSL(env["SMTP_HOST"], port, timeout=15, context=ssl.create_default_context())
    else:
        s = smtplib.SMTP(env["SMTP_HOST"], port, timeout=15)
    with s:
        if how == "starttls":
            s.starttls(context=ssl.create_default_context())
        if env.get("SMTP_USER"):
            s.login(env["SMTP_USER"], env.get("SMTP_PASSWORD", ""))
        s.send_message(msg)


def on_duty(at: datetime):
    """The people to tell right now, in order. `at` is the wall clock of the site."""
    minute = at.hour * 60 + at.minute
    today, before = str(at.weekday()), str((at - timedelta(days=1)).weekday())
    out = []
    q = (sa.select(db.duty, db.users.c.name, db.users.c.email).join(db.users).where(db.users.c.active)
         .order_by(db.duty.c.step, db.duty.c.id))
    for r in db.rows(q):
        a, b = r["from_min"], r["to_min"]
        if a < b:
            ok = today in r["days"] and a <= minute < b
        else:       # the turn runs past midnight, or the whole day when both times are the same
            ok = (today in r["days"] and minute >= a) or (before in r["days"] and minute < b)
        if ok and r["user_id"] not in [x["user_id"] for x in out]:
            out.append({k: r[k] for k in ("user_id", "name", "email", "step")})
    if out:
        return out
    # nobody is planned for this moment. A manager is better than nobody
    return [{"user_id": u["id"], "name": u["name"], "email": u["email"], "step": 1} for u in
            db.rows(sa.select(db.users).where(db.users.c.role == "manager", db.users.c.active).order_by(db.users.c.id))]


def _write(a, machine, sent):
    lines = [f"{x['text']}." for x in a["reasons"][:6]]
    start = common.when(common.wall(a["start"]))
    body = "\n".join([f"{machine}", "", *lines, "", f"Began: {start}", "", "Open it, and say that you have seen it:", f"{base_url()}/alarm/{a['id']}", "",
                      f"If nobody answers in {common.site('escalate_min')} minutes, the next person on duty gets this message."
                      + (" Someone before you has not answered." if sent else ""),
                      "", "This message does not replace the safety alarms on the machine."])
    return f"{machine}: {a['reasons'][0]['text']}", body


def tick():
    waiting = db.rows(sa.select(t, db.machines.c.name.label("machine")).join(db.machines).where(t.c.page == "waiting").order_by(t.c.id))
    if not waiting:
        return
    now = db.now()
    people = on_duty(datetime.now(common.tz()))
    for a in waiting:
        if a["ack_at"] or a["answer"]:
            _page(a["id"], "answered")
            continue
        sent = db.rows(sa.select(db.messages).where(db.messages.c.alarm_id == a["id"]).order_by(db.messages.c.id))
        if sent and sent[-1]["ok"] and now - sent[-1]["at"] < common.site("escalate_min") * 60_000:
            continue
        person = next((p for p in people if p["user_id"] not in {s["user_id"] for s in sent}), None)
        if person is None:
            _page(a["id"], "nobody")
            continue
        error = None
        try:
            if not ready():
                raise RuntimeError("Email is not set up")
            send(person["email"], *_write(a, a["machine"], sent))
        except Exception as e:      # a mail server can fail in many ways, and the next person must still be told
            error = str(e)[:300] or type(e).__name__
            log.warning("Alarm %s: no message to %s: %s", a["id"], person["name"], error)
        with db.tx() as c:
            c.execute(db.messages.insert().values(alarm_id=a["id"], user_id=person["user_id"], to=person["name"], step=len(sent) + 1,
                                                  at=now, ok=error is None, error=error))


def _page(aid, value):
    with db.tx() as c:
        c.execute(t.update().where(t.c.id == aid, t.c.page == "waiting").values(page=value))


def acknowledge(aid, name):
    """Someone has seen it. This stops the messages, but says nothing about real or false."""
    with db.tx() as c:
        done = c.execute(t.update().where(t.c.id == aid, t.c.ack_at.is_(None)).values(ack_by=name, ack_at=db.now())).rowcount
        c.execute(t.update().where(t.c.id == aid, t.c.page.in_(("waiting", "nobody"))).values(page="answered"))
        if done:
            db.log(name, "Saw an alarm", f"Alarm {aid}", c=c)
