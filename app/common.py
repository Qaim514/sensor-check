"""Small things every page needs: page data, dates, numbers and what to store for the charts."""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import threading
from pathlib import Path
from zoneinfo import ZoneInfo, available_timezones

import numpy as np
import pandas as pd
from fastapi import HTTPException, Request
from fastapi.responses import Response

from . import db, phases
from . import engine as E

HERE = Path(__file__).parent
SHOWN = 200
ROLES = {"viewer": 1, "engineer": 2, "manager": 3}


# ---------------------------------------------------------------- times

def _home_tz():
    name = os.environ.get("TZ") or os.path.realpath("/etc/localtime").partition("zoneinfo/")[2]
    return name if name in available_timezones() else "UTC"


def site(key=None):
    """Settings of the whole site, with a starting value for each."""
    base = {"tz": _home_tz(), "currency": "", "price_kwh": None, "stop_cost": None, "work_days": "01234", "work_from": 360, "work_to": 1320,
            "escalate_min": 15, "silent_min": 30, "monthly_mail": False}
    base.update(db.get_setting("site", {}))
    return base if key is None else base[key]


def tz():
    return ZoneInfo(site("tz"))


def wall(ms, zone=None):
    """A UTC time as nanoseconds on the wall clock of the site. The pages only show wall-clock times."""
    return pd.Timestamp(int(ms), unit="ms", tz="UTC").tz_convert(zone or tz()).tz_localize(None).as_unit("ns").value


def from_wall(ms, zone=None):
    t = pd.Timestamp(int(ms), unit="ms").tz_localize(zone or tz(), ambiguous=True, nonexistent="shift_forward")
    return int(t.tz_convert("UTC").timestamp() * 1000)


def to_utc_ms(t_ns, zone):
    """Many wall-clock times, as in a file, to UTC milliseconds."""
    i = pd.DatetimeIndex(np.asarray(t_ns, "int64").astype("datetime64[ns]")).tz_localize(zone, ambiguous=np.ones(len(t_ns), bool), nonexistent="shift_forward")
    return i.tz_convert("UTC").as_unit("ms").asi8


def when(ns, short=False):
    ts = pd.Timestamp(int(ns))
    return f"{ts.day} {ts:%b}, {ts:%H:%M}" if short else f"{ts.day} {ts:%b %Y}, {ts:%H:%M}"


def until(a, b):
    x, y = pd.Timestamp(int(a)), pd.Timestamp(int(b))
    if y - x < pd.Timedelta(minutes=1):
        return when(a, True)
    return f"{when(a, True)} to {y:%H:%M}" if x.date() == y.date() else f"{when(a, True)} to {when(b, True)}"


def ago(ms):
    return "never" if not ms else "just now" if db.now() - ms < 60_000 else f"{E.how_long((db.now() - ms) / 1000)} ago"


def _plain(x):
    """NumPy numbers, for JSON."""
    if hasattr(x, "tolist"):
        return x.tolist()
    raise TypeError(f"{type(x).__name__} cannot be sent to the browser")


