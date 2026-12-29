"""Group 2 checks and the two MVP weak points, on invented data."""
import numpy as np
import pandas as pd
import pytest

from app import engine as E
from app import sample as S

NOW = pd.Timestamp("2026-12-27").value


def plant(seed=0, days=28, step=60, wander=8):
    """A pump line where load drives everything, with one main meter and three sub-meters."""
    rng = np.random.default_rng(seed)
    n = days * 86400 // step
    t = pd.Timestamp("2026-10-01") + pd.to_timedelta(np.arange(n) * step, unit="s")
    h = t.hour + t.minute / 60
    slow = pd.Series(rng.normal(0, 1, n)).ewm(span=600).mean().to_numpy() * 17
    load = np.clip(60 + 15 * np.sin(2 * np.pi * (h - 9) / 24) + wander * slow, 15, 100)
    kw = {k: a * load / 60 * (1 + 0.15 * pd.Series(rng.normal(0, 1, n)).ewm(span=400).mean().to_numpy() * 14)
          for k, a in (("press", 22.0), ("oven", 35.0), ("pumps", 12.0))}
    df = pd.DataFrame({
        "time": t, "load_pct": load + rng.normal(0, 0.5, n), "flow_lpm": 3.1 * load + rng.normal(0, 2, n),
        "bearing_C": 30 + 0.45 * load + rng.normal(0, 0.4, n), "vibration_mms": 1 + 0.03 * load + rng.normal(0, 0.05, n),
    })
    for k, v in kw.items():
        df[f"{k}_kWh"] = (1000 + np.cumsum(np.clip(v, 0, None)) * step / 3600)
    df["main_kWh"] = 5000 + np.cumsum(sum(np.clip(v, 0, None) for v in kw.values()) * 1.03) * step / 3600
    return df


def check(df, change=None):
    cfg = E.guess_config(df)
    cfg["state"]["mode"] = "none"
    if change:
        change(cfg)
    r, d, _ = E.analyse(df, cfg, NOW)
    return r, cfg, d


def meters(cfg):
    cfg["balances"] = [{"main": "main_kWh", "subs": ["press_kWh", "oven_kWh", "pumps_kWh"], "allow_pct": 5}]


def kinds(r, *want):
    return [f for f in r["faults"] if f["type"] in want]


@pytest.mark.parametrize("seed", range(6))
def test_healthy_plants_get_no_advice(seed):
    r, _, _ = check(plant(seed), meters)
    assert kinds(r, "balance", "expected") == [] and r["warnings"] == []


@pytest.mark.parametrize("meter", ["oven_kWh", "press_kWh"])
def test_meter_that_reads_low_breaks_the_balance(meter):
    df = plant(1)
    cut = len(df) // 2
    step = np.diff(df[meter], prepend=df[meter].iloc[0])
    step[cut:] *= 0.7
    df[meter] = df[meter].iloc[0] + np.cumsum(step)
    r, _, _ = check(df, meters)
    [f] = kinds(r, "balance")
    assert abs(f["start"] - df.time[cut].value) < 24 * 3.6e12
    assert f["sensor"] in (meter, "main_kWh") and "less than before" in f["text"]


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("sensor,off", [("bearing_C", 6.0), ("flow_lpm", -25.0), ("vibration_mms", 0.5)])
def test_expected_value_names_the_drifting_sensor(seed, sensor, off):
    df = plant(seed)
    cut = len(df) // 2
    df.loc[cut:, sensor] += np.linspace(0, off, len(df) - cut)
    r, _, _ = check(df)
    hits = kinds(r, "expected")
    assert [f["sensor"] for f in hits] == [sensor]
    assert ("higher" if off > 0 else "lower") in hits[0]["text"]


def test_advice_never_hides_a_machine_alarm():
    """The bearing really gets hot. Expected value notices, and the alarm still comes through."""
    df = plant(2)
    cut = int(len(df) * 0.8)
    df.loc[cut:, "bearing_C"] += 25
    r, _, _ = check(df)
    assert any(f["sensor"] == "bearing_C" for f in kinds(r, "expected"))
    assert any(a["sensor"] == "bearing_C" for m in r["messages"] for a in m["alarms"])


@pytest.mark.parametrize("seed", range(4))
def test_early_warning_comes_before_the_alarm(seed):
    df = plant(seed, wander=2)
    days = np.arange(len(df)) / 1440
    df["bearing_C"] += np.clip(days - 8, 0, None) * 0.35
    r, _, _ = check(df)
    [w] = [w for w in r["warnings"] if w["sensor"] == "bearing_C"]
    alarm = min(m["start"] for m in r["messages"] if any(a["sensor"] == "bearing_C" for a in m["alarms"]))
    assert w["side"] == "above" and w["start"] < alarm


def test_sample_week_has_no_early_warning():
    r, _, _ = check(S.make(planted=False, real=False))
    assert r["warnings"] == []


# ---------------------------------------------------------------- the two weak points

def test_zero_can_mean_no_reading():
    df = S.make(planted=False, real=False)
    m = (df.time >= "2026-11-06 10:00") & (df.time < "2026-11-06 10:30")
    df.loc[m, "oil_temperature_C"] = 0.0
    cfg = E.guess_config(df)
    cfg["sensors"]["oil_temperature_C"]["zero_missing"] = True
    r, _, _ = E.analyse(df, cfg, NOW)
    [f] = r["faults"]
    assert (f["type"], f["rows"]) == ("missing", 180) and "zeros" in f["text"]
    assert not any(a["sensor"] == "oil_temperature_C" and a["start"] >= df.time[m].iloc[0].value
                   and a["end"] <= df.time[m].iloc[-1].value + 60e9 for g in r["messages"] for a in g["alarms"])


def test_a_person_can_pick_the_normal_dates():
    """The overload is on the first day. Learned as normal it is missed; with other dates it is found."""
    df = S.make(planted=False, real=False)
    m = (df.time >= "2026-11-02 08:00") & (df.time < "2026-11-02 16:00") & (df.motor_current_A > 5.5)
    df.loc[m, "motor_current_A"] += 1.6

    def found(change):
        cfg = E.guess_config(df)
        change(cfg)
        r, _, _ = E.analyse(df, cfg, NOW)
        return any(a["sensor"] == "motor_current_A" and a["start"] < pd.Timestamp("2026-11-03").value
                   for g in r["messages"] for a in g["alarms"])
    assert not found(lambda c: None)
    assert found(lambda c: c.update(normal_from="2026-11-04T00:00", normal_to="2026-11-08T00:00"))


def test_empty_normal_period_is_explained():
    df = S.make(planted=False, real=False)
    cfg = E.guess_config(df)
    cfg.update(normal_from="2020-01-01T00:00", normal_to="2020-02-01T00:00")
    with pytest.raises(E.DataProblem, match="normal period"):
        E.analyse(df, cfg, NOW)


def test_only_new_things_are_reported_when_asked():
    df = S.make()
    cfg = S.sample_config(E.guess_config(df))
    since = pd.Timestamp("2026-11-07").value
    r, _, _ = E.analyse(df, cfg, NOW, since_ns=since)
    assert r["faults"] and all(f["end"] >= since for f in r["faults"]) and all(m["end"] >= since for m in r["messages"])
