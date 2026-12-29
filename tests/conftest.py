"""Every test belongs to the phase that brought its module.

    python -m pytest                             all tests, on the whole app
    SENSOR_CHECK_PHASE=2 python -m pytest        the app as phase 2 has it, with the tests of phases 1 and 2
    python -m pytest -m phase3                   only the tests of phase 3
"""
import pytest

from app import phases

FILES = {"test_engine": 1, "test_app": 1, "test_accounts": 2, "test_events": 2, "test_gateway": 2, "test_live": 2, "test_advanced": 3, "test_phases": 1, "test_web": 2}
LATER = {
    # the two weak points of the MVP and the normal dates are part of phase 1
    "test_zero_can_mean_no_reading": 1, "test_a_person_can_pick_the_normal_dates": 1, "test_empty_normal_period_is_explained": 1,
    "test_only_new_things_are_reported_when_asked": 2,
    "test_copying_a_setup": 3,
    "test_no_password_or_key_leaves_the_server": 4,
    "test_ticket_from_an_alarm": 4, "test_savings_in_money": 4, "test_events_are_signed_and_tried_again": 4,
    "test_reading_api_and_ticket_updates": 4, "test_a_closed_key_stops_working": 4,
    "test_ranking_waits_for_enough_answers": 4, "test_ranking_learns_and_beats_the_rule": 4, "test_ranking_keeps_the_rule_when_answers_make_no_sense": 4,
}


def pytest_configure(config):
    for n, name in phases.NAMES.items():
        config.addinivalue_line("markers", f"phase{n}: {name}")


def pytest_collection_modifyitems(config, items):
    keep, later = [], []
    for x in items:
        n = LATER.get(x.originalname, FILES[x.module.__name__.rpartition(".")[2]])
        x.add_marker(f"phase{n}")
        (keep if phases.on(n) else later).append(x)
    config.hook.pytest_deselected(items=later)
    items[:] = keep
