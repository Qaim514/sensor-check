import io
import json
import re

import pytest

from app import main, phases
from app import sample as S
from tests.helpers import client, limits_form, setup_form


@pytest.fixture()
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path / "data")
    return client(tmp_path / "db")


def send(web, body, name="plant.csv"):
    return web.post("/upload", files={"file": (name, io.BytesIO(body), "text/csv")})


def run_sample(web):
    r = web.post("/sample")
    assert r.status_code == 303
    return r.headers["location"]


def stored(url, name):
    return json.loads((main.DATA / url.split("/")[2] / f"{name}.json").read_text("utf-8"))


def test_sample_report(web):
    url = run_sample(web)
    p = web.get(url).json()
    assert (len(p["r"]["faults"]), len(p["r"]["messages"]), p["meta"]["sample"]) == (8, 3, True)


def test_upload_setup_and_check(web):
    r = send(web, S.make().to_csv(index=False).encode())
    url = r.headers["location"]
    page = web.get(url)
    assert page.status_code == 200
    r = web.post(url, data=setup_form(page.text))
    assert r.status_code == 303, r.text
    p = web.get(r.headers["location"]).json()
    assert p["page"] == "report" and p["r"]["faults"] and not p["meta"]["sample"]


@pytest.mark.parametrize("body,part", [(b"", "empty"), (b"PK\x03\x04", "Excel"), (b"a,b\n1,2\n", "20 rows"), (b"\x00\xff\x00" * 500, "")])
def test_bad_uploads_explain_and_leave_nothing_behind(web, body, part):
    r = send(web, body)
    assert r.status_code == 400 and part in r.json()["problem"]
    assert not main.DATA.exists() or not list(main.DATA.iterdir())


@pytest.mark.parametrize("field,value,part", [
    ("learn_pct", "0", "between 5 and 100"), ("max_0", "abc", "must be a number"), ("off_below", "9", "lower number"),
    ("hold_s", "-5", "zero or more"), ("min_0", "99", "below the highest"),
])
def test_bad_setup_values_explain(web, field, value, part):
    url = run_sample(web) + "/setup"
    r = web.post(url, data={**setup_form(web.get(url).text), field: value})
    assert r.status_code == 400 and part in r.text


def test_false_alarm_leads_to_an_approved_limit(web):
    url = run_sample(web)
    before = stored(url, "result")["messages"]
    warm = next(m for m in before if m["alarms"][0]["sensor"] == "oil_temperature_C")
    web.post(url + "/answer", data={"key": warm["key"], "answer": "false", "note": "cold morning"})
    p = web.get(url).json()
    assert not p["hints"][warm["key"]][0]["blocked"] and p["answers"][warm["key"]]["note"] == "cold morning"
    r = web.post(url + "/approve", data={"sensor": "oil_temperature_C", "state": "idle", "side": "below", "who": "Ali"})
    assert r.status_code == 303
    after = stored(url, "result")["messages"]
    assert len(after) == len(before) - 1 and not any(m["alarms"][0]["sensor"] == "oil_temperature_C" for m in after)
    assert web.get(url).json()["changes"][-1]["who"] == ("Ali" if phases.on(2) else "This computer")


def test_nothing_to_approve_without_an_answer(web):
    url = run_sample(web)
    r = web.post(url + "/approve", data={"sensor": "oil_temperature_C", "state": "idle", "side": "below"})
    assert r.status_code == 404


def test_limits_edited_by_hand(web):
    url = run_sample(web)
    data = limits_form(web.get(url).text)
    r = web.post(url + "/limits", data=data)
    assert r.status_code == 303 and stored(url, "config") and not (main.DATA / url.split("/")[2] / "changes.json").exists()
    key = next(k for k in data if k.startswith("hi_0") and data[k].startswith("7."))
    web.post(url + "/limits", data={**data, key: "12"})
    assert not any(a["sensor"] == "motor_current_A" for m in stored(url, "result")["messages"] for a in m["alarms"])
    assert web.get(url).json()["changes"][-1]["why"] == "edited by hand"
    r = web.post(url + "/limits", data={**data, key: "1"})
    assert r.status_code == 400 and "below the high limit" in r.text


def test_chart_data(web):
    url = run_sample(web)
    res = stored(url, "result")
    r = web.get(f"/api{url}/series", params={"sensor": "motor_current_A"}).json()
    assert 1000 < len(r["good"][0]) < 8000 and r["outside"] == 14 and r["range"][1] < 20
    m = next(m for m in res["messages"] if m["alarms"][0]["sensor"] == "motor_current_A")
    z = web.get(f"/api{url}/series", params={"sensor": "motor_current_A", "start": m["start"] // 10**6, "end": m["end"] // 10**6}).json()
    assert z["hi"] and z["states"]
    assert web.get(f"/api{url}/series", params={"sensor": "nope"}).status_code == 404


def test_hostile_names_are_only_text(web):
    df = S.make().rename(columns={"oil_temperature_C": "<script>alert(1)</script>", "cooling_fan": "=cmd()", "air_pressure_bar": 'a"b</script>'})
    url = send(web, df.to_csv(index=False).encode(), "<img src=x onerror=alert(1)>.csv").headers["location"]
    # the browser gets JSON and never HTML. The interface shows every name as text
    assert web.get(url).headers["content-type"] == "application/json" and web.get(url).headers["x-content-type-options"] == "nosniff"
    main.check(url.split("/")[2], stored(url, "config"))
    assert web.get(url[:-6]).headers["content-type"] == "application/json"
    text = web.get(url[:-6] + "/sensor-problems.csv").content.decode("utf-8-sig")
    assert "\n=cmd" not in text and ",=cmd" not in text


def test_other_websites_cannot_post(web):
    assert web.post("/sample", headers={"origin": "https://evil.example"}).status_code == 403
    assert web.get("/", headers={"host": "evil.example"}).status_code == 400


def test_unknown_reports_and_paths(web):
    for u in ("/run/000000000000", "/run/..%2f..%2fetc", "/run/zz/setup"):
        assert web.get(u).status_code == 404


def test_delete(web):
    url = run_sample(web)
    assert web.post(url + "/delete").status_code == 303
    assert web.get(url).status_code == 404 and not list(main.DATA.iterdir())


def test_downloads(web):
    url = run_sample(web)
    a = web.get(url + "/machine-alarms.csv").content.decode("utf-8-sig").splitlines()
    b = web.get(url + "/sensor-problems.csv").content.decode("utf-8-sig").splitlines()
    assert len(a) >= 4 and len(b) == 9
