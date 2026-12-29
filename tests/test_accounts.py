"""Who may do what."""
import re

import pytest
import sqlalchemy as sa
from app import accounts, db, main, phases
from tests.helpers import PASSWORD, Browser, client, person, stranger


@pytest.fixture()
def boss(tmp_path):
    return client(tmp_path)


def all_routes():
    for r in main.app.routes:
        for x in (getattr(getattr(r, "original_router", None), "routes", None) or [r]):
            for m in getattr(x, "methods", None) or []:
                path = re.sub(r"\{[^}]*\}", "1", x.path)
                if m in ("GET", "POST") and phases.on(phases.of(path)):
                    yield m, path


def open_now(*paths):
    return [p for p in paths if phases.on(phases.of(p))]


def test_the_list_of_pages_is_complete():
    assert len(set(all_routes())) > {2: 35, 3: 36, 4: 45}[phases.now]


def test_strangers_see_nothing(boss):
    s = stranger()
    for m, path in all_routes():
        if accounts.OPEN.fullmatch(path) and not path.startswith("/api/"):
            continue
        r = s.request(m, path)
        assert r.status_code == 401 or (r.status_code == 303 and r.headers["location"] == "/login"), (m, path, r.status_code)


def test_viewers_cannot_change_anything(boss):
    v = person("Vera", "viewer")
    for m, path in all_routes():
        if m == "POST" and not path.startswith("/api/") and not accounts.OPEN.fullmatch(path) and not accounts.ANYONE_MAY_POST.fullmatch(path):
            assert v.post(path).status_code == 403, path
    for path in open_now("/people", "/settings", "/connections", "/history", "/machines/new"):
        assert v.get(path).status_code == 403
    assert v.get("/").status_code == 200 and v.get("/alarms").status_code == 200


def test_engineers_cannot_manage(boss):
    e = person("Emil", "engineer")
    for path in open_now("/people", "/settings", "/connections"):
        assert e.get(path).status_code == 403
    for path in open_now("/people", "/people/1", "/settings", "/settings/duty", "/settings/test-mail", "/connections/key", "/connections/hook", "/machine/1/remove"):
        assert e.post(path, data={"role": "manager", "email": "x@y.z", "name": "x", "password": PASSWORD}).status_code == 403, path
    assert e.get("/history").status_code == 200


def test_only_one_first_account(boss):
    s = stranger()
    assert s.get("/first").headers["location"] == "/login"
    assert s.post("/first", data={"email": "x@y.z", "name": "x", "password": PASSWORD}).status_code == 404


def test_first_account_from_another_computer_needs_the_code(tmp_path):
    db.start(None, tmp_path)
    s = Browser(main.app, follow_redirects=False, client=("192.168.1.50", 5000))
    data = {"email": "x@y.zz", "name": "x", "password": PASSWORD}
    assert s.get("/first").json()["code"] is True
    assert s.post("/first", data=data).status_code == 400 and accounts.no_users()
    assert s.post("/first", data={**data, "code": accounts.SETUP_CODE}).status_code == 303


def test_wrong_passwords_close_the_account_for_a_while(boss, monkeypatch):
    s = stranger()
    for _ in range(8):
        assert s.post("/login", data={"email": "ali@example.com", "password": "nope"}).status_code == 400
    good = {"email": "ali@example.com", "password": PASSWORD}
    assert s.post("/login", data=good).status_code == 400
    base = db.now()
    monkeypatch.setattr(db, "now", lambda: base + 16 * 60_000)
    assert s.post("/login", data=good).status_code == 303


def test_passwords_and_sessions_are_not_readable(boss):
    u = db.one(sa.select(db.users))
    assert u["password"].startswith("$argon2id$")
    token = boss.cookies.get(accounts.COOKIE)
    assert db.one(sa.select(db.sessions))["token"] != token
    r = stranger().post("/login", data={"email": "ali@example.com", "password": PASSWORD})
    assert "HttpOnly" in r.headers["set-cookie"] and "SameSite=lax" in r.headers["set-cookie"]


def test_log_out_and_closed_accounts(boss):
    v = person("Vera", "viewer")
    uid = db.one(sa.select(db.users.c.id).where(db.users.c.name == "Vera"))["id"]
    boss.post(f"/people/{uid}", data={"role": "viewer"})
    assert v.get("/").status_code == 303
    boss.post("/logout")
    assert boss.get("/").status_code == 303


def test_one_manager_must_stay(boss):
    r = boss.post("/people/1", data={"role": "viewer", "active": "yes"})
    assert r.status_code == 400 and "One active manager" in r.text
    assert db.one(sa.select(db.users.c.role))["role"] == "manager"


def test_changes_are_recorded(boss):
    boss.post("/people", data={"email": "s@example.com", "name": "Sara", "password": PASSWORD, "role": "engineer"})
    said = boss.get("/history").text
    assert "Added an account" in said and "Sara" in said and PASSWORD not in said
