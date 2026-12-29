import numpy as np
import pandas as pd
import pytest

from app import engine as E
from app import sample as S

NOW = pd.Timestamp("2026-12-27").value


def run(df, tmp_path, change=None, extra=True, **csv):
    p = tmp_path / "x.csv"
    df.to_csv(p, index=False, **csv)
    raw = E.read_table(p)
    cfg = E.guess_config(raw)
    if extra:
        S.sample_config(cfg)
    if change:
        change(cfg)
    r, d, _ = E.analyse(raw, cfg, NOW)
    return r, cfg, d


def overlap(f, a, b):
    return f["start"] <= b.value and f["end"] >= a.value


@pytest.fixture(scope="module")
def week(tmp_path_factory):
    return run(S.make(), tmp_path_factory.mktemp("w"))


@pytest.mark.parametrize("a,b,sensor,kind", S.TRUTH["faults"])
def test_planted_fault_is_found(week, a, b, sensor, kind):
    hits = [f for f in week[0]["faults"] if f["type"] == kind and f["sensor"] == sensor and overlap(f, a, b)]
    assert len(hits) == 1
    if kind in ("frozen", "missing", "scale"):
        assert abs(hits[0]["start"] - a.value) <= 30e9 and abs(hits[0]["end"] - b.value) <= 30e9


def test_drift_is_found_on_the_right_gauge(week):
    start, sensor = S.TRUTH["drift"]
    hits = [f for f in week[0]["faults"] if f["type"] == "drift"]
    assert [f["sensor"] for f in hits] == [sensor]
    assert 0 < (hits[0]["start"] - start.value) / 3.6e12 < 24


def test_nothing_else_is_reported(week):
    assert len(week[0]["faults"]) == len(S.TRUTH["faults"]) + 1


def test_both_real_problems_give_one_message_each(week):
    for a, b, _ in S.TRUTH["real"]:
        assert len([m for m in week[0]["messages"] if overlap(m, a, b)]) == 1


def test_far_fewer_messages_than_one_fixed_limit(week):
    assert len(week[0]["messages"]) <= 4 < 100 < week[0]["simple_count"]


@pytest.mark.parametrize("seed", range(8))
def test_clean_weeks_are_quiet(tmp_path, seed):
    r, _, _ = run(S.make(planted=False, real=False, seed=200 + seed), tmp_path)
    assert r["faults"] == []
    assert len(r["messages"]) <= 3


@pytest.mark.parametrize("seed", range(4))
def test_other_random_weeks_find_the_same_things(tmp_path, seed):
    r, _, _ = run(S.make(seed=300 + seed), tmp_path)
    kinds = {(f["sensor"], f["type"]) for f in r["faults"]}
    assert {(c, k) for _, _, c, k in S.TRUTH["faults"]} <= kinds
    assert all(any(overlap(m, a, b) for m in r["messages"]) for a, b, _ in S.TRUTH["real"])


def test_broken_sensor_never_raises_a_machine_alarm(tmp_path):
    df = S.make(planted=False, real=False)
    m = (df.time >= "2026-11-05 10:00") & (df.time < "2026-11-05 12:00")
    df.loc[m, "motor_current_A"] = 400.0
    r, _, _ = run(df, tmp_path)
    assert any(f["type"] == "impossible" for f in r["faults"])
    assert not any(a["sensor"] == "motor_current_A" for g in r["messages"] for a in g["alarms"])


def test_spike_without_physical_limits(tmp_path):
    df = S.make(planted=False, real=False)
    df.loc[[20000, 30000], "oil_temperature_C"] = 300.0
    r, _, _ = run(df, tmp_path)
    assert sum(f["rows"] for f in r["faults"] if f["type"] == "spike") == 2


def test_semicolon_and_decimal_comma(tmp_path, week):
    r, cfg, _ = run(S.make(), tmp_path, sep=";", decimal=",")
    assert len(r["faults"]) == len(week[0]["faults"])


@pytest.mark.parametrize("fmt", ["%d/%m/%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%d.%m.%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ",
                                 "%Y-%m-%d %H:%M:%S.%f"])
def test_date_styles(tmp_path, week, fmt):
    df = S.make()
    df["time"] = df["time"].dt.strftime(fmt)
    r, _, _ = run(df, tmp_path)
    assert (r["start"], r["end"]) == (week[0]["start"], week[0]["end"])


