"""Alarms of all machines, repair tickets and the savings report."""
from __future__ import annotations

import json
import re
from datetime import date

import numpy as np
import pandas as pd
import sqlalchemy as sa
from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from . import common, connect, db, notify, phases, ranking
from . import engine as E
from .common import number, oops, render, table, who

router = APIRouter()
STATUS = {"open": "Open", "doing": "In progress", "done": "Done"}
a_, t_ = db.alarms, db.tickets
H = 3_600_000


# ---------------------------------------------------------------- alarms

def alarm_rows(where, limit=300):
    q = sa.select(a_, db.machines.c.name.label("machine")).join(db.machines).where(db.machines.c.active, where).order_by(a_.c.start.desc()).limit(limit)
    rows = db.rows(q)
    have = {r["alarm_id"]: r["id"] for r in db.rows(sa.select(t_.c.id, t_.c.alarm_id).where(t_.c.alarm_id.in_([r["id"] for r in rows])))} if rows else {}
    return [dict(r, ticket=have.get(r["id"])) for r in rows]


def open_alarms(machine_id=None):
    q = a_.c.answer.is_(None) & (a_.c.start >= db.now() - 90 * 86_400_000)
    return ranking.sort(alarm_rows(q & (a_.c.machine_id == machine_id) if machine_id else q))


@router.get("/alarms")
def alarms(request: Request, show: str = "open"):
    if show == "answered":
        rows, about = alarm_rows(a_.c.answer.is_not(None)), ranking.current()[1]
    else:
        rows, about = open_alarms()
    return render(request, "alarms", rows=rows, about=about, show=show)


@router.get("/alarm/{aid}")
def alarm(request: Request, aid: int):
    rows = alarm_rows(a_.c.id == aid)
    if not rows:
        raise HTTPException(404)
    return render(request, "alarm", a=rows[0], sent=db.rows(sa.select(db.messages).where(db.messages.c.alarm_id == aid).order_by(db.messages.c.id)),
                  people=people(), today=date.today().isoformat())


@router.post("/alarm/{aid}/ack")
def ack(request: Request, aid: int):
    if db.one(sa.select(a_.c.id).where(a_.c.id == aid)) is None:
        raise HTTPException(404)
    notify.acknowledge(aid, who(request))
    return RedirectResponse(f"/alarm/{aid}", 303)


@router.post("/alarm/{aid}/answer")
def answer(request: Request, aid: int, answer: str = Form(...), note: str = Form(""), back: str = Form("")):
    old = db.one(sa.select(a_).where(a_.c.id == aid))
    if old is None or answer not in ("real", "false", "clear"):
        raise HTTPException(404)
    if any(c[2] == "silent" for c in old["causes"]) and answer == "false":
        return oops(request, "This one is not a false alarm", "It says that no readings arrived. Say that you have seen it, and check the connection.", f"/alarm/{aid}")
    v = {"answer": None, "note": None, "answered_by": None, "answered_at": None} if answer == "clear" else {
        "answer": answer, "note": note.strip()[:300], "answered_by": who(request), "answered_at": db.now()}
    with db.tx() as c:
        c.execute(a_.update().where(a_.c.id == aid).values(**v))
        db.log(who(request), "Answered an alarm", f"Alarm {aid}", {"real": "Real problem", "false": "False alarm", "clear": "Answer removed"}[answer], c=c)
    if answer != "clear":
        notify.acknowledge(aid, who(request))
    return RedirectResponse(back if re.fullmatch(r"/(alarms|machine/\d+|alarm/\d+)(#[\w-]+)?", back) else f"/alarm/{aid}", 303)


# ---------------------------------------------------------------- everything that happened, on all machines

def _moment(x, label):
    """A date from a filter, on the clock of the site, as UTC milliseconds."""
    if not x:
        return None
    try:
        return common.from_wall(np.datetime64(x, "ms").astype("int64"), common.tz())
    except ValueError:
        raise E.DataProblem(f"{label} is not a real date.") from None


