"""Live readings: take them in, check the newest ones again and again, and keep what was found.

Each check puts the machine's normal period in front of its newest readings, so the same
engine that checks a file also checks a live machine. A quick check looks at the last day.
A slow one, once an hour, looks at two weeks for meters, drift and early warnings.
"""
from __future__ import annotations

import copy
import logging
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np
import pandas as pd
import sqlalchemy as sa

from . import advanced, common, db, phases, ranking
from . import engine as E

log = logging.getLogger("sensor_check")
FOLDER = Path("data") / "live"
MS = 1_000_000
H = 3_600_000
DAY = 24 * H
QUICK, SLOW, MOST = DAY, 14 * DAY, 14 * DAY
SILENT = "No readings"
_locks: dict[int, threading.Lock] = {}
_baseline: OrderedDict = OrderedDict()
m_ = db.machines.c


def machine(mid):
    return db.one(sa.select(db.machines).where(m_.id == mid, m_.active))


def sensor_ids(mid, c=None):
    return {r["name"]: r["id"] for r in db.rows(sa.select(db.sensors.c.name, db.sensors.c.id).where(db.sensors.c.machine_id == mid).order_by(db.sensors.c.id), c)}


# ---------------------------------------------------------------- taking readings in

def read_time(x):
    """Milliseconds in UTC, from a number of seconds or milliseconds, or an ISO date with a time zone."""
    if isinstance(x, bool) or x is None:
        return None
    if isinstance(x, (int, float)):
        if not np.isfinite(x):
            return None
        return int(x if x > 1e11 else x * 1000)
    try:
        t = pd.Timestamp(str(x))
        if t is pd.NaT:
            return None
        return int((t.tz_localize("UTC") if t.tz is None else t).timestamp() * 1000)
    except (ValueError, OverflowError):
        return None


def ingest(mid, items):
    """Store new readings. Bad ones are counted and told back, never guessed at."""
    now = db.now()
    good, bad = {}, {}

    def refuse(why):
        bad[why] = bad.get(why, 0) + 1
    for x in items:
        if not isinstance(x, dict):
            refuse("not a reading")
            continue
        name, t, v = str(x.get("sensor") or "").strip()[:120], read_time(x.get("t")), x.get("value")
        try:
            v = float(v)
        except (TypeError, ValueError):
            v = np.nan
        if not name:
            refuse("no sensor name")
        elif t is None or t < 946_684_800_000:
            refuse("time could not be read")
        elif t > now + DAY:
            refuse("time is in the future")
        elif not np.isfinite(v):
            refuse("value is not a number")
        else:
            good.setdefault(name, []).append((t, v))
    with db.tx() as c:
        ids = sensor_ids(mid, c)
        for name in [n for n in good if n not in ids]:
            if len(ids) >= 500:
                bad["too many sensors"] = bad.get("too many sensors", 0) + len(good.pop(name))
                continue
            db_ins = db.sensors.insert().values(machine_id=mid, name=name)
            ids[name] = c.execute(db_ins).inserted_primary_key[0]
        for name, xs in good.items():
            db.add_readings(c, ids[name], *zip(*xs))
        wrong_time = sum(n for why, n in bad.items() if why.startswith("time"))
        if wrong_time:
            _wrong_time(c, mid, now, wrong_time)
        if good:
            ts = [t for xs in good.values() for t, _ in xs]
            lo, hi = min(ts), max(ts)
            c.execute(db.machines.update().where(m_.id == mid).values(
                first_t=sa.case((m_.first_t.is_(None) | (m_.first_t > lo), lo), else_=m_.first_t),
                last_t=sa.case((m_.last_t.is_(None) | (m_.last_t < hi), hi), else_=m_.last_t),
                recheck_from=sa.case((m_.recheck_from.is_(None) | (m_.recheck_from > lo), lo), else_=m_.recheck_from), last_live=now))
    return {"stored": sum(map(len, good.values())), "refused": bad}


