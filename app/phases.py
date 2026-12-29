"""The four phases of the project. Each phase is a working app that adds modules to the one before.

SENSOR_CHECK_PHASE, or `python run.py --phase 2`, says how far the app goes. Later pages stay
closed, and nothing is lost: the same data folder works in every phase.
"""
import os
import re

NAMES = {1: "Check files (MVP)", 2: "Go live", 3: "Catch more, with less setup", 4: "Grow the value"}

# the first phase that has a page. A page that is not listed belongs to phase 1
PAGES = [
    (4, r"/tickets|/ticket/.*|/savings(\.csv)?|/connections(/.*)?|/api/v1/.*"),
    (3, r"/machine/[^/]+/copy"),
    (2, r"/first|/people(/.*)?|/history|/settings(/.*)?|/alarms|/alarm/.*|/events|/machines/.*|/machine/.*"
        r"|/run/[^/]+/machine|/api/ingest|/api/machine/.*"),
]


def read(value):
    if value not in ("1", "2", "3", "4"):
        raise SystemExit(f"SENSOR_CHECK_PHASE must be 1, 2, 3 or 4, not {value!r}.")
    return int(value)


now = read(os.environ.get("SENSOR_CHECK_PHASE") or "4")


def on(phase):
    return now >= phase


def of(path):
    return next((n for n, pages in PAGES if re.fullmatch(pages, path)), 1)
