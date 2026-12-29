"""The interface and its data: who gets what, and nothing secret on the way."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main, web
from tests.helpers import client


@pytest.fixture()
def boss(tmp_path):
    return client(tmp_path)


@pytest.fixture()
def raw(boss, monkeypatch):
    """A plain browser, with a small interface."""
    w = main.app.build_middleware_stack()
    while not isinstance(w, web.Web):
        w = w.app
    w.files = {"index.html": b"<h1>Start</h1>", "alarm.html": b"<h1>Alarm</h1>", "404.html": b"<h1>Not here</h1>", "_next/static/a.js": b"1"}
    return TestClient(w, follow_redirects=False)


def test_pages_come_from_the_interface(raw):
    assert "Start" in raw.get("/").text and "Alarm" in raw.get("/alarm?id=3").text
    assert raw.get("/nothing").status_code == 404 and raw.post("/alarm").status_code == 404
    assert "immutable" in raw.get("/_next/static/a.js").headers["cache-control"]
    assert raw.get("/").headers["x-frame-options"] == "SAMEORIGIN"


@pytest.mark.parametrize("path", ["/../app/db.py", "/%2e%2e/app/db.py", "/..%2fREADME.md", "//etc/passwd"])
def test_only_files_of_the_interface_are_served(raw, path):
    assert raw.get(path).status_code == 404


def test_addresses_from_emails_still_work(raw):
    assert raw.get("/alarm/12").headers["location"] == "/alarm?id=12"
    assert raw.get("/machine/3/setup").headers["location"] == "/machine/setup?id=3"
    assert raw.get("/run/0123456789ab").headers["location"] == "/report?id=0123456789ab"


def test_data_needs_a_login(raw):
    r = raw.get("/api/app/alarms")
    assert r.json() == {"go": "/login"}
    assert raw.post("/api/app/tickets").status_code == 401


def test_no_password_or_key_leaves_the_server(boss):
    boss.post("/connections/key", data={"name": "SAP", "scope": "read"})
    for path in ("/people", "/connections", "/shell", "/me", "/settings"):
        said = boss.get(path).text
        assert "argon2" not in said and '"password"' not in said and '"hash"' not in said, path


def test_state_band_for_a_long_period():
    """A week has too many state changes to draw them all, so each slice shows the state it had most of the time."""
    from app import common
    t = np.arange(20_000, dtype="int64") * 10_000_000_000
    state = np.r_[np.zeros(10_000, "int8"), np.tile(np.r_[np.ones(9, "int8"), np.zeros(1, "int8")], 1000)]
    got = common.main_states(t, state, ["off", "loaded"])
    assert [x[2] for x in got] == ["off", "loaded"]
    assert got[0][0] == 0 and got[0][1] == got[1][0] and got[-1][1] == t[-1] // 1_000_000
    assert abs(got[1][0] - 100_000_000) < 600_000
    assert common.main_states(t[:1], state[:1], ["off", "loaded"]) == [[0, 0, "off"]]
