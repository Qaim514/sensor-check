"""Live machines: the overview, one page for each machine, its setup, and copying settings to others."""
from __future__ import annotations

import copy

import numpy as np
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from . import common, connect, db, live, phases, work
from . import engine as E
from .common import need, number, oops, render, state_list, wall, who

router = APIRouter()
m_, DAY, MS = db.machines.c, live.DAY, live.MS
RANGES = {1: "1 day", 7: "7 days", 30: "30 days", 365: "1 year"}


def types():
    return [r["type"] for r in db.rows(sa.select(m_.type).where(m_.active, m_.type != "").distinct().order_by(m_.type))]


def get(mid):
    m = live.machine(mid)
    if m is None:
        raise HTTPException(404)
    return m


def overview():
    rows = db.rows(sa.select(m_.id, m_.name, m_.type, m_.status, m_.last_t, m_.summary, m_.first_t, m_.learn_days, m_.config).where(m_.active).order_by(m_.name))
    a, w = db.alarms.c, db.warnings.c
    count, newest = {}, {}
    for r in db.rows(sa.select(a.machine_id, a.id, a.parts).where(a.answer.is_(None), a.start >= db.now() - 90 * DAY).order_by(a.start)):
        count[r["machine_id"]] = count.get(r["machine_id"], 0) + 1
        newest[r["machine_id"]] = r["parts"]
    early = {r["machine_id"]: r["n"] for r in db.rows(sa.select(w.machine_id, sa.func.count().label("n")).where(w.end >= db.now() - 2 * DAY).group_by(w.machine_id))}
    out = []
    for r in rows:
        r = dict(r)
        cfg, last = r.pop("config") or {}, next(iter(newest.get(r["id"]) or []), None)
        out.append(dict(r, alarms=count.get(r["id"], 0), early=early.get(r["id"], 0) if phases.on(3) else None, reading=reading(cfg, r["summary"]),
                        newest={"sensor": last["sensor"], "side": last["side"]} if last else None))
    return out


def reading(cfg, summary):
    """The one value that says most about a machine: its pressure if it has one, then a temperature, then its first measurement."""
    latest, sensors = (summary or {}).get("latest") or {}, cfg.get("sensors") or {}
    names = [n for n, v in latest.items() if v is not None and sensors.get(n, {}).get("kind") == "value"]
    if not names:
        return None
    rank = {"bar": 0, "psi": 0, "mbar": 0, "kpa": 0, "mpa": 0, "°c": 1, "°f": 1}
    n = min(names, key=lambda x: rank.get((sensors[x].get("unit") or "").lower(), 2))
    return {"sensor": n, "value": latest[n], "unit": sensors[n].get("unit") or ""}


