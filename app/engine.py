"""Checks sensor readings, works out what the machine is doing, then raises alarms.

The order matters. A reading must be healthy before it can raise an alarm, and the
limits it is compared with depend on what the machine is doing at that moment.
Nothing in here talks to a machine: it only reads a table of readings.
"""
from __future__ import annotations

import csv
import math
import re
import warnings

import numpy as np
import pandas as pd

FAULTS = {
    "missing": "Missing",
    "scale": "Wrong scale",
    "impossible": "Impossible value",
    "frozen": "Frozen",
    "spike": "Spike",
    "drift": "Drifting",
    "reset": "Total went down",
    "clock": "Wrong time",
    "balance": "Meters do not add up",
    "expected": "Not as expected",
}
ADVICE = ("balance", "expected")      # these point at a sensor, but never silence a machine alarm
ALL = "All sensors"
SHARE = "Loaded share of each hour"
NS = 1_000_000_000
NAT = np.iinfo(np.int64).min


class DataProblem(ValueError):
    """Something in the file that the person needs to fix. The text is shown to them."""


# ---------------------------------------------------------------- reading the file

def read_table(path) -> pd.DataFrame:
    with open(path, "rb") as f:
        head = f.read(65536)
    if not head.strip():
        raise DataProblem("This file is empty.")
    if head[:4] == b"PK\x03\x04" or head[:4] == b"\xd0\xcf\x11\xe0":
        raise DataProblem("This is an Excel file. Open it in Excel and save it as CSV first.")
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        enc = "utf-16"
    else:
        try:
            # the last character can be cut in half by the 64 KB sample
            head.decode("utf-8", errors="strict") if len(head) < 65536 else head[:-4].decode("utf-8", "ignore")
            enc = "utf-8-sig"
        except UnicodeDecodeError:
            enc = "cp1252"
    text = head.decode(enc, errors="ignore")
    lines = [ln for ln in text.splitlines()[:50] if ln.strip()]
    if len(lines) < 2:
        raise DataProblem("This file needs a header row and at least a few rows of readings.")
    try:
        sep = csv.Sniffer().sniff("\n".join(lines[:20]), delimiters=",;\t|").delimiter
    except csv.Error:
        sep = max(",;\t|", key=lines[0].count)
    dec = "," if sep != "," and re.search(r"\d,\d", "\n".join(lines[1:])) else "."
    try:
        df = pd.read_csv(path, sep=sep, decimal=dec, encoding=enc, encoding_errors="replace",
                         skipinitialspace=True, low_memory=False, on_bad_lines="skip")
    except Exception as e:  # pandas raises many types here
        raise DataProblem(f"This file could not be read as a table: {e}") from e
    df.columns = _unique([str(c).strip() for c in df.columns])
    df = df.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
    if len(df) < 20 or df.shape[1] < 2:
        raise DataProblem("This file needs one time column, at least one sensor column and at least 20 rows.")
    return df


def _unique(names):
    seen, out = {}, []
    for n in names:
        n = n or "column"
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else f"{n} ({seen[n]})")
    return out


def parse_time(s: pd.Series, day_first: bool | None = None) -> np.ndarray:
    """Times as int64 nanoseconds. NAT where a value cannot be read as a time."""
    num = pd.to_numeric(s, errors="coerce")
    if num.notna().mean() > 0.9:
        med = float(num.median())
        unit = next((u for u, lo in (("ns", 1e17), ("us", 1e14), ("ms", 1e11), ("s", 1e8)) if med > lo), None)
        if unit is None:
            return np.full(len(s), NAT, dtype="int64")
        t = pd.to_datetime(num, unit=unit, errors="coerce")
    else:
        txt = s.astype("string").str.strip()
        t = _read_dates(txt, day_first)
    if getattr(t.dt, "tz", None) is not None:
        t = t.dt.tz_convert("UTC").dt.tz_localize(None)
    out = t.astype("datetime64[ns]").astype("int64").to_numpy(copy=True)
    out[t.isna().to_numpy()] = NAT
    return out


def _read_dates(txt, day_first):
    first = txt.dropna()
    zone = bool(len(first) and re.search(r"(Z|[+-]\d\d:?\d\d)$", str(first.iloc[0])))
    if len(first) and re.match(r"\d{4}-\d\d?-\d\d?", str(first.iloc[0])):
        t = pd.to_datetime(txt, format="ISO8601", errors="coerce", utc=zone)
        if t.isna().mean() < 0.5:
            return t
    if day_first is None:
        # 03/04/2026 can mean two dates. A number above 12 settles it; otherwise keep
        # the reading that makes time move forward steadily
        part = first.iloc[np.unique(np.linspace(0, max(len(first) - 1, 0), 4000).astype(int))] if len(first) else first
        num = part.str.extract(r"^(\d{1,2})[./-](\d{1,2})[./-]").apply(pd.to_numeric, errors="coerce")
        num = num.to_numpy(dtype=float, na_value=np.nan)
        if len(num) and np.mean(num[:, 0] > 12) > 0.01:
            day_first = True
        elif len(num) and np.mean(num[:, 1] > 12) > 0.01:
            day_first = False
        else:
            head = first.iloc[:20000]
            day_first = _order_score(_to_dt(head, True, zone)) > _order_score(_to_dt(head, False, zone))
    return _to_dt(txt, day_first, zone)


def _to_dt(txt, day_first, zone):
    kw = {"errors": "coerce", "dayfirst": bool(day_first), "utc": zone}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        t = pd.to_datetime(txt, **kw)
        if len(t) and t.isna().mean() > 0.02:
            t2 = pd.to_datetime(txt, format="mixed", **kw)
            if t2.isna().sum() < t.isna().sum():
                t = t2
    return t