def _filters(kind, machine, sensor, type, state, q, a, b):
    """The same filters, written for each of the three tables. None means that the table can have no match."""
    t, words = {"alarm": a_, "fault": db.faults, "early": db.warnings}[kind].c, q.strip()
    out = [db.machines.c.active]
    if machine:
        out.append(t.machine_id == machine)
    if a is not None:
        out.append(t.end >= a)
    if b is not None:
        out.append(t.start <= b)
    if kind == "alarm":
        if type:
            return None
        if state:
            out.append(t.answer.is_(None) if state == "open" else t.answer == state if state in ("real", "false") else t.answer.is_not(None))
        if sensor:
            out.append(sa.cast(t.causes, sa.Text).contains(json.dumps(sensor), autoescape=True))
        text = [sa.cast(t.reasons, sa.Text), t.note, t.answered_by, t.ack_by]
    else:
        if state or (type and kind == "early"):
            return None
        if type:
            out.append(t.type == type)
        if sensor:
            out.append(t.sensor == sensor)
        text = [t.text, t.sensor]
    for w in words.split()[:6]:
        # a stored sensor name has underscores where people write spaces
        out.append(sa.or_(*(x.icontains(v, autoescape=True) for x in [*text, db.machines.c.name] for v in {w, json.dumps(w)[1:-1]})))
    return out


@router.get("/events")
def events(request: Request, kind: str = "", machine: int = 0, sensor: str = "", type: str = "", state: str = "", q: str = "",
           start: str = Query("", alias="from"), end: str = Query("", alias="to"), after: str = "", limit: int = 200):
    """Alarms, sensor problems and early warnings in one list, newest first. The database does the filtering, so the list can be any length.

    `after` is the last row of the page before: its start, kind and number."""
    try:
        a, b = _moment(start, "From"), _moment(end, "To")
    except E.DataProblem as e:
        return oops(request, "This filter does not work", str(e), "/alarms")
    limit, rows, count = max(1, min(limit, 500)), [], {}
    m = re.fullmatch(r"(\d+)\.(alarm|early|fault)\.(\d+)", after)
    for name in ("alarm", "fault", "early") if phases.on(3) else ("alarm", "fault"):
        where, t = _filters(name, machine, sensor, type, state, q, a, b), {"alarm": a_, "fault": db.faults, "early": db.warnings}[name]
        if where is None:
            count[name] = 0
            continue
        base = sa.select(t, db.machines.c.name.label("machine")).join(db.machines, t.c.machine_id == db.machines.c.id).where(*where)
        if not m:
            count[name] = db.one(sa.select(sa.func.count().label("n")).select_from(t).join(db.machines, t.c.machine_id == db.machines.c.id).where(*where))["n"]
        if kind and name != kind:
            continue
        if m:
            at, k, n = int(m[1]), m[2], int(m[3])
            # rows with the same start are ordered by kind, then by number
            same = t.c.id < n if name == k else sa.true() if name < k else sa.false()
            base = base.where(sa.or_(t.c.start < at, sa.and_(t.c.start == at, same)))
        rows += [dict(x, kind=name) for x in db.rows(base.order_by(t.c.start.desc(), t.c.id.desc()).limit(limit + 1))]
    rows.sort(key=lambda x: (x["start"], x["kind"], x["id"]), reverse=True)
    more, rows = len(rows) > limit, rows[:limit]
    have = {x["alarm_id"]: x["id"] for x in db.rows(sa.select(t_.c.id, t_.c.alarm_id).where(t_.c.alarm_id.in_([x["id"] for x in rows if x["kind"] == "alarm"])))}
    out = []
    for x in rows:
        y = {k: x[k] for k in ("id", "kind", "machine_id", "machine", "start", "end")}
        if x["kind"] == "alarm":
            y.update({k: x[k] for k in ("reasons", "causes", "answer", "note", "answered_by", "ack_by", "page")}, sensor=x["reasons"][0]["sensor"],
                     text=x["reasons"][0]["text"], ticket=have.get(x["id"]))
        else:
            y.update(sensor=x["sensor"], text=x["text"], type=x.get("type"))
        out.append(y)
    return render(request, "events", rows=out, count=count, after="{start}.{kind}.{id}".format(**rows[-1]) if more else None)


# ---------------------------------------------------------------- repair tickets

def people():
    return db.rows(sa.select(db.users.c.id, db.users.c.name).where(db.users.c.active).order_by(db.users.c.name))


def _due(x):
    if not x:
        return None
    try:
        return date.fromisoformat(x).isoformat()
    except ValueError:
        raise E.DataProblem("The date is not a real date.") from None


def _owner(x):
    if not x:
        return None
    if not x.isdigit() or int(x) not in {p["id"] for p in people()}:
        raise E.DataProblem("Choose an owner from the list.")
    return int(x)


