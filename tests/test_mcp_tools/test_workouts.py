"""Workout MCP tool tests."""
from __future__ import annotations

from typing import Any

import pytest

from tests.helpers import require_mcp

require_mcp()

from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from garmin_cli.exceptions import GarminCliError  # noqa: E402
from garmin_cli.mcp_server import create_mcp_server  # noqa: E402
from garmin_cli.mcp_tools import workouts as workout_tools  # noqa: E402
from tests.test_mcp_tools.support import _call, _config  # noqa: E402


class TestWorkoutTools:

    def test_workout_list(self, mocker: Any) -> None:

        mocker.patch("garmin_cli.mcp_tools._shared.ensure_authenticated")
        mocker.patch("garmin_cli.mcp_tools.workouts.list_workouts", return_value=[{"workoutId": 1, "workoutName": "Easy Run", "sportType": {"sportTypeKey": "running"}, "estimatedDurationInSecs": 1800}])
        server = create_mcp_server(_config())
        result = _call(server, "workout_list", {"limit": 10})
        assert result["count"] == 1
        assert result["rows"][0]["name"] == "Easy Run"

    def test_workout_get(self, mocker: Any) -> None:

        mocker.patch("garmin_cli.mcp_tools._shared.ensure_authenticated")
        mocker.patch("garmin_cli.mcp_tools.workouts.get_workout", return_value={"workoutId": 1, "workoutName": "Easy Run", "sportType": {"sportTypeKey": "running"}, "estimatedDurationInSecs": 1800, "workoutSegments": []})
        server = create_mcp_server(_config())
        result = _call(server, "workout_get", {"workout_id": 1})
        assert result["count"] == 1

    def test_workout_calendar(self, mocker: Any) -> None:

        mocker.patch("garmin_cli.mcp_tools._shared.ensure_authenticated")
        mocker.patch("garmin_cli.mcp_tools.workouts.get_calendar_range", return_value=[{"date": "2026-01-01", "workoutId": 1, "title": "Easy Run", "workoutTypeKey": "running", "durationInSeconds": 1800}])
        server = create_mcp_server(_config())
        result = _call(server, "workout_calendar", {"start_date": "2026-01-01", "end_date": "2026-01-07"})
        assert result["count"] == 1


_VALID_WORKOUT = {
    "name": "Easy Run",
    "sport": "running",
    "steps": [
        {
            "type": "interval",
            "duration": {"type": "time", "value": 1800},
            "target": {"type": "no.target"},
        }
    ],
}


