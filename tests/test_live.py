"""Live readings, alarms that people get told about, tickets, ranking, savings and the links to other systems."""
import json
import threading
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pandas as pd
import pytest
import sqlalchemy as sa

from app import common, connect, db, live, notify, phases, ranking, work
from app import engine as E
from app import sample as S
from tests.helpers import client, limits_form, person, setup_form

H = 3_600_000
DAY = 24 * H


@pytest.fixture()
def web(tmp_path, monkeypatch):
    c = client(tmp_path)
    db.set_setting("site", {"tz": "Asia/Karachi"})
    mails = []
    monkeypatch.setenv("SMTP_HOST", "mail.test")
    monkeypatch.setattr(notify, "send", lambda to, subject, body: mails.append((to, subject, body)))
    c.mails = mails
    return c


def machine(web, name="Compressor 1", **data):
    r = web.post("/machines/new", data={"names": name, "type": "Screw", "learn_days": "7", **data})
    assert r.status_code == 303, r.text
    return db.one(sa.select(db.machines.c.id).where(db.machines.c.name == name.splitlines()[-1]))["id"]


@lru_cache(maxsize=None)
def _week(days, seed):
    return S.make(planted=False, real=False, days=days, seed=seed)


def history(days=8, hour=20, seed=3):
    """The invented compressor. Its clock stands at `hour` right now, and it runs from 6 to 22."""
    df = _week(days + 1, seed).copy()
    here = S.START + pd.Timedelta(days=days, hours=hour)
    df["ago_h"] = (df["time"] - here).dt.total_seconds() / 3600
    df["time"] = (df["ago_h"] * H + db.now() // 10_000 * 10_000).round().astype("int64")
    return df[df["ago_h"] <= 0].reset_index(drop=True)


def put(mid, df, settled=True):
    """Like many calls of the gateway, only faster. `settled` means that the last call was a minute ago."""
    with db.tx() as c:
        ids = live.sensor_ids(mid, c)
        for n in df.columns:
            if n in ("time", "ago_h"):
                continue
            if n not in ids:
                ids[n] = c.execute(db.sensors.insert().values(machine_id=mid, name=n)).inserted_primary_key[0]
            db.add_readings(c, ids[n], df["time"], df[n])
    live.ingest(mid, [{"sensor": "cooling_fan", "t": int(df["time"].iloc[0]), "value": 0}, {"sensor": "cooling_fan", "t": int(df["time"].iloc[-1]), "value": 1}])
    if settled:
        with db.tx() as c:
            c.execute(db.machines.update().where(db.machines.c.id == mid).values(last_live=db.now() - 61_000))


def get(mid):
    return db.one(sa.select(db.machines).where(db.machines.c.id == mid))


def alarms(mid):
    return db.rows(sa.select(db.alarms).where(db.alarms.c.machine_id == mid).order_by(db.alarms.c.start))


def faults(mid, *kinds):
    return db.rows(sa.select(db.faults).where(db.faults.c.machine_id == mid, *([db.faults.c.type.in_(kinds)] if kinds else [])).order_by(db.faults.c.start))


@pytest.fixture()
def running(web):
    """A machine that has learned, with an overload in the last hour and a frozen thermometer before it."""
    mid = machine(web)
    df = history()
    frozen = df.ago_h.between(-7, -5)
    df.loc[frozen, "oil_temperature_C"] = df.loc[frozen, "oil_temperature_C"].iloc[0]
    df.loc[(df.ago_h > -1) & (df.motor_current_A > 5.5), "motor_current_A"] += 1.8
    old = df[df.ago_h < -10]
    put(mid, old)
    live.check(mid)
    put(mid, df[df.ago_h >= -10])
    live.check(mid)
    return mid


# ---------------------------------------------------------------- readings in

def test_ingest_needs_the_right_key(web):
    a, b = machine(web, "A"), machine(web, "B")
    key = connect.make_key("gw", "ingest", a)
    body = {"machine": "A", "readings": [{"sensor": "p", "t": db.now(), "value": 1.5}]}
    head = {"Authorization": f"Bearer {key}"}
    assert web.post("/api/ingest", json=body).status_code == 401
    assert web.post("/api/ingest", json=body, headers=head).json() == {"stored": 1, "refused": {}}
    assert web.post("/api/ingest", json={**body, "machine": "B"}, headers=head).status_code == 404
    assert web.get("/api/v1/machines", headers=head).status_code == (403 if phases.on(4) else 404)
    assert web.post("/api/ingest", content=b"{", headers=head).status_code == 400
    assert live.sensor_ids(b) == {}


def test_bad_readings_are_refused_and_told(web):
    mid = machine(web)
    r = live.ingest(mid, [{"sensor": "p", "t": db.now() + 3 * DAY, "value": 1}, {"sensor": "p", "t": "soon", "value": 1}, {"sensor": "p", "t": db.now(), "value": "x"},
                          {"sensor": "", "t": db.now(), "value": 1}, 7, {"sensor": "p", "t": "2026-12-01T10:00:00+05:00", "value": 2}])
    assert r["stored"] == 1 and sum(r["refused"].values()) == 5
    [f] = faults(mid)
    assert f["type"] == "clock" and f["rows"] == 2


def test_sending_twice_stores_once(web):
    mid = machine(web)
    x = [{"sensor": "p", "t": db.now() - i * 1000, "value": i} for i in range(100)]
    live.ingest(mid, x)
    live.ingest(mid, x)
    assert db.one(sa.select(sa.func.count().label("n")).select_from(db.readings))["n"] == 100


# ---------------------------------------------------------------- the checks

def test_learning_then_watching(web, running):
    m = get(running)
    assert m["status"] == "running" and m["normal_from"] and m["config"]["state"]["mode"] == "signal"
    assert m["config"]["sensors"]["motor_current_A"]["limits"]["loaded"]
    [f] = faults(running, "frozen")
    assert f["sensor"] == "oil_temperature_C" and abs(f["end"] - f["start"] - 2 * H) < H / 10
    motor = [a for a in alarms(running) if any(c[0] == "motor_current_A" for c in a["causes"])]
    assert len(motor) == 1 and motor[0]["page"] == "waiting"
    assert not any(c[0] == "oil_temperature_C" and a["start"] >= f["start"] and a["end"] <= f["end"] for a in alarms(running) for c in a["causes"])


def test_time_that_was_left_out_is_not_a_hole(web, running):
    for slow in (False, True):
        live.check(running, slow)
        assert [f for f in faults(running) if f["sensor"] == E.ALL] == []


def test_no_alarms_while_learning(web):
    mid = machine(web)
    df = history(days=3)
    df.loc[df.ago_h > -1, "motor_current_A"] += 3
    put(mid, df)
    live.check(mid)
    assert get(mid)["status"] == "learning" and alarms(mid) == []
    assert web.get(f"/machine/{mid}").json()["m"]["status"] == "learning"


def test_checking_again_changes_nothing(web, running):
    before = (faults(running), alarms(running))
    for slow in (False, True, False):
        live.check(running, slow)
    after = (faults(running), alarms(running))
    strip = lambda rows: [{k: r[k] for k in ("start", "end") if k in r} | {"x": r.get("text") or r.get("causes")} for r in rows]  # noqa: E731
    assert strip(before[0]) == strip([f for f in after[0] if f["type"] not in E.ADVICE])
    assert [a["id"] for a in before[1]] == [a["id"] for a in after[1]]


def test_an_alarm_older_than_the_window_keeps_its_start(web, running):
    """A day later the check no longer sees the beginning, but the message still does."""
    [a] = [a for a in alarms(running) if a["causes"][0][0] == "motor_current_A"]
    cfg = get(running)["config"]
    part = {**a["parts"][-1]}
    part["start"], part["end"], part["active_s"] = part["end"] - 60 * E.NS, part["end"] + 3600 * E.NS, 3660
    with db.tx() as c:
        assert live._keep_alarm(c, get(running), [part], cfg, db.now()) == a["id"]
    [b] = [x for x in alarms(running) if x["id"] == a["id"]]
    assert b["start"] == a["start"] and b["end"] > a["end"] and b["parts"][-1]["active_s"] >= 3600


def test_late_readings_fill_the_hole(web):
    """The gateway was cut off for three hours and sends them later."""
    mid = machine(web)
    df = history()
    hole = df.ago_h.between(-6, -3)
    put(mid, df[~hole])
    live.check(mid)
    assert any(f["sensor"] == E.ALL and "No rows" in f["text"] for f in faults(mid, "missing"))
    put(mid, df[hole])
    assert get(mid)["recheck_from"] is not None
    live.check(mid)
    assert not any(f["sensor"] == E.ALL for f in faults(mid, "missing"))


def test_a_silent_machine_is_reported(web, running, monkeypatch):
    later = db.now() + 2 * H
    monkeypatch.setattr(db, "now", lambda: later)
    live.check(running)
    m = get(running)
    assert m["status"] == "silent"
    quiet = [a for a in alarms(running) if a["causes"][0][2] == "silent"]
    assert len(quiet) == 1 and quiet[0]["page"] == "waiting"
    r = web.post(f"/alarm/{quiet[0]['id']}/answer", data={"answer": "false"})
    assert r.status_code == 400
    assert web.get(f"/machine/{running}").json()["m"]["status"] == "silent" and web.get("/").json()["machines"][0]["status"] == "silent"


def test_worker_checks_what_is_new_and_survives_a_broken_machine(web, monkeypatch):
    good, bad = machine(web, "Good"), machine(web, "Bad")
    df = history(days=2)
    put(good, df)
    put(bad, df)
    real = live._check
    monkeypatch.setattr(live, "_check", lambda m, slow: 1 / 0 if m["id"] == bad else real(m, slow))
    live.Worker().once()
    assert get(good)["status"] == "learning" and get(bad)["status"].startswith("error")
    assert get(bad)["recheck_from"] is not None          # it is tried again
    assert any(m["status"].startswith("error") for m in web.get("/").json()["machines"])


# ---------------------------------------------------------------- pages of a machine

@pytest.mark.parametrize("days", [1, 7, 30])
def test_machine_page_and_chart(web, running, days):
    live.check(running, slow=True)
    p = web.get(f"/machine/{running}?days={days}").json()
    assert p["rows"] and "motor_current_A" in p["names"] and p["m"]["normal_from"] is not None
    r = web.get(f"/api/machine/{running}/series", params={"sensor": "motor_current_A", "days": days}).json()
    assert len(r["good"][0]) > 500
    newest = max(x for x in r["good"][0])
    assert abs(newest - common.wall(db.now()) / 1e6) < 2 * H        # wall clock of the site, not UTC
    assert web.get(f"/api/machine/{running}/series", params={"sensor": E.SHARE, "days": days}).status_code == 200


def test_limits_and_answers_on_a_live_machine(web, running):
    [a] = [a for a in alarms(running) if a["causes"][0][0] == "motor_current_A"]
    r = web.post(f"/alarm/{a['id']}/answer", data={"answer": "false", "note": "test run", "back": f"/machine/{running}"})
    assert r.headers["location"] == f"/machine/{running}"
    assert any(not h["blocked"] for h in web.get(f"/machine/{running}").json()["hints"])
    old = get(running)["config"]["sensors"]["motor_current_A"]["limits"]["loaded"][1]
    assert web.post(f"/machine/{running}/approve", data={"sensor": "motor_current_A", "state": "loaded", "side": "above"}).status_code == 303
    new = get(running)["config"]["sensors"]["motor_current_A"]["limits"]["loaded"][1]
    assert new > old and web.get(f"/machine/{running}").json()["changes"][-1]["who"] == "Ali"
    data = limits_form(web.get(f"/machine/{running}").text)
    assert web.post(f"/machine/{running}/limits", data=data).status_code == 303
    assert len(db.rows(sa.select(db.limit_changes))) == 1       # saving the same numbers changes nothing


def test_an_answer_cannot_send_people_elsewhere(web, running):
    a = alarms(running)[0]
    r = web.post(f"/alarm/{a['id']}/answer", data={"answer": "real", "back": "https://evil.example/"})
    assert r.headers["location"] == f"/alarm/{a['id']}"


def test_setup_of_a_live_machine(web, running):
    url = f"/machine/{running}/setup"
    form = setup_form(web.get(url).text)
    assert "learn_pct" not in form and form["normal_from"]
    names = list(get(running)["config"]["sensors"])
    i = names.index("oil_temperature_C")
    r = web.post(url, data={**form, f"max_{i}": "150", f"zero_{i}": "1", "keep_limits": "1"})
    assert r.status_code == 303, r.text
    m = get(running)
    assert m["confirmed"] and m["config"]["sensors"]["oil_temperature_C"]["max"] == 150 and m["config"]["sensors"]["oil_temperature_C"]["zero_missing"]
    assert m["config"]["sensors"]["motor_current_A"]["limits"]
    r = web.post(url, data={**form, "normal_to": ""})
    assert r.status_code == 400 and "both dates" in r.text
    # other dates: the limits are learned again and saved
    b = pd.Timestamp(form["normal_from"]) + pd.Timedelta(days=5)
    form.pop("keep_limits")
    assert web.post(url, data={**form, "normal_to": f"{b:%Y-%m-%dT%H:%M}"}).status_code == 303
    assert get(running)["normal_to"] < m["normal_to"] and get(running)["config"]["sensors"]["motor_current_A"]["limits"]["loaded"]


# ---------------------------------------------------------------- many machines

def test_copying_a_setup(web, running):
    first = get(running)["config"]
    r = web.post("/machines/new", data={"names": "C2\nC3\n", "copy_from": str(running), "limits": "1", "learn_days": "7"})
    assert r.status_code == 303
    c2, c3 = (db.one(sa.select(db.machines).where(db.machines.c.name == n)) for n in ("C2", "C3"))
    assert c2["type"] == "Screw" and c3["config"]["sensors"]["motor_current_A"]["limits"] == first["sensors"]["motor_current_A"]["limits"]
    # copied limits work from the first day
    df = history(days=2, seed=5)
    df.loc[(df.ago_h > -1) & (df.motor_current_A > 5.5), "motor_current_A"] += 1.8
    put(c2["id"], df)
    live.check(c2["id"])
    assert get(c2["id"])["status"] == "learning" and any(a["causes"][0][0] == "motor_current_A" for a in alarms(c2["id"]))
    # and are replaced once it has learned its own
    put(c3["id"], history(days=8, seed=6))
    live.check(c3["id"])
    own = get(c3["id"])
    assert own["normal_from"] and not own["config"].get("copied_limits")
    assert own["config"]["sensors"]["motor_current_A"]["limits"] != first["sensors"]["motor_current_A"]["limits"]
    # a later change reaches the others, but not their limits
    keep = own["config"]["sensors"]["motor_current_A"]["limits"]
    cfg = get(running)["config"]
    cfg["sensors"]["motor_current_A"]["max"] = 77
    live.save_config(get(running), cfg)
    assert web.post(f"/machine/{running}/copy").status_code == 303
    now_ = get(c3["id"])["config"]["sensors"]["motor_current_A"]
    assert now_["max"] == 77 and now_["limits"] == keep


def test_names_are_used_once(web):
    machine(web, "A")
    assert "already used" in web.post("/machines/new", data={"names": "A"}).text


def test_report_becomes_a_live_machine(web, tmp_path, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "DATA", tmp_path / "data")
    url = web.post("/sample").headers["location"]
    res = json.loads((tmp_path / "data" / url.split("/")[2] / "result.json").read_text())
    web.post(url + "/answer", data={"key": res["messages"][0]["key"], "answer": "real", "note": "seen"})
    r = web.post(url + "/machine", data={"name": "From file", "type": "Screw"})
    assert r.status_code == 303, r.text
    m = db.one(sa.select(db.machines).where(db.machines.c.name == "From file"))
    got = alarms(m["id"])
    assert len(got) == len(res["messages"]) and got[0]["answer"] == "real" and got[0]["answered_by"] == "Ali" and all(a["page"] == "none" for a in got)
    # the file says 15:00 on the clock of the factory, which is 10:00 in UTC
    assert common.wall(got[0]["start"]) // 10**9 == res["messages"][0]["start"] // 10**9
    assert len(faults(m["id"])) == len(res["faults"])
    assert m["config"]["sensors"]["motor_current_A"]["limits"] and m["normal_to"]
    live.check(m["id"])         # nothing live yet, so nothing to do
    notify.tick()
    assert web.mails == []
    assert web.get(f"/machine/{m['id']}").json()["m"]["status"] == "waiting"


# ---------------------------------------------------------------- messages to people

def test_one_message_then_the_next_person(web, running, monkeypatch):
    person("Sara", "engineer")
    person("Omar", "viewer")
    ids = {u["name"]: u["id"] for u in db.rows(sa.select(db.users))}
    for step, n in enumerate(("Sara", "Omar"), 1):
        r = web.post("/settings/duty", data={"user": ids[n], "step": step, "days": list("0123456"), "from": "00:00", "to": "00:00"})
        assert r.status_code == 303
    with db.tx() as c:          # leave one alarm to follow
        keep = next(a["id"] for a in alarms(running) if a["causes"][0][0] == "motor_current_A")
        c.execute(db.alarms.update().where(db.alarms.c.id != keep).values(page="none"))
    notify.tick()
    notify.tick()
    assert [m[0] for m in web.mails] == ["sara@example.com"]        # one message, not one every round
    assert "motor_current_A stayed above" in web.mails[0][1] and f"/alarm/{keep}" in web.mails[0][2]
    base = db.now()
    monkeypatch.setattr(db, "now", lambda: base + 16 * 60_000)
    notify.tick()
    assert [m[0] for m in web.mails] == ["sara@example.com", "omar@example.com"]
    monkeypatch.setattr(db, "now", lambda: base + 40 * 60_000)
    notify.tick()
    assert "nobody" in [x["page"] for x in web.get("/alarms").json()["rows"]]
    notify.acknowledge(keep, "Omar")
    monkeypatch.setattr(db, "now", lambda: base + 60 * 60_000)
    notify.tick()
    assert len(web.mails) == 2 and web.get(f"/alarm/{keep}").json()["a"]["ack_by"] == "Omar"


def test_an_answer_stops_the_chain(web, running):
    notify.tick()
    n = len(web.mails)
    assert n >= 1 and all(m[0] == "ali@example.com" for m in web.mails)      # nobody is planned, so the manager gets it
    for a in alarms(running):
        web.post(f"/alarm/{a['id']}/ack")
    notify.tick()
    assert all(a["page"] != "waiting" for a in alarms(running)) and len(web.mails) == n


def test_a_failed_message_goes_to_the_next_person_at_once(web, running, monkeypatch):
    accounts = [person("Sara", "engineer"), person("Omar", "engineer")]
    assert accounts
    for step, u in enumerate(db.rows(sa.select(db.users).where(db.users.c.name != "Ali").order_by(db.users.c.name.desc())), 1):
        web.post("/settings/duty", data={"user": u["id"], "step": step, "days": list("0123456"), "from": "00:00", "to": "00:00"})
    got = []

    def send(to, *_):
        if to.startswith("sara"):
            raise OSError("mailbox is full")
        got.append(to)
    monkeypatch.setattr(notify, "send", send)
    notify.tick()
    notify.tick()
    assert got and set(got) == {"omar@example.com"}
    assert "mailbox is full" in web.get(f"/alarm/{db.rows(sa.select(db.messages))[0]['alarm_id']}").text


@pytest.mark.parametrize("at,who", [("2026-12-28 10:00", "Sara"), ("2026-12-28 23:00", "Omar"), ("2026-12-29 03:00", "Omar"), ("2026-12-30 23:00", "Ali")])
def test_who_is_on_duty(web, at, who):
    """Sara works Monday by day. Omar's Monday night turn ends on Tuesday morning."""
    person("Sara", "engineer")
    person("Omar", "engineer")
    ids = {u["name"]: u["id"] for u in db.rows(sa.select(db.users))}
    for n, a, b in (("Sara", "06:00", "22:00"), ("Omar", "22:00", "06:00")):
        web.post("/settings/duty", data={"user": ids[n], "step": 1, "days": ["0"], "from": a, "to": b})
    assert [p["name"] for p in notify.on_duty(datetime.fromisoformat(at))] == [who]


# ---------------------------------------------------------------- tickets

def test_ticket_from_an_alarm(web, running):
    a = alarms(running)[0]
    r = web.post("/tickets", data={"title": "Check the motor", "machine": running, "alarm_id": a["id"], "due": "2027-01-05"})
    url = r.headers["location"]
    assert web.get(url).status_code == 200 and "Check the motor" in web.get("/tickets").text
    base = {"title": "Check the motor", "owner": "1", "due": "2027-01-05"}
    assert "before you close" in web.post(url, data={**base, "status": "done"}).text
    assert web.post(url, data={**base, "status": "done", "result": "New bearing", "stop_hours": "4"}).status_code == 303
    assert "New bearing" in web.get("/tickets?show=done").text and "status done" in web.get(url).text
    assert web.post("/tickets", data={"title": "x", "machine": 99}).status_code == 400


# ---------------------------------------------------------------- ranking

def fake_answers(n, seed=0, noise=0.1):
    """On this site, long alarms on sensor A are real. How far they go over the limit says nothing."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        hours, s = float(rng.exponential(1)), str(rng.choice(["A", "B"]))
        real = (hours > 0.7 and s == "A") != (rng.random() < noise)
        out.append({"machine_id": 1, "causes": [[s, "loaded", "above"]], "answer": "real" if real else "false",
                    "facts": {"over": float(rng.exponential(0.5)), "hours": hours, "times": int(rng.integers(1, 5)), "causes": 1}})
    return out


def test_ranking_waits_for_enough_answers():
    _, about = ranking.train(fake_answers(150))
    assert not about["model"]
    _, about = ranking.train([dict(a, answer="real") for a in fake_answers(400)])
    assert not about["model"]


def test_ranking_learns_and_beats_the_rule():
    score, about = ranking.train(fake_answers(500))
    assert about["model"] and about["model_auc"] > about["rule_auc"] and about["model_auc"] > 0.8
    fresh = fake_answers(300, seed=9)
    assert ranking.auc([score(a) for a in fresh], np.array([a["answer"] == "real" for a in fresh]).astype(int)) > 0.8


def test_ranking_keeps_the_rule_when_answers_make_no_sense():
    beat = [ranking.train(fake_answers(400, seed=s, noise=0.5))[1] for s in range(10)]
    assert np.mean([b["model_auc"] for b in beat]) < 0.6


def test_alarm_list_hides_nothing(web, running):
    rows, _ = work.open_alarms()
    assert {a["id"] for a in rows} == {a["id"] for a in alarms(running)} and len(rows) > 0


# ---------------------------------------------------------------- savings

def test_savings_in_money(web, monkeypatch):
    """Known numbers: 40 kW loaded, 10 kW idle, 25% loaded is normal, one leak of 10 hours at 75%."""
    mid = machine(web)
    zone = common.tz()
    begin = int(pd.Timestamp("2026-11-02 00:00", tz=zone).timestamp() * 1000)      # a Monday
    cfg = {"sensors": {}, "state": {"mode": "signal", "loaded_above": 5}, "share": {"normal": 25.0, "limit": 40}}
    leak = range(8, 18)
    hours = []
    for i in range(48):
        share = 0.75 if i in leak else 0.25 if 6 <= i % 24 < 22 else 0.0
        off = 0 if 6 <= i % 24 < 22 else 1
        kwh = share * 40 + (1 - share) * 10 * (1 - off) + off * 0.5
        hours.append({"machine_id": mid, "hour": begin // H + i, "known_s": 3600, "loaded_s": share * 3600, "off_s": off * 3600, "kwh": kwh, "share": 100 * share})
    db.set_setting("site", {"tz": "Asia/Karachi", "currency": "PKR", "price_kwh": 50, "stop_cost": 1000, "work_days": "01234", "work_from": 360, "work_to": 1320})
    part = {"sensor": E.SHARE, "state": "any", "side": "above", "start": (begin + 8 * H) * 10**6, "end": (begin + 18 * H) * 10**6, "peak": 75, "limit": 40, "times": 1, "active_s": 36000, "unit": "%"}
    with db.tx() as c:
        db.upsert(c, db.hours, hours)
        c.execute(db.machines.update().values(config=cfg))
        c.execute(db.alarms.insert().values(machine_id=mid, start=begin + 8 * H, end=begin + 18 * H, parts=[part], causes=[[E.SHARE, "any", "above"]], reasons=[{"text": "x", "sensor": E.SHARE}], page="none"))
        c.execute(db.tickets.insert().values(machine_id=mid, title="Belt", status="done", stop_hours=3, closed=begin + DAY))
    r = work.month_report(2026, 11)
    [x] = r["rows"]
    assert x["leak_kwh"] == pytest.approx(10 * 0.5 * 30, rel=0.01)          # ten hours, half an hour extra each, 30 kW more
    assert x["leak_cost"] == pytest.approx(7500, rel=0.01)
    assert x["night_kwh"] == pytest.approx(16 * 0.5) and x["stop_value"] == 3000
    assert 7500 in [round(v) for v in web.get("/savings?month=2026-11").json()["rep"]["total"].values() if v]
    assert b"Belt" not in web.get("/savings.csv?month=2026-11").content
    with db.tx() as c:
        c.execute(db.alarms.update().values(answer="false"))
    assert work.month_report(2026, 11)["rows"][0]["leak_kwh"] == 0
    assert work.month_report(2026, 9)["rows"] == []


# ---------------------------------------------------------------- other systems

@pytest.fixture()
def receiver():
    got = []

    class Take(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append((self.headers["X-Sensor-Check-Signature"], body))
            self.send_response(200 if len(got) > 1 else 500)
            self.end_headers()

        def log_message(self, *_):
            pass
    s = HTTPServer(("127.0.0.1", 0), Take)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}/hook", got
    s.shutdown()


def test_events_are_signed_and_tried_again(web, receiver, monkeypatch):
    import hashlib
    import hmac
    url, got = receiver
    assert web.post("/connections/hook", data={"name": "CMMS", "url": url, "events": ["ticket.new"]}).status_code == 303
    mid = machine(web)
    web.post("/tickets", data={"title": "Fix it", "machine": mid})
    connect.tick()
    connect.tick()                  # too early for the second try
    assert len(got) == 1 and web.get("/connections").json()["failed"][0]["done"] is False
    base = db.now()
    monkeypatch.setattr(db, "now", lambda: base + 20_000)
    connect.tick()
    connect.tick()
    assert len(got) == 2
    sign, body = got[1]
    secret = db.rows(sa.select(db.hooks))[0]["secret"]
    assert sign == "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert json.loads(body)["data"]["title"] == "Fix it"


def test_reading_api_and_ticket_updates(web, running):
    read, tick = ({"Authorization": f"Bearer {connect.make_key(s, s)}"} for s in ("read", "tickets"))
    web.post("/tickets", data={"title": "Fix it", "machine": running})
    assert web.get("/api/v1/machines", headers=read).json()[0]["status"] == "running"
    assert web.get("/api/v1/alarms", headers=read).json()
    got = web.get("/api/v1/readings", headers=read, params={"machine": "Compressor 1", "sensor": "motor_current_A", "start": db.now() - H, "end": db.now()}).json()
    assert 300 < len(got["t_value"]) <= 361
    assert web.post("/api/v1/tickets/1", headers=read, json={"status": "done"}).status_code == 403
    assert web.post("/api/v1/tickets/1", headers=tick, json={"status": "gone"}).status_code == 400
    assert web.post("/api/v1/tickets/1", headers=tick, json={"status": "done", "result": "Hose replaced"}).json()["changed"] == ["closed", "result", "status"]
    assert "Hose replaced" in web.get("/tickets?show=done").text


def test_a_closed_key_stops_working(web):
    key = connect.make_key("x", "read")
    assert web.get("/api/v1/machines", headers={"Authorization": f"Bearer {key}"}).status_code == 200
    web.post("/connections/key/1/close")
    assert web.get("/api/v1/machines", headers={"Authorization": f"Bearer {key}"}).status_code == 401


def test_a_real_mail_goes_out(monkeypatch):
    """Against a small mail server, without the stand-in the other tests use."""
    import socketserver
    got = []

    class Mail(socketserver.StreamRequestHandler):
        def handle(self):
            say = lambda x: self.wfile.write(x + b"\r\n")  # noqa: E731
            say(b"220 test")
            while line := self.rfile.readline():
                word = line[:4].upper().strip()
                if word == b"DATA":
                    say(b"354 go")
                    text = b""
                    while (row := self.rfile.readline()) != b".\r\n":
                        text += row
                    got.append(text.decode())
                say(b"250 ok" if word != b"QUIT" else b"221 bye")
                if word == b"QUIT":
                    break
    s = socketserver.TCPServer(("127.0.0.1", 0), Mail)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    for k, v in {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(s.server_address[1]), "SMTP_SECURITY": "none", "SMTP_FROM": "app@example.com"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("SMTP_USER", raising=False)
    notify.send("sara@example.com", "Compressor 1:\nBcc: x@evil.example", "It is hot, 80 °C")
    s.shutdown()
    head = got[0].split("\r\n\r\n")[0]
    assert "To: sara@example.com" in head and not any(x.startswith("Bcc") for x in head.splitlines())


def test_nothing_is_learned_from_half_a_history(web, monkeypatch):
    """A week of old readings takes a while to arrive, one sensor after the other."""
    mid = machine(web)
    df = history()
    worker = live.Worker(every=0)
    put(mid, df[["time", "ago_h", "motor_current_A"]], settled=False)
    worker.once()
    assert get(mid)["checked"] is None and alarms(mid) == []
    live.check(mid)             # even a check that a person asks for does not learn yet
    put(mid, df, settled=False)
    live.ingest(mid, [{"sensor": "cooling_fan", "t": int(df.time.iloc[0]), "value": 0}])
    live.check(mid)
    assert get(mid)["normal_from"] is None
    later = db.now() + 2 * 60_000
    monkeypatch.setattr(db, "now", lambda: later)
    live.ingest(mid, [{"sensor": "cooling_fan", "t": later, "value": 1}])
    worker.once()
    m = get(mid)
    assert m["status"] == "running" and m["config"]["sensors"]["oil_temperature_C"]["limits"]


def test_a_wrong_clock_is_said(web, running):
    """A PLC that sends its local time as UTC."""
    with db.tx() as c:
        c.execute(db.machines.update().values(last_t=db.now() - 5 * H, last_live=db.now()))
    live.check(running)
    assert get(running)["status"] == "late" and web.get(f"/machine/{running}").json()["m"]["status"] == "late"
    assert not any(a["causes"][0][2] == "silent" for a in alarms(running))


def test_another_time_zone_moves_the_whole_chart(web, running):
    form = {"tz": "Europe/Berlin", "escalate_min": "15", "silent_min": "30", "work_from": "06:00", "work_to": "22:00", "work_days": ["0"]}
    assert web.post("/settings", data=form).status_code == 200 and common.site("tz") == "Europe/Berlin"
    for _ in range(2):          # before and after the charts are made again
        r = web.get(f"/api/machine/{running}/series", params={"sensor": "motor_current_A"}).json()
        assert abs(max(r["good"][0]) - common.wall(db.now()) / 1e6) < H
        live.check(running)
    trust = {h["sensor"]: h["trusted"] for h in get(running)["summary"]["health"]}
    assert 85 < trust["oil_temperature_C"] < 95 and trust["motor_current_A"] > 99
