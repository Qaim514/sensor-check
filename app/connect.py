"""Links to other systems: readings come in, alarms and tickets go out.

Every key can do one thing. `ingest` may only add readings, `read` may only look, and
`tickets` may look and change tickets. Nothing in here can change a machine.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import urllib.error
import urllib.request

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from . import db, live
from .common import need, render, who

router = APIRouter()
SCOPES = {"ingest": "Add readings", "read": "Read machines, readings and alarms", "tickets": "Read, and change tickets"}
EVENTS = {"alarm.new": "New machine alarm", "warning.new": "New early warning", "ticket.new": "New repair ticket", "ticket.changed": "Repair ticket changed"}
MAX_BODY = 5 * 1_048_576
WAITS = [10, 60, 300, 1800, 7200, 21600, 43200]       # seconds between tries


# ---------------------------------------------------------------- keys

def make_key(name, scope, machine_id=None):
    key = "sc_" + secrets.token_urlsafe(30)
    with db.tx() as c:
        c.execute(db.keys.insert().values(name=name, hash=hashlib.sha256(key.encode()).hexdigest(), hint=key[-4:], scope=scope,
                                          machine_id=machine_id, created=db.now(), active=True))
    return key


def with_key(*scopes):
    def test(request: Request):
        head = request.headers.get("authorization", "")
        k = db.one(sa.select(db.keys).where(db.keys.c.hash == hashlib.sha256(head.removeprefix("Bearer ").encode()).hexdigest(), db.keys.c.active))
        if not head.startswith("Bearer ") or k is None:
            raise HTTPException(401, "Send a valid key as 'Authorization: Bearer <key>'")
        if k["scope"] not in scopes:
            raise HTTPException(403, "This key may not do that")
        if db.now() - (k["used"] or 0) > 60_000:
            with db.tx() as c:
                c.execute(db.keys.update().where(db.keys.c.id == k["id"]).values(used=db.now()))
        return k
    return test


reader = with_key("read", "tickets")


def _machine(k, ref):
    m = db.machines
    q = sa.select(m).where(m.c.active, (m.c.name == str(ref)) | (m.c.id == (int(ref) if re.fullmatch(r"\d{1,9}", str(ref)) else -1)))
    found = db.rows(q)
    x = next((f for f in found if f["name"] == str(ref)), next(iter(found), None))
    if x is None or (k["machine_id"] and k["machine_id"] != x["id"]):
        raise HTTPException(404, "There is no such machine for this key")
    return x


# ---------------------------------------------------------------- readings in

@router.post("/api/ingest")
async def take_readings(request: Request, k=Depends(with_key("ingest"))):
    """{"machine": "Compressor 1", "readings": [{"sensor": "pressure_bar", "t": 1766900000000, "value": 7.4}]}"""
    if int(request.headers.get("content-length") or 0) > MAX_BODY:
        raise HTTPException(413, "Send at most 5 MB at a time")
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_BODY:
            raise HTTPException(413, "Send at most 5 MB at a time")
    try:
        data = json.loads(body)
        items = data["readings"]
        assert isinstance(items, list)
    except (ValueError, KeyError, TypeError, AssertionError):
        raise HTTPException(400, "Send JSON with a machine and a list of readings") from None
    if len(items) > 50_000:
        raise HTTPException(413, "Send at most 50,000 readings at a time")

    def work():
        return live.ingest(_machine(k, data.get("machine") or k["machine_id"] or "")["id"], items)
    return await run_in_threadpool(work)


# ---------------------------------------------------------------- data out

@router.get("/api/v1/machines")
def api_machines(k=Depends(reader)):
    m = db.machines.c
    q = sa.select(m.id, m.name, m.type, m.status, m.last_t, m.summary).where(m.active).order_by(m.name)
    return db.rows(q.where(m.id == k["machine_id"]) if k["machine_id"] else q)


@router.get("/api/v1/alarms")
def api_alarms(since: int = 0, limit: int = 100, k=Depends(reader)):
    a = db.alarms.c
    q = (sa.select(a.id, a.machine_id, db.machines.c.name.label("machine"), a.start, a.end, a.reasons, a.answer, a.note, a.ack_by)
         .join(db.machines).where(a.end >= since).order_by(a.id.desc()).limit(max(1, min(limit, 1000))))
    return db.rows(q.where(a.machine_id == k["machine_id"]) if k["machine_id"] else q)


@router.get("/api/v1/readings")
def api_readings(machine: str, sensor: str, start: int, end: int, limit: int = 10_000, k=Depends(reader)):
    sid = live.sensor_ids(_machine(k, machine)["id"]).get(sensor)
    if sid is None:
        raise HTTPException(404, "There is no such sensor")
    r = db.readings.c
    with db._engine.connect() as c:
        got = c.execute(sa.select(r.t, r.value).where(r.sensor_id == sid, r.t >= start, r.t <= end).order_by(r.t).limit(max(1, min(limit, 100_000))))
        return {"t_value": [[t, v] for t, v in got]}


@router.get("/api/v1/tickets")
def api_tickets(k=Depends(reader)):
    q = sa.select(db.tickets, db.machines.c.name.label("machine")).join(db.machines).order_by(db.tickets.c.id.desc()).limit(1000)
    return db.rows(q.where(db.tickets.c.machine_id == k["machine_id"]) if k["machine_id"] else q)


@router.post("/api/v1/tickets/{tid}")
async def api_ticket(tid: int, request: Request, k=Depends(with_key("tickets"))):
    """Maintenance software can report back: {"status": "done", "result": "Hose replaced"}"""
    from . import work
    try:
        data = await request.json()
        status, result = data.get("status"), data.get("result")
    except (ValueError, AttributeError):
        raise HTTPException(400, "Send JSON with a status, a result, or both") from None
    if status not in (None, *work.STATUS):
        raise HTTPException(400, f"The status must be one of {', '.join(work.STATUS)}")

    def do():
        old = db.one(sa.select(db.tickets).where(db.tickets.c.id == tid))
        if old is None or (k["machine_id"] and k["machine_id"] != old["machine_id"]):
            raise HTTPException(404, "There is no such ticket")
        new = {"status": status or old["status"], "result": old["result"] if result is None else str(result)[:2000]}
        return work.change(old, new, f"Key {k['name']}")
    return JSONResponse(await run_in_threadpool(do))


# ---------------------------------------------------------------- events out

def tell(c, event, data):
    """Put an event in the queue, in the same step that saved it, so none gets lost."""
    now = db.now()
    for h in db.rows(sa.select(db.hooks).where(db.hooks.c.active), c):
        if event in h["events"].split(","):
            text = "; ".join(data.get("text") or [data.get("title", "")]) if isinstance(data.get("text"), list) else data.get("text") or data.get("title", "")
            body = json.dumps({"event": event, "text": f"{data.get('machine', '')}: {text}", "data": data, "at": now}, ensure_ascii=False)
            c.execute(db.outbox.insert().values(hook_id=h["id"], event=event, body=body, tries=0, next=now, done=False, at=now))


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_open = urllib.request.build_opener(_Stay).open


def post(url, secret, body):
    """Sign with HMAC-SHA256, so the other side can tell that the message is ours."""
    raw = body.encode()
    sign = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    req = urllib.request.Request(url, raw, {"Content-Type": "application/json", "X-Sensor-Check-Signature": f"sha256={sign}", "User-Agent": "SensorCheck"})
    with _open(req, timeout=10) as r:
        r.read(1000)


def tick():
    o, now = db.outbox, db.now()
    q = (sa.select(o, db.hooks.c.url, db.hooks.c.secret).join(db.hooks).where(~o.c.done, o.c.next <= now, db.hooks.c.active).order_by(o.c.id).limit(20))
    for x in db.rows(q):
        try:
            post(x["url"], x["secret"], x["body"])
            v = {"done": True, "error": None}
        except (OSError, ValueError, urllib.error.URLError) as e:
            n = x["tries"]
            v = {"tries": n + 1, "error": str(e)[:300], "done": n >= len(WAITS), "next": now + WAITS[min(n, len(WAITS) - 1)] * 1000}
        with db.tx() as c:
            c.execute(o.update().where(o.c.id == x["id"]).values(**v))


# ---------------------------------------------------------------- the page

def page(request, problem=None, new_key=None, status=200):
    o = db.outbox.c
    return render(request, "connections", status, problem=problem, new_key=new_key, scopes=SCOPES, events=EVENTS,
                  keys=db.rows(sa.select(*[db.keys.c[k] for k in ("id", "name", "scope", "hint", "used")], db.machines.c.name.label("machine")).outerjoin(db.machines).where(db.keys.c.active).order_by(db.keys.c.id)),
                  hooks=db.rows(sa.select(db.hooks).where(db.hooks.c.active).order_by(db.hooks.c.id)),
                  machines=db.rows(sa.select(db.machines.c.id, db.machines.c.name).where(db.machines.c.active).order_by(db.machines.c.name)),
                  failed=db.rows(sa.select(o.event, o.error, o.at, o.tries, o.done).where(o.error.is_not(None)).order_by(o.id.desc()).limit(10)))


@router.get("/connections")
def connections(request: Request, _=Depends(need("manager"))):
    return page(request)


@router.post("/connections/key")
def new_key(request: Request, name: str = Form(""), scope: str = Form(""), machine: str = Form(""), _=Depends(need("manager"))):
    if not name.strip() or scope not in SCOPES:
        return page(request, "Give the key a name and choose what it may do.", status=400)
    mid = int(machine) if machine.isdigit() else None
    if mid and live.machine(mid) is None:
        raise HTTPException(404)
    key = make_key(name.strip()[:60], scope, mid)
    db.log(who(request), "Made a key", name, SCOPES[scope])
    r = page(request, new_key=key)
    r.headers["Cache-Control"] = "no-store"
    return r


@router.post("/connections/key/{kid}/close")
def close_key(request: Request, kid: int, _=Depends(need("manager"))):
    with db.tx() as c:
        c.execute(db.keys.update().where(db.keys.c.id == kid).values(active=False))
        db.log(who(request), "Closed a key", f"Key {kid}", c=c)
    return RedirectResponse("/connections", 303)


@router.post("/connections/hook")
async def new_hook(request: Request, _=Depends(need("manager"))):
    form = await request.form()
    name, url = str(form.get("name") or "").strip()[:60], str(form.get("url") or "").strip()
    events = [e for e in form.getlist("events") if e in EVENTS]

    def do():
        if not name or not events or not re.fullmatch(r"https?://[^\s/]+\S*", url):
            return page(request, "Enter a name, an address that starts with https:// or http://, and at least one event.", status=400)
        secret = secrets.token_hex(20)
        with db.tx() as c:
            c.execute(db.hooks.insert().values(name=name, url=url, secret=secret, events=",".join(events), active=True))
            db.log(who(request), "Added a link to another system", name, c=c)
        return RedirectResponse("/connections", 303)
    return await run_in_threadpool(do)


@router.post("/connections/hook/{hid}/close")
def close_hook(request: Request, hid: int, _=Depends(need("manager"))):
    with db.tx() as c:
        c.execute(db.hooks.update().where(db.hooks.c.id == hid).values(active=False))
        db.log(who(request), "Closed a link", f"Link {hid}", c=c)
    return RedirectResponse("/connections", 303)