@router.get("/tickets")
def tickets(request: Request, show: str = "open"):
    q = (sa.select(t_, db.machines.c.name.label("machine"), db.users.c.name.label("owner")).join(db.machines, t_.c.machine_id == db.machines.c.id)
         .outerjoin(db.users, t_.c.owner_id == db.users.c.id))
    q = q.where(t_.c.status == "done").order_by(t_.c.closed.desc()) if show == "done" else q.where(t_.c.status != "done").order_by(t_.c.due.is_(None), t_.c.due, t_.c.id)
    return render(request, "tickets", rows=db.rows(q.limit(500)), show=show, status=STATUS, today=date.today().isoformat(), people=people(),
                  machines=db.rows(sa.select(db.machines.c.id, db.machines.c.name).where(db.machines.c.active).order_by(db.machines.c.name)))


@router.post("/tickets")
def new_ticket(request: Request, title: str = Form(""), machine: int = Form(...), alarm_id: str = Form(""), owner: str = Form(""), due: str = Form("")):
    try:
        if not title.strip():
            raise E.DataProblem("Write what needs to be done.")
        v = {"title": title.strip()[:200], "machine_id": machine, "owner_id": _owner(owner), "due": _due(due), "status": "open",
             "alarm_id": int(alarm_id) if alarm_id.isdigit() else None, "created": db.now(), "created_by": who(request)}
        m = db.one(sa.select(db.machines.c.name).where(db.machines.c.id == machine, db.machines.c.active))
        if m is None or (v["alarm_id"] and db.one(sa.select(a_.c.id).where(a_.c.id == v["alarm_id"], a_.c.machine_id == machine)) is None):
            raise E.DataProblem("Choose a machine from the list.")
    except E.DataProblem as e:
        return oops(request, "The ticket was not made", str(e), "/tickets")
    with db.tx() as c:
        tid = c.execute(t_.insert().values(**v)).inserted_primary_key[0]
        db.log(who(request), "Made a ticket", f"Ticket {tid}", v["title"], c=c)
        connect.tell(c, "ticket.new", {"ticket": tid, "machine": m["name"], "title": v["title"], "due": v["due"], "status": "open"})
    return RedirectResponse(f"/ticket/{tid}", 303)


def _ticket(tid):
    x = db.one(sa.select(t_, db.machines.c.name.label("machine")).join(db.machines).where(t_.c.id == tid))
    if x is None:
        raise HTTPException(404)
    return x


@router.get("/ticket/{tid}")
def ticket(request: Request, tid: int):
    log = db.rows(sa.select(db.audit).where(db.audit.c.object == f"Ticket {tid}").order_by(db.audit.c.id))
    return render(request, "ticket", x=_ticket(tid), status=STATUS, people=people(), log=log)


def change(old, new, name):
    """Save the new values of a ticket and say what changed."""
    tid = old["id"]
    diff = {k: v for k, v in new.items() if v != old[k]}
    if diff.get("status") == "done":
        diff["closed"] = db.now()
    elif "status" in diff:
        diff["closed"] = None
    if diff:
        with db.tx() as c:
            c.execute(t_.update().where(t_.c.id == tid).values(**diff))
            words = {"owner_id": "owner", "due": "date", "stop_hours": "stop avoided", "title": "title", "result": "result"}
            said = [f"status {STATUS[diff['status']].lower()}"] * ("status" in diff) + [words[k] for k in diff if k in words]
            db.log(name, "Changed a ticket", f"Ticket {tid}", ", ".join(said), c=c)
            m = c.execute(sa.select(db.machines.c.name).where(db.machines.c.id == old["machine_id"])).scalar()
            connect.tell(c, "ticket.changed", {"ticket": tid, "machine": m, "title": new.get("title", old["title"]),
                                               "status": new.get("status", old["status"]), "result": new.get("result", old["result"])})
    return {"ticket": tid, "changed": sorted(diff)}


