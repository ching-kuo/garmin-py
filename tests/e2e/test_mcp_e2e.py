"""E2E tests for MCP tools against the live Garmin Connect API."""
from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from typing import Any

import pytest

from tests.helpers import require_mcp

require_mcp()

from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from tests.e2e.conftest import assert_row_has_keys  # noqa: E402


def _call_tool_json(
    mcp_server: Any,
    rate_limiter: Any,
    tool_name: str,
    args: dict[str, Any] | None = None,
    *,
    extra_delay: float = 0.0,
) -> dict[str, Any]:
    rate_limiter.wait(extra_delay)
    try:
        result = asyncio.run(mcp_server.call_tool(tool_name, args or {}))
    finally:
        rate_limiter.mark_complete()
    return json.loads(result.content[0].text)


def assert_mcp_envelope_ok(parsed: dict[str, Any]) -> None:
    assert isinstance(parsed, dict), "MCP tool response is not a dict"
    assert "count" in parsed, "Missing 'count' key in MCP response"
    assert "rows" in parsed, "Missing 'rows' key in MCP response"
    assert isinstance(parsed["count"], int), "count is not an int"
    assert isinstance(parsed["rows"], list), "rows is not a list"
    assert parsed["count"] == len(parsed["rows"]), (
        f"count mismatch: count={parsed['count']}, len(rows)={len(parsed['rows'])}"
    )


@pytest.fixture(scope="module")
def single_day_range() -> dict[str, str]:
    today = date.today()
    return {"start_date": today.isoformat(), "end_date": today.isoformat()}


@pytest.fixture(scope="module")
def recent_range() -> dict[str, str]:
    end = date.today()
    start = end - timedelta(days=6)
    return {"start_date": start.isoformat(), "end_date": end.isoformat()}


@pytest.mark.e2e
def test_health_body_battery_mcp(mcp_server_live, rate_limiter, recent_range):
    """health_body_battery rows carry start/end/max levels on Garmin's 0-100 scale."""
    parsed = _call_tool_json(mcp_server_live, rate_limiter, "health_body_battery", recent_range)
    assert_mcp_envelope_ok(parsed)
    if not parsed["rows"]:
        pytest.skip("No body battery data for the window")
    for row in parsed["rows"]:
        assert_row_has_keys(row, ["date", "start_level", "end_level", "max_level"])
        for key in ("start_level", "end_level", "max_level"):
            assert row[key] is None or 0 <= row[key] <= 100, f"{key} is outside 0-100"
        if None not in (row["start_level"], row["end_level"], row["max_level"]):
            assert row["max_level"] >= max(row["start_level"], row["end_level"])


@pytest.mark.e2e
def test_performance_race_predictions_mcp(mcp_server_live, rate_limiter):
    try:
        parsed = _call_tool_json(mcp_server_live, rate_limiter, "performance_race_predictions", {})
    except ToolError as exc:
        assert "Not found" in str(exc)
    else:
        assert_mcp_envelope_ok(parsed)
        if parsed["rows"]:
            assert_row_has_keys(parsed["rows"][0], ["race_type", "predicted_time_seconds", "distance_meters"])


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("tool", "range_fixture", "keys"),
    [
        (
            "health_daily_summary",
            "single_day_range",
            [
                "date",
                "total_steps",
                "distance_km",
                "active_kilocalories",
                "floors_ascended",
                "floors_descended",
                "moderate_intensity_minutes",
                "vigorous_intensity_minutes",
                "resting_heart_rate",
            ],
        ),
        ("health_steps", "recent_range", ["date", "total_steps", "total_distance", "step_goal"]),
        ("health_intensity_minutes", "recent_range", ["date", "moderate_value", "vigorous_value", "weekly_goal"]),
        ("performance_endurance_score", "single_day_range", ["date", "overall_score", "endurance_classification"]),
        (
            "performance_hill_score",
            "single_day_range",
            ["date", "overall_score", "endurance_score", "strength_score"],
        ),
        ("performance_ftp_history", "recent_range", ["date", "sport", "ftp_watts"]),
        ("performance_acclimation", "recent_range", ["date", "heat_acclimation_pct", "altitude_acclimation"]),
        ("performance_cycling_ability", "recent_range", ["date", "aerobic_endurance", "profile_type"]),
        ("performance_power_curve", "recent_range", ["duration_s", "power_w", "activity_id"]),
        ("performance_fastest_splits", "recent_range", ["distance_m", "time_s", "activity_id"]),
        ("device_list", None, ["device_id", "display_name", "device_type", "last_sync_time"]),
    ],
)
def test_read_tool_row_keys_mcp(request, mcp_server_live, rate_limiter, tool, range_fixture, keys):
    args = request.getfixturevalue(range_fixture) if range_fixture else {}
    parsed = _call_tool_json(mcp_server_live, rate_limiter, tool, args)
    assert_mcp_envelope_ok(parsed)
    if parsed["rows"]:
        assert_row_has_keys(parsed["rows"][0], keys)


