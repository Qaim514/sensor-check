"""Login, roles and the record of who changed what.

Passwords are hashed with Argon2 from the argon2-cffi library. The browser only holds a random
session number, and the database only holds a hash of it.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets

import sqlalchemy as sa
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from . import db, phases
from . import engine as E
from .common import ROLES, need, oops, render, who

router = APIRouter()
COOKIE = "sensor_check"
DAYS = 14
hasher = PasswordHasher()
_nobody = hasher.hash(secrets.token_hex(8))
# printed at the start. Needed for the first account when the browser is on another computer
SETUP_CODE = os.environ.get("SENSOR_CHECK_SETUP_CODE") or secrets.token_hex(4)
OPEN = re.compile(r"/(login|first|health|api/ingest|api/v1/.*)")
THIS_COMPUTER = {"id": 0, "name": "This computer", "email": "", "role": "manager"}      # phase 1 has no accounts
ANYONE_MAY_POST = re.compile(r"/(logout|me|alarm/\d+/ack)")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def no_users():
    return db.one(sa.select(db.users.c.id).limit(1)) is None


def current(token):
    if not token:
        return None
    return db.one(sa.select(db.users.c.id, db.users.c.name, db.users.c.email, db.users.c.role).join(db.sessions)
                  .where(db.sessions.c.token == digest(token), db.sessions.c.expires > db.now(), db.users.c.active))


def check_request(request: Request):
    """Who is asking, or the answer to send when they may not. Everything is closed unless it is listed as open."""
    request.state.user = None
    path = request.url.path
    later = phases.of(path)
    if not phases.on(2) and path != "/health" and no_users():
        # nobody logs in here, so nobody else may come in. Once there are accounts, phase 1 asks for them too
        if not is_local(request):
            return Response("Phase 1 has no login, so it only opens on the computer where it runs.", 403)
        request.state.user = THIS_COMPUTER
        return None if phases.on(later) else not_yet(request, later)
    if OPEN.fullmatch(path):
        return None if phases.on(later) else not_yet(request, later)
    user = request.state.user = current(request.cookies.get(COOKIE))
    if user is None:
        if path.startswith("/api/") or request.method != "GET":
            return oops(request, "Log in first", "Your login has ended. Log in and try again.", "/login", 401)
        return RedirectResponse("/first" if no_users() else "/login", 303)
    if request.method != "GET" and ROLES[user["role"]] < ROLES["engineer"] and not ANYONE_MAY_POST.fullmatch(path):
        return oops(request, "Your account can only look", "Ask a manager for the engineer role to make changes.", status=403)
    return None if phases.on(later) else not_yet(request, later)


def not_yet(request, later):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": f"This is part of phase {later}. The app runs phase {phases.now}."}, 404)
    return oops(request, f"This is part of phase {later}", f"The app now runs phase {phases.now}. Start it with --phase {later} to open this page.", status=404)


def check_new(email, name, password):
    email = email.strip().lower()
    if not re.fullmatch(r"[^@\s<>,;\"]+@[^@\s<>,;\"]+", email) or len(email) > 200:
        raise E.DataProblem("Enter a full email address.")
    if not name.strip():
        raise E.DataProblem("Enter a name.")
    check_password(password)
    return email, name.strip()[:60]


def check_password(password):
    if not 10 <= len(password) <= 200:
        raise E.DataProblem("The password needs at least 10 characters.")


def add_user(email, name, password, role):
    email, name = check_new(email, name, password)
    if role not in ROLES:
        raise E.DataProblem("Choose a role.")
    try:
        with db.tx() as c:
            return c.execute(db.users.insert().values(email=email, name=name, role=role, password=hasher.hash(password),
                                                      active=True, created=db.now(), fails=0, locked_until=0)).inserted_primary_key[0]
    except sa.exc.IntegrityError:
        raise E.DataProblem("There is already an account with this email address.") from None


def log_in(request, user_id):
    token = secrets.token_urlsafe(32)
    with db.tx() as c:
        c.execute(db.sessions.delete().where(db.sessions.c.expires < db.now()))
        c.execute(db.sessions.insert().values(token=digest(token), user_id=user_id, expires=db.now() + DAYS * 86_400_000))
        c.execute(db.users.update().where(db.users.c.id == user_id).values(fails=0, locked_until=0))
    r = RedirectResponse("/", 303)
    r.set_cookie(COOKIE, token, max_age=DAYS * 86400, httponly=True, samesite="lax", secure=request.url.scheme == "https")
    return r


def is_local(request):
    return bool(request.client) and request.client.host in ("127.0.0.1", "::1", "testclient")


@router.get("/first")
def first(request: Request):
    if not no_users():
        return RedirectResponse("/login", 303)
    return render(request, "login", first=True, code=not is_local(request))


@router.post("/first")
def make_first(request: Request, email: str = Form(""), name: str = Form(""), password: str = Form(""), code: str = Form("")):
    if not no_users():
        raise HTTPException(404)
    local = is_local(request)
    try:
        if not local and not hmac.compare_digest(code.strip().encode(), SETUP_CODE.encode()):
            raise E.DataProblem("The setup code is wrong. It is printed where the app was started.")
        uid = add_user(email, name, password, "manager")
    except E.DataProblem as e:
        return render(request, "login", 400, first=True, code=not local, problem=str(e), email=email, name=name)
    db.log(name.strip(), "Made the first account", email)
    return log_in(request, uid)


@router.get("/login")
def login_page(request: Request):
    return RedirectResponse("/first", 303) if no_users() else render(request, "login", first=False)


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form("")):
    u = db.one(sa.select(db.users).where(db.users.c.email == email.strip().lower(), db.users.c.active))
    locked = u is not None and u["locked_until"] > db.now()
    try:
        ok = hasher.verify(u["password"] if u else _nobody, password[:200]) and u is not None and not locked
    except (VerificationError, InvalidHashError):
        ok = False
    if ok:
        return log_in(request, u["id"])
    if u and not locked:
        fails = u["fails"] + 1
        with db.tx() as c:
            c.execute(db.users.update().where(db.users.c.id == u["id"]).values(
                fails=0 if fails >= 8 else fails, locked_until=db.now() + 15 * 60_000 if fails >= 8 else 0))
    # the same words for every reason, so nobody can find out which addresses have an account
    return render(request, "login", 400, first=False, email=email,
                  problem="The email or password is wrong. After 8 wrong tries, an account is closed for 15 minutes.")


@router.post("/logout")
def logout(request: Request):
    with db.tx() as c:
        c.execute(db.sessions.delete().where(db.sessions.c.token == digest(request.cookies.get(COOKIE, ""))))
    r = RedirectResponse("/login", 303)
    r.delete_cookie(COOKIE)
    return r


@router.get("/me")
def me(request: Request):
    return render(request, "me")


@router.post("/me")
def change_password(request: Request, old: str = Form(""), new: str = Form("")):
    u = db.one(sa.select(db.users).where(db.users.c.id == request.state.user["id"]))
    try:
        hasher.verify(u["password"], old[:200])
        check_password(new)
    except VerificationError:
        return render(request, "me", 400, problem="The current password is wrong.")
    except E.DataProblem as e:
        return render(request, "me", 400, problem=str(e))
    set_password(u["id"], new)
    db.log(u["name"], "Changed their own password")
    return log_in(request, u["id"])


def set_password(uid, new):
    with db.tx() as c:
        c.execute(db.users.update().where(db.users.c.id == uid).values(password=hasher.hash(new), fails=0, locked_until=0))
        c.execute(db.sessions.delete().where(db.sessions.c.user_id == uid))


# ---------------------------------------------------------------- people and history

def people_page(request, problem=None, status=200):
    return render(request, "people", status, problem=problem, people=db.rows(sa.select(*[db.users.c[k] for k in ("id", "name", "email", "role", "active")]).order_by(db.users.c.name)))


@router.get("/people")
def people(request: Request, _=Depends(need("manager"))):
    return people_page(request)


@router.post("/people")
def new_person(request: Request, email: str = Form(""), name: str = Form(""), password: str = Form(""), role: str = Form(""), _=Depends(need("manager"))):
    try:
        add_user(email, name, password, role)
    except E.DataProblem as e:
        return people_page(request, str(e), 400)
    db.log(who(request), "Added an account", name, f"Role {role}")
    return RedirectResponse("/people", 303)


@router.post("/people/{uid}")
def change_person(request: Request, uid: int, role: str = Form(""), active: str = Form(""), password: str = Form(""), _=Depends(need("manager"))):
    u = db.one(sa.select(db.users).where(db.users.c.id == uid))
    if u is None or role not in ROLES:
        raise HTTPException(404)
    on = active == "yes"
    try:
        with db.tx() as c:
            c.execute(db.users.update().where(db.users.c.id == uid).values(role=role, active=on))
            if not c.execute(sa.select(db.users.c.id).where(db.users.c.role == "manager", db.users.c.active).limit(1)).first():
                raise E.DataProblem("One active manager must stay, otherwise nobody can manage the accounts.")
            if not on:
                c.execute(db.sessions.delete().where(db.sessions.c.user_id == uid))
        if password:
            check_password(password)
            set_password(uid, password)
    except E.DataProblem as e:
        return people_page(request, str(e), 400)
    done = [f"role {u['role']} to {role}"] * (role != u["role"]) + [f"account {'opened' if on else 'closed'}"] * (on != u["active"]) + ["new password"] * bool(password)
    if done:
        db.log(who(request), "Changed an account", u["name"], ", ".join(done))
    return RedirectResponse("/people", 303)


@router.get("/history")
def history(request: Request, before: int | None = None, q: str = "", who: str = "", _=Depends(need("engineer"))):
    """Who changed what, newest first. The words can be anywhere in a line."""
    a = db.audit.c
    where = [a.who == who] if who else []
    for w in q.split()[:6]:
        where.append(sa.or_(*(x.icontains(w, autoescape=True) for x in (a.who, a.action, a.object, a.detail))))
    found = None if before else db.one(sa.select(sa.func.count().label("n")).select_from(db.audit).where(*where))["n"]
    rows = db.rows(sa.select(db.audit).where(*where, *([a.id < before] if before else [])).order_by(a.id.desc()).limit(200))
    return render(request, "history", items=rows, count=found, names=[x["who"] for x in db.rows(sa.select(a.who).distinct().order_by(a.who))])
