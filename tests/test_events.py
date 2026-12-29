"""The list of everything that happened: filters, pages and long lists."""
import random
import time

import pytest

from app import common, db, phases
from tests.helpers import client, person

H = 3_600_000


@pytest.fixture()
def web(tmp_path):
    c = client(tmp_path)
    c.now = db.now()
    with db.tx() as x:
        for n in ("Compressor 1", "Pump 100%", "Old one"):
            x.execute(db.machines.insert().values(name=n, type="", active=n != "Old one", created=c.now, version=0, status="running"))
        for i in range(1, 8):
            why = "motor_current_A stayed above 7.4 A" if i % 2 else "oil_temperature_C was below 50 °C"
            name = "motor_current_A" if i % 2 else "oil_temperature_C"
            x.execute(db.alarms.insert().values(machine_id=1 + (i > 5), start=c.now - i * H, end=c.now - i * H + 60_000, reasons=[{"sensor": name, "text": why}],
                                                causes=[[name, "loaded", "above"]], parts=[], facts={}, answer={1: "real", 2: "false"}.get(i), note="Belt was loose" if i == 1 else None,
                                                answered_by="Ali" if i < 3 else None, created=c.now, page="none"))
        for i in range(1, 6):
            x.execute(db.faults.insert().values(machine_id=1 + (i > 3), sensor="oil_temperature_C", type="stuck" if i % 2 else "missing", start=c.now - i * H, end=c.now, rows=5, text="stuck at 59.2 °C"))
        x.execute(db.faults.insert().values(machine_id=3, sensor="oil_temperature_C", type="stuck", start=c.now, end=c.now, rows=5, text="on a removed machine"))
        x.execute(db.warnings.insert().values(machine_id=1, sensor="vibration", state="loaded", side="above", start=c.now - 3 * H, end=c.now, text="vibration creeps up"))
    return c


def ask(c, **f):
    r = c.get("/events", params=f)
    assert r.status_code == 200, r.text
    return r.json()


def test_every_filter(web):
    early = int(phases.on(3))
    assert ask(web)["count"] == {"alarm": 7, "fault": 5} | ({"early": 1} if early else {})
    assert len(ask(web)["rows"]) == 12 + early
    assert [x["kind"] for x in ask(web, kind="alarm")["rows"]] == ["alarm"] * 7
    assert ask(web, kind="alarm")["count"]["fault"] == 5            # the other tabs keep their numbers
    assert {x["machine"] for x in ask(web, machine=2)["rows"]} == {"Pump 100%"}
    assert ask(web, state="open")["count"]["alarm"] == 5 and ask(web, state="answered")["count"]["alarm"] == 2
    assert ask(web, state="real")["rows"][0]["note"] == "Belt was loose" and not ask(web, state="open")["count"]["fault"]
    assert ask(web, type="missing")["count"]["fault"] == 2 and not ask(web, type="missing")["count"]["alarm"]
    assert {x["sensor"] for x in ask(web, sensor="oil_temperature_C")["rows"]} == {"oil_temperature_C"}
    assert ask(web, sensor="oil_temperature_C")["count"]["alarm"] == 3


def test_words_are_found_where_people_see_them(web):
    assert ask(web, q="motor current")["count"]["alarm"] == 4       # the stored name is motor_current_A
    assert ask(web, q="BELT")["count"]["alarm"] == 1
    assert ask(web, q="50 °C")["count"]["alarm"] == 3               # JSON may store this sign in another way
    assert ask(web, q="100%")["count"]["alarm"] == 2                # a percent sign is a letter here, not a wildcard
    assert ask(web, q="%%%")["rows"] == [] and ask(web, q="'; DROP TABLE alarms; --")["rows"] == []


def test_dates_are_on_the_clock_of_the_site(web):
    zone = common.tz()
    local = lambda ms: str(common.np.datetime64(common.wall(ms, zone), "ns").astype("datetime64[m]"))  # noqa: E731
    rows = ask(web, kind="alarm", **{"from": local(web.now - 4 * H - 120_000), "to": local(web.now - 2 * H + 120_000)})["rows"]
    assert [round((web.now - x["start"]) / H) for x in rows] == [2, 3, 4]
    assert web.get("/events", params={"from": "yesterday"}).status_code == 400


def test_pages_join_without_a_gap_or_a_repeat(web):
    whole = [(x["kind"], x["id"]) for x in ask(web)["rows"]]
    for size in (1, 2, 5):
        got, after = [], ""
        while after is not None:
            p = ask(web, limit=size, after=after)
            got += [(x["kind"], x["id"]) for x in p["rows"]]
            after = p["after"]
        assert got == whole


def test_a_long_list_stays_quick(web):
    r = random.Random(1)
    with db.tx() as c:
        c.execute(db.faults.insert(), [{"machine_id": 1 + i % 2, "sensor": f"s{i % 40}", "type": "stuck", "start": web.now - r.randrange(9000 * H), "end": web.now, "rows": 1,
                                        "text": f"stuck at {i}"} for i in range(60_000)])
    t = time.time()
    p = ask(web)
    assert p["count"]["fault"] == 60_005 and len(p["rows"]) == 200
    q = ask(web, after=p["after"])
    assert q["rows"][0]["start"] <= p["rows"][-1]["start"]
    assert ask(web, q="stuck 59999")["count"]["fault"] == 1
    assert time.time() - t < 6


def test_history_is_searched_on_the_server(web):
    with db.tx() as c:
        for i in range(450):
            db.log("Sara" if i % 3 else "Ali", "Changed limits", f"Machine {i}", "3 limits", c=c)
    p = web.get("/history", params={"q": "machine 7", "who": "Sara"}).json()
    assert p["count"] == len(p["items"]) and {x["who"] for x in p["items"]} == {"Sara"} and all("7" in x["object"] for x in p["items"])
    assert set(p["names"]) >= {"Ali", "Sara"}
    assert web.get("/history").json()["count"] >= 450
    first = web.get("/history", params={"q": "limits"}).json()
    assert first["count"] == 450 and len(first["items"]) == 200
    assert web.get("/history", params={"q": "limits", "before": first["items"][-1]["id"]}).json()["items"][0]["id"] < first["items"][-1]["id"]


def test_a_viewer_may_read_the_list(web):
    v = person("Viewer", "viewer")
    assert ask(v)["count"]["alarm"] == 7 and not ask(v)["can_edit"]