@pytest.mark.parametrize("div", [10**9, 10**6])
def test_epoch_times(tmp_path, week, div):
    df = S.make()
    df["time"] = df["time"].astype("datetime64[ns]").astype("int64") // div
    r, _, _ = run(df, tmp_path)
    assert r["start"] == week[0]["start"]


def test_state_from_a_text_column(tmp_path):
    df = S.make(real=True)
    a = df["motor_current_A"]
    df["mode"] = np.where(a < 2, "Stopped", np.where(a < 5.5, "Idle", "Load"))

    def change(cfg):
        cfg["state"] = {"mode": "column", "column": "mode", "off_value": "stopped", "off_below": None, "loaded_above": None}

    r, cfg, _ = run(df, tmp_path, change)
    assert set(r["states"]) == {"off", "Idle", "Load"}
    a, b, _ = S.TRUTH["real"][0]
    assert any(overlap(m, a, b) for m in r["messages"])


def test_no_state_at_all_still_works(tmp_path):
    r, _, _ = run(S.make(), tmp_path, lambda c: c["state"].update(mode="none"))
    assert r["states"] == ["running"]


def test_words_in_a_number_column_count_as_missing(tmp_path):
    df = S.make(planted=False, real=False)
    df["oil_temperature_C"] = df["oil_temperature_C"].astype(object)
    df.loc[30000:30100, "oil_temperature_C"] = "ERR"
    r, _, _ = run(df, tmp_path)
    assert [(f["type"], f["rows"]) for f in r["faults"]] == [("missing", 101)]


def test_first_guesses():
    cfg = E.guess_config(S.make())
    assert cfg["time_col"] == "time"
    assert {k: v["kind"] for k, v in cfg["sensors"].items()} == {
        "motor_current_A": "value", "air_pressure_bar": "value", "air_pressure_backup_bar": "value",
        "oil_temperature_C": "value", "energy_total_kWh": "total", "cooling_fan": "switch"}
    assert cfg["state"]["column"] == "motor_current_A"
    assert cfg["sensors"]["air_pressure_bar"]["unit"] == "bar"


@pytest.mark.parametrize("body,part", [
    (b"", "empty"), (b"PK\x03\x04rest", "Excel"), (b"a,b\n1,2\n", "20 rows"),
    ("\n".join(["name,score"] + [f"x{i},{i % 7}" for i in range(50)]).encode(), "time column"),
])
def test_bad_files_get_a_clear_message(tmp_path, body, part):
    p = tmp_path / "bad.csv"
    p.write_bytes(body)
    with pytest.raises(E.DataProblem) as e:
        E.guess_config(E.read_table(p))
    assert part in str(e.value)


def test_false_answer_suggests_a_limit_and_real_one_blocks_it(week):
    r, cfg, _ = week
    warm = next(m for m in r["messages"] if m["alarms"][0]["sensor"] == "oil_temperature_C")
    sug = E.suggest_limits(r["messages"], {warm["key"]: {"answer": "false"}}, cfg)
    assert len(sug) == 1 and sug[0]["new"] < warm["alarms"][0]["peak"] and not sug[0]["blocked"]
    # the same kind of alarm, smaller, marked as real: widening would hide it
    twin = {"key": "t", "start": 1, "end": 2, "alarms": [dict(warm["alarms"][0], peak=warm["alarms"][0]["limit"] - 0.1)]}
    sug = E.suggest_limits(r["messages"] + [twin], {warm["key"]: {"answer": "false"}, "t": {"answer": "real"}}, cfg)
    assert sug[0]["blocked"]


def test_answers_never_switch_off_the_air_leak_alarm():
    """Found on MetroPT-3: one false answer raised the limit to 100% and hid three real leaks."""
    cfg = {"sensors": {}, "share": {"on": True, "limit": 28.0, "normal": 12.0}}

    def msg(key, peak):
        return {"key": key, "alarms": [{"sensor": E.SHARE, "state": "any", "side": "above", "peak": peak}]}
    false = {"a": {"answer": "false"}, "b": {"answer": "false"}}
    big, both = (E.suggest_limits(m, false, cfg) for m in ([msg("a", 100.0)], [msg("a", 100.0), msg("b", 40.0)]))
    assert big[0]["blocked"] and big[0]["why"] == "leak"
    assert not both[0]["blocked"] and both[0]["new"] == 42 and both[0]["count"] == 1