def last_day():
    """What the overview draws for each machine: the last 24 hours, one bar for each hour."""
    now = db.now()
    since, h, a, f = now - DAY, db.hours.c, db.alarms.c, db.faults.c
    out = {}
    for r in db.rows(sa.select(h.machine_id, h.hour, h.known_s, h.loaded_s, h.off_s).where(h.hour > since // live.H).order_by(h.hour)):
        out.setdefault(r["machine_id"], {"hours": [], "alarms": [], "faults": []})["hours"].append([r["hour"] * live.H, r["known_s"], r["loaded_s"], r["off_s"]])
    for key, t in (("alarms", a), ("faults", f)):
        for r in db.rows(sa.select(t.machine_id, t.start, t.end).where(t.end >= since).order_by(t.start).limit(2000)):
            out.setdefault(r["machine_id"], {"hours": [], "alarms": [], "faults": []})[key].append([r["start"], r["end"]])
    return {"from": since, "to": now, "machines": out}


def new_names(text):
    """One name on each line. Every name must be free."""
    names = list(dict.fromkeys(x.strip() for x in text.splitlines() if x.strip()))
    if not names:
        raise E.DataProblem("Give the machine a name.")
    if len(names) > 200 or any(len(n) > 80 for n in names):
        raise E.DataProblem("Use at most 200 names of at most 80 letters.")
    taken = db.rows(sa.select(m_.name).where(m_.name.in_(names)))
    if taken:
        raise E.DataProblem(f"The name {taken[0]['name']} was already used. Choose another one.")
    return names


# ---------------------------------------------------------------- new machines

@router.get("/machines/new")
def new(request: Request, _=Depends(need("engineer"))):
    return render(request, "machine_new", types=types(), machines=db.rows(sa.select(m_.id, m_.name, m_.type).where(m_.active, m_.config.is_not(None)).order_by(m_.name)))


@router.post("/machines/new")
def make(request: Request, names: str = Form(""), type: str = Form(""), copy_from: str = Form(""), limits: str = Form(""), learn_days: str = Form("7")):
    try:
        new = new_names(names)
        days = number(learn_days, "Days to learn")
        if days is None or not 0.5 <= days <= 90:
            raise E.DataProblem("Days to learn must be between 0.5 and 90.")
        src = get(int(copy_from)) if copy_from.isdigit() and phases.on(3) else None
        cfg = live.copy_setup(src["config"], limits == "1") if src and src["config"] else None
    except E.DataProblem as e:
        return oops(request, "The machines were not made", str(e), "/machines/new")
    kind = type.strip()[:60] or (src["type"] if src else "")
    with db.tx() as c:
        for n in new:
            mid = c.execute(db.machines.insert().values(name=n, type=kind, config=cfg, confirmed=cfg is not None, learn_days=days, created=db.now(),
                                                        active=True, status="waiting", version=0)).inserted_primary_key[0]
        db.log(who(request), "Added machines", ", ".join(new)[:200], f"Setup copied from {src['name']}" if cfg else "", c=c)
    return RedirectResponse(f"/machine/{mid}/connect" if len(new) == 1 else "/", 303)


@router.get("/machine/{mid}/connect")
def how(request: Request, mid: int, _=Depends(need("engineer"))):
    m = get(mid)
    return render(request, "connect", m=m, url=str(request.base_url).rstrip("/"), key=None, sensors=list(live.sensor_ids(mid)))


@router.post("/machine/{mid}/connect")
def key(request: Request, mid: int):
    m = get(mid)
    k = connect.make_key(f"Gateway for {m['name']}"[:60], "ingest", mid)
    db.log(who(request), "Made a key", m["name"], "Add readings")
    r = render(request, "connect", m=m, url=str(request.base_url).rstrip("/"), key=k, sensors=list(live.sensor_ids(mid)))
    r.headers["Cache-Control"] = "no-store"
    return r


# ---------------------------------------------------------------- one machine

def shown(m, days):
    """The period on the page, in UTC milliseconds. It ends at the newest reading."""
    end = max(m["last_t"] or 0, db.now() if m["last_live"] else 0)
    return max(end - days * DAY, m["first_t"] or 0), end


@router.get("/machine/{mid}")
def page(request: Request, mid: int, days: int = 1):
    m, days = get(mid), days if days in RANGES else 1
    cfg = m["config"]
    if not cfg or not m["last_t"]:
        return render(request, "machine_wait", m=m)
    a, b = shown(m, days)
    zone = common.tz()
    w = lambda ms: wall(ms, zone)  # noqa: E731
    f, al = db.faults, db.alarms
    faults = [dict(x, start=w(max(x["start"], a)), end=w(x["end"]), began=w(x["start"])) for x in db.rows(
        sa.select(f).where(f.c.machine_id == mid, f.c.end >= a).order_by(f.c.start.desc()).limit(1500))]
    rows, about = work.open_alarms(mid)
    period = db.rows(sa.select(al).where(al.c.machine_id == mid, al.c.end >= a).order_by(al.c.start).limit(500))
    marks = []
    for x in period:
        parts = [dict(p, start=w(max(p["start"] // MS, a)), end=w(p["end"] // MS)) for p in x["parts"] if p["end"] // MS >= a]
        marks.append({"key": str(x["id"]), "start": w(max(x["start"], a)), "end": w(x["end"]), "alarms": parts, "reasons": x["reasons"]})
    result = common.load(live.FOLDER / str(mid), "result")
    names = [n for n in live.sensor_ids(mid) if cfg["sensors"].get(n, {}).get("kind", "ignore") != "ignore"]
    states = state_list(result or {"states": sorted({s for x in cfg["sensors"].values() for s in x["limits"]}) or ["running"]})
    learn = (w(max(m["normal_from"], a)), w(max(m["normal_to"], a))) if m["normal_from"] is not None else (w(a), w(b) if m["status"] == "learning" else w(a))
    strip = common.strip_data(w(a), w(b), learn, names, faults, marks, bool(cfg["share"].get("limit") and result))
    ws = db.warnings
    limited = [n for n in names if cfg["sensors"][n]["kind"] == "value"]
    return render(request, "machine", m=m, cfg=cfg, days=days, ranges=RANGES, strip=strip, rows=rows, about=about, faults=faults, names=names,
                  r={"sensors": names, "states": states}, states=states, limited=limited, base=f"/machine/{mid}", hints=suggestions(m, rows),
                  warnings=db.rows(sa.select(ws).where(ws.c.machine_id == mid, ws.c.end >= db.now() - 2 * DAY).order_by(ws.c.id.desc())) if phases.on(3) else [],
                  changes=[dict(x, **{"from": x["old"], "to": x["new"], "at": wall(x["at"]) / 1e9}) for x in db.rows(
                      sa.select(db.limit_changes).where(db.limit_changes.c.machine_id == mid).order_by(db.limit_changes.c.id))],
                  health=(m["summary"] or {}).get("health", []), latest=(m["summary"] or {}).get("latest", {}),
                  siblings=[x["name"] for x in db.rows(sa.select(m_.name).where(m_.active, m_.type == m["type"], m_.type != "", m_.id != mid))] if phases.on(3) else [],
                  no_limits=[s for s in states if m["normal_from"] is not None and limited and not any(s in cfg["sensors"][c]["limits"] for c in limited)])


def _answered(m):
    a = db.alarms.c
    rows = db.rows(sa.select(a.id, a.parts, a.answer).where(a.machine_id == m["id"], a.answer.in_(("real", "false")), a.end >= db.now() - 180 * DAY))
    msgs = [{"key": str(x["id"]), "alarms": [p for p in x["parts"] if p["side"] != "silent"]} for x in rows]
    return msgs, {str(x["id"]): {"answer": x["answer"]} for x in rows}


def suggestions(m, _rows=None):
    return E.suggest_limits(*_answered(m), m["config"]) if m["config"] else []


def write_limits(request, m, todo, why):
    cfg = copy.deepcopy(m["config"])
    with db.tx() as c:
        for sensor, state, side, new in todo:
            old, unit = common.put_limit(cfg, sensor, state, side, new)
            c.execute(db.limit_changes.insert().values(machine_id=m["id"], sensor=sensor, state=state, side=side, old=old, new=new, unit=unit,
                                                       who=who(request), why=why, at=db.now()))
        if not live.save_config(m, cfg, c):
            raise HTTPException(409, "Someone else changed this machine at the same moment. Open it again.")
        db.log(who(request), "Changed limits", m["name"], f"{len(todo)} limit{'s' if len(todo) != 1 else ''}, {why}", c=c)


@router.post("/machine/{mid}/approve")
def approve(request: Request, mid: int, sensor: str = Form(...), state: str = Form(...), side: str = Form(...)):
    m = get(mid)
    hint = next((h for h in suggestions(m) if (h["sensor"], h["state"], h["side"]) == (sensor, state, side) and not h["blocked"]), None)
    if hint is None:
        raise HTTPException(404)
    write_limits(request, m, [(sensor, state, side, hint["new"])], "false alarm answers")
    return RedirectResponse(f"/machine/{mid}#limits", 303)


@router.post("/machine/{mid}/limits")
async def limits(request: Request, mid: int):
    form = await request.form()

    def do():
        m = get(mid)
        cfg = m["config"]
        names = [n for n in live.sensor_ids(mid) if cfg["sensors"].get(n, {}).get("kind", "ignore") != "ignore"]
        states = (common.load(live.FOLDER / str(mid), "result") or {}).get("states") or sorted({s for x in cfg["sensors"].values() for s in x["limits"]}) or ["running"]
        try:
            todo = common.read_limits(form, {"sensors": names, "states": states}, cfg)
        except E.DataProblem as e:
            return oops(request, "The limits were not saved", str(e), f"/machine/{mid}#limits")
        if todo:
            write_limits(request, m, todo, "edited by hand")
        return RedirectResponse(f"/machine/{mid}#limits", 303)
    return await run_in_threadpool(do)


@router.post("/machine/{mid}/copy")
def copy_to_type(request: Request, mid: int):
    """Give every other machine of this type the same setup. Each keeps the limits it learned itself."""
    m = get(mid)
    others = db.rows(sa.select(db.machines).where(m_.active, m_.type == m["type"], m_.type != "", m_.id != mid))
    if not others or not m["config"]:
        raise HTTPException(404)
    with db.tx() as c:
        for o in others:
            cfg = live.copy_setup(m["config"])
            old = o["config"] or {}
            if old:
                cfg["share"] = old["share"]
                cfg["copied_limits"] = old.get("copied_limits", False)
                cfg.update({k: old[k] for k in ("measured", "interval_s") if k in old})
                same = cfg["state"] == old["state"]     # other states need other limits
                for n, s in cfg["sensors"].items():
                    if n in old["sensors"] and same and old["sensors"][n]["kind"] == s["kind"]:
                        s["limits"] = old["sensors"][n]["limits"]
                cfg["sensors"].update({n: s for n, s in old["sensors"].items() if n not in cfg["sensors"]})
            if not live.save_config(o, cfg, c, confirmed=True):
                raise HTTPException(409, "Someone else changed one of these machines. Try again.")
        db.log(who(request), "Copied a setup", m["name"], f"To {', '.join(o['name'] for o in others)}", c=c)
    return RedirectResponse("/", 303)


@router.post("/machine/{mid}/remove")
def remove(request: Request, mid: int, _=Depends(need("manager"))):
    m = get(mid)
    with db.tx() as c:
        c.execute(db.machines.update().where(m_.id == mid).values(active=False, name=f"{m['name']} (removed {mid})"))
        c.execute(db.keys.update().where(db.keys.c.machine_id == mid).values(active=False))
        db.log(who(request), "Removed a machine", m["name"], "Its readings are still in the database", c=c)
    return RedirectResponse("/", 303)


# ---------------------------------------------------------------- setup

def setup_page(request, m, cfg, problem=None, status=200, dates=None):
    zone = common.tz()
    local = lambda ms: "" if ms is None else str(np.datetime64(wall(ms, zone), "ns").astype("datetime64[m]"))  # noqa: E731
    latest = (m["summary"] or {}).get("latest", {})
    return render(request, "setup", status, meta={"name": m["name"], "id": m["id"]}, cfg=cfg, cols=[], names=list(cfg["sensors"]),
                  peek={k: f"{v:g}" for k, v in latest.items() if v is not None}, problem=problem, checked=True, live=m, base=f"/machine/{m['id']}",
                  normal=dates or (local(m["normal_from"]), local(m["normal_to"])))


@router.get("/machine/{mid}/setup")
def setup(request: Request, mid: int):
    m = get(mid)
    return setup_page(request, m, m["config"]) if m["config"] else render(request, "machine_wait", m=m)


@router.post("/machine/{mid}/setup")
async def save_setup(request: Request, mid: int):
    from .main import normal_dates, read_setup
    form = await request.form()

    def do():
        m = get(mid)
        if not m["config"]:
            raise HTTPException(404)
        cfg = copy.deepcopy(m["config"])
        dates = None
        try:
            read_setup(form, cfg, m["config"])
            dates = normal_dates(form)
            if (dates[0] is None) != (dates[1] is None):
                raise E.DataProblem("Enter both dates of the normal period, or none.")
            days = number(form.get("learn_days"), "Days to learn")
            if days is None or not 0.5 <= days <= 90:
                raise E.DataProblem("Days to learn must be between 0.5 and 90.")
            if not form.get("keep_limits"):
                cfg["copied_limits"] = False
            zone = common.tz()
            a, b = (None if x is None else common.from_wall(np.datetime64(x, "ms").astype("int64"), zone) for x in dates)
            if a is not None and b <= (m["first_t"] or 0):
                raise E.DataProblem("There are no readings in the normal period. Choose other dates.")
            if not live.save_config(m, cfg, confirmed=True, learn_days=days, normal_from=a, normal_to=b, type=(form.get("type") or "").strip()[:60]):
                raise E.DataProblem("Someone else saved this setup at the same moment. Open the page again.")
        except E.DataProblem as e:
            return setup_page(request, m, cfg, str(e), 400, dates and [x or "" for x in dates])
        db.log(who(request), "Changed the setup", m["name"])
        try:
            live.check(mid)
        except E.DataProblem as e:
            return setup_page(request, get(mid), cfg, f"Saved, but the check could not run. {e}", 400)
        return RedirectResponse(f"/machine/{mid}", 303)
    return await run_in_threadpool(do)


# ---------------------------------------------------------------- chart

@router.get("/api/machine/{mid}/series")
def series(mid: int, sensor: str, days: int = 1, start: int | None = None, end: int | None = None):
    m = get(mid)
    zone = common.tz()
    a, b = (common.from_wall(start, zone), common.from_wall(end, zone)) if start is not None and end is not None else shown(m, days if days in RANGES else 1)
    folder = live.FOLDER / str(mid)
    r = common.load(folder, "result")
    if r and a >= r["since"] - 60_000 and r.get("tz") == zone.key and m["config"]:
        return common.series_from(folder, r, m["config"], sensor, wall(a, zone) // MS, wall(b, zone) // MS)
    return long_series(m, sensor, a, b, zone)


def long_series(m, sensor, a, b, zone, points=1200):
    """The lowest and highest reading of each small slice, worked out by the database."""
    empty = {"good": [[], []], "bad": [[], []], "hi": None, "lo": None, "states": None}
    size = max(1000, (b - a) // points)
    if sensor == E.SHARE:
        h = db.hours.c
        got = db.rows(sa.select(h.hour, h.share).where(h.machine_id == m["id"], h.hour >= a // live.H, h.hour <= b // live.H).order_by(h.hour))
        xs, lo = [x["hour"] * live.H for x in got], [x["share"] for x in got]
        top = m["config"]["share"]["limit"]
        ys = [None if y is None else round(y, 1) for y in lo]
        return dict(empty, good=[[wall(x, zone) // MS for x in xs], ys], hi=[[wall(a, zone) // MS, wall(b, zone) // MS], [top, top]] if top else None)
    sid = live.sensor_ids(m["id"]).get(sensor)
    if sid is None:
        raise HTTPException(404)
    r = db.readings.c
    slot = r.t - r.t % sa.literal_column(str(int(size)))     # a plain number, so PostgreSQL sees the same text in GROUP BY
    q = sa.select(slot.label("s"), sa.func.min(r.value).label("lo"), sa.func.max(r.value).label("hi")).where(r.sensor_id == sid, r.t >= a, r.t <= b)
    got = db.rows(q.group_by(slot).order_by(slot))
    xs, ys, last = [], [], None
    hole = max(3 * size, 3000 * m["config"]["interval_s"])
    for x in got:
        if last is not None and x["s"] - last > hole:
            xs.append(wall(last, zone) // MS + 1)
            ys.append(None)
        t = wall(x["s"], zone) // MS
        xs += [t, t + size // 2]
        ys += [round(x["lo"], 4), round(x["hi"], 4)]
        last = x["s"]
    out = dict(empty, good=[xs, ys])
    seen = [y for y in ys if y is not None]
    if seen:
        lo, hi = np.quantile(seen, [0.002, 0.998])
        pad = 0.08 * (hi - lo) or max(abs(hi) * 0.1, 1)
        out["range"] = [float(lo - pad), float(hi + pad)]
    return out