@pytest.fixture(scope="module")
def first_activity_id(mcp_server_live, rate_limiter):
    parsed = _call_tool_json(
        mcp_server_live, rate_limiter, "activity_list", {"limit": 1},
    )
    if not parsed["rows"]:
        pytest.skip("No activities found")
    return int(parsed["rows"][0]["id"])


@pytest.mark.e2e
def test_activity_get_detail_mcp_manifest(mcp_server_live, rate_limiter, first_activity_id):
    """activity_get(detail=True) returns union schema and (when present)
    a well-formed unavailable[] manifest."""
    parsed = _call_tool_json(
        mcp_server_live, rate_limiter,
        "activity_get",
        {"activity_id": first_activity_id, "detail": True},
    )
    assert_mcp_envelope_ok(parsed)
    if not parsed["rows"]:
        pytest.skip("No detail row returned")

    row = parsed["rows"][0]
    assert_row_has_keys(
        row,
        [
            "norm_power_w", "intensity_factor", "tss",
            "avg_ground_contact_time", "avg_vertical_oscillation",
            "swolf", "total_strokes",
            "aerobic_training_effect", "anaerobic_training_effect",
        ],
    )

    type_key = (row.get("type") or "").lower()
    is_multisport = "multi" in type_key
    if not is_multisport:
        assert "unavailable" in parsed, "Detail envelope is missing the unavailable[] manifest"
    if "unavailable" in parsed:
        manifest = parsed["unavailable"]
        assert isinstance(manifest, list)
        for entry in manifest:
            assert_row_has_keys(entry, ["field", "reason"])
            assert entry["reason"] in {
                "not_applicable_to_sport", "absent_in_response",
            }
        if not is_multisport:
            assert any(
                e["reason"] == "not_applicable_to_sport" for e in manifest
            ), "Expected at least one not_applicable_to_sport entry for a sport-specific activity"


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("tool", "keys"),
    [
        ("activity_laps", ["lap_index", "duration_min", "distance_km"]),
        ("activity_hr_zones", ["zone", "zone_low_bpm", "zone_high_bpm", "minutes_in_zone"]),
    ],
)
def test_activity_row_keys_mcp(mcp_server_live, rate_limiter, first_activity_id, tool, keys):
    parsed = _call_tool_json(mcp_server_live, rate_limiter, tool, {"activity_id": first_activity_id})
    assert_mcp_envelope_ok(parsed)
    if parsed["rows"]:
        assert_row_has_keys(parsed["rows"][0], keys)


@pytest.mark.e2e
def test_activity_metrics_describe_mcp(mcp_server_live, rate_limiter, first_activity_id):
    parsed = _call_tool_json(
        mcp_server_live, rate_limiter,
        "activity_metrics_describe",
        {"activity_id": first_activity_id},
    )
    assert_mcp_envelope_ok(parsed)
    if parsed["rows"]:
        first = parsed["rows"][0]
        assert_row_has_keys(first, ["key", "unit", "metricsIndex"])
        # A descriptor row with key=None means the wire field name drifted
        # (e.g. metricDescriptorKey vs key) and rows are silently empty.
        assert first["key"] is not None, (
            "metric descriptor key is None; serializer may be reading the wrong wire field"
        )


