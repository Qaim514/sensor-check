"""Each phase shows its own modules and keeps the later ones closed."""
import pytest

from app import accounts, main, phases
from app import sample as S
from tests.helpers import PASSWORD, client, setup_form
from tests.test_app import run_sample, send, stored


@pytest.fixture()
def at(tmp_path, monkeypatch):
    """The app in one phase, on the same data."""
    monkeypatch.setattr(main, "DATA", tmp_path / "data")
    kept = {}

    def go(phase):
        monkeypatch.setattr(phases, "now", phase)
        kept["web"] = kept.get("web") or client(tmp_path / "db")
        return kept["web"]
    return go


@pytest.mark.parametrize("phase", [1, 2, 3, 4])
def test_later_pages_are_closed(at, phase):
    web = at(phase)
    pages = {"/": 1, "/alarms": 2, "/settings": 2, "/machines/new": 2, "/tickets": 4, "/savings": 4, "/connections": 4}
    for path, first in pages.items():
        r = web.get(path)
        assert r.status_code == (200 if phase >= first else 404), path
        assert phase >= first or f"This is part of phase {first}" in r.text


def test_phase_1_needs_no_login_but_only_opens_here(at, monkeypatch):
    web = at(1)
    assert web.get("/").status_code == 200
    monkeypatch.setattr(accounts, "is_local", lambda r: False)
    assert web.get("/").status_code == 403 and web.post("/sample").status_code == 403


def test_going_back_to_phase_1_does_not_open_a_protected_app(at):
    web = at(2)
    at(1)
    assert web.get("/").status_code == 200          # still logged in
    web.cookies.clear()
    assert web.get("/").headers["location"] == "/login"
    assert web.post("/sample").status_code == 401
    assert web.post("/login", data={"email": "ali@example.com", "password": PASSWORD}).status_code == 303


def test_a_report_moves_through_the_phases(at):
    """Saving the setup in an early phase must not switch off the checks of a later one."""
    web = at(1)
    url = send(web, S.make().to_csv(index=False).encode()).headers["location"]
    assert web.post(url, data=setup_form(web.get(url).text)).status_code == 303
    run = url.rpartition("/")[0]
    assert web.get(run).status_code == 200 and stored(run, "config").get("expected", True)
    web = at(4)
    assert web.post("/first", data={"email": "ali@example.com", "name": "Ali", "password": PASSWORD}).status_code == 303
    assert web.get(url).json()["cfg"].get("expected", True)
    assert web.get(run).status_code == 200