def _finite(x):
    """JSON has no word for a number that is not a number."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {str(k): _finite(v) for k, v in x.items()}
    return [_finite(v) for v in x] if isinstance(x, (list, tuple)) else x


def render(request, name, code=200, /, **values):
    """The data of one page. The interface in web/ draws it."""
    user = getattr(request.state, "user", None)
    level = ROLES[user["role"]] if user else 0
    data = {"page": name, "user": user, "can_edit": level >= 2, "is_manager": level >= 3, "phase": phases.now, **values}
    return Response(json.dumps(_finite(json.loads(json.dumps(data, default=_plain))), ensure_ascii=False), code, media_type="application/json",
                    headers={"Cache-Control": "no-store"})


def oops(request, title, text, back="/", status=400):
    return render(request, "error", status, title=title, text=text, back=back)


# ---------------------------------------------------------------- people

def need(role):
    """Use as a dependency on pages that not every account may open."""
    def test(request: Request):
        u = request.state.user
        if ROLES[u["role"]] < ROLES[role]:
            raise HTTPException(403)
        return u
    return test


def who(request):
    return request.state.user["name"]


# ---------------------------------------------------------------- numbers and files

def number(x, label):
    x = str(x or "").strip().replace(",", ".")
    if x == "":
        return None
    try:
        v = float(x)
    except ValueError:
        v = math.nan
    if not math.isfinite(v):
        raise E.DataProblem(f"{label} must be a number.")
    return v


def minutes(x, label):
    try:
        h, m = str(x).split(":")[:2]
        v = int(h) * 60 + int(m)
        if 0 <= v < 1440:
            return v
    except ValueError:
        pass
    raise E.DataProblem(f"{label} must be a time, such as 06:00.")


def load(d: Path, name, default=None):
    p = d / f"{name}.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else default


def save(d: Path, name, value):
    tmp = d / f"{name}.{threading.get_ident()}.tmp"
    tmp.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
    tmp.replace(d / f"{name}.json")


def store_check(d: Path, result, data, share, start=0, times=None):
    """Keep what the charts need. `start` leaves out the rows before it."""
    codes = {s: i for i, s in enumerate(result["states"])}
    kinds = {"": 0, **{k: i + 1 for i, k in enumerate(E.FAULTS)}}
    cut = slice(start, None)
    keep = {"t": data.t[cut] if times is None else times[cut], "brk": data.brk[cut], "state": np.array([codes[s] for s in data.state[cut]], "int8")}
    for i, c in enumerate(result["sensors"]):
        keep[f"v{i}"] = data.cols[c][cut].astype("float32")
        keep[f"b{i}"] = np.array([kinds[x] for x in data.label[c][cut]], "int8")
    if share is not None:
        keep["share"] = share[cut].astype("float32")
    tmp = d / f"clean.{threading.get_ident()}.tmp.npz"
    np.savez(tmp, **keep)
    tmp.replace(d / "clean.npz")


def state_list(r):
    order = {"off": 0, "idle": 1, "loaded": 2}
    return sorted((s for s in r["states"] if s != "unknown"), key=lambda s: (order.get(s, 3), s))


def _ms(ns):
    return int(ns) // 1_000_000


def series_from(folder: Path, r, cfg, sensor, start, end):
    """Points for the chart, with the limits and the machine state when they can be read."""
    if r is None or not (folder / "clean.npz").exists() or (sensor not in r["sensors"] and sensor != E.SHARE):
        raise HTTPException(404)
    with np.load(folder / "clean.npz") as z:
        t = z["t"]
        a = int(np.searchsorted(t, start * 1_000_000)) if start is not None else 0
        b = int(np.searchsorted(t, end * 1_000_000, "right")) if end is not None else len(t)
        a, b = max(0, min(a, len(t) - 1)), max(1, b)
        t = t[a:b]
        brk, state = z["brk"][a:b], z["state"][a:b]
        if sensor == E.SHARE:
            if "share" not in z:
                raise HTTPException(404)
            v = z["share"][a:b].astype(float)
            bad = np.zeros(len(v), "int8")
        else:
            i = r["sensors"].index(sensor)
            v, bad = z[f"v{i}"][a:b].astype(float), z[f"b{i}"][a:b]
    reset = list(E.FAULTS).index("reset") + 1
    faulty = (bad != 0) & (bad != reset)
    good_v = np.where(faulty, np.nan, v)
    out = {"good": thin(t, good_v, brk), "bad": thin(t, np.where(faulty, v, np.nan), brk), "hi": None, "lo": None, "states": None}

    # the machine state is only readable when it does not change hundreds of times
    names = r["states"]
    ch = np.flatnonzero(np.r_[True, state[1:] != state[:-1]]) if len(state) else np.empty(0, int)
    few = 0 < len(ch) <= 160
    if few and cfg["state"]["mode"] != "none":
        ends = np.r_[ch[1:], len(state) - 1]
        out["states"] = [[_ms(t[i]), _ms(t[j]), names[state[i]]] for i, j in zip(ch, ends)]
    elif len(state) and cfg["state"]["mode"] != "none":
        out["states"] = main_states(t, state, names)
    seen = []
    if sensor == E.SHARE:
        if cfg["share"]["limit"] is not None and len(t):
            out["hi"] = [[_ms(t[0]), _ms(t[-1])], [cfg["share"]["limit"]] * 2]
            seen.append(cfg["share"]["limit"])
    elif few:
        lim = cfg["sensors"][sensor]["limits"]
        ends = np.r_[ch[1:], len(state) - 1]
        for k, side in ((0, "lo"), (1, "hi")):
            xs, ys = [], []
            for i, j in zip(ch, ends):
                p = lim.get(names[state[i]], [None, None])[k]
                xs += [_ms(t[i]), _ms(t[j]), _ms(t[j])]
                ys += [p, p, None]
                if p is not None:
                    seen.append(p)
            if any(y is not None for y in ys):
                out[side] = [xs, ys]
    ok = good_v[np.isfinite(good_v)]
    if len(ok):
        lo, hi = float(ok.min()), float(ok.max())
        if seen:
            lo, hi = min(lo, *seen), max(hi, *seen)
        pad = 0.06 * (hi - lo) or max(abs(hi) * 0.1, 1)
        out["range"] = [lo - pad, hi + pad]
        far = v[faulty & np.isfinite(v)]
        out["outside"] = int(((far < lo - pad) | (far > hi + pad)).sum())
    return out


def main_states(t, state, names, slices=700):
    """The state of the machine for most of each small slice, for a period with too many changes to draw them all."""
    slot = np.minimum((t - t[0]) * slices // max(int(t[-1] - t[0]), 1), slices - 1).astype(int)
    count = np.zeros((slices, len(names)), int)
    np.add.at(count, (slot, state), 1)
    first = np.flatnonzero(np.r_[True, slot[1:] != slot[:-1]])
    most = count[slot[first]].argmax(axis=1)
    keep = np.flatnonzero(np.r_[True, most[1:] != most[:-1]])
    ends = np.r_[first[keep[1:]], len(t) - 1]
    return [[_ms(t[first[i]]), _ms(t[j]), names[most[i]]] for i, j in zip(keep, ends)]


def thin(t, v, brk, buckets=1500):
    """Keep the highest and lowest reading of each small slice, so no peak disappears."""
    ok = np.flatnonzero(np.isfinite(v))
    if not len(ok):
        return [[], []]
    if len(ok) > 2 * buckets:
        slot = (np.arange(len(ok)) * buckets) // len(ok)
        cut = np.flatnonzero(np.r_[True, slot[1:] != slot[:-1]])
        size, x = np.diff(np.r_[cut, len(ok)]), v[ok]
        pick = []
        for edge in (np.minimum, np.maximum):
            hit = np.flatnonzero(x == np.repeat(edge.reduceat(x, cut), size))     # no sorting, so millions of rows stay quick
            pick.append(hit[np.r_[True, slot[hit[1:]] != slot[hit[:-1]]]])
        pick = np.unique(np.concatenate(pick))
        idx = ok[pick]
    else:
        idx = ok
    # break the line where readings are missing or belong to the other line
    holes = np.cumsum(brk | ~np.isfinite(v))
    split = np.flatnonzero(np.diff(holes[idx]) > 0) + 1
    xs = (t[idx] // 1_000_000).astype(float)
    ys = v[idx].astype(float)
    xs, ys = np.insert(xs, split, xs[np.minimum(split, len(xs) - 1)]), np.insert(ys, split, np.nan)
    return [[int(x) for x in xs], [None if math.isnan(y) else round(y, 4) for y in ys]]


# ---------------------------------------------------------------- the limits form, used by reports and machines

def read_limits(form, r, cfg):
    """Changes a person made in the limits table: [(sensor, state, side, new)]."""
    todo, states = [], state_list(r)
    for i, c in enumerate(r["sensors"]):
        if cfg["sensors"].get(c, {}).get("kind") != "value":
            continue
        lim = cfg["sensors"][c]["limits"]
        for j, s in enumerate(states):
            if f"lo_{i}_{j}" not in form:
                continue
            lo, hi = number(form[f"lo_{i}_{j}"], f"{c}, low"), number(form[f"hi_{i}_{j}"], f"{c}, high")
            if None not in (lo, hi) and lo >= hi:
                raise E.DataProblem(f"{c}, {s}: the low limit must be below the high limit.")
            old = lim.get(s, [None, None])
            todo += [(c, s, side, b) for side, a, b in (("below", old[0], lo), ("above", old[1], hi)) if a != b]
    share = number(form.get("share"), "Loaded share") if "share" in form else cfg["share"]["limit"]
    if share != cfg["share"]["limit"]:
        todo.append((E.SHARE, "any", "above", share))
    return todo


def put_limit(cfg, sensor, state, side, new):
    """Change one limit. Gives back the old value and the unit, for the history."""
    if sensor == E.SHARE:
        old = cfg["share"]["limit"]
        cfg["share"].update(limit=None if new is None else float(new), on=new is not None)
        return old, "%"
    pair = cfg["sensors"][sensor]["limits"].setdefault(state, [None, None])
    k = 1 if side == "above" else 0
    old, pair[k] = pair[k], None if new is None else float(new)
    return old, cfg["sensors"][sensor]["unit"]


def strip_data(start, end, learn, rows, faults, messages, share):
    """The map of problems over time. All times here are wall-clock nanoseconds."""
    return {
        "start": _ms(start), "end": _ms(end), "learn0": _ms(learn[0]), "learn": _ms(learn[1]), "rows": rows, "share": share,
        "faults": [{"s": f["sensor"], "k": E.FAULTS[f["type"]], "a": _ms(f["start"]), "b": _ms(f["end"]), "x": f["text"]} for f in faults[:1500]],
        "alarms": [{"s": a["sensor"], "a": _ms(a["start"]), "b": _ms(a["end"]), "x": E.alarm_text(a), "m": m["key"]} for m in messages[:500] for a in m["alarms"]],
        "messages": [{"a": _ms(m["start"]), "b": _ms(m["end"]), "x": m["reasons"][0]["text"], "m": m["key"], "s": m["reasons"][0]["sensor"]} for m in messages[:500]],
    }


# ---------------------------------------------------------------- downloads

def safe(x):
    """Stop a spreadsheet from running a cell that starts like a formula."""
    s = "" if x is None else str(x).replace("\u00a0", " ")
    return "'" + s if s[:1] in "=+-@\t\r" and not re.fullmatch(r"-?[\d.]+", s) else s


def table(name, head, rows):
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow(head)
    w.writerows([[safe(c) for c in row] for row in rows])
    return Response(f.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def stamp(ns):
    return f"{pd.Timestamp(int(ns)):%Y-%m-%d %H:%M:%S}"
