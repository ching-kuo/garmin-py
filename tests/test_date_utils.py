"""Tests for garmin_cli.date_utils — resolve_date_range()."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import click
import pytest

from garmin_cli.date_utils import resolve_date_range, today


TODAY = date.today()


def _resolve(**kwargs: Any) -> tuple[date, date]:
    """Call resolve_date_range with sensible defaults for unspecified args."""
    defaults: dict[str, Any] = {
        "date": None,
        "from_date": None,
        "to_date": None,
        "days": None,
        "ahead": None,
        "default_days": 1,
    }
    defaults.update(kwargs)
    return resolve_date_range(
        defaults["date"],
        defaults["from_date"],
        defaults["to_date"],
        defaults["days"],
        defaults["ahead"],
        defaults["default_days"],
    )


class TestResolveDefault:

    def test_no_args_returns_today_to_today(self) -> None:
        start, end = _resolve()
        assert start == TODAY
        assert end == TODAY

    def test_no_args_default_days_7_returns_past_7_days(self) -> None:
        start, end = _resolve(default_days=7)
        assert start == TODAY - timedelta(days=6)
        assert end == TODAY


class TestResolveDate:

    def test_date_returns_single_day_range(self) -> None:
        d = date(2026, 3, 11)
        start, end = _resolve(date=d)
        assert start == d
        assert end == d


class TestResolveDays:

    @pytest.mark.parametrize(("days", "days_back"), [(1, 0), (7, 6), (14, 13), (30, 29), (90, 89)])
    def test_days_returns_past_days_inclusive(self, days: int, days_back: int) -> None:
        start, end = _resolve(days=days)
        assert start == TODAY - timedelta(days=days_back)
        assert end == TODAY


class TestResolveAhead:

    @pytest.mark.parametrize(("ahead", "days_forward"), [(1, 0), (7, 6), (14, 13), (30, 29)])
    def test_ahead_returns_next_days_inclusive(self, ahead: int, days_forward: int) -> None:
        start, end = _resolve(ahead=ahead)
        assert start == TODAY
        assert end == TODAY + timedelta(days=days_forward)


class TestResolveFromTo:

    def test_from_and_to_returns_explicit_range(self) -> None:
        from_d = date(2026, 3, 1)
        to_d = date(2026, 3, 10)
        start, end = _resolve(from_date=from_d, to_date=to_d)
        assert start == from_d
        assert end == to_d

    def test_from_equals_to_is_valid(self) -> None:
        d = date(2026, 3, 11)
        start, end = _resolve(from_date=d, to_date=d)
        assert start == d
        assert end == d

    def test_from_without_to_raises_usage_error(self) -> None:
        with pytest.raises(click.UsageError):
            _resolve(from_date=date(2026, 3, 1), to_date=None)

    def test_to_without_from_raises_usage_error(self) -> None:
        with pytest.raises(click.UsageError):
            _resolve(from_date=None, to_date=date(2026, 3, 10))

    def test_from_after_to_raises_usage_error(self) -> None:
        with pytest.raises(click.UsageError):
            _resolve(from_date=date(2026, 3, 15), to_date=date(2026, 3, 1))

    def test_range_exceeding_90_days_raises_usage_error(self) -> None:
        from_d = date(2026, 1, 1)
        to_d = date(2026, 4, 10)  # > 90 days
        with pytest.raises(click.UsageError, match="90 days"):
            _resolve(from_date=from_d, to_date=to_d)

    def test_range_exactly_90_days_is_valid(self) -> None:
        from_d = date(2026, 1, 1)
        to_d = from_d + timedelta(days=89)  # 90 days inclusive
        start, end = _resolve(from_date=from_d, to_date=to_d)
        assert start == from_d
        assert end == to_d


class TestResolveDateConflicts:

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"date": date(2026, 3, 11), "from_date": date(2026, 3, 1)},
            {"date": date(2026, 3, 11), "to_date": date(2026, 3, 11)},
            {"date": date(2026, 3, 11), "days": 7},
            {"date": date(2026, 3, 11), "ahead": 7},
            {"days": 7, "ahead": 7},
            {"days": 7, "from_date": date(2026, 3, 1)},
            {"days": 7, "to_date": date(2026, 3, 10)},
            {"ahead": 7, "from_date": date(2026, 3, 1)},
            {"ahead": 7, "to_date": date(2026, 3, 10)},
        ],
        ids="-".join,
    )
    def test_conflicting_options_raise_usage_error(self, kwargs: dict[str, Any]) -> None:
        with pytest.raises(click.UsageError) as exc_info:
            _resolve(**kwargs)
        # Both names: a lone --from or --to raises a different UsageError once a conflict check is gone.
        for name in kwargs:
            assert f"--{name.removesuffix('_date')}" in exc_info.value.message


class TestToday:
    def test_prefers_the_garmin_profile_date(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.backend.profile_today", return_value=date(2030, 1, 2))
        assert today() == date(2030, 1, 2)

    def test_falls_back_to_the_host_date(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.backend.profile_today", return_value=None)
        assert today() == date.today()

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"days": 0}, "positive integer"),
            ({"days": -1}, "positive integer"),
            ({"days": 91}, "90 days"),
            ({"ahead": 0}, "positive integer"),
            ({"ahead": -5}, "positive integer"),
            ({"ahead": 91}, "90 days"),
        ],
        ids=["days-0", "days-negative", "days-91", "ahead-0", "ahead-negative", "ahead-91"],
    )
    def test_out_of_bounds_raises_without_looking_up_today(
        self, mocker: Any, kwargs: dict[str, int], message: str
    ) -> None:
        lookup = mocker.patch("garmin_cli.date_utils.today")
        with pytest.raises(click.UsageError, match=message):
            _resolve(**kwargs)
        lookup.assert_not_called()
