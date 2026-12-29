"""A fresh database and people who are logged in."""
import json
import os

from fastapi.testclient import TestClient
from httpx import Headers

from app import accounts, db, live, main, phases, ranking, web

PASSWORD = "correct horse battery"


class Browser(TestClient):
    """Asks for page data like the interface does: `/alarms` becomes `/api/app/alarms`.

    The interface learns where to go next from {"go": "/somewhere"}. Here that reads as the redirect it stands for.
    """

    def request(self, method, url, **kw):
        if not str(url).startswith(("/api/", "/health")):
            url = web.PREFIX + str(url)
        r = super().request(method, url, **kw)
        if r.headers.get("content-type", "").startswith("application/json") and r.status_code == 200:
            to = r.json().get("go") if isinstance(r.json(), dict) else None
            if to:
                r.status_code, r.headers = 303, Headers([*r.headers.multi_items(), ("location", to)])
        return r


def stranger():
    return Browser(main.app, follow_redirects=False)


def client(folder):
    """An empty app and its first manager, called Ali. Set SENSOR_CHECK_TEST_DB to run on PostgreSQL."""
    url = os.environ.get("SENSOR_CHECK_TEST_DB")
    if url:
        worker = os.environ.get("PYTEST_XDIST_WORKER", "one")
        import psycopg
        with psycopg.connect(url, autocommit=True) as c:
            c.execute(f"DROP DATABASE IF EXISTS test_{worker} WITH (FORCE)")
            c.execute(f"CREATE DATABASE test_{worker}")
        url = url.rsplit("/", 1)[0] + f"/test_{worker}"
    db.start(url, folder)
    live.FOLDER = folder / "live"
    live._baseline.clear()
    ranking._kept.update(n=-1)
    c = stranger()
    if not phases.on(2):
        return c            # phase 1 has no accounts
    assert c.post("/first", data={"email": "ali@example.com", "name": "Ali", "password": PASSWORD}).status_code == 303
    return c


def person(name, role):
    """Another logged-in person."""
    accounts.add_user(f"{name.lower()}@example.com", name, PASSWORD, role)
    c = stranger()
    assert c.post("/login", data={"email": f"{name.lower()}@example.com", "password": PASSWORD}).status_code == 303
    return c


def setup_form(page):
    """What the interface sends when a person saves the setup without a change."""
    p = json.loads(page)
    cfg, names, live_ = p["cfg"], p["names"], p["live"]
    text = lambda x: "" if x is None else f"{x:g}" if isinstance(x, float) else str(x)  # noqa: E731
    st = cfg["state"]
    f = {"more": "1", "state_mode": st["mode"], "state_signal": st["column"] or names[0], "state_column": st["column"] or names[0], "off_below": text(st["off_below"]),
         "loaded_above": text(st["loaded_above"]), "off_value": st["off_value"] or "", "normal_from": p["normal"][0], "normal_to": p["normal"][1],
         **{k: text(cfg[k]) for k in ("hold_s", "settle_s", "group_min")}}
    f.update({"type": live_["type"], "learn_days": text(live_["learn_days"])} if live_ else
             {"time_col": cfg["time_col"], "day_first": {True: "day", False: "month"}.get(cfg.get("day_first"), "auto"), "learn_pct": text(cfg["learn_pct"])})
    for i, n in enumerate(names):
        s = cfg["sensors"][n]
        f.update({f"kind_{i}": s["kind"], f"unit_{i}": s["unit"], f"min_{i}": text(s["min"]), f"max_{i}": text(s["max"]), f"with_{i}": s["compare_with"] or ""})
        if s.get("zero_missing"):
            f[f"zero_{i}"] = "1"
    if p["checked"]:
        f["keep_limits"] = "1"
    if cfg.get("expected", True):
        f["expected"] = "1"
    for i, b in enumerate(cfg.get("balances") or []):
        f.update({f"main_{i}": b["main"], f"subs_{i}": b["subs"], f"allow_{i}": text(b["allow_pct"])})
    kw = cfg.get("power") or {}
    f.update(kw_loaded=text(kw.get("loaded")), kw_idle=text(kw.get("idle")))
    return f


def limits_form(page):
    """What the interface sends when a person saves the limits without a change."""
    p = json.loads(page)
    text = lambda x: "" if x is None else f"{x:g}"  # noqa: E731
    f = {"share": text(p["cfg"]["share"]["limit"])}
    for i, n in enumerate(p["r"]["sensors"]):
        for j, s in enumerate(p["states"]):
            if n in p["limited"]:
                f[f"lo_{i}_{j}"], f[f"hi_{i}_{j}"] = map(text, p["cfg"]["sensors"][n]["limits"].get(s, [None, None]))
    return f