@pytest.mark.parametrize("factor", [None, 0.001])
def test_a_sensor_that_reads_about_zero_while_loaded_has_no_wrong_scale(tmp_path, factor):
    """Found on MetroPT-3: a long loaded stretch looked like values 1,000 times too low."""
    rng = np.random.default_rng(3)
    n = 6 * 1440
    t = pd.date_range("2026-11-02", periods=n, freq="min")
    loaded = np.arange(n) % 10 < 3
    loaded[5 * 1440:5 * 1440 + 400] = True
    h1 = np.where(loaded, 0.009, 9.2) + rng.normal(0, 0.0004, n) + np.where(loaded, 0, rng.normal(0, 0.05, n))
    if factor:
        h1[4 * 1440:4 * 1440 + 300] *= factor
    df = pd.DataFrame({"time": t, "current_A": np.where(loaded, 6.0, 3.8) + rng.normal(0, 0.05, n), "h1_bar": h1})

    def change(cfg):
        cfg["state"].update(mode="signal", column="current_A", off_below=1.0, loaded_above=5.0)
        cfg["learn_pct"] = 50
    r, _, _ = run(df, tmp_path, change, extra=False)
    hits = [f for f in r["faults"] if f["type"] == "scale" and f["sensor"] == "h1_bar"]
    assert len(hits) == (1 if factor else 0)


def test_small_numbers_keep_their_digits():
    assert [E.show(x) for x in (0, -0.0028, 0.00031, 0.5, 12.34)] == ["0", "-0.0028", "0.00031", "0.5", "12.3"]


def test_fast_switching_is_not_mistaken_for_spikes(tmp_path):
    """During a leak a machine idles for only a few readings at a time."""
    rng = np.random.default_rng(5)
    n = 40000
    st = np.zeros(n, int)
    i = 0
    while i < n:
        for s, a, b in ((2, 8, 14), (1, 4, 8) if 20000 < i < 24000 else (1, 40, 70)):
            k = int(rng.integers(a, b))
            st[i:i + k] = s
            i += k
    df = pd.DataFrame({"time": pd.Timestamp("2026-10-01") + pd.to_timedelta(np.arange(n) * 10, unit="s"),
                       "motor_current_A": np.choose(st, [0, 4.0, 7.0]) + rng.normal(0, 0.05, n),
                       "outlet_bar": np.choose(st, [0, 0.0, 9.0]) + rng.normal(0, 0.03, n)})

    def change(cfg):
        cfg["state"].update(mode="signal", column="motor_current_A", off_below=2, loaded_above=5.5)

    r, _, _ = run(df, tmp_path, change, extra=False)
    assert r["faults"] == []
    assert any(a["sensor"] == E.SHARE for m in r["messages"] for a in m["alarms"])


def test_twin_gauges_are_spotted():
    cfg = E.guess_config(S.make())
    assert {c: s["compare_with"] for c, s in cfg["sensors"].items() if s["compare_with"]} == {"air_pressure_backup_bar": "air_pressure_bar"}


@pytest.mark.parametrize("seed", range(4))
def test_a_fault_that_keeps_coming_back_is_one_message(tmp_path, seed):
    """Nobody said the two gauges should match, so the drifting one crosses its limit on every cycle."""

    def change(cfg):
        cfg["sensors"]["air_pressure_backup_bar"]["compare_with"] = None

    r, _, _ = run(S.make(seed=400 + seed), tmp_path, change)
    assert len(r["messages"]) <= 7
    drift = [m for m in r["messages"] if {a["sensor"] for a in m["alarms"]} == {"air_pressure_backup_bar"}]
    assert drift and max(len(m["alarms"]) for m in drift) > 10
    # the real problems, which happen at the same time, still get their own message
    for (a, b, _), cause in zip(S.TRUTH["real"], ("motor_current_A", E.SHARE)):
        own = [m for m in r["messages"] if overlap(m, a, b) and any(x["sensor"] == cause for x in m["alarms"])]
        assert len(own) == 1 and own[0]["start"] >= a.value
