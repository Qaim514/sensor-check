"""Send an invented air compressor to Sensor Check, so you can watch the live parts work without a machine.

    python simulate.py YOUR_KEY --machine "Demo compressor"

It sends eight days of history first, so the app can learn, and then one set of readings every
10 seconds. In the last hours of the history the oil thermometer freezes and the motor draws too much.
"""
import argparse
import json
import time
import urllib.request

import pandas as pd

from app import sample


def send(url, key, machine, df):
    cols = [c for c in df.columns if c != "time"]
    items = [{"sensor": c, "t": int(row[0]), "value": float(v)} for row in df[["time", *cols]].itertuples(index=False) for c, v in zip(cols, row[1:]) if pd.notna(v)]
    for i in range(0, len(items), 20000):
        body = json.dumps({"machine": machine, "readings": items[i:i + 20000]}).encode()
        req = urllib.request.Request(url + "/api/ingest", body, {"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            r.read()
    return len(items)


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("key")
    a.add_argument("--machine", default="Demo compressor")
    a.add_argument("--server", default="http://127.0.0.1:8000")
    a.add_argument("--history", type=int, default=8, help="days")
    a.add_argument("--once", action="store_true", help="stop after the history")
    x = a.parse_args()
    df = sample.make(planted=False, real=False, days=x.history + 2)
    # "now" is 20:00 on the invented clock, when the machine is running
    here = sample.START + pd.Timedelta(days=x.history, hours=20)
    hours = (df["time"] - here).dt.total_seconds() / 3600
    frozen = (hours > -7) & (hours < -5)
    df.loc[frozen, "oil_temperature_C"] = df.loc[frozen, "oil_temperature_C"].iloc[0]
    df.loc[(hours > -1) & (df["motor_current_A"] > 5.5), "motor_current_A"] += 1.8
    df["time"] = (df["time"] - here).dt.total_seconds() * 1000 + (time.time() // 10 * 10_000)
    old = df[df["time"] <= time.time() * 1000]
    print(f"Sent {send(x.server, x.key, x.machine, old):,} readings of history.")
    for _, row in ([] if x.once else df[len(old):].iterrows()):
        time.sleep(max(0, row["time"] / 1000 - time.time()))
        send(x.server, x.key, x.machine, row.to_frame().T)
        print(time.strftime("%H:%M:%S"), "motor", row["motor_current_A"], "A, pressure", row["air_pressure_bar"], "bar", flush=True)