class TestMcpWorkoutCreate:
    def test_live_create_happy_path(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        create = mocker.patch(
            "garmin_cli.mcp_tools.workouts.create_workout",
            return_value={"workoutId": 12345, "workoutName": "Easy Run"},
        )
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        result = _call(server, "workout_create", {"workout": dict(_VALID_WORKOUT)})

        assert result["count"] == 1
        row = result["rows"][0]
        assert row == {"ok": True, "action": "created", "workout_id": 12345}
        create.assert_called_once()
        log.assert_called_once()
        event = log.call_args.args[0]
        assert event.tool == "workout_create"
        assert event.outcome == "success"
        assert event.dry_run is False
        assert event.workout_id == 12345
        assert event.name_len == len("Easy Run")

    def test_dry_run_skips_garmin_and_auth(self, mocker: Any) -> None:
        auth = mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        create = mocker.patch("garmin_cli.mcp_tools.workouts.create_workout")
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        result = _call(
            server,
            "workout_create",
            {"workout": dict(_VALID_WORKOUT), "dry_run": True},
        )

        assert result["count"] == 1
        row = result["rows"][0]
        assert row["ok"] is True
        assert row["dry_run"] is True
        assert row["validation_report"] == {"ok": True}
        assert "wire_payload" in row
        assert row["wire_payload"]["workoutName"] == "Easy Run"
        # The load-bearing safety contract: dry-run never touches Garmin or auth.
        auth.assert_not_called()
        create.assert_not_called()
        event = log.call_args.args[0]
        assert event.outcome == "dry-run"
        assert event.dry_run is True

    def test_dry_run_accepts_custom_watt_range_and_rejects_zone_mix(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())
        step = {"type": "interval", "duration": {"type": "time", "value": 600}}

        ok = _call(server, "workout_create", {"workout": {
            "name": "SST", "sport": "cycling", "steps": [{**step, "target": {"type": "power.zone", "min": 240, "max": 260}}],
        }, "dry_run": True})["rows"][0]
        mixed = _call(server, "workout_create", {"workout": {
            "name": "SST", "sport": "cycling", "steps": [{**step, "target": {"type": "power.zone", "zone": 3, "min": 240, "max": 260}}],
        }, "dry_run": True})["rows"][0]

        wire_step = ok["wire_payload"]["workoutSegments"][0]["workoutSteps"][0]
        assert wire_step["targetType"]["workoutTargetTypeKey"] == "power.3s"
        assert (wire_step["targetValueOne"], wire_step["targetValueTwo"], wire_step["zoneNumber"]) == (240, 260, None)
        assert mixed["ok"] is False
        assert any("either 'zone' or 'min'/'max'" in error for error in mixed["errors"])

    @pytest.mark.parametrize("extra", [{}, {"dry_run": True}], ids=["live", "dry-run"])
    def test_validation_error_returns_envelope(self, mocker: Any, extra: dict[str, Any]) -> None:
        auth = mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        create = mocker.patch("garmin_cli.mcp_tools.workouts.create_workout")
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        bad = {"name": "x", "sport": "running", "steps": []}  # empty steps
        result = _call(server, "workout_create", {"workout": bad, **extra})

        row = result["rows"][0]
        assert row["ok"] is False
        assert row["error_code"] == "INVALID_INPUT"
        assert isinstance(row["errors"], list)
        assert any("steps" in e for e in row["errors"])
        auth.assert_not_called()
        create.assert_not_called()
        event = log.call_args.args[0]
        assert event.outcome == "failed-validation"
        assert event.errors_count == len(row["errors"])

    def test_validation_warmupp_typo(self, mocker: Any) -> None:
        """A step with type='warmupp' is rejected by the input schema, naming the path."""
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        create = mocker.patch("garmin_cli.mcp_tools.workouts.create_workout")
        mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        bad = {
            "name": "Easy Run",
            "sport": "running",
            "steps": [
                {
                    "type": "warmupp",
                    "duration": {"type": "time", "value": 600},
                    "target": {"type": "no.target"},
                }
            ],
        }
        with pytest.raises(ToolError, match=r"workout\.steps\.0\.type(.|\n)*Input should be 'warmup'"):
            _call(server, "workout_create", {"workout": bad})
        create.assert_not_called()


class TestMcpWorkoutSchedule:

    def test_happy_path(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch("garmin_cli.services.schedule_writes.get_calendar_range", return_value=[])
        mocker.patch(
            "garmin_cli.services.workouts.schedule_workout",
            return_value={"workoutScheduleId": 9988, "calendarDate": "2026-06-01"},
        )
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        result = _call(
            server,
            "workout_schedule",
            {"workout_id": 12345, "date": "2026-06-01"},
        )

        row = result["rows"][0]
        assert row == {
            "ok": True,
            "action": "scheduled",
            "workout_id": 12345,
            "workout_schedule_id": 9988,
            "date": "2026-06-01",
        }
        event = log.call_args.args[0]
        assert event.tool == "workout_schedule"
        assert event.outcome == "success"
        assert event.workout_id == 12345

    def test_existing_schedule_returns_no_op(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.services.schedule_writes.get_calendar_range",
            return_value=[{
                "date": "2026-06-01",
                "workoutId": 12345,
                "workoutScheduleId": 9988,
                "title": "Easy Run",
            }],
        )
        schedule = mocker.patch("garmin_cli.services.workouts.schedule_workout")
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        result = _call(
            server,
            "workout_schedule",
            {"workout_id": 12345, "date": "2026-06-01"},
        )

        assert result["rows"] == [{
            "ok": True,
            "action": "no_op",
            "workout_id": 12345,
            "workout_schedule_id": 9988,
            "date": "2026-06-01",
        }]
        schedule.assert_not_called()
        assert log.call_args.args[0].outcome == "success"

    def test_bad_date_format(self, mocker: Any) -> None:
        schedule = mocker.patch("garmin_cli.services.workouts.schedule_workout")
        server = create_mcp_server(_config())
        with pytest.raises(ToolError, match="Invalid date format"):
            _call(server, "workout_schedule", {"workout_id": 1, "date": "not-a-date"})
        schedule.assert_not_called()

    def test_upstream_not_found(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch("garmin_cli.services.schedule_writes.get_calendar_range", return_value=[])
        mocker.patch(
            "garmin_cli.services.workouts.schedule_workout",
            side_effect=GarminCliError(error="Not found.", error_code="NOT_FOUND"),
        )
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        with pytest.raises(ToolError, match="Not found"):
            _call(server, "workout_schedule", {"workout_id": 99, "date": "2026-06-01"})

        event = log.call_args.args[0]
        assert event.outcome == "failed-upstream"


_EXISTING_WORKOUT = {
    "workoutId": 42,
    "workoutName": "Old Name",
    "ownerId": 99,
    "createdDate": "2025-12-01T00:00:00",
    "atpPlanId": 7,
    "sportType": {"sportTypeId": 1, "sportTypeKey": "running"},
    "workoutSegments": [
        {
            "segmentOrder": 1,
            "sportType": {"sportTypeId": 1, "sportTypeKey": "running"},
            "workoutSteps": [],
        }
    ],
}


class TestMcpWorkoutUpdate:

    def test_dry_run_reads_but_does_not_write(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        get = mocker.patch(
            "garmin_cli.mcp_tools.workouts.get_workout",
            return_value=dict(_EXISTING_WORKOUT),
        )
        update = mocker.patch("garmin_cli.mcp_tools.workouts.update_workout")
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        result = _call(
            server,
            "workout_update",
            {"workout_id": 42, "workout": {"name": "New Name"}, "dry_run": True},
        )

        row = result["rows"][0]
        assert row["ok"] is True
        assert row["dry_run"] is True
        assert "wire_payload" in row
        assert row["wire_payload"]["workoutName"] == "New Name"
        # Lineage preserved by merge_workout_payload deepcopy.
        assert row["wire_payload"]["workoutId"] == 42
        assert row["wire_payload"]["ownerId"] == 99
        assert row["wire_payload"]["atpPlanId"] == 7
        get.assert_called_once_with(42)
        update.assert_not_called()
        event = log.call_args.args[0]
        assert event.outcome == "dry-run"
        assert event.dry_run is True

    def test_dry_run_update_with_custom_hr_range(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch("garmin_cli.mcp_tools.workouts.get_workout", return_value=dict(_EXISTING_WORKOUT))
        mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())
        steps = [{"type": "interval", "duration": {"type": "time", "value": 600},
                  "target": {"type": "heart.rate.zone", "min": 145, "max": 155}}]

        row = _call(server, "workout_update", {"workout_id": 42, "workout": {"steps": steps}, "dry_run": True})["rows"][0]

        wire_step = row["wire_payload"]["workoutSegments"][0]["workoutSteps"][0]
        assert wire_step["targetType"] == {"workoutTargetTypeId": 4, "workoutTargetTypeKey": "heart.rate.zone"}
        assert (wire_step["targetValueOne"], wire_step["targetValueTwo"], wire_step["zoneNumber"]) == (145, 155, None)

    @pytest.mark.parametrize("dry_run", [False, True])
    def test_steps_update_of_multi_segment_workout_is_rejected(self, mocker: Any, dry_run: bool) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        segments = _EXISTING_WORKOUT["workoutSegments"] * 2
        mocker.patch(
            "garmin_cli.mcp_tools.workouts.get_workout",
            return_value={**_EXISTING_WORKOUT, "workoutSegments": segments},
        )
        update = mocker.patch("garmin_cli.mcp_tools.workouts.update_workout")
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        steps = [{"type": "interval", "duration": {"type": "time", "value": 600}}]

        result = _call(
            create_mcp_server(_config()),
            "workout_update",
            {"workout_id": 42, "workout": {"steps": steps}, "dry_run": dry_run},
        )

        # A rule violation the client can correct: the documented ok=false row, not a tool error.
        row = result["rows"][0]
        assert (row["ok"], row["error_code"]) == (False, "INVALID_INPUT")
        assert "2 segments" in row["errors"][0]
        update.assert_not_called()
        assert log.call_args.args[0].outcome == "failed-validation"

    def test_live_update_calls_both_get_and_update(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.mcp_tools.workouts.get_workout",
            return_value=dict(_EXISTING_WORKOUT),
        )
        update = mocker.patch("garmin_cli.mcp_tools.workouts.update_workout")
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        result = _call(
            server,
            "workout_update",
            {"workout_id": 42, "workout": {"name": "New Name"}},
        )

        row = result["rows"][0]
        assert row == {"ok": True, "action": "updated", "workout_id": 42}
        update.assert_called_once()
        called_workout_id, called_payload = update.call_args.args
        assert called_workout_id == 42
        assert called_payload["workoutName"] == "New Name"
        assert called_payload["workoutId"] == 42
        assert called_payload["atpPlanId"] == 7
        event = log.call_args.args[0]
        assert event.outcome == "success"

    def test_conflicting_schedule_is_rejected(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.services.schedule_writes.get_calendar_range",
            return_value=[{"date": "2026-06-01", "workoutId": 98765, "workoutScheduleId": 9988}],
        )
        schedule = mocker.patch("garmin_cli.services.workouts.schedule_workout")
        server = create_mcp_server(_config())

        with pytest.raises(ToolError, match="different scheduled workout"):
            _call(server, "workout_schedule", {"workout_id": 12345, "date": "2026-06-01"})

        schedule.assert_not_called()

    def test_allow_multiple_schedules_next_to_other_workout(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.services.schedule_writes.get_calendar_range",
            return_value=[{"date": "2026-06-01", "workoutId": 98765, "workoutScheduleId": 9988}],
        )
        schedule = mocker.patch(
            "garmin_cli.services.workouts.schedule_workout", return_value={"workoutScheduleId": 9989}
        )

        result = _call(
            create_mcp_server(_config()),
            "workout_schedule",
            {"workout_id": 12345, "date": "2026-06-01", "allow_multiple": True},
        )

        assert result["rows"][0]["action"] == "scheduled"
        assert result["rows"][0]["workout_schedule_id"] == 9989
        schedule.assert_called_once()

    def test_merge_warnings_in_dry_run(self, mocker: Any) -> None:
        """When user_input contains read-only fields, merge_workout_payload
        emits a warning that surfaces in the dry-run validation_report."""
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.mcp_tools.workouts.get_workout",
            return_value=dict(_EXISTING_WORKOUT),
        )
        mocker.patch("garmin_cli.mcp_tools.workouts.update_workout")
        mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        result = _call(
            server,
            "workout_update",
            {
                "workout_id": 42,
                "workout": {"name": "New Name", "workoutId": 999},
                "dry_run": True,
            },
        )
        warnings = result["rows"][0]["validation_report"]["warnings"]
        assert any("workoutId" in w for w in warnings)

    def test_validation_error_blocks_garmin_calls(self, mocker: Any) -> None:
        auth = mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        get = mocker.patch("garmin_cli.mcp_tools.workouts.get_workout")
        update = mocker.patch("garmin_cli.mcp_tools.workouts.update_workout")
        mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        # Empty string name -- fails partial validator.
        result = _call(
            server,
            "workout_update",
            {"workout_id": 42, "workout": {"name": ""}},
        )
        row = result["rows"][0]
        assert row["ok"] is False
        assert row["error_code"] == "INVALID_INPUT"
        auth.assert_not_called()
        get.assert_not_called()
        update.assert_not_called()

    def test_get_workout_404(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.mcp_tools.workouts.get_workout",
            side_effect=GarminCliError(error="Not found.", error_code="NOT_FOUND"),
        )
        update = mocker.patch("garmin_cli.mcp_tools.workouts.update_workout")
        server = create_mcp_server(_config())

        with pytest.raises(ToolError, match="Not found"):
            _call(server, "workout_update", {"workout_id": 42, "workout": {"name": "x"}})

        update.assert_not_called()

    @pytest.mark.parametrize(
        ("error", "error_code", "outcome"),
        [
            ("Internal server error.", "SERVER_ERROR", "failed-upstream"),
            ("Token expired.", "AUTH_FAILED", "failed-auth"),
        ],
    )
    def test_update_workout_failure_during_write(
        self, mocker: Any, error: str, error_code: str, outcome: str
    ) -> None:
        """The audit outcome separates auth failures from upstream failures."""
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.mcp_tools.workouts.get_workout",
            return_value=dict(_EXISTING_WORKOUT),
        )
        mocker.patch(
            "garmin_cli.mcp_tools.workouts.update_workout",
            side_effect=GarminCliError(error=error, error_code=error_code),
        )
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        with pytest.raises(ToolError, match=error):
            _call(server, "workout_update", {"workout_id": 42, "workout": {"name": "x"}})

        event = log.call_args.args[0]
        assert event.outcome == outcome


class TestMcpWorkoutDelete:

    def test_happy_path(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        delete = mocker.patch("garmin_cli.mcp_tools.workouts.delete_workout")
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        result = _call(server, "workout_delete", {"workout_id": 12345})
        row = result["rows"][0]
        assert row == {"ok": True, "action": "deleted", "workout_id": 12345}
        delete.assert_called_once_with(12345)
        event = log.call_args.args[0]
        assert event.tool == "workout_delete"
        assert event.outcome == "success"
        assert event.workout_id == 12345


class TestMcpWorkoutUnschedule:

    def test_happy_path(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
        unschedule = mocker.patch("garmin_cli.mcp_tools.workouts.unschedule_workout")
        log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
        server = create_mcp_server(_config())

        result = _call(server, "workout_unschedule", {"schedule_id": 555})
        row = result["rows"][0]
        assert row == {"ok": True, "action": "unscheduled", "schedule_id": 555}
        unschedule.assert_called_once_with(555)
        event = log.call_args.args[0]
        assert event.tool == "workout_unschedule"
        assert event.outcome == "success"
        assert event.schedule_id == 555
        assert event.workout_id is None


@pytest.mark.parametrize(
    ("tool", "args", "writer"),
    [
        ("workout_schedule", {"workout_id": 0, "date": "2026-01-01"}, "services.workouts.schedule_workout"),
        ("workout_update", {"workout_id": 0, "workout": {"name": "x"}}, "mcp_tools.workouts.update_workout"),
        ("workout_delete", {"workout_id": -1}, "mcp_tools.workouts.delete_workout"),
        ("workout_unschedule", {"schedule_id": 0}, "mcp_tools.workouts.unschedule_workout"),
    ],
)
def test_non_positive_id_is_rejected(mocker: Any, tool: str, args: dict[str, Any], writer: str) -> None:
    write = mocker.patch(f"garmin_cli.{writer}")
    server = create_mcp_server(_config())
    with pytest.raises(ToolError, match="positive"):
        _call(server, tool, args)
    write.assert_not_called()


@pytest.mark.parametrize(
    ("tool", "args", "untouched"),
    [
        ("workout_create", {"workout": dict(_VALID_WORKOUT)}, ["mcp_tools.workouts.create_workout"]),
        ("workout_schedule", {"workout_id": 1, "date": "2026-06-01"}, ["services.workouts.schedule_workout"]),
        (
            "workout_update",
            {"workout_id": 42, "workout": {"name": "x"}},
            ["mcp_tools.workouts.get_workout", "mcp_tools.workouts.update_workout"],
        ),
        ("workout_delete", {"workout_id": 1}, ["mcp_tools.workouts.delete_workout"]),
        ("workout_unschedule", {"schedule_id": 555}, ["mcp_tools.workouts.unschedule_workout"]),
    ],
)
def test_auth_missing(mocker: Any, tool: str, args: dict[str, Any], untouched: list[str]) -> None:
    mocker.patch(
        "garmin_cli.mcp_tools.workouts.ensure_authenticated",
        side_effect=GarminCliError(error="No usable saved session", error_code="AUTH_MISSING"),
    )
    endpoints = [mocker.patch(f"garmin_cli.{name}") for name in untouched]
    log = mocker.spy(workout_tools, "_emit_write_log")
    server = create_mcp_server(_config())

    with pytest.raises(ToolError, match="garmin-cli login"):
        _call(server, tool, args)

    for endpoint in endpoints:
        endpoint.assert_not_called()
    event = log.call_args.args[0]
    assert event.outcome == "failed-auth"


@pytest.mark.parametrize(
    ("tool", "args", "endpoint", "error", "error_code", "outcome"),
    [
        ("workout_create", {"workout": dict(_VALID_WORKOUT)}, "create_workout",
         "Internal server error.", "SERVER_ERROR", "failed-upstream"),
        # Garmin returns NOT_FOUND or AUTH_FAILED for inaccessible IDs.
        ("workout_delete", {"workout_id": 999999999}, "delete_workout",
         "Inaccessible.", "NOT_FOUND", "failed-upstream"),
        ("workout_delete", {"workout_id": 999999999}, "delete_workout",
         "Inaccessible.", "AUTH_FAILED", "failed-auth"),
        ("workout_unschedule", {"schedule_id": 999}, "unschedule_workout",
         "Not found.", "NOT_FOUND", "failed-upstream"),
    ],
)
def test_upstream_failure(
    mocker: Any, tool: str, args: dict[str, Any], endpoint: str, error: str, error_code: str, outcome: str
) -> None:
    mocker.patch("garmin_cli.mcp_tools.workouts.ensure_authenticated")
    mocker.patch(
        f"garmin_cli.mcp_tools.workouts.{endpoint}",
        side_effect=GarminCliError(error=error, error_code=error_code),
    )
    log = mocker.patch("garmin_cli.mcp_tools.workouts._emit_write_log")
    server = create_mcp_server(_config())

    with pytest.raises(ToolError, match=error):
        _call(server, tool, args)

    event = log.call_args.args[0]
    assert event.outcome == outcome
