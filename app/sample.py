"""One invented week of readings from an air compressor, with faults planted on purpose.

TRUTH lists what was planted and when, so the tests can compare it with what the
checks find. None of this data comes from a real machine.
"""
import numpy as np
import pandas as pd

START = pd.Timestamp("2026-11-02")
STEP = 10  # seconds


def _at(day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return START + pd.Timedelta(days=day - 1, hours=h, minutes=m)


# day, from, to, column, kind
FAULTS = [
    (3, "10:00", "13:00", "oil_temperature_C", "frozen"),
    (3, "14:00", "16:00", "motor_current_A", "impossible"),
    (4, "08:00", "08:45", "All sensors", "missing"),
    (4, "11:00", "11:25", "air_pressure_bar", "missing"),
    (5, "09:00", "09:00", "energy_total_kWh", "reset"),
    (6, "08:00", "09:30", "oil_temperature_C", "scale"),
    (6, "13:00", "13:10", "All sensors", "clock"),
]
DRIFT = (4, "06:00", "air_pressure_backup_bar")
REAL = [
    (5, "15:00", "17:00", "overload"),
    (7, "10:00", "14:00", "air leak"),
]
TRUTH = {
    "faults": [(_at(d, a), _at(d, b), c, k) for d, a, b, c, k in FAULTS],
    "drift": (_at(DRIFT[0], DRIFT[1]), DRIFT[2]),
    "real": [(_at(d, a), _at(d, b), k) for d, a, b, k in REAL],
}


def make(planted=True, real=True, seed=11, days=7):
    rng = np.random.default_rng(seed)
    n = days * 86400 // STEP
    time = START + pd.to_timedelta(np.arange(n) * STEP, unit="s")
    hour = time.hour + time.minute / 60
    on = (hour >= 6) & (hour < 22)
    leak = np.zeros(n)
    over = np.zeros(n, bool)
    if real:
        for d, a, b, kind in REAL:
            m = (time >= _at(d, a)) & (time < _at(d, b))
            if kind == "overload":
                over = m
            else:
                leak[m] = 0.0060

    # pressure rises while loaded and falls with use; the machine switches at 7.2 and 8.2 bar
    use = 0.0068 + 0.0012 * np.sin(np.arange(n) / 700) + rng.normal(0, 0.0006, n)
    state = np.zeros(n, int)
    pressure = np.empty(n)
    p, s = 7.4, 0
    for i in range(n):
        if not on[i]:
            s, p = 0, max(p - 0.0004, 5.5)
        else:
            if s == 0:
                s = 2
            p += (0.0190 if s == 2 else 0.0) - use[i] - leak[i]
            s = 1 if p >= 8.2 else 2 if p <= 7.2 else s
        state[i], pressure[i] = s, p

    amps = np.choose(state, [0.05, 4.0, 7.0]) + rng.normal(0, 0.10, n)
    begin = np.flatnonzero((state == 2) & (np.r_[0, state[:-1]] != 2))
    amps[begin] = 9.0 + rng.normal(0, 0.15, len(begin))      # start-up peak
    amps[over & (state == 2)] += 1.6
    target = np.choose(state, [24.0, 56.0, 66.0])
    temp = np.empty(n)
    x = 30.0
    for i in range(n):
        x += (target[i] - x) * STEP / 1500
        temp[i] = x
    temp += rng.normal(0, 0.15, n)
    energy = 18250 + np.cumsum(np.choose(state, [0.2, 11.0, 37.0]) * STEP / 3600)

    df = pd.DataFrame({
        "time": time,
        "motor_current_A": np.clip(amps, 0, None).round(2),
        "air_pressure_bar": (pressure + rng.normal(0, 0.012, n)).round(3),
        "air_pressure_backup_bar": (pressure + 0.03 + rng.normal(0, 0.012, n)).round(3),
        "oil_temperature_C": temp.round(1),
        "energy_total_kWh": energy.round(2),
        "cooling_fan": (temp > 58).astype(int),
    })
    if not planted:
        return df

    def span(day, a, b):
        return (df["time"] >= _at(day, a)) & (df["time"] < _at(day, b))

    m = span(3, "10:00", "13:00")
    df.loc[m, "oil_temperature_C"] = df.loc[m, "oil_temperature_C"].iloc[0]
    m = np.flatnonzero(span(3, "14:00", "16:00"))
    df.loc[rng.choice(m, 14, replace=False), "motor_current_A"] = 400.0
    df.loc[span(4, "11:00", "11:25"), "air_pressure_bar"] = np.nan
    late = (df["time"] - TRUTH["drift"][0]).dt.total_seconds().clip(lower=0) / 3600
    df["air_pressure_backup_bar"] = (df["air_pressure_backup_bar"] + 0.006 * late).round(3)
    m = df["time"] >= _at(5, "09:00")
    df.loc[m, "energy_total_kWh"] = (df.loc[m, "energy_total_kWh"] - df.loc[m, "energy_total_kWh"].iloc[0]).round(2)
    m = span(6, "08:00", "09:30")
    df.loc[m, "oil_temperature_C"] = (df.loc[m, "oil_temperature_C"] * 10).round(0)
    df.loc[span(6, "13:00", "13:05"), "time"] -= pd.Timedelta(days=1)
    df = df[~span(4, "08:00", "08:45")]
    return df.reset_index(drop=True)


def sample_config(cfg):
    """Facts a person would type in: what each sensor can measure."""
    cfg["sensors"]["motor_current_A"].update(min=0.0, max=40.0)
    cfg["sensors"]["air_pressure_bar"].update(min=0.0, max=16.0)
    cfg["sensors"]["air_pressure_backup_bar"].update(min=0.0, max=16.0)
    return cfg
