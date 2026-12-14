"""Live parity of the Personal API key against the login session (read-only).

Needs --e2e, a saved session, and GARMIN_API_KEY. Each read runs once through
each transport in this process; serialized rows must match, except the columns
the key's payload omits (KEY_NULL_COLUMNS).
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any, Callable

import pytest

from garmin_cli import backend, personal_api
from garmin_cli.endpoints import activities, health, performance
from garmin_cli.serializers import (
    serialize_activity_detail,
    serialize_activity_summary,
    serialize_body_battery,
    serialize_daily_summary,
    serialize_hrv,
    serialize_resting_hr,
    serialize_sleep,
    serialize_spo2,
    serialize_steps,
    serialize_stress,
    serialize_vo2max,
    serialize_weight,
    serialize_zones,
)

pytestmark = pytest.mark.e2e

END = date.today() - timedelta(days=1)
WEEK = (END - timedelta(days=6), END)
# Missing from the key's activity payloads (live 2026-12-13).
KEY_NULL_COLUMNS = frozenset({"workout_id"})


@pytest.fixture(scope="module")
def transports(garth_session: str) -> None:
    if personal_api.api_key() is None:
        pytest.skip(f"{personal_api.API_KEY_ENV} is not set")
    backend.resume(garth_session, read_only=True)


@contextmanager
def _key_only() -> Iterator[None]:
    backend.set_key_only(True)
    try:
        yield
    finally:
        backend.set_key_only(False)


def _read_both(read: Callable[[], list[dict[str, Any]]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    session = read()
    with _key_only():
        return session, read()


CASES: dict[str, Callable[[], list[dict[str, Any]]]] = {
    "sleep": lambda: serialize_sleep(health.get_sleep(*WEEK)),
    "hrv": lambda: serialize_hrv(health.get_hrv(*WEEK)),
    "steps": lambda: serialize_steps(health.get_steps_range(*WEEK)),
    "body_battery": lambda: serialize_body_battery(health.get_body_battery_range(*WEEK)),
    "daily_summary": lambda: serialize_daily_summary(health.get_daily_summary_range(*WEEK)),
    "stress": lambda: serialize_stress(health.get_stress_range(*WEEK)),
    "resting_hr": lambda: serialize_resting_hr(health.get_resting_hr_range(*WEEK)),
    "spo2": lambda: serialize_spo2(health.get_spo2_range(END - timedelta(days=2), END)),
    "weight": lambda: serialize_weight(health.get_weight(END - timedelta(days=89), END)),
    "vo2max": lambda: serialize_vo2max(performance.get_vo2max(END)),
    "hr_zones": lambda: serialize_zones({"heart_rate": performance.get_heart_rate_zones(), "power": []}),
    "activity_list": lambda: serialize_activity_summary(activities.list_activities(5, 0, None, None, None, None)),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_key_rows_match_session_rows(transports: None, name: str) -> None:
    session, key = _read_both(CASES[name])
    _assert_same(name, session, key)


def test_activity_get_matches(transports: None) -> None:
    activity_id = activities.list_activities(1, 0, None, None, None, None)[0]["activityId"]
    session, key = _read_both(lambda: serialize_activity_detail(activities.get_activity(activity_id)))
    _assert_same("activity_get", session, key)


@pytest.mark.parametrize(
    "read",
    [
        lambda start: health.get_hrv(start, END),
        lambda _start: performance.get_latest_vo2max(days_back=90),  # today minus 90 through today
        lambda start: health.get_daily_summary_range(start, END),
        lambda start: health.get_weight(start, END),
    ],
    ids=["hrv", "vo2max", "daily_summaries", "weight"],
)
def test_key_serves_91_dates(transports: None, read: Callable[[date], Any]) -> None:
    # The coaching snapshot asks for baseline_days + 1 = 91 dates at most.
    with _key_only():
        read(END - timedelta(days=90))


def _assert_same(name: str, session: list[dict[str, Any]], key: list[dict[str, Any]]) -> None:
    # pytest.fail with names only: a plain assert would print the account's health rows.
    if not session:
        pytest.fail(f"{name}: the session returned no rows to compare")
    if len(session) != len(key):
        pytest.fail(f"{name}: {len(session)} session rows vs {len(key)} key rows")
    differing = sorted({
        column
        for s_row, k_row in zip(session, key, strict=True)
        for column in s_row.keys() | k_row.keys()
        if s_row.get(column) != k_row.get(column) and not (column in KEY_NULL_COLUMNS and k_row.get(column) is None)
    })
    if differing:
        pytest.fail(f"{name}: key rows differ from session rows in {differing}")