@router.post("/ticket/{tid}")
def save_ticket(request: Request, tid: int, title: str = Form(""), owner: str = Form(""), due: str = Form(""), status: str = Form("open"),
                result: str = Form(""), stop_hours: str = Form("")):
    old = _ticket(tid)
    try:
        if status not in STATUS or not title.strip():
            raise E.DataProblem("A ticket needs a title and a status.")
        if status == "done" and not result.strip():
            raise E.DataProblem("Write what was found or done before you close the ticket.")
        hours = number(stop_hours, "Stop avoided")
        if hours is not None and not 0 <= hours <= 10_000:
            raise E.DataProblem("Stop avoided must be a number of hours, zero or more.")
        owner_id = old["owner_id"] if owner == str(old["owner_id"]) else _owner(owner)
        change(old, {"title": title.strip()[:200], "owner_id": owner_id, "due": _due(due), "status": status, "result": result.strip()[:2000] or None,
                     "stop_hours": hours}, who(request))
    except E.DataProblem as e:
        return oops(request, "The ticket was not saved", str(e), f"/ticket/{tid}")
    return RedirectResponse(f"/ticket/{tid}", 303)


# ---------------------------------------------------------------- savings

def power(cfg, hours):
    """Kilowatts while loaded and idle: typed in, or worked out from the energy meter."""
    typed = cfg.get("power") or {}
    if typed.get("loaded") is not None and typed.get("idle") is not None:
        return typed["loaded"], typed["idle"], "typed in"
    ok = [h for h in hours if h["kwh"] is not None and h["known_s"] > 3000]
    if len(ok) < 48:
        return None
    X = np.array([[h["loaded_s"], h["known_s"] - h["loaded_s"] - h["off_s"], h["off_s"]] for h in ok]) / 3600
    if np.linalg.matrix_rank(X) < 2 or X[:, 0].std() < 0.02:
        return None
    k = np.linalg.lstsq(X, np.array([h["kwh"] for h in ok]), rcond=None)[0]
    return (float(k[0]), float(max(k[1], 0)), "from the energy meter") if k[0] > max(k[1], 0) else None