def _order_score(t):
    d = t.diff().dt.total_seconds()
    if d.notna().sum() == 0:
        return -1.0
    step = d[d > 0].median()
    return float(t.notna().mean() + ((d > 0) & (d < 50 * step)).mean())


# ---------------------------------------------------------------- first guesses

UNITS = {"a": "A", "amp": "A", "amps": "A", "bar": "bar", "psi": "psi", "kpa": "kPa", "c": "°C", "degc": "°C",
         "f": "°F", "kw": "kW", "w": "W", "kwh": "kWh", "wh": "Wh", "mwh": "MWh", "v": "V", "hz": "Hz",
         "rpm": "rpm", "m3": "m³", "m3h": "m³/h", "lpm": "l/min", "mms": "mm/s", "pct": "%", "%": "%"}


def guess_unit(name):
    m = re.search(r"[\[(]([^\])]+)[\])]\s*$", name)
    if m:
        return m.group(1).strip()[:10]
    return UNITS.get(re.split(r"[_\s]", name.strip())[-1].lower(), "") if re.search(r"[_\s]", name.strip()) else ""


def guess_config(df: pd.DataFrame) -> dict:
    """A starting setup. The person can change every part of it."""
    time_col = _guess_time(df)
    t = parse_time(df[time_col])
    order = np.sort(t[t != NAT])
    if len(order) < 20:
        raise DataProblem("No time column was found. The file needs a column with a date and time in each row.")
    step = np.diff(order)
    interval = float(np.median(step[step > 0])) / NS if (step > 0).any() else 1.0

    sensors = {}
    for c in df.columns:
        if c == time_col:
            continue
        sensors[c] = {"kind": _guess_kind(df[c], c), "unit": guess_unit(c), "min": None, "max": None,
                      "compare_with": None, "zero_missing": False, "limits": {}}
    cfg = {
        "time_col": time_col,
        "day_first": None,
        "interval_s": interval,
        "learn_pct": 25,
        "normal_from": None,
        "normal_to": None,
        "balances": [],
        "expected": True,
        "state": {"mode": "none", "column": None, "off_below": None, "loaded_above": None, "off_value": None},
        "settle_s": max(10.0, 2 * interval),
        "hold_s": max(60.0, 3 * interval),
        "group_min": 15,
        "clear_gap_pct": 5,
        "share": {"on": True, "limit": None, "normal": None},
        "sensors": sensors,
    }
    values = [c for c, s in sensors.items() if s["kind"] == "value"]
    for c, other in find_twins(df, values, sensors).items():
        sensors[c]["compare_with"] = other
    hint = re.compile(r"current|amp|power|kw\b|_a$|speed|rpm", re.I)
    for c in [c for c in values if hint.search(c)]:
        cut = suggest_states(pd.to_numeric(df[c], errors="coerce").to_numpy(float))
        if cut:
            cfg["state"].update(mode="signal", column=c, off_below=cut[0], loaded_above=cut[1])
            break
    return cfg


def _guess_time(df):
    names = [c for c in df.columns if re.search(r"time|date|stamp|zeit|fecha", c, re.I)]
    best, score = None, 0.0
    head = df.head(2000)
    for c in names + [c for c in df.columns if c not in names]:
        s = head[c]
        if pd.api.types.is_numeric_dtype(s) and c not in names and float(s.median() or 0) < 1e8:
            continue
        ok = float((parse_time(s) != NAT).mean())
        if ok > score + 0.05:
            best, score = c, ok
    if best is None or score < 0.5:
        raise DataProblem("No time column was found. The file needs a column with a date and time in each row.")
    return best


def _guess_kind(s, name):
    v = pd.to_numeric(s, errors="coerce")
    if v.notna().sum() < 0.05 * s.notna().sum():
        return "ignore"
    v = v.dropna()
    d = np.diff(v.to_numpy(float))
    if len(d) and (re.match(r"^(unnamed.*|index|id|row|no\.?|#)$", name, re.I) or np.all(d == d[0]) and d[0] != 0):
        return "ignore"
    if v.nunique() <= 2:
        return "switch"
    falls = float((d < 0).mean()) if len(d) else 1.0
    if falls < 0.001 and v.nunique() > 20 and (d > 0).mean() > 0.02:
        return "total"
    return "value"


