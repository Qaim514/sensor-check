"""The web app: checking files, and the parts that every page shares.

Files stay in the data folder on this computer. Live machines, accounts and tickets are in the database.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
import sqlalchemy as sa
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import accounts, admin, common, connect, db, live, machines, notify, phases, sample, web, work
from . import engine as E
from .common import HERE, load, number, render, save, stamp, state_list, table, who

DATA = Path(os.environ.get("SENSOR_CHECK_DATA", HERE.parent / "data"))
MAX_MB = int(os.environ.get("SENSOR_CHECK_MAX_MB", "500"))
HOSTS = [h.strip() for h in os.environ.get("SENSOR_CHECK_HOSTS", "localhost,127.0.0.1,testserver").split(",")]


@asynccontextmanager
async def life(_):
    db.start(folder=DATA)
    live.FOLDER = DATA / "live"
    if phases.on(2) and accounts.no_users():
        print(f"There are no accounts yet. Open the app to make the first one. Setup code, if it asks for one: {accounts.SETUP_CODE}", flush=True)
    worker = None
    if phases.on(2) and os.environ.get("SENSOR_CHECK_WORKER", "1") != "0":
        worker = live.Worker(int(os.environ.get("SENSOR_CHECK_EVERY", "30")))
        worker.start()
    yield
    if worker:
        worker.stop.set()
        await run_in_threadpool(worker.join, 30)


app = FastAPI(title="Sensor Check", docs_url=None, redoc_url=None, openapi_url=None, lifespan=life)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)
for part in (accounts, admin, connect, machines, work):
    app.include_router(part.router)
_locks: dict[str, threading.Lock] = {}


# ---------------------------------------------------------------- files on disk

def folder(run_id) -> Path:
    if not re.fullmatch(r"[a-f0-9]{12}", run_id or "") or not (DATA / run_id / "meta.json").exists():
        raise HTTPException(404)
    return DATA / run_id


def new_run(name, is_sample=False):
    run_id = uuid.uuid4().hex[:12]
    d = DATA / run_id
    d.mkdir(parents=True)
    save(d, "meta", {"id": run_id, "name": name, "created": time.time(), "sample": is_sample})
    return run_id, d


def check(run_id, cfg):
    """Run every check again and store the result."""
    d = folder(run_id)
    with _locks.setdefault(run_id, threading.Lock()):
        result, data, share = E.analyse(E.read_table(d / "source.csv"), cfg, slow=phases.on(3))
        common.store_check(d, result, data, share)
        save(d, "config", cfg)
        save(d, "result", result)


def same_problem(a, m):
    """Answers are matched by time and cause, because a new limit can move the start of a message."""
    causes = {(x["sensor"], x["state"], x["side"]) for x in m["alarms"]}
    return a["start"] <= m["end"] and a["end"] >= m["start"] and bool(causes & {tuple(c) for c in a["causes"]})


def answers_for(d: Path, messages):
    return {m["key"]: a for a in load(d, "answers", []) for m in messages if same_problem(a, m)}


# ---------------------------------------------------------------- safety and errors

@app.middleware("http")
async def guard(request: Request, call_next):
    """Another website open in the same browser must not be able to change anything here, and strangers see nothing."""
    if request.method == "POST":
        origin = request.headers.get("origin")
        if origin and origin != "null" and urlparse(origin).netloc not in (request.headers.get("host"), urlparse(os.environ.get("SENSOR_CHECK_URL", "")).netloc):
            return Response("This request came from another website.", 403)
    r = await run_in_threadpool(accounts.check_request, request) or await call_next(request)
    if request.scope.get("pages") and r.status_code in (302, 303, 307):
        # fetch() cannot see where a redirect goes, so say it in words
        go = JSONResponse({"go": r.headers["location"]}, headers={"Cache-Control": "no-store"})
        go.raw_headers += [h for h in r.raw_headers if h[0] == b"set-cookie"]
        r = go
    r.headers.update(web.SAFE)
    return r


app.add_middleware(web.Web)


@app.exception_handler(HTTPException)
@app.exception_handler(404)
def missing(request: Request, e):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": e.detail}, e.status_code)
    title, text = {403: ("Your account may not open this", "Ask a manager if you need it."),
                   404: ("This is not here", "It may have been deleted. Everything else is on the start page.")}.get(
        e.status_code, ("This did not work", str(e.detail)))
    return render(request, "error", e.status_code, title=title, text=text)


@app.exception_handler(Exception)
def broken(request: Request, exc: Exception):
    return render(request, "error", 500, title="The check stopped with an error",
                  text=f"Your data is unchanged. The error was: {type(exc).__name__}: {exc}")


@app.get("/health")
def health():
    db.rows(sa.text("SELECT 1"))
    return {"ok": True, "timescale": db.timescale}


# ---------------------------------------------------------------- start page

@app.get("/shell")
def shell(request: Request):
    """What every page of the interface shows around its own content."""
    ms = machines.overview() if phases.on(2) else []
    return render(request, "shell", tz=common.site("tz"), currency=common.site("currency"), now=db.now(), fault_names=E.FAULTS, phases=phases.NAMES,
                  machines=[dict({k: m[k] for k in ("id", "name", "type", "status", "alarms", "newest", "reading")}, state=(m["summary"] or {}).get("state")) for m in ms], mail=notify.ready())


def home(request, problem=None, status=200):
    runs = []
    if DATA.exists():
        for p in DATA.iterdir():
            meta = load(p, "meta") if p.is_dir() else None
            if meta:
                res = load(p, "result")
                meta["done"] = res is not None
                if res:
                    meta.update(rows=res["rows"], simple=res["simple_count"], faults=len(res["faults"]), messages=len(res["messages"]), start=res["start"], end=res["end"])
                runs.append(meta)
    runs.sort(key=lambda m: -m["created"])
    return render(request, "home", status, runs=runs, problem=problem, max_mb=MAX_MB, machines=machines.overview() if phases.on(2) else [],
                  day=machines.last_day() if phases.on(2) else None, queue=work.open_alarms()[0][:8] if phases.on(2) else [])


@app.get("/")
def start(request: Request):
    return home(request)


@app.post("/upload")
def upload(request: Request, file: UploadFile = File(...)):
    name = Path(file.filename or "").name
    if not name:
        return home(request, "Choose a CSV file first.", 400)
    run_id, d = new_run(name[:120])
    try:
        size = 0
        with open(d / "source.csv", "wb") as f:
            while chunk := file.file.read(1 << 20):
                size += len(chunk)
                if size > MAX_MB * 1_048_576:
                    raise E.DataProblem(f"This file is larger than {MAX_MB} MB. Export a shorter period or fewer sensors.")
                f.write(chunk)
        save(d, "config", E.guess_config(E.read_table(d / "source.csv")))
    except E.DataProblem as e:
        shutil.rmtree(d, ignore_errors=True)
        return home(request, str(e), 400)
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise
    return RedirectResponse(f"/run/{run_id}/setup", 303)


@app.post("/sample")
def try_sample():
    run_id, d = new_run("Sample: one week of an air compressor", True)
    sample.make().to_csv(d / "source.csv", index=False)
    check(run_id, sample.sample_config(E.guess_config(E.read_table(d / "source.csv"))))
    return RedirectResponse(f"/run/{run_id}", 303)


@app.post("/run/{run_id}/delete")
def delete(run_id: str):
    shutil.rmtree(folder(run_id))
    return RedirectResponse("/", 303)


# ---------------------------------------------------------------- setup page

def setup_page(request, run_id, cfg, problem=None, status=200):
    d = folder(run_id)
    cols = [cfg["time_col"], *cfg["sensors"]]
    return render(request, "setup", status, meta=load(d, "meta"), cfg=cfg, cols=cols, names=list(cfg["sensors"]),
                  peek=peek(d, cfg), problem=problem, checked=(d / "result.json").exists(), live=None, base=f"/run/{run_id}",
                  normal=(cfg.get("normal_from") or "", cfg.get("normal_to") or ""))


def peek(d, cfg):
    """A few example values, so people recognise their own columns."""
    try:
        head = E.read_table(_head(d))
        return {c: ", ".join(str(x) for x in head[c].dropna().head(3)) if c in head else "" for c in [cfg["time_col"], *cfg["sensors"]]}
    except E.DataProblem:
        return {}


def _head(d):
    p = d / "head.csv"
    if not p.exists():
        with open(d / "source.csv", "rb") as f:
            p.write_bytes(b"".join(f.readline() for _ in range(200)))
    return p


@app.get("/run/{run_id}/setup")
def setup(request: Request, run_id: str):
    return setup_page(request, run_id, load(folder(run_id), "config"))


@app.post("/run/{run_id}/setup")
async def save_setup(request: Request, run_id: str):
    d = folder(run_id)
    old = load(d, "config")
    form = await request.form()
    cfg = json.loads(json.dumps(old))
    try:
        read_setup(form, cfg, old)
        await run_in_threadpool(check, run_id, cfg)
    except E.DataProblem as e:
        return setup_page(request, run_id, cfg, str(e), 400)
    return RedirectResponse(f"/run/{run_id}", 303)


def normal_dates(form):
    """The first and last moment of the normal period, as the person typed them."""
    out = []
    for key, label in (("normal_from", "Normal from"), ("normal_to", "Normal to")):
        x = (form.get(key) or "").strip()
        try:
            out.append(pd.Timestamp(x).strftime("%Y-%m-%dT%H:%M") if x else None)
        except ValueError:
            raise E.DataProblem(f"{label} must be a date and time.") from None
    if None not in out and out[0] >= out[1]:
        raise E.DataProblem("The normal period must begin before it ends.")
    return out


def read_balances(form, cfg, names):
    """Each line of the form: one main meter and the meters under it."""
    kinds, out = cfg["sensors"], []
    for i in range(30):
        main, subs = form.get(f"main_{i}"), [x for x in form.getlist(f"subs_{i}") if x in names]
        if main not in names:
            continue
        subs = [x for x in dict.fromkeys(subs) if x != main]
        if not subs:
            raise E.DataProblem(f"Choose the meters under {main}.")
        if any(kinds[x]["kind"] != kinds[main]["kind"] or kinds[x]["kind"] not in ("value", "total") for x in subs) or \
                len({kinds[x]["unit"].lower() for x in [main, *subs]}) > 1:
            raise E.DataProblem(f"{main} and the meters under it must have the same type and unit.")
        allow = number(form.get(f"allow_{i}"), "Allowed difference")
        if allow is not None and not 0 < allow <= 100:
            raise E.DataProblem("The allowed difference must be between 0 and 100 percent.")
        out.append({"main": main, "subs": subs, "allow_pct": allow or 5})
    return out


def read_setup(form, cfg, old):
    names = list(old["sensors"])
    tcol = form.get("time_col") or old["time_col"]
    cfg["day_first"] = {"day": True, "month": False}.get(form.get("day_first"))
    mode = form.get("state_mode", "none")
    cfg["state"] = {
        "mode": mode if mode in ("none", "signal", "column") else "none",
        "column": form.get("state_signal") if mode == "signal" else form.get("state_column") if mode == "column" else None,
        "off_below": number(form.get("off_below"), "Off below"),
        "loaded_above": number(form.get("loaded_above"), "Loaded above"),
        "off_value": (form.get("off_value") or "").strip() or None,
    }
    st = cfg["state"]
    if mode in ("signal", "column") and st["column"] not in names:
        raise E.DataProblem("Choose the column that shows what the machine is doing.")
    if mode == "signal" and st["off_below"] is None and st["loaded_above"] is None:
        raise E.DataProblem("Enter at least one level: off below, or loaded above.")
    if mode == "signal" and None not in (st["off_below"], st["loaded_above"]) and st["off_below"] >= st["loaded_above"]:
        raise E.DataProblem("Off below must be a lower number than loaded above.")
    if "learn_pct" in form:
        learn = number(form.get("learn_pct"), "Learning period")
        if learn is None or not 5 <= learn <= 100:
            raise E.DataProblem("The learning period must be between 5 and 100 percent.")
        cfg["learn_pct"] = learn
        cfg["normal_from"], cfg["normal_to"] = normal_dates(form)
    for key, label, low in (("hold_s", "Hold time", 0), ("settle_s", "Wait after a change", 0), ("group_min", "Group alarms", 0)):
        v = number(form.get(key), label)
        if v is None or v < low:
            raise E.DataProblem(f"{label} must be zero or more.")
        cfg[key] = v
    for i, c in enumerate(names):
        s = cfg["sensors"][c]
        kind = form.get(f"kind_{i}", s["kind"])
        s["kind"] = kind if kind in ("value", "total", "switch", "ignore") else "ignore"
        s["unit"] = (form.get(f"unit_{i}") or "").strip()[:12]
        s["min"], s["max"] = number(form.get(f"min_{i}"), f"{c}, lowest possible"), number(form.get(f"max_{i}"), f"{c}, highest possible")
        if None not in (s["min"], s["max"]) and s["min"] >= s["max"]:
            raise E.DataProblem(f"{c}: the lowest possible value must be below the highest.")
        other = form.get(f"with_{i}")
        s["compare_with"] = other if other in names and other != c else None
        if "more" in form:
            s["zero_missing"] = form.get(f"zero_{i}") == "1"
        if not form.get("keep_limits"):
            s["limits"] = {}
    if not form.get("keep_limits"):
        cfg["share"].update(limit=None, normal=None)
    if "more" in form and phases.on(3):
        cfg["expected"] = form.get("expected") == "1"
        cfg["balances"] = read_balances(form, cfg, names)
    if "more" in form and phases.on(4):
        loaded, idle = number(form.get("kw_loaded"), "Power while loaded"), number(form.get("kw_idle"), "Power while idle")
        cfg["power"] = {"loaded": loaded, "idle": idle}
    if tcol != old["time_col"]:
        if tcol not in names:
            raise E.DataProblem("Choose the column with the date and time.")
        cfg["sensors"] = {(old["time_col"] if c == tcol else c): (dict(v, kind="ignore", limits={}) if c == tcol else v)
                          for c, v in cfg["sensors"].items()}
        cfg["time_col"] = tcol
        cfg["balances"] = [b for b in cfg.get("balances") or [] if tcol not in (b["main"], *b["subs"])]


# ---------------------------------------------------------------- report

@app.get("/run/{run_id}")
def report(request: Request, run_id: str):
    d = folder(run_id)
    r, cfg, meta = load(d, "result"), load(d, "config"), load(d, "meta")
    if r is None:
        return RedirectResponse(f"/run/{run_id}/setup", 303)
    ans = answers_for(d, r["messages"])
    hints = E.suggest_limits(r["messages"], ans, cfg)
    by_msg = {}
    for m in r["messages"]:
        if ans.get(m["key"], {}).get("answer") == "false":
            keys = {(a["sensor"], a["state"], a["side"]) for a in m["alarms"]}
            mine = [h for h in hints if (h["sensor"], h["state"], h["side"]) in keys]
            # the loaded share limit is only moved past small alarms, so a big one gets its own answer
            top = max((a["peak"] for a in m["alarms"] if a["sensor"] == E.SHARE), default=0)
            by_msg[m["key"]] = [dict(h, blocked=True, why="leak") if h["sensor"] == E.SHARE and not h["blocked"] and top > h["new"] else h for h in mine]
    learn = (r.get("learn_start", r["start"]), r["learn_end"])
    strip = common.strip_data(r["start"], r["end"], learn, r["sensors"], r["faults"], r["messages"],
                              bool((d / "clean.npz").exists() and cfg["share"].get("limit")))
    states = state_list(r)
    limited = [c for c in r["sensors"] if cfg["sensors"][c]["kind"] == "value"]
    return render(request, "report", meta=meta, r=r, cfg=cfg, answers=ans, hints=by_msg, strip=strip, states=states, limited=limited,
                  changes=load(d, "changes", []), days=(r["end"] - r["start"]) / 8.64e13, base=f"/run/{run_id}", learn=learn,
                  answered={k: sum(1 for m in r["messages"] if ans.get(m["key"], {}).get("answer") == k) for k in ("real", "false")},
                  no_limits=[s for s in states if limited and not any(s in cfg["sensors"][c]["limits"] for c in limited)], types=machines.types() if phases.on(2) else [])


@app.post("/run/{run_id}/answer")
def answer(run_id: str, key: str = Form(...), answer: str = Form(...), note: str = Form("")):
    d = folder(run_id)
    m = next((m for m in load(d, "result")["messages"] if m["key"] == key), None)
    if m is None or answer not in ("real", "false", "clear"):
        raise HTTPException(404)
    rest = [a for a in load(d, "answers", []) if not same_problem(a, m)]
    if answer != "clear":
        causes = sorted({(x["sensor"], x["state"], x["side"]) for x in m["alarms"]})
        rest.append({"start": m["start"], "end": m["end"], "causes": causes, "answer": answer, "note": note.strip()[:300], "at": time.time()})
    save(d, "answers", rest)
    return RedirectResponse(f"/run/{run_id}#m-{key}", 303)


def set_limit(d, cfg, sensor, state, side, new, name, why):
    old, unit = common.put_limit(cfg, sensor, state, side, new)
    save(d, "changes", [*load(d, "changes", []), {"sensor": sensor, "state": state, "side": side, "from": old, "to": new, "unit": unit,
                                                   "who": name, "why": why, "at": time.time()}])


@app.post("/run/{run_id}/approve")
def approve(request: Request, run_id: str, sensor: str = Form(...), state: str = Form(...), side: str = Form(...)):
    d = folder(run_id)
    cfg, r = load(d, "config"), load(d, "result")
    # work the number out again here, so the page cannot send a different one
    hint = next((h for h in E.suggest_limits(r["messages"], answers_for(d, r["messages"]), cfg)
                 if (h["sensor"], h["state"], h["side"]) == (sensor, state, side) and not h["blocked"]), None)
    if hint is None:
        raise HTTPException(404)
    set_limit(d, cfg, sensor, state, side, hint["new"], who(request), "false alarm answers")
    check(run_id, cfg)
    return RedirectResponse(f"/run/{run_id}#limits", 303)


@app.post("/run/{run_id}/limits")
async def limits(request: Request, run_id: str):
    d = folder(run_id)
    cfg, r = load(d, "config"), load(d, "result")
    form = await request.form()
    try:
        todo = common.read_limits(form, r, cfg)
    except E.DataProblem as e:
        return common.oops(request, "The limits were not saved", str(e), f"/run/{run_id}#limits")
    for c, s, side, b in todo:
        set_limit(d, cfg, c, s, side, b, who(request), "edited by hand")
    if todo:
        await run_in_threadpool(check, run_id, cfg)
    return RedirectResponse(f"/run/{run_id}#limits", 303)


# ---------------------------------------------------------------- chart data

@app.get("/api/run/{run_id}/series")
def series(run_id: str, sensor: str, start: int | None = None, end: int | None = None):
    d = folder(run_id)
    return common.series_from(d, load(d, "result"), load(d, "config"), sensor, start, end)


# ---------------------------------------------------------------- downloads

@app.get("/run/{run_id}/sensor-problems.csv")
def faults_csv(run_id: str):
    r = load(folder(run_id), "result")
    if r is None:
        raise HTTPException(404)
    return table("sensor-problems.csv", ["Start", "End", "Sensor", "Problem", "Readings", "Details"],
                 [[stamp(f["start"]), stamp(f["end"]), f["sensor"], E.FAULTS[f["type"]], f["rows"], f["text"]] for f in r["faults"]])


@app.get("/run/{run_id}/machine-alarms.csv")
def alarms_csv(run_id: str):
    d = folder(run_id)
    r = load(d, "result")
    if r is None:
        raise HTTPException(404)
    ans = answers_for(d, r["messages"])
    return table("machine-alarms.csv", ["Message", "Start", "End", "Sensor", "State", "Limit", "Worst value", "Unit", "Reason", "Answer", "Note"],
                 [[n, stamp(a["start"]), stamp(a["end"]), a["sensor"], a["state"], round(a["limit"], 4), round(a["peak"], 4), a["unit"],
                   E.alarm_text(a), ans.get(m["key"], {}).get("answer", ""), ans.get(m["key"], {}).get("note", "")]
                  for n, m in enumerate(r["messages"], 1) for a in m["alarms"]])


# ---------------------------------------------------------------- from a report to a live machine

@app.post("/run/{run_id}/machine")
def to_machine(request: Request, run_id: str, name: str = Form(""), type: str = Form("")):
    d = folder(run_id)
    cfg, r = load(d, "config"), load(d, "result")
    if r is None:
        raise HTTPException(404)
    try:
        name = machines.new_names(name)[0]
        saved = load(d, "answers", [])
        mid = live.from_report(name, type.strip()[:60], E.read_table(d / "source.csv"), cfg,
                               lambda g: next((a for a in saved if same_problem(a, g)), None), who(request))
    except E.DataProblem as e:
        return common.oops(request, "The machine was not made", str(e), f"/run/{run_id}#live")
    return RedirectResponse(f"/machine/{mid}/connect", 303)
