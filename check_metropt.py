"""Score the checks on MetroPT-3, a public set of readings from a real train compressor.

1. Download it from https://archive.ics.uci.edu/dataset/791/metropt+3+dataset and unzip it.
2. Run:  python check_metropt.py "MetroPT3(AirCompressor).csv"

It learns from the first month, then compares its messages with the four air leaks
that the train company reported. After that it plays one round of answers: every message
in the second month is answered, the suggested limits are approved, and the messages
from the third month on are counted again.

The company listed only these leaks. A message outside them is counted as false here,
although some may be a smaller problem that nobody wrote down.
"""
import copy
import sys
import time

import pandas as pd

from app import common, engine

LEAKS = [("2020-04-18 00:00", "2020-04-18 23:59"), ("2020-05-29 23:30", "2020-05-30 06:00"),
         ("2020-06-05 10:00", "2020-06-07 14:30"), ("2020-07-15 14:30", "2020-07-15 19:00")]
DAY = 86400 * engine.NS
MONTH = 30.4 * DAY


def hit(m, a, b):
    return m["start"] <= pd.Timestamp(b).value and m["end"] >= pd.Timestamp(a).value


def count(r, since):
    """Which leaks were found, and the messages outside them, from one moment on."""
    late = [m for m in r["messages"] if m["start"] > since]
    found = [any(hit(m, a, b) for m in late) for a, b in LEAKS]
    return found, [m for m in late if not any(hit(m, a, b) for a, b in LEAKS)]


def score(path, show=True):
    began = time.time()
    df = engine.read_table(path)
    cfg = engine.guess_config(df)
    t = engine.parse_time(df[cfg["time_col"]])
    good = t != engine.NAT
    first, last = t[good].min(), t[good].max()
    if "Motor_current" in df.columns:
        # the motor current shows off, idle and loaded. Setup suggests where to cut, from the first month only
        cut = engine.suggest_states(df["Motor_current"].to_numpy(float)[good & (t < first + 30 * DAY)])
        cfg["state"].update(mode="signal", column="Motor_current", off_below=cut[0], loaded_above=cut[1])
    cfg["learn_pct"] = 100 * 30 * DAY / (last - first)
    r, _, _ = engine.analyse(df, cfg)
    took = time.time() - began
    found, other = count(r, r["learn_end"])
    months = (last - r["learn_end"]) / MONTH

    until = r["learn_end"] + int(MONTH)
    told = {m["key"]: {"answer": "false" if m in other else "real"}
            for m in r["messages"] if r["learn_end"] < m["start"] <= until}
    cfg2 = copy.deepcopy(cfg)
    for h in engine.suggest_limits(r["messages"], told, cfg):
        if not h["blocked"]:
            common.put_limit(cfg2, h["sensor"], h["state"], h["side"], h["new"])
    r2, _, _ = engine.analyse(df, cfg2)
    found2, other2 = count(r2, until)
    before = len(count(r, until)[1])
    rest = (last - until) / MONTH

    if show:
        print(f"{r['rows']:,} rows, one reading every {r['interval_s']:g} seconds, checked in {took:.0f} seconds")
        for (a, b), ok, ok2 in zip(LEAKS, found, found2):
            print(f"  Leak {a} to {b}: {'found' if ok else 'MISSED'}, after answers {'found' if ok2 else 'MISSED'}")
            for m in [m for m in r["messages"] if m["start"] > r["learn_end"] and hit(m, a, b)][:2]:
                print(f"      {pd.Timestamp(m['start']):%d %b %H:%M}  {m['reasons'][0]['text']}")
        print(f"  Messages outside the four leaks: {len(other)}, about {len(other) / months:.1f} a month")
        print(f"  From the third month on: {before / rest:.1f} a month before answers, {len(other2) / rest:.1f} after one round")
        for m in other2[:40]:
            print(f"      {pd.Timestamp(m['start']):%d %b %H:%M}  {m['reasons'][0]['text']}")
        kinds = pd.Series([f"{engine.FAULTS[f['type']]}, {f['sensor']}" for f in r["faults"]]).value_counts()
        print(f"  Sensor problems found: {len(r['faults'])}")
        for k, n in kinds.items():
            print(f"      {n:4}  {k}")
    return {"found": found, "other": len(other) / months, "found_after": found2, "other_after": len(other2) / rest, "result": r, "result_after": r2}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    score(sys.argv[1])