def find_twins(df, values, sensors):
    """Two sensors that show almost the same value at the start of the file should keep doing so."""
    part = df.iloc[: max(200, len(df) // 4)]
    part = part.iloc[:: max(1, len(part) // 5000)]
    x = {c: pd.to_numeric(part[c], errors="coerce").to_numpy(float) for c in values}
    out = {}
    for i, b in enumerate(values):
        for a in values[:i]:
            if a in out or sensors[a]["unit"] != sensors[b]["unit"]:
                continue
            ok = np.isfinite(x[a]) & np.isfinite(x[b])
            if ok.sum() < 100:
                continue
            p, q = x[a][ok], x[b][ok]
            span = np.quantile(p, 0.98) - np.quantile(p, 0.02)
            if span <= 0 or np.std(q) == 0:
                continue
            if np.median(np.abs(p - q)) < 0.05 * span and np.corrcoef(p, q)[0, 1] > 0.97:
                out[b] = a
                break
    return out


def suggest_states(v):
    """Look for 3 (off, idle, loaded) or 2 (off, running) clear levels in a signal."""
    v = v[np.isfinite(v)]
    if len(v) < 100:
        return None
    if len(v) > 50_000:
        v = v[:: len(v) // 50_000]
    lo, hi = np.quantile(v, [0.002, 0.995])
    v = np.clip(v, lo, hi)
    if hi <= lo:
        return None
    for k in (3, 2):
        c = np.linspace(lo, hi, k)
        for _ in range(40):
            who = np.abs(v[:, None] - c[None, :]).argmin(1)
            new = np.array([v[who == i].mean() if (who == i).any() else c[i] for i in range(k)])
            if np.allclose(new, c):
                break
            c = new
        share = np.array([(who == i).mean() for i in range(k)])
        sd = np.array([v[who == i].std() if (who == i).any() else 0 for i in range(k)])
        gap = np.diff(c)
        if (share > 0.02).all() and all(gap[i] > 3 * (sd[i] + sd[i + 1]) for i in range(k - 1)):
            cut = [float(f"{(c[i] + c[i + 1]) / 2:.3g}") for i in range(k - 1)]
            # the lowest level must really be "off", close to zero compared with the top
            if abs(c[0]) > 0.25 * abs(c[-1]):
                continue
            return (cut[0], cut[1] if k == 3 else None)
    return None


# ---------------------------------------------------------------- helpers

def runs(mask, brk):
    """First and last row of every unbroken stretch of True."""
    mask = np.asarray(mask, bool)
    if not mask.any():
        return np.empty(0, int), np.empty(0, int)
    prev = np.r_[False, mask[:-1]] & ~brk
    nxt = np.r_[mask[1:], False] & ~np.r_[brk[1:], True]
    return np.flatnonzero(mask & ~prev), np.flatnonzero(mask & ~nxt)


def _num(x):
    return None if x is None or not np.isfinite(x) else float(x)


def show(x, unit=""):
    if x is None or not np.isfinite(x):
        return "nothing"
    a = abs(x)
    s = f"{x:,.0f}" if a >= 1000 else f"{x:.1f}" if a >= 10 else f"{x:.2f}" if a >= 0.1 or a == 0 else f"{x:.2g}"
    if "e" in s:
        s = f"{x:.6f}"      # a very small number, still written without an exponent
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return f"{s}\u00a0{unit}" if unit else s      # keeps a number and its unit on one line


def how_long(sec):
    sec = float(sec)
    if sec < 90:
        return f"{sec:.0f} seconds" if round(sec) != 1 else "1 second"
    if sec < 5400:
        return f"{sec / 60:.0f} minutes"
    if sec < 172800:
        return f"{sec / 3600:.1f} hours".replace(".0 ", " ")
    return f"{sec / 86400:.1f} days".replace(".0 ", " ")


# ---------------------------------------------------------------- the clock

def clean_time(t, interval_s, now_ns):
    """Which rows have a usable time, and a list of clock problems.

    Rows with a bad time stay in the file, but they are left out of the checks,
    because nobody can say when they happened.
    """
    n = len(t)
    keep = t != NAT
    problems = []
    bad = ~keep
    if bad.any():
        problems.append((bad, "The time could not be read"))
    future = keep & (t > now_ns + 86400 * NS)
    if future.any():
        problems.append((future, "The time is in the future"))
        keep &= ~future
    idx = np.flatnonzero(keep)
    tt = t[idx]
    if len(tt) > 3 and (np.diff(tt) < 0).any():
        # compare each row with the clock of its neighbours
        off = tt - np.arange(len(tt), dtype="int64") * int(interval_s * NS)
        base = pd.Series(off.astype(float)).rolling(101, center=True, min_periods=1).median().to_numpy()
        jump = np.abs(off - base) > max(20 * interval_s, 120) * NS
        if jump.any() and jump.mean() < 0.2:
            m = np.zeros(n, bool)
            m[idx[jump]] = True
            problems.append((m, "The clock jumped away and came back"))
            keep &= ~m
    idx = np.flatnonzero(keep)
    tt = t[idx]
    top = np.r_[NAT, np.maximum.accumulate(tt)[:-1]] if len(tt) else tt
    late = tt <= top
    if late.any():
        m = np.zeros(n, bool)
        m[idx[late]] = True
        problems.append((m, "The same time was used again"))
        keep &= ~m
    return keep, problems


# ---------------------------------------------------------------- sensor checks

class Data:
    """One machine's readings in time order, plus what we learn about them."""

    def __init__(self, t, cols, interval_s):
        self.t = t
        self.cols = cols
        self.interval = interval_s
        step = np.diff(t) / NS
        self.gap_s = 3 * interval_s
        self.brk = np.r_[True, step > self.gap_s]               # a hole in time before this row
        self.dt = np.minimum(np.r_[step, interval_s], self.gap_s)  # seconds each row stands for
        self.dt[np.r_[step > self.gap_s, False]] = interval_s
        self.state = np.full(len(t), "running", dtype=object)
        self.since = np.full(len(t), np.inf)
        self.label = {c: np.full(len(t), "", dtype=object) for c in cols}

    def set_state(self, state):
        self.state = state
        change = np.r_[True, state[1:] != state[:-1]] | self.brk
        start = np.maximum.accumulate(np.where(change, np.arange(len(state)), 0))
        self.since = (self.t - self.t[start]) / NS


def work_out_state(d: Data, st: dict, texts: dict):
    n = len(d.t)
    if st["mode"] == "signal" and st.get("column") in d.cols:
        v = d.cols[st["column"]]
        lo = st.get("off_below")
        hi = st.get("loaded_above")
        s = np.full(n, "running" if hi is None else "idle", dtype=object)
        if hi is not None:
            s[v >= hi] = "loaded"
        if lo is not None:
            s[v < lo] = "off"
        s[~np.isfinite(v)] = "unknown"
        return s
    if st["mode"] == "column" and st.get("column") in texts:
        raw = texts[st["column"]]
        off = str(st.get("off_value") or "").strip().lower()
        s = np.array([("unknown" if x == "" else "off" if x.lower() == off else x) for x in raw], dtype=object)
        return s
    return np.full(n, "running", dtype=object)


def frozen_after(d: Data, v, on):
    """How long a value may stay the same, learned from this sensor's own habits."""
    same = np.r_[False, v[1:] == v[:-1]] & ~d.brk
    rid = np.cumsum(~same)
    dur = np.bincount(rid, weights=np.where(on, d.dt, 0.0))
    dur = dur[dur > 0]
    floor = max(300.0, 6 * d.interval)
    if len(dur) < 50:
        return max(floor, 900.0), rid
    return float(min(max(floor, 4 * np.quantile(dur, 0.995)), 6 * 3600)), rid


def check_sensor(d: Data, name, s, learn, cfg):
    """Label every reading of one sensor. Empty label means healthy."""
    v = d.cols[name]
    lab = np.full(len(v), "", dtype=object)
    details = {}
    ok = np.isfinite(v)
    known = d.state != "unknown"
    on = (d.state != "off") & known
    lab[~ok] = "missing"
    if s["kind"] == "switch":
        return lab, details

    if s["kind"] == "total":
        prev = pd.Series(v).ffill().shift().to_numpy()
        fell = ok & np.isfinite(prev) & (v < prev)
        lab[fell] = "reset"
        details["reset"] = [(i, f"The total fell from {show(prev[i], s['unit'])} to {show(v[i], s['unit'])}")
                            for i in np.flatnonzero(fell)[:200]]

    # wrong scale: the usual level is about 10, 100 or 1,000 times off for a while. Each
    # reading is compared with the normal level of the same machine state, because many
    # sensors read about zero in one state. There a ratio is only noise, so it is skipped
    if s["kind"] == "value":
        ratio = np.full(len(v), np.nan)
        level = {}
        for st in pd.unique(d.state[on]):
            x = v[ok & learn & (d.state == st)]
            if len(x) > 20:
                level[st] = float(np.median(x))
        top = max((abs(x) for x in level.values()), default=0.0)
        for st, x in level.items():
            if abs(x) > 0.05 * top:
                m = ok & (d.state == st)
                ratio[m] = v[m] / x
        use = np.flatnonzero(ratio > 0)
        normal = ratio[use][learn[use]]
        size = max(20, int(round(1200 / d.interval)))
        if len(normal) > 20 and len(use) >= size:
            med, p90 = float(np.median(normal)), float(np.quantile(normal, 0.9))
            blk = np.arange(len(use)) // size
            g = pd.Series(ratio[use]).groupby(blk)
            lm = np.log10(g.median().to_numpy() / med)
            lq = np.log10(g.quantile(0.9).to_numpy() / p90)
            k = np.round(lm)
            hit = (np.abs(k) >= 1) & (np.abs(lm - k) < 0.08) & (np.abs(lq - k) < 0.08)
            if hit.any():
                pos = np.flatnonzero(hit)
                near = np.unique(np.clip(np.r_[pos - 1, pos, pos + 1], 0, blk[-1]))
                kk = np.zeros(blk[-1] + 1)
                for p in near:
                    around = [q for q in (p, p - 1, p + 1) if 0 <= q < len(hit) and hit[q]]
                    kk[p] = k[around[0]] if around else 0
                kr = kk[blk]
                lr = np.log10(ratio[use] / med)
                row = ((kr > 0) & (lr > kr / 2)) | ((kr < 0) & (lr < kr / 2))
                lab[use[row]] = "scale"
                f = 10 ** abs(int(k[pos[0]]))
                details["scale_text"] = f"Values are about {f:,} times {'higher' if k[pos[0]] > 0 else 'lower'} than normal"

    free = lab == ""
    if s.get("min") is not None:
        lab[free & (v < s["min"])] = "impossible"
    if s.get("max") is not None:
        lab[free & (v > s["max"])] = "impossible"

    # frozen: the same value for much longer than this sensor ever holds one
    stateless = cfg["state"]["mode"] == "none"
    live = on & ok & ~(stateless & (v == 0))
    limit, rid = frozen_after(d, np.where(ok, v, np.nan), live)
    if s.get("frozen_min"):
        limit = 60.0 * float(s["frozen_min"])
    details["frozen_after_s"] = limit
    total = np.bincount(rid, weights=np.where(live, d.dt, 0.0))
    if s["kind"] == "value" or not stateless:
        lab[(lab == "") & live & (total[rid] >= limit)] = "frozen"

    if s["kind"] == "value":
        # spike: one to three readings far from their neighbours
        good = np.flatnonzero(lab == "")
        if len(good) > 30:
            x = v[good]
            near = pd.Series(x).rolling(11, center=True, min_periods=3).median().to_numpy()
            r = np.abs(x - near)
            noise = 1.4826 * float(np.median(r))
            span = float(np.quantile(x, 0.99) - np.quantile(x, 0.01))
            far = max(12 * noise, 0.5 * span)
            hit = (r > far) & (r > 0) & (d.since[good] >= cfg["settle_s"])
            # a machine that switches quickly also makes short jumps. Those are only
            # spikes if the value is strange for what the machine is doing right then
            usual = pd.Series(x).groupby(d.state[good]).transform("median").to_numpy()
            hit &= np.abs(x - usual) > far
            habit = hit & learn[good]
            if habit.sum() >= 20:
                # short jumps are normal for this sensor, so only much bigger ones count
                hit &= r > 1.5 * r[habit].max()
            a, b = runs(hit, np.zeros(len(hit), bool))
            for i, j in zip(a, b):
                if j - i < 3:
                    lab[good[i:j + 1]] = "spike"
    return lab, details


def check_drift(d: Data, name, other, s, learn):
    """Compare a sensor with a second one that should read the same."""
    lab = d.label[name]
    use = (lab == "") & (d.label[other] == "") & (d.state != "unknown")
    # a different load can move two gauges apart, so compare like with like
    states = [x for x in pd.unique(d.state[use]) if x != "off"] or list(pd.unique(d.state[use]))
    if not states:
        return None
    main = max(states, key=lambda x: (d.state[use] == x).sum())
    use &= d.state == main
    idx = np.flatnonzero(use)
    if len(idx) < 200 or (use & learn).sum() < 50:
        return None
    diff = d.cols[name][idx] - d.cols[other][idx]
    size = max(50, len(idx) // 150)
    blk = np.arange(len(idx)) // size
    m = pd.Series(diff).groupby(blk).median().to_numpy()
    first = idx[np.minimum(np.arange(len(m)) * size, len(idx) - 1)]
    base = m[learn[first]]
    if len(base) < 3:
        return None
    centre = float(np.median(base))
    noise = 1.4826 * float(np.median(np.abs(base - centre)))
    v = d.cols[name][idx]
    span = float(np.quantile(v, 0.99) - np.quantile(v, 0.01))
    allow = max(6 * noise, 0.05 * span, 0.01 * abs(float(np.median(v))))
    away = np.abs(m - centre) > allow
    if len(away) < 4 or not away[-1]:
        # it must still be wrong at the end, otherwise it was a passing difference
        return None
    start = len(away) - 1
    while start > 0 and away[start - 1]:
        start -= 1
    if len(away) - start < 3:
        return None
    lab[(lab == "") & (np.arange(len(lab)) >= first[start])] = "drift"
    return (first[start], f"No longer agrees with {other}. It now reads {show(abs(m[-1] - centre), s['unit'])} "
            f"{'higher' if m[-1] > centre else 'lower'} than before, so one of the two is wrong")


# ---------------------------------------------------------------- limits and alarms

def learn_limits(d: Data, name, learn, cfg):
    """Normal range in each machine state, from healthy readings in the learning period.

    An alarm needs a value to stay out of range for the hold time, so the range covers
    every level that was held that long while things were normal, plus a margin.
    A state that was seen only a few times gets no limits: one quiet night says
    little about the next one, and guessing there is how false alarms are made.
    """
    v, out = d.cols[name], {}
    ok = (d.label[name] == "") & learn & (d.since >= cfg["settle_s"])
    need = max(1, int(round(cfg["hold_s"] / d.interval)))
    for st in sorted({x for x in d.state[ok] if x != "unknown"}):
        m = ok & (d.state == st)
        x = v[m]
        a, _ = runs(m, d.brk)
        if len(x) < 30 or (cfg["state"]["mode"] != "none" and len(a) < 5 and d.dt[m].sum() < 48 * 3600):
            continue
        lo, hi = np.quantile(x, [0.001, 0.999])
        part = np.cumsum(np.r_[True, np.diff(np.flatnonzero(m)) > 1])
        g = pd.Series(x).groupby(part)
        held_hi = g.rolling(need).min().max()
        held_lo = g.rolling(need).max().min()
        if np.isfinite(held_hi):
            hi, lo = max(hi, held_hi), min(lo, held_lo)
        pad = max(0.15 * (hi - lo), 0.01 * abs(float(np.median(x))), 1e-9)
        out[st] = [_round(lo - pad), _round(hi + pad)]
    return out


def _round(x):
    return 0.0 if x == 0 else float(f"{x:.4g}")


def find_alarms(d: Data, name, limits, cfg, unit, values=None, healthy=None, any_state=False, clear_gap=None):
    v = d.cols[name] if values is None else values
    ok = (d.label[name] == "") if healthy is None else healthy
    ok = ok & np.isfinite(v)
    if not any_state:
        ok &= (d.state != "unknown") & (d.since >= cfg["settle_s"])
    lo = np.full(len(v), -np.inf)
    hi = np.full(len(v), np.inf)
    for st, (a, b) in limits.items():
        m = np.ones(len(v), bool) if any_state else d.state == st
        lo[m] = -np.inf if a is None else a
        hi[m] = np.inf if b is None else b
    width = np.where(np.isfinite(lo) & np.isfinite(hi), hi - lo, np.where(np.isfinite(hi), np.abs(hi), np.abs(lo)))
    gap = np.nan_to_num(width, posinf=0) * cfg["clear_gap_pct"] / 100 if clear_gap is None else clear_gap
    change = d.brk | np.r_[True, d.state[1:] != d.state[:-1]] if not any_state else d.brk
    out = []
    for side, beyond, still in (("above", v > hi, v > hi - gap), ("below", v < lo, v < lo + gap)):
        a, b = runs(ok & beyond, change)
        if not len(a):
            continue
        long = (d.t[b] - d.t[a]) / NS + d.interval >= cfg["hold_s"]
        a, b = a[long], b[long]
        if not len(a):
            continue
        # once it has started, it ends only when the value is clearly back inside
        sa, sb = runs(ok & still, change)
        home = np.searchsorted(sa, a, side="right") - 1
        found = {}
        for h in np.unique(home):
            i, j = int(a[home == h][0]), int(sb[h])
            seg = v[i:j + 1]
            peak = float(np.nanmax(seg) if side == "above" else np.nanmin(seg))
            st = "any" if any_state else str(d.state[i])
            one = {"sensor": name, "unit": unit, "state": st, "side": side, "peak": peak,
                   "limit": float(hi[i] if side == "above" else lo[i]), "times": 1,
                   "active_s": (d.t[j] - d.t[i]) / NS + d.interval,
                   "start": int(d.t[i]), "end": int(d.t[j] + d.interval * NS)}
            last = found.get(st)
            if last is not None:
                # the machine may only have left this state for a while. Unless it came
                # back and ran normally for the hold time, it is still the same alarm
                k = last[1] + 1
                same = ok[k:i] & ~still[k:i] & (any_state | (d.state[k:i] == st))
                if d.dt[k:i][same].sum() < cfg["hold_s"] and d.t[i] - d.t[last[1]] < 12 * 3600 * NS:
                    w = last[0]
                    w["end"], w["times"] = one["end"], w["times"] + 1
                    w["active_s"] += one["active_s"]
                    w["peak"] = (max if side == "above" else min)(w["peak"], peak)
                    found[st] = (w, j)
                    continue
            out.append(one)
            found[st] = (one, j)
    return out


def loaded_share(d: Data):
    """Percent of the last hour that the machine was loaded. Rises when air leaks."""
    n = len(d.t)
    known = d.state != "unknown"
    s = pd.Series(np.where(d.state == "loaded", d.dt, 0.0), index=pd.to_datetime(d.t))
    k = pd.Series(np.where(known, d.dt, 0.0), index=s.index)
    r = pd.Timedelta(hours=1)
    top, base = s.rolling(r).sum().to_numpy(), k.rolling(r).sum().to_numpy()
    out = np.full(n, np.nan)
    full = base > 0.8 * 3600
    out[full] = 100 * top[full] / base[full]
    return out


def alarm_text(a):
    dur = how_long(a["active_s"])
    if a["side"] == "silent":
        return f"No readings arrived, for {dur}"
    if a["times"] > 1:
        dur += f" in total, {a['times']} times"
    if a["sensor"] == SHARE:
        return (f"The machine was loaded for more than {show(a['limit'])}% of the hour, for {dur}. "
                f"Highest: {show(a['peak'])}%")
    while_ = "" if a["state"] in ("running", "any") else f" while {a['state']}"
    word = "Highest" if a["side"] == "above" else "Lowest"
    return (f"{a['sensor']} stayed {a['side']} {show(a['limit'], a['unit'])}{while_}, for {dur}. "
            f"{word}: {show(a['peak'], a['unit'])}")


def reasons(alarms):
    """One sentence for each cause, the longest first."""
    by = {}
    for a in alarms:
        by.setdefault((a["sensor"], a["state"], a["side"]), []).append(a)
    rows = []
    for (_, _, side), xs in by.items():
        one = dict(xs[0], times=sum(x["times"] for x in xs), active_s=sum(x["active_s"] for x in xs),
                   peak=(max if side == "above" else min)(x["peak"] for x in xs))
        rows.append({"text": alarm_text(one), "sensor": one["sensor"], "times": one["times"], "active_s": one["active_s"]})
    return sorted(rows, key=lambda r: -r["active_s"])


def group_alarms(alarms, minutes, repeat_h=12):
    """Turn alarms into messages for people.

    First, the same alarm coming back within a few hours is one problem that has not
    been fixed. Then, different problems that begin together become one message.
    A new problem still gets its own message while an old one keeps coming back.
    """
    problems, last = [], {}
    for a in sorted(alarms, key=lambda x: x["start"]):
        key = (a["sensor"], a["state"], a["side"])
        p = last.get(key)
        if p and a["start"] - p["end"] <= repeat_h * 3600 * NS:
            p["alarms"].append(a)
            p["end"] = max(p["end"], a["end"])
        else:
            p = last[key] = {"start": a["start"], "end": a["end"], "first_end": a["end"], "alarms": [a]}
            problems.append(p)
    out = []
    for p in sorted(problems, key=lambda x: x["start"]):
        if out and p["start"] - out[-1]["first_end"] <= minutes * 60 * NS:
            g = out[-1]
            g["alarms"] += p["alarms"]
            g["end"], g["first_end"] = max(g["end"], p["end"]), max(g["first_end"], p["first_end"])
        else:
            out.append(p)
    for g in out:
        g["reasons"] = reasons(g["alarms"])
        g["key"] = f"{g['start'] // NS}"
        g["alarms"].sort(key=lambda x: x["start"])
        del g["first_end"]
    return out


def simple_alarm_count(d: Data, name, limits):
    """What one fixed limit per sensor would do, with no checks at all."""
    lows = [a for a, _ in limits.values() if a is not None]
    highs = [b for _, b in limits.values() if b is not None]
    v = d.cols[name]
    m = np.zeros(len(v), bool)
    if highs:
        m |= v > max(highs)
    if lows:
        m |= v < min(lows)
    return int((m & ~np.r_[False, m[:-1]]).sum())


# ---------------------------------------------------------------- everything together

def learning_rows(t, cfg):
    """Which rows show normal running: the dates a person picked, or else the first part of the file."""
    a, b = (None if x in (None, "") else pd.Timestamp(x).value for x in (cfg.get("normal_from"), cfg.get("normal_to")))
    if a is None and b is None:
        a, b = int(t[0]), int(t[0] + (t[-1] - t[0]) * cfg["learn_pct"] / 100)
    a, b = int(t[0]) if a is None else a, int(t[-1]) if b is None else b
    learn = (t >= a) & (t <= b)
    if learn.sum() < 20:
        raise DataProblem("The normal period has fewer than 20 readings in it. Choose other dates.")
    return learn, max(a, int(t[0])), min(b, int(t[-1]))


def analyse(df: pd.DataFrame, cfg: dict, now_ns: int | None = None, since_ns: int | None = None, slow: bool = True):
    """Run every check. The live version passes since_ns, because it puts the normal period in
    front of the newest readings and only wants to hear about the newest ones."""
    now_ns = now_ns or pd.Timestamp.now().value
    t = parse_time(df[cfg["time_col"]], cfg.get("day_first"))
    keep, clock = clean_time(t, cfg["interval_s"], now_ns)
    if keep.sum() < 20:
        raise DataProblem("Fewer than 20 rows have a usable time, so there is nothing to check.")
    order = np.flatnonzero(keep)
    names = [c for c, s in cfg["sensors"].items() if s["kind"] != "ignore" and c in df.columns]
    if not names:
        raise DataProblem("Every column is set to Ignore. Choose at least one sensor to check.")
    st = cfg["state"]
    cols = {c: pd.to_numeric(df[c], errors="coerce").to_numpy(float)[order] for c in names}
    if st["mode"] == "signal" and st.get("column") and st["column"] not in cols and st["column"] in df.columns:
        cols[st["column"]] = pd.to_numeric(df[st["column"]], errors="coerce").to_numpy(float)[order]
    for c, v in cols.items():
        if cfg["sensors"].get(c, {}).get("zero_missing"):
            v[v == 0] = np.nan      # this logger writes 0 when it has no reading
    texts = {}
    if st["mode"] == "column" and st.get("column") in df.columns:
        raw = df[st["column"]]
        if pd.api.types.is_float_dtype(raw) and (raw.dropna() % 1 == 0).all():
            raw = raw.astype("Int64")
        texts[st["column"]] = raw.astype("string").fillna("").str.strip().to_numpy(dtype=object)[order]
        if len(set(texts[st["column"]])) > 12:
            raise DataProblem(f"{st['column']} has more than 12 different values, so it cannot be the machine state.")
    d = Data(t[order], cols, cfg["interval_s"])
    learn, learn_start, learn_end = learning_rows(d.t, cfg)

    details = {}
    # the signal that shows the state is checked first: if it is broken, the state is unknown
    d.set_state(work_out_state(d, st, texts))
    first = st["column"] if st["mode"] == "signal" and st.get("column") in cols else None
    todo = names if first is None else ([first] if first in names else []) + [c for c in names if c != first]
    for c in todo:
        d.label[c], details[c] = check_sensor(d, c, cfg["sensors"][c], learn, cfg)
        if c == first:
            broken = d.label[c] != ""
            if broken.any():
                s2 = d.state.copy()
                s2[broken] = "unknown"
                d.set_state(s2)
    drift_text = {}
    for c in names:
        other = cfg["sensors"][c].get("compare_with")
        if other and other in names and other != c and cfg["sensors"][c]["kind"] == "value":
            got = check_drift(d, c, other, cfg["sensors"][c], learn)
            if got:
                drift_text[c] = got[1]

    # ---- list of sensor faults
    faults = []
    near = 30 * 60 * NS
    for c in names:
        s = cfg["sensors"][c]
        if s["kind"] == "total":
            for i, text in details[c].get("reset", []):
                faults.append({"sensor": c, "type": "reset", "start": int(d.t[i]),
                               "end": int(d.t[i] + d.interval * NS), "rows": 1, "text": text})
        for kind in ("missing", "scale", "impossible", "frozen", "spike", "drift"):
            a, b = runs(d.label[c] == kind, d.brk if kind == "missing" else np.zeros(len(d.t), bool) | (np.arange(len(d.t)) == 0))
            if not len(a):
                continue
            if kind == "drift":
                a, b = a[:1], b[-1:]
            merged = []
            for i, j in zip(a, b):
                rows = int((d.label[c][i:j + 1] == kind).sum())
                if merged and kind != "frozen" and d.t[i] - d.t[merged[-1][1]] <= near:
                    merged[-1][1] = j
                    merged[-1][2] += rows
                else:
                    merged.append([i, j, rows])
            for i, j, rows in merged:
                x = d.cols[c][i:j + 1][d.label[c][i:j + 1] == kind]
                faults.append({"sensor": c, "type": kind, "start": int(d.t[i]), "end": int(d.t[j] + d.interval * NS),
                               "rows": rows, "text": _fault_text(kind, x, rows, s, details[c], drift_text.get(c), d.interval)})
    hole = np.flatnonzero(d.brk[1:]) + 1
    removed = np.cumsum(~keep)
    for i in hole:
        if removed[order[i]] > removed[order[i - 1]]:
            continue        # those rows exist, their time was wrong: already listed as a clock problem
        faults.append({"sensor": ALL, "type": "missing", "start": int(d.t[i - 1] + d.interval * NS), "end": int(d.t[i]),
                       "rows": 0, "text": f"No rows at all for {how_long((d.t[i] - d.t[i - 1]) / NS - d.interval)}"})
    clock_rows = 0
    row_time = pd.Series(np.where(keep, t, np.nan)).ffill().bfill().to_numpy()
    for mask, text in clock:
        a, b = runs(mask, np.r_[True, np.zeros(len(mask) - 1, bool)])
        clock_rows += int(mask.sum())
        for i, j in zip(a[:500], b[:500]):
            n = int(j - i + 1)
            faults.append({"sensor": ALL, "type": "clock", "start": int(row_time[i]), "end": int(row_time[i] + d.interval * NS),
                           "rows": n, "text": f"{text} in {n:,} row{'s' if n != 1 else ''}. Left out of the checks"})
    if slow:
        faults += advanced.check_balances(d, cfg, learn)
        if cfg.get("expected", True):
            faults += advanced.check_expected(d, cfg, learn, {c for c in drift_text})
    if since_ns is not None:
        faults = [f for f in faults if f["end"] >= since_ns]
    faults.sort(key=lambda f: f["start"])

    # ---- limits, then alarms
    alarms, simple = [], 0
    for c in names:
        s = cfg["sensors"][c]
        if s["kind"] != "value":
            continue
        if not s["limits"]:
            s["limits"] = learn_limits(d, c, learn, cfg)
        alarms += find_alarms(d, c, s["limits"], cfg, s["unit"])
        simple += simple_alarm_count(d, c, s["limits"])
    share = None
    if st["mode"] == "signal" and st.get("loaded_above") is not None and cfg["share"]["on"]:
        share = loaded_share(d)
        if cfg["share"]["limit"] is None:
            known = share[learn & np.isfinite(share)]
            if len(known) * d.interval > 6 * 3600:
                cfg["share"]["limit"] = float(math.ceil(min(np.max(known) + 8, 100)))
                cfg["share"]["normal"] = _round(float(np.median(known)))
        if cfg["share"]["limit"] is not None and cfg["share"]["limit"] < 100:
            # the share swings as the machine cycles, so the alarm ends half way back to normal
            top = cfg["share"]["limit"]
            half = max(5.0, (top - (cfg["share"].get("normal") or top - 10)) / 2)
            alarms += find_alarms(d, SHARE, {"any": [None, top]}, dict(cfg, hold_s=max(600, cfg["hold_s"])),
                                  "%", values=share, healthy=np.isfinite(share), any_state=True, clear_gap=half)
    if since_ns is not None:
        alarms = [a for a in alarms if a["end"] >= since_ns]
    messages = group_alarms(alarms, cfg["group_min"])
    warnings_ = advanced.early_warnings(advanced.daily_levels(d, cfg), cfg) if slow else []

    # ---- how much of the time each sensor could be trusted
    lost = float(sum((d.t[i] - d.t[i - 1]) / NS - d.interval for i in hole))
    whole = float(d.dt.sum()) + lost
    health = []
    for c in names:
        bad = float(d.dt[(d.label[c] != "") & (d.label[c] != "reset")].sum()) + lost
        kinds = sorted({f["type"] for f in faults if f["sensor"] == c})
        health.append({"sensor": c, "unit": cfg["sensors"][c]["unit"], "kind": cfg["sensors"][c]["kind"],
                       "trusted": 100 * (1 - bad / whole), "faults": kinds,
                       "frozen_after_s": details[c].get("frozen_after_s")})
    codes = sorted(set(d.state))
    result = {
        "rows": int(len(df)), "rows_used": int(len(order)), "clock_rows": clock_rows,
        "start": int(d.t[0]), "end": int(d.t[-1]), "learn_start": learn_start, "learn_end": learn_end, "interval_s": d.interval,
        "sensors": names, "health": health, "faults": faults, "messages": messages,
        "alarm_count": len(alarms), "simple_count": simple, "states": codes,
        "state_share": {k: 100 * float(d.dt[d.state == k].sum()) / float(d.dt.sum()) for k in codes},
        "warnings": warnings_,
    }
    return result, d, share


def _fault_text(kind, x, rows, s, det, drift, interval):
    u = s["unit"]
    n = f"{rows:,} reading{'s' if rows != 1 else ''}"
    if kind == "missing":
        return f"{n} missing" + (", counting zeros" if s.get("zero_missing") else "")
    if kind == "scale":
        return det.get("scale_text", "Values are far from their normal level")
    if kind == "impossible":
        far = x[np.argmax(np.abs(x))]
        return f"{n} the sensor cannot truly give, such as {show(far, u)}"
    if kind == "frozen":
        return f"Stuck at {show(x[0], u)} while the machine was on"
    if kind == "spike":
        far = x[np.argmax(np.abs(x - np.median(x)))] if len(x) > 1 else x[0]
        return f"{n} far from the readings around {'it' if rows == 1 else 'them'}, such as {show(far, u)}"
    if kind == "drift":
        return drift or "Moving away from the second sensor"
    return ""


from . import advanced  # noqa: E402  (at the end, because it uses the helpers above)


# ---------------------------------------------------------------- learning from answers

def suggest_limits(messages, answers, cfg):
    """Turn 'false alarm' answers into limit changes that a person can approve."""
    false, real = {}, {}
    for m in messages:
        ans = answers.get(m["key"], {}).get("answer")
        if ans not in ("real", "false"):
            continue
        for a in m["alarms"]:
            (false if ans == "false" else real).setdefault((a["sensor"], a["state"], a["side"]), []).append(a)
    out = []
    for key, xs in false.items():
        sensor, state, side = key
        if sensor == SHARE:
            now, unit, width = cfg["share"]["limit"], "%", 100.0
            now_pair = [None, now]
            if now is None:
                continue
            # working most of the hour is what an air leak looks like. A limit above half way
            # from normal to 100% would hide the next leak, so such an answer never moves it
            most = ((cfg["share"].get("normal") or 0) + 100) / 2
            small = [a for a in xs if a["peak"] + 0.02 * width <= most]
            if not small:
                out.append({"sensor": sensor, "state": state, "side": side, "unit": unit, "now": now, "new": None,
                            "count": len(xs), "blocked": True, "why": "leak"})
                continue
            xs = small
        else:
            now_pair = cfg["sensors"].get(sensor, {}).get("limits", {}).get(state)
            unit = cfg["sensors"].get(sensor, {}).get("unit", "")
            if not now_pair:
                continue
            now = now_pair[1] if side == "above" else now_pair[0]
            width = (now_pair[1] or 0) - (now_pair[0] or 0) if None not in now_pair else abs(now or 0)
        if now is None:
            continue
        pad = 0.02 * abs(width)
        new = max(a["peak"] for a in xs) + pad if side == "above" else min(a["peak"] for a in xs) - pad
        new = float(math.ceil(new)) if sensor == SHARE else _round(new)
        already = now >= new if side == "above" else now <= new
        if already:
            continue
        hides = [a for a in real.get(key, []) if (a["peak"] <= new if side == "above" else a["peak"] >= new)]
        out.append({"sensor": sensor, "state": state, "side": side, "unit": unit, "now": now, "new": new,
                    "count": len(xs), "blocked": bool(hides), "why": "real" if hides else ""})
    return out

