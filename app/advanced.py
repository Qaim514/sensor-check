"""Group 2 checks: meter balance, expected value and early warning, plus hourly and daily summaries.

Meter balance and expected value only give advice. They can say that something no longer
fits, but not whether the sensor or the machine changed, so they never silence an alarm.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import engine as E

NS = E.NS
DAY = 86400 * NS
HOUR = 3600 * NS


def _to_end(away, least):
    """First position of a problem that is still there at the end and has at least `least` points."""
    if len(away) < least or not away[-least:].all():
        return None
    start = len(away) - 1
    while start > 0 and away[start - 1]:
        start -= 1
    return start


# ---------------------------------------------------------------- meter balance

def _amount(d, name, kind, blk, n):
    """What a meter measured in every block of time. NaN where the block is not complete."""
    v = np.where(d.label[name] == "", d.cols[name], np.nan)
    count = np.bincount(blk, weights=np.isfinite(v), minlength=n)
    if kind != "total":
        with np.errstate(invalid="ignore", divide="ignore"):
            out = np.bincount(blk, weights=np.nan_to_num(v), minlength=n) / count
        rows = np.bincount(blk, minlength=n)
        out[(count < 0.8 * rows) | (rows == 0)] = np.nan
        return out
    ok = np.flatnonzero(np.isfinite(v))
    out = np.full(n, np.nan)
    if len(ok) < 2:
        return out
    last = np.full(n, np.nan)
    last[blk[ok]] = v[ok]                      # rows are in time order, so the last one stays
    out[1:] = np.diff(last)
    fell = np.unique(blk[d.label[name] == "reset"])
    out[fell] = np.nan
    out[out < 0] = np.nan
    return out


def check_balances(d, cfg, learn):
    faults = []
    for b in cfg.get("balances") or []:
        main, subs = b["main"], [s for s in b["subs"] if s in d.cols and s != b["main"]]
        if main not in d.cols or not subs or len(subs) != len(b["subs"]):
            continue
        size = int(max(3600, 20 * d.interval) * NS)
        blk = (d.t // size - d.t[0] // size).astype(int)
        n = int(blk[-1]) + 1
        x = {m: _amount(d, m, cfg["sensors"][m]["kind"], blk, n) for m in [main, *subs]}
        total, parts = x[main], sum(x[s] for s in subs)
        ok = np.isfinite(total) & np.isfinite(parts)
        if not ok.any():
            continue
        ok &= total > 0.2 * np.median(total[ok])       # a small total makes any percentage look large
        where = np.flatnonzero(ok)
        if len(where) < 18:
            continue
        gap = 100 * (total[where] - parts[where]) / total[where]
        normal = np.bincount(blk, weights=learn, minlength=n)[where] > 0
        # some energy is never metered. What was missing in the normal period is allowed
        base = float(np.median(gap[normal])) if normal.sum() >= 12 else 0.0
        noise = 1.4826 * float(np.median(np.abs(gap[normal] - base))) if normal.sum() >= 12 else 0.0
        smooth = pd.Series(gap - base).rolling(6, min_periods=3).median().fillna(0).to_numpy()
        start = _to_end(np.abs(smooth) > max(float(b.get("allow_pct") or 5), 4 * noise), 12)
        if start is None or (normal.sum() >= 12 and where[start] <= where[normal][0]):
            continue
        bad = where[start:]
        off = float(np.median(gap[start:] - base))
        extra = total[bad] - parts[bad] - base / 100 * total[bad]
        suspect = _suspect(extra, {m: x[m][bad] for m in [main, *subs]})
        way = "less" if off > 0 else "more"
        text = f"The meters under {main} now add up to {abs(off):.0f}% {way} than before, compared with {main}"
        text += f". {suspect} fits best as the one that is wrong" if suspect else ". One of these meters is wrong, or something new is connected"
        faults.append({"sensor": suspect or main, "type": "balance", "start": int((bad[0] + d.t[0] // size) * size),
                       "end": int(d.t[-1] + d.interval * NS), "rows": 0, "text": text})
    return faults


def _suspect(extra, amounts):
    """The error grows with the readings of the meter that causes it. Name it only when it is clear."""
    left = {}
    for m, a in amounts.items():
        k = float(a @ extra / (a @ a)) if (a @ a) > 0 else 0.0
        left[m] = float(((extra - k * a) ** 2).sum())
    best = sorted(left, key=left.get)
    return best[0] if left[best[0]] < 0.4 * left[best[1]] else None


# ---------------------------------------------------------------- expected value

def _fit(X, y, alpha=1.0):
    """Ridge regression on standard-size columns and their squares."""
    mu, sd = X.mean(0), X.std(0)
    sd[sd < 1e-9 * (np.abs(mu) + 1)] = np.inf

    def make(Z):
        z = (Z - mu) / sd
        return np.c_[z, z ** 2]
    A = make(X)
    m, y0 = A.mean(0), y.mean()
    B = A - m
    w = np.linalg.solve(B.T @ B + alpha * np.eye(B.shape[1]), B.T @ (y - y0))
    return lambda Z: (make(Z) - m) @ w + y0


def check_expected(d, cfg, learn, skip=()):
    """Predict each sensor from the others and tell when they stop agreeing for good."""
    names = [c for c in d.cols if cfg["sensors"].get(c, {}).get("kind") == "value" and c not in skip]
    if len(names) < 2:
        return []
    size = int(max(1800, 20 * d.interval) * NS)
    blk = (d.t // size - d.t[0] // size).astype(int)
    n = int(blk[-1]) + 1
    rows = np.bincount(blk, minlength=n)
    mean = {c: _amount(d, c, "value", blk, n) for c in names}
    states = [s for s in sorted(set(d.state)) if s != "unknown"][:-1]
    with np.errstate(invalid="ignore", divide="ignore"):
        shares = [np.bincount(blk, weights=d.state == s, minlength=n) / rows for s in states]
        normal = np.bincount(blk, weights=learn, minlength=n) / rows > 0.5
    active = np.bincount(blk, weights=(d.state != "off") & (d.state != "unknown"), minlength=n) > 0.5 * rows

    def away(c, without=()):
        """(first bad block, size of the error) or None. False when this sensor cannot be predicted."""
        use = [o for o in names if o != c and o not in without]
        if not use:
            return False
        X = np.column_stack([mean[o] for o in use] + shares)
        ok = np.isfinite(X).all(1) & np.isfinite(mean[c]) & active
        tr = np.flatnonzero(ok & normal)
        if len(tr) < 60:
            return False
        cut = int(len(tr) * 0.7)
        y = mean[c]
        test = _fit(X[tr[:cut]], y[tr[:cut]])(X[tr[cut:]]) - y[tr[cut:]]
        spread = float(np.var(y[tr[cut:]]))
        if spread <= 0 or 1 - float(np.mean(test ** 2)) / spread < 0.8:
            return False                        # the others say too little about this sensor
        lo, hi = X[tr].min(0), X[tr].max(0)
        room = 0.15 * (hi - lo) + 1e-9
        later = np.flatnonzero(ok & ~normal & (np.arange(n) > tr[0]))
        later = later[((X[later] >= lo - room) & (X[later] <= hi + room)).all(1)]
        if len(later) < 24:
            return None
        res = y[later] - _fit(X[tr], y[tr])(X[later])
        span = float(np.quantile(y[tr], 0.98) - np.quantile(y[tr], 0.02))
        allow = max(5 * 1.4826 * float(np.median(np.abs(test))), 1.5 * float(np.quantile(np.abs(test), 0.98)), 0.05 * span)
        smooth = pd.Series(res).rolling(12, min_periods=6).median().fillna(0).to_numpy()
        start = _to_end(np.abs(smooth) > allow, 24)
        if start is None:
            return None
        return later[start], float(np.median(res[-24:])), abs(float(np.median(res[-24:]))) / allow

    # one wrong sensor also spoils the guesses for the others. Take out the one that explains the rest
    faults, removed = [], []
    for _ in range(3):
        left = [c for c in names if c not in removed]
        hit = {c: a for c in left if (a := away(c, removed))}
        if not hit:
            break
        def rest(c):
            return sum(bool(away(o, [*removed, c])) for o in hit if o != c)
        cause = min(hit, key=lambda c: (rest(c), -hit[c][2])) if len(hit) > 1 else next(iter(hit))
        first, off, _ = hit[cause]
        unit = cfg["sensors"][cause]["unit"]
        faults.append({"sensor": cause, "type": "expected", "start": int((first + d.t[0] // size) * size),
                       "end": int(d.t[-1] + d.interval * NS), "rows": 0,
                       "text": f"Reads {E.show(abs(off), unit)} {'higher' if off > 0 else 'lower'} than the other sensors suggest. "
                               "The sensor is drifting, or the machine has changed"})
        removed.append(cause)
    return faults


# ---------------------------------------------------------------- early warning

def daily_levels(d, cfg):
    """How low and how high each sensor normally goes, for each day and state: [sensor, state, day, low, high, hours]."""
    out = []
    day = d.t // DAY
    for c, s in cfg["sensors"].items():
        if s["kind"] != "value" or c not in d.cols:
            continue
        ok = (d.label[c] == "") & (d.state != "unknown") & (d.since >= cfg["settle_s"])
        if not ok.any():
            continue
        g = pd.DataFrame({"state": d.state[ok], "day": day[ok], "v": d.cols[c][ok], "dt": d.dt[ok]}).groupby(["state", "day"])
        t = g["v"].quantile([0.05, 0.95]).unstack()
        t["sec"] = g["dt"].sum()
        out += [[c, str(st), int(dd), float(lo), float(hi), float(sec) / 3600] for (st, dd), lo, hi, sec in t.itertuples() if sec >= 1800]
    return out


def early_warnings(levels, cfg, look_back=14, ahead=14, least=6):
    """A level that moves the same way day after day and will reach a limit within `ahead` days."""
    by = {}
    for c, st, day, lo, hi, hrs in levels:
        by.setdefault((c, st), []).append((day, lo, hi, hrs))
    out = []
    for (c, st), pts in by.items():
        pair = cfg["sensors"].get(c, {}).get("limits", {}).get(st)
        if not pair or None in pair:
            continue
        # a day with only a few hours in it does not show how high or low the level goes
        full = 0.5 * float(np.median([p[3] for p in pts]))
        pts = sorted(p for p in pts if p[3] >= full)
        days, unit = np.array([p[0] for p in pts], float), cfg["sensors"][c]["unit"]
        # the highest part of each day meets the high limit first, and the lowest part the low limit
        for side, sign, y, goal in (("below", -1, np.array([p[1] for p in pts]), pair[0]), ("above", 1, np.array([p[2] for p in pts]), pair[1])):
            last = None
            for k in range(least, len(pts) + 1):
                m = days[:k] > days[k - 1] - look_back
                x, v = days[:k][m], y[:k][m]
                if len(x) < least:
                    continue
                i, j = np.triu_indices(len(x), 1)
                rise = (v[j] - v[i]) * sign
                slope = float(np.median(rise / (x[j] - x[i])))
                # Mann-Kendall test: how unlikely this many rises would be in a level that only wanders
                steady = float(np.sign(rise).sum()) / np.sqrt(len(x) * (len(x) - 1) * (2 * len(x) + 5) / 18)
                now = float(np.median(v - sign * slope * x) + sign * slope * x[-1])
                room = (goal - now) * sign
                if steady < 2.6 or slope * (x[-1] - x[0]) < 0.07 * (pair[1] - pair[0]) or not 0 < room <= ahead * slope:
                    continue
                end = int((x[-1] + 1) * DAY)
                if last and end - last["end"] <= 2 * DAY:
                    last["end"] = end
                else:
                    last = {"sensor": c, "state": st, "unit": unit, "start": end, "end": end, "side": side, "limit": goal}
                    out.append(last)
                left = max(1, round(room / slope))
                while_ = "" if st == "running" else f" while {st}"
                last.update(days_left=left, per_day=sign * slope, level=now,
                            text=f"{c}{while_} is {'rising' if sign > 0 else 'falling'} by about {E.show(slope, unit)} a day. "
                                 f"At this speed it reaches its limit of {E.show(goal, unit)} in about {left} day{'s' if left != 1 else ''}")
    return sorted(out, key=lambda w: w["start"])


# ---------------------------------------------------------------- hourly summary, used by the savings report

ENERGY = {"wh": 0.001, "kwh": 1.0, "mwh": 1000.0}


def energy_sensor(cfg):
    pick = cfg.get("energy_sensor")
    if pick in cfg["sensors"]:
        return pick
    return next((c for c, s in cfg["sensors"].items() if s["kind"] == "total" and s["unit"].lower() in ENERGY), None)


def hourly(d, cfg, share=None):
    """[hour, seconds known, seconds loaded, seconds off, kWh or None, highest loaded share or None]"""
    hour = d.t // HOUR
    h0 = int(hour[0])
    k = (hour - h0).astype(int)
    n = int(k[-1]) + 1
    tot = [np.bincount(k, weights=np.where(m, d.dt, 0.0), minlength=n)
           for m in (d.state != "unknown", d.state == "loaded", d.state == "off")]
    kwh = np.full(n, np.nan)
    c = energy_sensor(cfg)
    if c in d.cols:
        scale = ENERGY.get(cfg["sensors"][c]["unit"].lower(), 1.0)
        ok = np.flatnonzero(np.isfinite(d.cols[c]) & np.isin(d.label[c], ("", "reset", "frozen")))
        if len(ok) > 1:
            step = np.diff(d.cols[c][ok])
            # a reading after a long silence covers many hours, so it is not put into one of them
            use = (step >= 0) & (np.diff(d.t[ok]) <= 2 * HOUR)
            kwh = np.bincount(k[ok[1:]][use], weights=step[use] * scale, minlength=n)
            kwh[np.bincount(k[ok], minlength=n) == 0] = np.nan
    top = np.full(n, np.nan)
    if share is not None:
        s = pd.Series(share).groupby(k).max()
        top[s.index.to_numpy()] = s.to_numpy()
    return [[h0 + i, tot[0][i], tot[1][i], tot[2][i], E._num(kwh[i]), E._num(top[i])] for i in range(n) if tot[0][i] > 0 or np.isfinite(kwh[i])]