@pytest.mark.e2e
def test_activity_detail_metrics_mcp(mcp_server_live, rate_limiter, first_activity_id):
    """activity_detail_metrics returns one row per sample keyed by metric key;
    a metrics filter (derived from activity_metrics_describe) keeps the response
    small and the row keys must match exactly that filter."""
    describe = _call_tool_json(
        mcp_server_live, rate_limiter,
        "activity_metrics_describe",
        {"activity_id": first_activity_id},
    )
    assert_mcp_envelope_ok(describe)
    keys = [row["key"] for row in describe["rows"] if row.get("key")]
    if not keys:
        pytest.skip("Activity has no detail metric stream")

    # Pick a small subset so the pivoted response stays small.
    wanted = keys[:2]
    parsed = _call_tool_json(
        mcp_server_live, rate_limiter,
        "activity_detail_metrics",
        {"activity_id": first_activity_id, "metrics": ",".join(wanted)},
    )
    assert_mcp_envelope_ok(parsed)
    if not parsed["rows"]:
        pytest.skip("Activity has a descriptor schema but no recorded samples")
    for sample in parsed["rows"]:
        assert set(sample.keys()) == set(wanted), "row keys must match the requested metrics filter"


@pytest.mark.e2e
def test_activity_laps_mcp_multisport_fan_out(mcp_server_live, rate_limiter):
    """activity_laps fans out across multisport child legs and stamps leg_index."""
    parsed = _call_tool_json(
        mcp_server_live, rate_limiter,
        "activity_list",
        {"limit": 50, "activity_type": "multi_sport"},
    )
    rows = parsed.get("rows") or []
    if not rows:
        pytest.skip("No multisport activities found in account")

    ms_id = int(rows[0]["id"])
    parsed = _call_tool_json(
        mcp_server_live, rate_limiter, "activity_laps", {"activity_id": ms_id},
    )
    assert_mcp_envelope_ok(parsed)
    if not parsed["rows"]:
        pytest.skip("Multisport parent has no lap rows from any leg")

    assert all(
        isinstance(row.get("leg_index"), int) for row in parsed["rows"]
    ), "Multisport laps must stamp integer leg_index on every row"
    leg_indices = {row["leg_index"] for row in parsed["rows"]}
    assert min(leg_indices) == 0, "leg_index is 0-based"
    assert len(leg_indices) >= 2, (
        "Expected fan-out across >=2 multisport child legs"
    )


@pytest.mark.e2e
@pytest.mark.parametrize(
    "kind,expected_sections",
    [
        ("morning", {"sleep", "hrv", "readiness", "body_battery", "planned_today"}),
        ("evening", {"steps", "intensity_minutes", "stress", "body_battery", "activities_today", "planned_tomorrow"}),
        (
            "weekly",
            {"sleep", "hrv", "stress", "steps", "resting_hr", "body_battery", "activities", "endurance_score", "race_predictions"},
        ),
    ],
)
def test_report_snapshot_mcp(mcp_server_live, rate_limiter, kind, expected_sections):
    parsed = _call_tool_json(
        mcp_server_live, rate_limiter, "report_snapshot", {"kind": kind}, extra_delay=2.0
    )
    assert parsed["kind"] == kind
    assert set(parsed["date_range"]) == {"from", "to"}
    # The section set is fixed regardless of data availability.
    assert set(parsed["sections"]) == expected_sections
    # Every section is a list; absent data shows up as an empty list + an
    # `unavailable` note rather than a missing key.
    assert all(isinstance(rows, list) for rows in parsed["sections"].values())
    noted = {entry["section"] for entry in parsed.get("unavailable", [])}
    for name, rows in parsed["sections"].items():
        if not rows:
            assert name in noted, f"empty section {name} must be listed in unavailable"