def _wrong_time(c, mid, now, n):
    """One line an hour is enough to show that a clock is wrong."""
    f = db.faults
    old = db.one(sa.select(f).where(f.c.machine_id == mid, f.c.type == "clock", f.c.start > now - H).limit(1), c)
    rows = n + (old["rows"] if old else 0)
    text = f"The time could not be read or is in the future in {rows:,} reading{'s' if rows != 1 else ''}. Not stored"
    if old:
        c.execute(f.update().where(f.c.id == old["id"]).values(rows=rows, text=text, end=now))
    else:
        c.execute(f.insert().values(machine_id=mid, sensor=E.ALL, type="clock", start=now, end=now, rows=rows, text=text))


# ---------------------------------------------------------------- readings as a table

def grid(ids, t0, t1, step):
    """One row for each interval and one column for each sensor. Intervals with no readings at all are left out."""
    b0, n = t0 // step, t1 // step - t0 // step + 1
    cols = {}
    with db._engine.connect() as c:
        for name, sid in ids.items():
            r = db.readings.c
            got = c.execute(sa.select(r.t, r.value).where(r.sensor_id == sid, r.t >= t0, r.t <= t1).order_by(r.t)).fetchall()
            v = np.full(n, np.nan)
            if got:
                ts, vs = zip(*got)          # much faster than giving the rows to numpy
                v[np.array(ts, "int64") // step - b0] = vs
            cols[name] = v
    if not cols:
        return pd.DataFrame({"time": np.empty(0, "int64")})
    full = np.isfinite(np.column_stack(list(cols.values()))).any(1)
    # sensors of one machine are not read at the same moment, so a value may stand for the next two rows
    df = pd.DataFrame(cols).ffill(limit=2)[full]
    df.insert(0, "time", (np.flatnonzero(full) + b0) * step * MS)
    return df.reset_index(drop=True)


def usual_step(ids, t1):
    """The normal time between two readings, in seconds, from the busiest sensor."""
    best = None
    with db._engine.connect() as c:
        for sid in ids.values():
            r = db.readings.c
            t = [x[0] for x in c.execute(sa.select(r.t).where(r.sensor_id == sid, r.t <= t1).order_by(r.t.desc()).limit(500))]
            if len(t) > 5:
                s = float(np.median(-np.diff(t))) / 1000
                best = s if best is None else min(best, s)
    return max(1.0, round(best or 10.0, 1 if (best or 10) < 5 else 0))


def baseline(m, ids, step):
    """The normal period, kept in memory because it does not change."""
    a, b = max(m["normal_from"], m["normal_to"] - MOST), m["normal_to"]
    key = (m["id"], a, b, step, tuple(ids.items()))
    if key not in _baseline:
        _baseline[key] = grid(ids, a, b, step)
        while len(_baseline) > 64:
            _baseline.popitem(last=False)
    _baseline.move_to_end(key)
    return _baseline[key]


# ---------------------------------------------------------------- one check of one machine

def check(mid, slow=False):
    with _locks.setdefault(mid, threading.Lock()):
        m = machine(mid)
        if m is None or m["last_live"] is None:
            return None
        with db.tx() as c:
            c.execute(db.machines.update().where(m_.id == mid).values(recheck_from=None))
        try:
            return _check(m, slow)
        except Exception:
            # try the same readings again next time
            with db.tx() as c:
                if m["recheck_from"]:
                    c.execute(db.machines.update().where(m_.id == mid, m_.recheck_from.is_(None)).values(recheck_from=m["recheck_from"]))
            raise


def catching_up(m, now):
    """Old readings are still pouring in, for example after a day without a connection."""
    return m["recheck_from"] is not None and m["recheck_from"] < now - H and m["last_live"] > now - 60_000


def _set(mid, **v):
    with db.tx() as c:
        c.execute(db.machines.update().where(m_.id == mid).values(**v))


def save_config(m, cfg, c=None, **more):
    """Save the setup, unless a person changed it in the meantime."""
    q = db.machines.update().where(m_.id == m["id"], m_.version == m["version"]).values(config=cfg, version=m["version"] + 1, **more)
    if c is not None:
        return c.execute(q).rowcount == 1
    with db.tx() as c:
        return c.execute(q).rowcount == 1


def _first_setup(m, ids, now):
    """Guess the setup of sensors that have none yet. False when there is too little to guess from."""
    cfg = m["config"]
    new = [n for n in ids if n not in (cfg or {}).get("sensors", {})]
    if cfg and not new and cfg.get("measured"):
        return cfg
    if m["last_t"] - m["first_t"] < H // 2:
        return None
    step = usual_step(ids, now)
    df = grid(ids, max(m["first_t"], m["last_t"] - 2 * DAY), m["last_t"], int(step * 1000))
    if len(df) < 100:
        return None
    guess = E.guess_config(df)
    if cfg is None:
        cfg = guess
    else:
        cfg = copy.deepcopy(cfg)
        cfg["sensors"].update({n: guess["sensors"][n] for n in new if n in guess["sensors"]})
    cfg.update(interval_s=step, measured=True, time_col="time")
    cfg["settle_s"], cfg["hold_s"] = max(cfg["settle_s"], 2 * step), max(cfg["hold_s"], 3 * step)
    for n in new:       # a column with nothing in it yet
        cfg["sensors"].setdefault(n, {"kind": "ignore", "unit": "", "min": None, "max": None, "compare_with": None, "limits": {}})
    if not save_config(m, cfg):
        return None
    m["version"] += 1
    m["config"] = cfg
    return cfg


def _check(m, slow):
    mid, now = m["id"], db.now()
    ids = sensor_ids(mid)
    cfg = _first_setup(m, ids, now)
    wait = max(300_000, 10_000 * (cfg or {}).get("interval_s", 10))
    # readings may arrive now and still be old: the gateway is catching up, or a clock is wrong
    silent, late = now - max(m["last_t"], m["last_live"]) > wait, abs(now - m["last_t"]) > max(wait, H // 2)
    odd = "silent" if silent else "late" if late else None
    if cfg is None:
        _set(mid, checked=now, status=odd or "starting")
        return None

    just_learned = False
    if not catching_up(m, now) and m["normal_from"] is None and m["last_t"] - m["first_t"] >= m["learn_days"] * DAY:
        m["normal_from"], m["normal_to"], just_learned = m["first_t"], int(m["first_t"] + m["learn_days"] * DAY), True
        _baseline.clear()
        if not m["confirmed"]:      # nobody has corrected the first guesses, so guess again from more data
            t0 = max(m["first_t"], m["normal_to"] - MOST)
            again = E.guess_config(grid(ids, t0, m["normal_to"], int(cfg["interval_s"] * 1000)))
            cfg = {**cfg, "sensors": {**cfg["sensors"], **again["sensors"]}, "state": again["state"]}
    learned = m["normal_from"] is not None

    span = SLOW if slow else QUICK
    deep = slow and phases.on(3)        # meters, expected values and early warnings
    since = max(min(now - span, m["recheck_from"] or now), now - MOST)
    run = copy.deepcopy(cfg)
    if just_learned:
        run["share"].update(limit=None, normal=None)
        for s in run["sensors"].values():
            s["limits"] = {}
        run.pop("copied_limits", None)
    step = int(cfg["interval_s"] * 1000)
    if learned:
        if m["normal_to"] < since:
            df = pd.concat([baseline(m, ids, step), grid(ids, since, now + DAY, step)], ignore_index=True)
        else:
            df = grid(ids, min(max(m["normal_from"], m["normal_to"] - MOST), since), now + DAY, step)
        run.update(normal_from=m["normal_from"] * MS, normal_to=m["normal_to"] * MS)
    else:
        df = grid(ids, max(m["first_t"], since), now + DAY, step)
        run.update(normal_from=None, normal_to=None, learn_pct=100)
        if not run.get("copied_limits"):
            run["share"] = {"on": False, "limit": None, "normal": None}
    if len(df) < 60:
        _set(mid, checked=now, status=odd or "starting")
        return None
    r, d, share = E.analyse(df, run, (now + DAY) * MS, since_ns=since * MS, slow=deep)
    if learned and m["normal_to"] < since:
        # the time between the normal period and the newest readings was left out on purpose. It is not a hole
        for f in r["faults"]:
            if f["sensor"] == E.ALL and f["type"] == "missing" and f["start"] < since * MS:
                f["start"] = since * MS
                f["text"] = f"No rows at all for {E.how_long((f['end'] - f['start']) / E.NS)}"
        r["faults"] = [f for f in r["faults"] if not (f["sensor"] == E.ALL and f["end"] - f["start"] <= 3 * step * MS)]
    if not learned and not run.get("copied_limits"):
        r["messages"] = []          # there is nothing to compare with yet

    # keep limits that this check learned, for the whole machine or for a sensor that had none
    filled = learned and (any(s["limits"] and not cfg["sensors"][n]["limits"] for n, s in run["sensors"].items())
                          or (cfg["share"]["limit"] is None and run["share"]["limit"] is not None))
    if just_learned or filled:
        cfg = {**run, "normal_from": None, "normal_to": None}
        if not save_config(m, cfg, normal_from=m["normal_from"], normal_to=m["normal_to"]):
            return None             # a person saved the setup at the same moment. The next check uses theirs
        db.log("Sensor Check", "Learned what is normal", m["name"], f"From {common.when(common.wall(m['normal_from']))} to {common.when(common.wall(m['normal_to']))}")

    first = int(np.searchsorted(d.t, since * MS))
    status = odd or ("learning" if not learned else "running")
    with db.tx() as c:
        if silent:
            r["faults"].append({"sensor": E.ALL, "type": "missing", "start": m["last_t"] * MS, "end": now * MS, "rows": 0,
                                "text": f"No readings since {common.when(common.wall(m['last_t']))}"})
        kinds = [k for k in E.FAULTS if k != "clock" and (deep or k not in E.ADVICE)]
        _keep_faults(c, mid, r["faults"], since, kinds, now)
        for g in r["messages"]:
            _keep_alarm(c, m, g["alarms"], run, now)
        if silent and now - max(m["last_t"], m["last_live"]) >= common.site("silent_min") * 60_000:
            _keep_alarm(c, m, [{"sensor": E.ALL, "unit": "", "state": "any", "side": "silent", "peak": 0, "limit": 0, "times": 1,
                                "active_s": (now - m["last_t"]) / 1000, "start": m["last_t"] * MS, "end": now * MS}], run, now)
        part = slice(first, None)
        new = _part(d, part)
        db.upsert(c, db.hours, [dict(zip(("machine_id", "hour", "known_s", "loaded_s", "off_s", "kwh", "share"), [mid, *h])) for h in
                                advanced.hourly(new, run, None if share is None else share[part]) if h[0] * H >= since] if len(new.t) else [])
        db.upsert(c, db.days, [dict(zip(("machine_id", "sensor", "state", "day", "low", "high", "hours"), [mid, *x])) for x in
                               advanced.daily_levels(new, run) if x[2] * DAY >= since] if len(new.t) else [])
        if deep and learned:
            _keep_warnings(c, m, run, now)
        r["health"] = _trust(new, r["sensors"], since)
        summary = {"faults": len({(f["sensor"], f["type"]) for f in r["faults"] if f["end"] >= (now - 2 * H) * MS and f["type"] not in ("spike", "reset")}),
                   "health": r["health"], "latest": {k: E._num(v[-1]) for k, v in d.cols.items()}, "state": str(d.state[-1])}
        c.execute(db.machines.update().where(m_.id == mid).values(checked=now, status=status, summary=summary, **({"slow_checked": now} if slow else {})))
    if not slow and first < len(d.t):
        folder = FOLDER / str(mid)
        folder.mkdir(parents=True, exist_ok=True)
        zone = common.tz()
        # the clock can only shift by whole minutes, so shift every row by the offset of its hour
        hour = d.t[first:] // (H * MS)
        u, back = np.unique(hour, return_inverse=True)
        off = np.array([common.wall(int(h) * H, zone) - int(h) * H * MS for h in u], "int64")[back]
        common.store_check(folder, r, d, share, first, d.t + np.r_[np.zeros(first, "int64"), off])
        common.save(folder, "result", {"sensors": r["sensors"], "states": r["states"], "since": since, "until": now, "tz": zone.key})
    return r


def _trust(d, names, since):
    """Percent of the checked period with a healthy reading, for each sensor. Holes count as not trusted."""
    whole = max(float(d.dt.sum()), (int(d.t[-1]) - since * MS) / E.NS) if len(d.t) else 0
    return [{"sensor": c, "trusted": 100 * float(d.dt[np.isin(d.label[c], ("", "reset"))].sum()) / whole} for c in names] if whole > 0 else []


def _part(d, cut):
    """The newest rows of a check, for the summaries."""
    p = copy.copy(d)
    p.t, p.dt, p.state, p.since = d.t[cut], d.dt[cut], d.state[cut], d.since[cut]
    p.cols, p.label = {k: v[cut] for k, v in d.cols.items()}, {k: v[cut] for k, v in d.label.items()}
    return p


# ---------------------------------------------------------------- keeping what was found

def _keep_faults(c, mid, found, since, kinds, now):
    """Replace the problems of the checked period. Problems that began earlier keep their real start."""
    f = db.faults
    here = (f.c.machine_id == mid) & f.c.type.in_(kinds)
    old = db.rows(sa.select(f).where(here, f.c.end >= since - 60_000), c)
    before = [o for o in old if o["start"] < since]
    c.execute(f.delete().where(f.c.id.in_([o["id"] for o in old])))
    rows, used = [], set()
    for x in found:
        if x["type"] not in kinds:
            continue
        a, b = x["start"] // MS, x["end"] // MS
        for o in before:
            if (o["sensor"], o["type"]) == (x["sensor"], x["type"]) and a <= max(o["end"], since) + 1_800_000:
                a = min(a, o["start"])
                used.add(o["id"])
        rows.append({"machine_id": mid, "sensor": x["sensor"], "type": x["type"], "start": a, "end": b, "rows": x["rows"], "text": x["text"]})
    for o in before:
        if o["id"] not in used:
            rows.append({k: o[k] for k in ("machine_id", "sensor", "type", "start", "rows", "text")} | {"end": min(o["end"], since)})
    if rows:
        c.execute(f.insert(), rows)


def _cause(a):
    return (a["sensor"], a["state"], a["side"])


def _keep_alarm(c, m, parts, cfg, now, imported=False, answer=None):
    """Add a new message, or make a known one longer. The same alarm within 12 hours stays one message."""
    t = db.alarms
    start, end = min(p["start"] for p in parts) // MS, max(p["end"] for p in parts) // MS
    causes = {_cause(p) for p in parts}
    near = db.rows(sa.select(t).where(t.c.machine_id == m["id"], t.c.end >= start - 12 * H, t.c.start <= end).order_by(t.c.start.desc()), c)
    old = next((o for o in near if causes & {tuple(x) for x in o["causes"]}), None)
    if old is None:
        text = [{"text": f"No readings have arrived since {common.when(common.wall(start))}. Nobody is watching this machine", "sensor": E.ALL,
                 "times": 1, "active_s": (end - start) / 1000}] if parts[0]["side"] == "silent" else E.reasons(parts)
        late = end < now - H or imported
        aid = c.execute(t.insert().values(
            machine_id=m["id"], start=start, end=end, reasons=text, causes=sorted(causes), parts=parts[:500], facts=ranking.facts(parts, cfg),
            created=now, imported=imported, page="none" if late else "waiting", **(answer or {}))).inserted_primary_key[0]
        if not imported:
            from . import connect
            connect.tell(c, "alarm.new", {"alarm": aid, "machine": m["name"], "start": start, "text": [x["text"] for x in text]})
        return aid
    # parts that began before the checked period come back with a later start, so join them to the ones we have
    have = old["parts"]
    for p in parts:
        same = next((h for h in have if _cause(h) == _cause(p) and p["start"] <= h["end"] + 1 and p["end"] >= h["start"]), None)
        if same is None:
            have.append(p)
        else:
            more = max(0, (p["start"] - same["start"]) / E.NS) if p["start"] > same["start"] else 0
            same["active_s"] = max(same["active_s"], min(p["active_s"] + more, (max(p["end"], same["end"]) - min(p["start"], same["start"])) / E.NS))
            same["peak"] = max(same["peak"], p["peak"]) if p["side"] != "below" else min(same["peak"], p["peak"])
            same["times"] = max(same["times"], p["times"])
            same["start"], same["end"] = min(same["start"], p["start"]), max(same["end"], p["end"])
    have = sorted(have, key=lambda p: p["start"])[-500:]
    text = old["reasons"] if parts[0]["side"] == "silent" else E.reasons(have)
    c.execute(t.update().where(t.c.id == old["id"]).values(
        start=min(old["start"], start), end=max(old["end"], end), parts=have, reasons=text,
        causes=sorted({tuple(x) for x in old["causes"]} | causes), facts=ranking.facts(have, cfg)))
    return old["id"]


def _keep_warnings(c, m, cfg, now):
    today = now // DAY
    x = db.days.c
    levels = [tuple(r) for r in c.execute(sa.select(x.sensor, x.state, x.day, x.low, x.high, x.hours)
                                          .where(x.machine_id == m["id"], x.day >= today - 28, x.day < today))]
    w = db.warnings
    for e in advanced.early_warnings(levels, cfg):
        a, b = e["start"] // MS, e["end"] // MS
        if b < now - 2 * DAY:
            continue
        old = db.one(sa.select(w).where(w.c.machine_id == m["id"], w.c.sensor == e["sensor"], w.c.state == e["state"], w.c.side == e["side"],
                                        w.c.end >= a - 3 * DAY).order_by(w.c.id.desc()).limit(1), c)
        if old:
            c.execute(w.update().where(w.c.id == old["id"]).values(end=max(b, old["end"]), text=e["text"]))
        else:
            c.execute(w.insert().values(machine_id=m["id"], start=a, end=b, **{k: e[k] for k in ("sensor", "state", "side", "text")}))
            from . import connect
            connect.tell(c, "warning.new", {"machine": m["name"], "text": e["text"]})


# ---------------------------------------------------------------- from a file to a live machine

def from_report(name, kind, df, cfg, answers_of, who):
    """Make a machine from a checked file: its setup, limits, normal period, readings, alarms and answers."""
    zone, now = common.tz(), db.now()
    run = copy.deepcopy(cfg)
    r, d, share = E.analyse(df, run, slow=phases.on(3))
    utc = common.to_utc_ms(d.t, zone)
    lo, hi = common.from_wall(r["learn_start"] // MS, zone), common.from_wall(r["learn_end"] // MS, zone)
    use = ((utc >= hi - MOST) & (utc <= hi) & (utc >= lo)) | (utc >= utc[-1] - MOST)
    keep = {**run, "time_col": "time", "normal_from": None, "normal_to": None, "measured": True}
    with db.tx() as c:
        mid = c.execute(db.machines.insert().values(
            name=name, type=kind, config=keep, confirmed=True, learn_days=7.0, normal_from=lo, normal_to=hi, created=now, active=True,
            first_t=int(utc[0]), last_t=int(utc[-1]), status="waiting", version=0)).inserted_primary_key[0]
        for s, conf in keep["sensors"].items():
            if conf["kind"] != "ignore" and s in d.cols:
                sid = c.execute(db.sensors.insert().values(machine_id=mid, name=s)).inserted_primary_key[0]
                db.add_readings(c, sid, utc[use], d.cols[s][use])
        d.t = utc * MS
        db.upsert(c, db.hours, [dict(zip(("machine_id", "hour", "known_s", "loaded_s", "off_s", "kwh", "share"), [mid, *h])) for h in advanced.hourly(d, run, share)])
        db.upsert(c, db.days, [dict(zip(("machine_id", "sensor", "state", "day", "low", "high", "hours"), [mid, *x])) for x in advanced.daily_levels(d, run)])

        def utc_ns(x):
            return {**x, "start": common.from_wall(x["start"] // MS, zone) * MS, "end": common.from_wall(x["end"] // MS, zone) * MS}
        fs = [utc_ns(f) for f in r["faults"]]
        if fs:
            c.execute(db.faults.insert(), [{"machine_id": mid, "sensor": f["sensor"], "type": f["type"], "start": f["start"] // MS, "end": f["end"] // MS,
                                            "rows": f["rows"], "text": f["text"]} for f in fs])
        for g in r["messages"]:
            a = answers_of(g)
            _keep_alarm(c, {"id": mid, "name": name}, [utc_ns(p) for p in g["alarms"]], run, now, imported=True, answer=a and {
                "answer": a["answer"], "note": a.get("note"), "answered_by": who, "answered_at": int(a["at"] * 1000)})
        db.log(who, "Made a machine from a report", name, c=c)
    return mid


def copy_setup(cfg, limits=False):
    """The setup of one machine, ready for another one of the same type."""
    out = copy.deepcopy(cfg)
    out.pop("measured", None)
    out["copied_limits"] = bool(limits)
    if not limits:
        out["share"] = {"on": True, "limit": None, "normal": None}
        for s in out["sensors"].values():
            s["limits"] = {}
    return out


# ---------------------------------------------------------------- the worker

class Worker(threading.Thread):
    def __init__(self, every=30):
        super().__init__(daemon=True, name="checks")
        self.every, self.stop, self.held = every, threading.Event(), {}

    def run(self):
        while not self.stop.wait(5):
            try:
                self.once()
            except Exception:
                log.exception("The checks stopped for a moment")

    def once(self):
        from . import connect, notify, work
        now = db.now()
        for m in db.rows(sa.select(m_.id, m_.name, m_.recheck_from, m_.checked, m_.slow_checked, m_.last_t, m_.last_live).where(m_.active, m_.last_live.is_not(None))):
            if self.stop.is_set():
                return
            if now - (m["checked"] or 0) < self.every * 1000 or (m["recheck_from"] is None and now - m["last_t"] < 300_000):
                continue
            # half of a history says little, so wait until the rest is here, but never longer than ten minutes
            if not catching_up(m, now):
                self.held.pop(m["id"], None)
            elif now - self.held.setdefault(m["id"], now) < 600_000:
                continue
            try:
                check(m["id"])
                if now - (m["slow_checked"] or 0) > H:
                    check(m["id"], slow=True)
            except Exception as e:
                log.exception("Check of %s failed", m["name"])
                _set(m["id"], status=f"error: {e if isinstance(e, E.DataProblem) else type(e).__name__}"[:200], checked=now)
        notify.tick()
        connect.tick()
        if phases.on(4):
            work.monthly_mail()
