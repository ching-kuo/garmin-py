"""Tests for the metric registry foundation."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from garmin_cli.metrics.registry import (
    REGISTRY,
    MetricEntry,
    resolve,
)
from garmin_cli.serializers import COLUMNS_ACTIVITY_DETAIL, serialize_activity_detail


class TestMetricEntry:

    def test_entry_is_frozen(self) -> None:
        entry = REGISTRY["avg_power_w"]
        with pytest.raises((AttributeError, Exception)):
            entry.key = "other"  # type: ignore[misc]

    def test_every_entry_has_at_least_one_source_path(self) -> None:
        for entry in REGISTRY.values():
            assert entry.source_paths, f"{entry.key} has no source paths"
            for path in entry.source_paths:
                assert isinstance(path, tuple)
                assert len(path) >= 1
                for segment in path:
                    assert isinstance(segment, str) and segment

    def test_unknown_key_raises_keyerror(self) -> None:
        with pytest.raises(KeyError):
            REGISTRY["not_a_real_metric"]


class TestResolve:

    def test_top_level_value_takes_precedence_over_summary(self) -> None:
        entry = REGISTRY["norm_power_w"]
        activity = {"normPower": 250, "summaryDTO": {"normPower": 200, "normalizedPower": 180}}
        assert resolve(entry, activity) == 250

    def test_summary_dto_used_when_top_level_missing(self) -> None:
        entry = REGISTRY["norm_power_w"]
        assert resolve(entry, {"summaryDTO": {"normPower": 200}}) == 200

    def test_normalized_power_alias_used_as_last_resort(self) -> None:
        entry = REGISTRY["norm_power_w"]
        assert resolve(entry, {"summaryDTO": {"normalizedPower": 180}}) == 180

    def test_normalized_power_at_top_level_resolves(self) -> None:
        entry = REGISTRY["norm_power_w"]
        assert resolve(entry, {"normalizedPower": 250, "summaryDTO": {}}) == 250

    def test_norm_power_top_level_takes_precedence_over_normalized_power_top_level(self) -> None:
        entry = REGISTRY["norm_power_w"]
        assert resolve(entry, {"normPower": 240, "normalizedPower": 250}) == 240

    def test_returns_none_when_no_path_resolves(self) -> None:
        entry = REGISTRY["norm_power_w"]
        assert resolve(entry, {}) is None
        assert resolve(entry, {"summaryDTO": {}}) is None

    def test_explicit_none_falls_through_to_next_path(self) -> None:
        entry = REGISTRY["norm_power_w"]
        assert resolve(entry, {"normPower": None, "summaryDTO": {"normPower": 195}}) == 195

    @pytest.mark.parametrize(
        ("key", "activity", "expected"),
        [
            ("avg_speed_kmh", {"averageSpeed": 10.0}, 36.0),
            ("distance_km", {"distance": 12500.0}, 12.5),
            ("duration_min", {"duration": 1800.0}, 30.0),
            ("recovery_time_h", {"recoveryTime": 1440}, 24.0),
        ],
    )
    def test_formatter_applied(self, key: str, activity: dict[str, Any], expected: float) -> None:
        assert resolve(REGISTRY[key], activity) == pytest.approx(expected, rel=0.01)

    def test_formatter_not_applied_to_none(self) -> None:
        # The registry's own formatters map None to None, which would hide the call.
        entry = replace(REGISTRY["avg_speed_kmh"], formatter=str)
        assert resolve(entry, {}) is None
        assert resolve(entry, {"averageSpeed": None}) is None

    def test_summary_dto_arg_used_for_summary_paths(self) -> None:
        entry = REGISTRY["max_hr"]
        assert resolve(entry, {"otherStuff": True}, {"maxHR": 180}) == 180

    def test_nested_type_key_resolved(self) -> None:
        entry = REGISTRY["type"]
        assert resolve(entry, {"activityType": {"typeKey": "cycling"}}) == "cycling"

    def test_nested_path_returns_none_when_intermediate_missing(self) -> None:
        entry = REGISTRY["type"]
        assert resolve(entry, {}) is None
        assert resolve(entry, {"activityType": {}}) is None


# ---------------------------------------------------------------------------
# Load-bearing back-compat fixture: serialize_activity_detail must keep every
# legacy COLUMNS_ACTIVITY_DETAIL key, value and position.
# ---------------------------------------------------------------------------


_LEGACY_DETAIL_KEYS: tuple[str, ...] = (
    "id",
    "date",
    "name",
    "type",
    "distance_km",
    "duration_min",
    "avg_hr",
    "max_hr",
    "calories",
    "elevation_gain_m",
    "elevation_loss_m",
    "avg_speed_kmh",
    "max_speed_kmh",
    "avg_cadence_spm",
    "avg_cadence_rpm",
    "avg_power_w",
    "max_power_w",
    "norm_power_w",
    "tss",
    "intensity_factor",
)


@pytest.fixture()
def cycling_top_level_payload() -> dict[str, Any]:
    return {
        "activityId": 90001,
        "startTimeLocal": "2026-04-01T08:00:00",
        "activityName": "Morning Ride",
        "activityType": {"typeKey": "cycling"},
        "distance": 50000.0,
        "duration": 5400.0,
        "averageHR": 145,
        "maxHR": 178,
        "calories": 850,
        "elevationGain": 600.0,
        "elevationLoss": 580.0,
        "averageSpeed": 9.259,
        "maxSpeed": 15.0,
        "averageBikingCadenceInRevPerMinute": 85.0,
        "averageRunningCadenceInStepsPerMinute": None,
        "averagePower": 210.0,
        "maxPower": 650.0,
        "normPower": 230.0,
        "trainingStressScore": 120.5,
        "intensityFactor": 0.92,
    }


@pytest.fixture()
def cycling_summary_dto_payload() -> dict[str, Any]:
    return {
        "activityId": 90002,
        "activityName": "Evening Ride",
        "activityType": {"typeKey": "cycling"},
        "summaryDTO": {
            "startTimeLocal": "2026-04-04T07:00:00",
            "distance": 20000.0,
            "duration": 3600.0,
            "averageHR": 140,
            "maxHR": 175,
            "calories": 500,
            "elevationGain": 200.0,
            "elevationLoss": 190.0,
            "averageSpeed": 5.556,
            "maxSpeed": 12.0,
            "averageBikingCadenceInRevPerMinute": 80.0,
            "averageRunningCadenceInStepsPerMinute": 160.0,
            "averagePower": 180.0,
            "maxPower": 400.0,
            "normPower": 200.0,
            "trainingStressScore": 80.0,
            "intensityFactor": 0.85,
        },
    }


@pytest.fixture()
def cycling_mixed_payload() -> dict[str, Any]:
    return {
        "activityId": 90003,
        "startTimeLocal": "2026-04-05T09:00:00",
        "activityName": "Mixed Ride",
        "activityType": {"typeKey": "cycling"},
        "maxHR": 185,
        "averagePower": 250.0,
        "summaryDTO": {
            "calories": 800,
            "elevationGain": 200.0,
            "averageSpeed": 6.0,
            "averageBikingCadenceInRevPerMinute": 82.0,
            "trainingStressScore": 90.0,
        },
    }


@pytest.fixture()
def cycling_both_cadences_payload(cycling_mixed_payload: dict[str, Any]) -> dict[str, Any]:
    return {**cycling_mixed_payload, "averageBikeCadence": 84.0}


@pytest.mark.parametrize(
    ("fixture_name", "expected"),
    [
        (
            "cycling_top_level_payload",
            (90001, "2026-04-01T08:00:00", "Morning Ride", "cycling", 50.0, 90.0, 145, 178, 850, 600.0, 580.0,
             33.3324, 54.0, None, 85.0, 210.0, 650.0, 230.0, 120.5, 0.92),
        ),
        (
            "cycling_summary_dto_payload",
            (90002, "2026-04-04T07:00:00", "Evening Ride", "cycling", 20.0, 60.0, 140, 175, 500, 200.0, 190.0,
             20.0016, 43.2, 160.0, 80.0, 180.0, 400.0, 200.0, 80.0, 0.85),
        ),
        (
            "cycling_mixed_payload",
            (90003, "2026-04-05T09:00:00", "Mixed Ride", "cycling", None, None, None, 185, 800, 200.0, None,
             21.6, None, None, 82.0, 250.0, None, None, 90.0, None),
        ),
        (
            "cycling_both_cadences_payload",
            (90003, "2026-04-05T09:00:00", "Mixed Ride", "cycling", None, None, None, 185, 800, 200.0, None,
             21.6, None, None, 84.0, 250.0, None, None, 90.0, None),
        ),
    ],
)
def test_back_compat_legacy_detail_keys(
    fixture_name: str, expected: tuple[Any, ...], request: pytest.FixtureRequest
) -> None:
    """The serialized row keeps every legacy detail key's value (in _LEGACY_DETAIL_KEYS order)."""
    row = serialize_activity_detail(request.getfixturevalue(fixture_name))[0]
    for key, value in zip(_LEGACY_DETAIL_KEYS, expected, strict=True):
        assert row[key] == (pytest.approx(value) if isinstance(value, float) else value), key


def test_resolve_with_summary_dto_none_walks_activity(
    cycling_summary_dto_payload: dict[str, Any],
) -> None:
    """resolve() works without a separate summary_dto arg (paths walk activity)."""
    entry = REGISTRY["norm_power_w"]
    assert resolve(entry, cycling_summary_dto_payload) == 200
    assert resolve(entry, cycling_summary_dto_payload, None) == 200


def test_legacy_detail_keys_keep_legacy_positions() -> None:
    """Legacy column positions must be preserved (no reordering, only appending)."""
    assert COLUMNS_ACTIVITY_DETAIL[: len(_LEGACY_DETAIL_KEYS)] == _LEGACY_DETAIL_KEYS
