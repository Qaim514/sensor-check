"""Site settings, and who is on duty when."""
from __future__ import annotations

from zoneinfo import available_timezones

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from . import common, db, notify, phases, work
from . import engine as E
from .common import minutes, need, number, render, who

router = APIRouter()
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WORDS = {"tz": "Time zone", "currency": "Currency", "price_kwh": "Price of 1 kWh", "stop_cost": "One hour of stop", "work_days": "Working days", "work_from": "Work begins",
         "work_to": "Work ends", "escalate_min": "Minutes before the next person", "silent_min": "Minutes until a machine is silent", "monthly_mail": "Monthly email"}


def _say(key, v):
    """A setting in the words of the history page."""
    if key == "work_days":
        return " ".join(DAYS[int(d)] for d in v) or "none"
    if key in ("work_from", "work_to"):
        return f"{v // 60:02d}:{v % 60:02d}"
    if isinstance(v, bool):
        return "on" if v else "off"
    return "nothing" if v in (None, "") else f"{v:g}" if isinstance(v, (int, float)) else str(v)


def page(request, problem=None, said=None, status=200):
    q = sa.select(db.duty, db.users.c.name, db.users.c.active).join(db.users).order_by(db.duty.c.step, db.duty.c.id)
    return render(request, "settings", status, problem=problem, said=said, site=common.site(), zones=sorted(available_timezones()), day_names=DAYS,
                  duty=db.rows(q), people=work.people(), mail=notify.ready())


@router.get("/settings")
def settings(request: Request, _=Depends(need("manager"))):
    return page(request)


@router.post("/settings")
async def save(request: Request, _=Depends(need("manager"))):
    form = await request.form()

    def do():
        try:
            zone = form.get("tz")
            if zone not in available_timezones():
                raise E.DataProblem("Choose a time zone from the list.")
            wait, silent = number(form.get("escalate_min"), "Minutes before the next person"), number(form.get("silent_min"), "Minutes without readings")
            if wait is None or not 1 <= wait <= 1440 or silent is None or not 5 <= silent <= 1440:
                raise E.DataProblem("The waiting times must be between 1 (or 5 for missing readings) and 1,440 minutes.")
            old = common.site()
            price, stop = number(form.get("price_kwh"), "Price of energy"), number(form.get("stop_cost"), "Cost of a stop")
            if min(price or 0, stop or 0) < 0:
                raise E.DataProblem("Prices must be zero or more.")
            new = {"tz": zone, "currency": (form.get("currency") or "").strip()[:8], "price_kwh": price, "stop_cost": stop,
                   "work_days": "".join(d for d in form.getlist("work_days") if d in "0123456" and len(d) == 1),
                   "work_from": minutes(form.get("work_from", "06:00"), "Work begins"), "work_to": minutes(form.get("work_to", "22:00"), "Work ends"),
                   "escalate_min": wait, "silent_min": silent, "monthly_mail": form.get("monthly_mail") == "1"}
            if not phases.on(4):        # the page does not show these yet
                new.update({k: old[k] for k in ("currency", "price_kwh", "stop_cost", "work_days", "work_from", "work_to", "monthly_mail")})
        except E.DataProblem as e:
            return page(request, str(e), status=400)
        db.set_setting("site", new)
        if old["tz"] != zone:       # the stored charts use the old clock, so make them again
            with db.tx() as c:
                c.execute(db.machines.update().where(db.machines.c.last_live.is_not(None), db.machines.c.recheck_from.is_(None)).values(recheck_from=db.now()))
        diff = [f"{WORDS[k]}: {_say(k, old[k])} to {_say(k, v)}" for k, v in new.items() if old[k] != v]
        if diff:
            db.log(who(request), "Changed the settings", "", "; ".join(diff))
        return page(request, said="Saved.")
    return await run_in_threadpool(do)


@router.post("/settings/duty")
async def add_duty(request: Request, _=Depends(need("manager"))):
    form = await request.form()

    def do():
        try:
            uid, step = form.get("user") or "", form.get("step") or ""
            days = "".join(sorted({d for d in form.getlist("days") if d in "0123456" and len(d) == 1}))
            if not uid.isdigit() or int(uid) not in {p["id"] for p in work.people()} or step not in ("1", "2", "3", "4"):
                raise E.DataProblem("Choose a person and their place in the order.")
            if not days:
                raise E.DataProblem("Choose at least one day.")
            v = {"user_id": int(uid), "step": int(step), "days": days, "from_min": minutes(form.get("from"), "From"), "to_min": minutes(form.get("to"), "To")}
        except E.DataProblem as e:
            return page(request, str(e), status=400)
        with db.tx() as c:
            c.execute(db.duty.insert().values(**v))
            db.log(who(request), "Changed the duty plan", "", "Added a turn", c=c)
        return RedirectResponse("/settings#duty", 303)
    return await run_in_threadpool(do)


@router.post("/settings/duty/{did}/delete")
def drop_duty(request: Request, did: int, _=Depends(need("manager"))):
    with db.tx() as c:
        if not c.execute(db.duty.delete().where(db.duty.c.id == did)).rowcount:
            raise HTTPException(404)
        db.log(who(request), "Changed the duty plan", "", "Removed a turn", c=c)
    return RedirectResponse("/settings#duty", 303)


@router.post("/settings/test-mail")
def test_mail(request: Request, _=Depends(need("manager"))):
    to = request.state.user["email"]
    if not notify.ready():
        return page(request, "Email is not set up. Fill in the SMTP lines in the .env file and start the app again.", status=400)
    try:
        notify.send(to, "Sensor Check test", "Email from Sensor Check works. Alarm messages will look like this one.")
    except Exception as e:
        return page(request, f"The mail server refused the message: {e}", status=400)
    return page(request, said=f"Sent to {to}.")