def month_report(year, month):
    """What air leaks and energy outside working hours cost, and what avoided stops were worth."""
    s = common.site()
    zone = common.tz()
    a = pd.Timestamp(year=year, month=month, day=1, tz=zone)
    b = a + pd.offsets.MonthBegin(1)
    lo, hi = int(a.timestamp() * 1000), int(b.timestamp() * 1000)
    price = s["price_kwh"]
    out = []
    for m in db.rows(sa.select(db.machines).where(db.machines.c.active, db.machines.c.config.is_not(None)).order_by(db.machines.c.name)):
        cfg = m["config"]
        if not cfg:
            continue
        every = db.rows(sa.select(db.hours).where(db.hours.c.machine_id == m["id"], db.hours.c.hour < -(-hi // H), db.hours.c.hour >= lo // H - 60 * 24)
                        .order_by(db.hours.c.hour))
        hours = [h for h in every if h["hour"] * H >= lo]
        row = {"machine": m["name"], "id": m["id"], "days": len(hours) / 24, "kwh": None, "night_kwh": None, "leak_kwh": None, "leak_h": 0.0, "why": []}
        metered = [h for h in hours if h["kwh"] is not None]
        if metered:
            row["kwh"] = sum(h["kwh"] for h in metered)
            t = pd.to_datetime([h["hour"] * H for h in metered], unit="ms", utc=True).tz_convert(zone)
            mins = t.hour * 60 + t.minute
            f, g = s["work_from"], s["work_to"]
            inside = (mins >= f) & (mins < g) if f < g else (mins >= f) | (mins < g)
            # with a night turn, the hours after midnight belong to the day before
            wd = np.where((f >= g) & (mins < g), (t.day_of_week - 1) % 7, t.day_of_week)
            work = inside & np.isin(wd, [int(x) for x in s["work_days"]])
            row["night_kwh"] = float(sum(h["kwh"] for h, w in zip(metered, work) if not w))
        elif hours:
            row["why"].append("no energy meter")
        kw = power(cfg, every)
        normal = (cfg.get("share") or {}).get("normal")
        if normal is not None and kw:
            leaks = [x for x in db.rows(sa.select(a_.c.parts, a_.c.answer).where(a_.c.machine_id == m["id"], a_.c.start < hi, a_.c.end >= lo))
                     if x["answer"] != "false"]
            spans = [(p["start"] // 1_000_000, p["end"] // 1_000_000) for x in leaks for p in x["parts"] if p["sensor"] == E.SHARE]
            extra = 0.0
            for h in hours:
                h0 = h["hour"] * H
                if any(p < h0 + H and q > h0 for p, q in spans) and h["known_s"] > 0:
                    over = max(0.0, h["loaded_s"] - h["known_s"] * normal / 100) / 3600
                    extra += over * (kw[0] - kw[1])
                    row["leak_h"] += h["known_s"] / 3600
            row["leak_kwh"], row["kw_from"] = extra, kw[2]
        elif hours and (cfg.get("state") or {}).get("loaded_above") is not None:
            row["why"].append("power while loaded and idle is unknown")
        done = db.rows(sa.select(t_.c.id, t_.c.title, t_.c.stop_hours).where(t_.c.machine_id == m["id"], t_.c.status == "done", t_.c.closed >= lo, t_.c.closed < hi,
                                                                              t_.c.stop_hours > 0))
        row["stops"], row["stop_hours"] = done, sum(d["stop_hours"] for d in done)
        cost = lambda kwh: None if kwh is None or price is None else kwh * price  # noqa: E731
        row["night_cost"], row["leak_cost"] = cost(row["night_kwh"]), cost(row["leak_kwh"])
        row["stop_value"] = None if s["stop_cost"] is None else row["stop_hours"] * s["stop_cost"]
        if hours or done:
            out.append(row)
    keys = ("kwh", "night_kwh", "leak_kwh", "night_cost", "leak_cost", "stop_value", "stop_hours")
    total = {k: sum(r[k] for r in out if r[k] is not None) if any(r[k] is not None for r in out) else None for k in keys}
    return {"rows": out, "total": total, "site": s, "name": f"{a:%B %Y}", "whole": hi <= db.now()}


def _month(x):
    if x and re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", x):
        return int(x[:4]), int(x[5:])
    t = pd.Timestamp.now(tz=common.tz())
    return t.year, t.month


@router.get("/savings")
def savings(request: Request, month: str = ""):
    y, m = _month(month)
    first = pd.Timestamp(year=y, month=m, day=1)
    return render(request, "savings", rep=month_report(y, m), month=f"{y}-{m:02d}", before=f"{first - pd.offsets.MonthBegin(1):%Y-%m}",
                  after=f"{first + pd.offsets.MonthBegin(1):%Y-%m}")


@router.get("/savings.csv")
def savings_csv(month: str = ""):
    y, m = _month(month)
    r = month_report(y, m)
    n = lambda v: "" if v is None else round(v, 2)  # noqa: E731
    cur = r["site"]["currency"]
    return table(f"savings-{y}-{m:02d}.csv", ["Machine", "Energy kWh", "Outside working hours kWh", f"Outside working hours {cur}".strip(), "Air leaks kWh",
                                              f"Air leaks {cur}".strip(), "Stops avoided hours", f"Stops avoided {cur}".strip()],
                 [[x["machine"], n(x["kwh"]), n(x["night_kwh"]), n(x["night_cost"]), n(x["leak_kwh"]), n(x["leak_cost"]), n(x["stop_hours"]), n(x["stop_value"])]
                  for x in r["rows"]])


def monthly_mail():
    """On the first days of a month, send last month's numbers to the managers, once."""
    if not common.site("monthly_mail") or not notify.ready():
        return
    t = pd.Timestamp.now(tz=common.tz())
    last = t.normalize().replace(day=1) - pd.Timedelta(days=1)
    key = f"{last:%Y-%m}"
    if t.hour < 7 or db.get_setting("mailed_month") in (None, key):
        if db.get_setting("mailed_month") is None:
            db.set_setting("mailed_month", key)     # just turned on: begin with this month
        return
    db.set_setting("mailed_month", key)
    r = month_report(last.year, last.month)
    cur, tot = r["site"]["currency"], r["total"]
    money = lambda v: "not known yet" if v is None else f"{v:,.0f} {cur}".strip()  # noqa: E731
    body = "\n".join([f"Sensor Check, {r['name']}", "", f"Cost of air leaks: {money(tot['leak_cost'])}",
                      f"Energy used outside working hours: {money(tot['night_cost'])}", f"Stops avoided: {money(tot['stop_value'])}", "",
                      f"{notify.base_url()}/savings?month={key}"])
    for u in db.rows(sa.select(db.users.c.email).where(db.users.c.role == "manager", db.users.c.active)):
        try:
            notify.send(u["email"], f"Savings report, {r['name']}", body)
        except Exception as e:
            db.log("Sensor Check", "The monthly report was not sent", u["email"], str(e)[:200])
