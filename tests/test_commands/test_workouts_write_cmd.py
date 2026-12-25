"""CLI integration tests for workout write commands: create, update, delete, schedule."""
from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest
from click.testing import CliRunner

from garmin_cli.cli import cli
from garmin_cli.exceptions import GarminCliError


# ---------------------------------------------------------------------------
# Shared fixtures and helpers
# ---------------------------------------------------------------------------

_SAMPLE_WORKOUT_PAYLOAD: dict = {
    "name": "Morning Run",
    "sport": "running",
    "steps": [
        {
            "type": "warmup",
            "duration": {"type": "time", "value": 300},
        }
    ],
}

_SAMPLE_CREATED_WORKOUT: dict = {
    "workoutId": 12345,
    "workoutName": "Morning Run",
    "sportType": {"sportTypeId": 1, "sportTypeKey": "running"},
    "workoutSegments": [],
}

_SAMPLE_EXISTING_WORKOUT: dict = {
    "workoutId": 12345,
    "ownerId": 9999,
    "workoutName": "Old Name",
    "sportType": {"sportTypeId": 1, "sportTypeKey": "running"},
    "workoutSegments": [],
}

_SAMPLE_SCHEDULE_RESPONSE: dict = {
    "workoutScheduleId": 555,
    "calendarDate": "2026-04-01",
    "workoutId": 12345,
}


# ---------------------------------------------------------------------------
# workout create command
# ---------------------------------------------------------------------------

class TestWorkoutCreateCommand:

    def test_create_dry_run_shows_payload_without_auth_or_write(
        self, mocker: Any, tmp_path: Any
    ) -> None:
        auth = mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        create = mocker.patch("garmin_cli.commands.workouts.create_workout")
        f = tmp_path / "workout.json"
        f.write_text(json.dumps(_SAMPLE_WORKOUT_PAYLOAD))
        result = CliRunner(mix_stderr=False).invoke(
            cli, ["workout", "create", str(f), "--dry-run", "--json"]
        )
        assert result.exit_code == 0, result.stderr
        row = json.loads(result.stdout)["data"][0]
        assert row["dry_run"] is True
        assert row["wire_payload"]["workoutName"] == "Morning Run"
        auth.assert_not_called()
        create.assert_not_called()

    def test_create_dry_run_plain_text_prints_payload(self, mocker: Any, tmp_path: Any) -> None:
        create = mocker.patch("garmin_cli.commands.workouts.create_workout")
        f = tmp_path / "workout.json"
        f.write_text(json.dumps(_SAMPLE_WORKOUT_PAYLOAD))
        result = CliRunner(mix_stderr=False).invoke(cli, ["workout", "create", str(f), "--dry-run"])
        assert result.exit_code == 0, result.stderr
        assert json.loads(result.stdout)["workoutName"] == "Morning Run"
        assert "Dry run: nothing was saved" in result.stderr
        create.assert_not_called()

    @pytest.mark.parametrize(
        "args", [["workout", "create", "--dry-run"], ["workout", "update", "12345", "--dry-run"]]
    )
    def test_dry_run_rejects_csv_before_reading_input(
        self, mocker: Any, tmp_path: Any, args: list[str]
    ) -> None:
        read = mocker.patch("garmin_cli.commands.workouts.read_workout_input")
        auth = mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        result = CliRunner(mix_stderr=False).invoke(cli, [*args, "x.json", "--format", "csv"])
        assert result.exit_code == 1
        assert "--json" in result.stderr
        read.assert_not_called()
        auth.assert_not_called()

    def test_create_dry_run_rejects_invalid_input(self, mocker: Any, tmp_path: Any) -> None:
        create = mocker.patch("garmin_cli.commands.workouts.create_workout")
        f = tmp_path / "workout.json"
        f.write_text(json.dumps({"name": "x"}))
        result = CliRunner(mix_stderr=False).invoke(
            cli, ["--json", "workout", "create", str(f), "--dry-run"]
        )
        assert result.exit_code == 1
        assert json.loads(result.stdout)["error_code"] == "INVALID_INPUT"
        create.assert_not_called()

    def test_create_exit_code_0(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value=_SAMPLE_WORKOUT_PAYLOAD,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.create_workout",
            return_value=_SAMPLE_CREATED_WORKOUT,
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "workout.json"
        f.write_text(json.dumps(_SAMPLE_WORKOUT_PAYLOAD))
        result = runner.invoke(cli, ["--json", "workout", "create", str(f)])
        assert result.exit_code == 0

    def test_create_json_ok_true(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value=_SAMPLE_WORKOUT_PAYLOAD,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.create_workout",
            return_value=_SAMPLE_CREATED_WORKOUT,
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "workout.json"
        f.write_text(json.dumps(_SAMPLE_WORKOUT_PAYLOAD))
        result = runner.invoke(cli, ["--json", "workout", "create", str(f)])
        parsed = json.loads(result.output)
        assert parsed["ok"] is True

    def test_create_calls_build_garmin_payload_and_passes_result_to_create_workout(
        self, mocker: Any, tmp_path: Any
    ) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value=_SAMPLE_WORKOUT_PAYLOAD,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        garmin_shaped = {"workoutName": "Morning Run", "sportType": {"sportTypeId": 1}}
        mock_build = mocker.patch(
            "garmin_cli.commands.workouts.build_garmin_payload",
            return_value=garmin_shaped,
        )
        mock_create = mocker.patch(
            "garmin_cli.commands.workouts.create_workout",
            return_value=_SAMPLE_CREATED_WORKOUT,
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "workout.json"
        f.write_text(json.dumps(_SAMPLE_WORKOUT_PAYLOAD))
        runner.invoke(cli, ["workout", "create", str(f)])
        mock_build.assert_called_once_with(_SAMPLE_WORKOUT_PAYLOAD)
        mock_create.assert_called_once_with(garmin_shaped)

    def test_create_from_stdin(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value=_SAMPLE_WORKOUT_PAYLOAD,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.create_workout",
            return_value=_SAMPLE_CREATED_WORKOUT,
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(
            cli,
            ["--json", "workout", "create", "--stdin"],
            input=json.dumps(_SAMPLE_WORKOUT_PAYLOAD),
        )
        assert result.exit_code == 0

    @pytest.mark.parametrize("prefix", [["create"], ["update", "123"]])
    def test_file_with_stdin_rejected_before_auth(
        self, mocker: Any, tmp_path: Any, prefix: list[str]
    ) -> None:
        auth = mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        f = tmp_path / "w.json"
        f.write_text(json.dumps(_SAMPLE_WORKOUT_PAYLOAD))
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(
            cli,
            ["--json", "workout", *prefix, str(f), "--stdin"],
            input=json.dumps(_SAMPLE_WORKOUT_PAYLOAD),
        )
        assert result.exit_code == 1
        assert json.loads(result.stdout)["error_code"] == "INVALID_INPUT"
        auth.assert_not_called()

    def test_create_invalid_json_exit_1(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            side_effect=GarminCliError(error="Invalid JSON", error_code="INVALID_INPUT"),
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "bad.json"
        f.write_text("{bad json}")
        result = runner.invoke(cli, ["workout", "create", str(f)])
        assert result.exit_code == 1

    def test_create_validation_error_exit_1(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value={"name": "No Sport"},
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=["sport is required"],
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "workout.json"
        f.write_text(json.dumps({"name": "No Sport"}))
        result = runner.invoke(cli, ["workout", "create", str(f)])
        assert result.exit_code == 1

    def test_create_response_has_id(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value=_SAMPLE_WORKOUT_PAYLOAD,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.create_workout",
            return_value=_SAMPLE_CREATED_WORKOUT,
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "workout.json"
        f.write_text(json.dumps(_SAMPLE_WORKOUT_PAYLOAD))
        result = runner.invoke(cli, ["--json", "workout", "create", str(f)])
        parsed = json.loads(result.output)
        row = parsed["data"][0]
        assert "id" in row or "workoutId" in row

    def test_create_auth_failure_exit_1(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch(
            "garmin_cli.commands.workouts.ensure_authenticated",
            side_effect=GarminCliError(error="No creds", error_code="AUTH_MISSING"),
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "workout.json"
        f.write_text(json.dumps(_SAMPLE_WORKOUT_PAYLOAD))
        result = runner.invoke(cli, ["workout", "create", str(f)])
        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# workout update command
# ---------------------------------------------------------------------------

class TestWorkoutUpdateCommand:

    def test_update_dry_run_shows_merged_payload_without_write(
        self, mocker: Any, tmp_path: Any
    ) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            return_value=_SAMPLE_EXISTING_WORKOUT,
        )
        update = mocker.patch("garmin_cli.commands.workouts.update_workout")
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"name": "New Name"}))
        result = CliRunner(mix_stderr=False).invoke(
            cli, ["workout", "update", "12345", str(f), "--dry-run"]
        )
        assert result.exit_code == 0, result.stderr
        assert json.loads(result.stdout)["workoutName"] == "New Name"
        assert "Dry run" in result.stderr
        update.assert_not_called()

    def test_update_dry_run_json_matches_sdk_put_body(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            return_value={**_SAMPLE_EXISTING_WORKOUT, "workoutId": "12345"},
        )
        update = mocker.patch("garmin_cli.commands.workouts.update_workout")
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"name": "New Name"}))
        result = CliRunner(mix_stderr=False).invoke(
            cli, ["workout", "update", "12345", str(f), "--dry-run", "--json"]
        )
        assert result.exit_code == 0, result.stderr
        row = json.loads(result.stdout)["data"][0]
        assert row["dry_run"] is True
        # The SDK forces workoutId to the integer path id before the PUT.
        assert row["wire_payload"]["workoutId"] == 12345
        update.assert_not_called()

    @pytest.mark.parametrize("flags", [[], ["--dry-run"]])
    def test_update_steps_of_multi_segment_workout_is_rejected(
        self, mocker: Any, tmp_path: Any, flags: list[str]
    ) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            return_value={**_SAMPLE_EXISTING_WORKOUT, "workoutSegments": [{"segmentOrder": 1}, {"segmentOrder": 2}]},
        )
        update = mocker.patch("garmin_cli.commands.workouts.update_workout")
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"steps": _SAMPLE_WORKOUT_PAYLOAD["steps"]}))
        result = CliRunner(mix_stderr=False).invoke(cli, ["--json", "workout", "update", "12345", str(f), *flags])
        assert result.exit_code == 1
        assert "INVALID_INPUT" in result.output + result.stderr
        assert "2 segments" in result.output + result.stderr
        update.assert_not_called()

    def test_update_exit_code_0(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            return_value=_SAMPLE_EXISTING_WORKOUT,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value={"name": "New Name"},
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.merge_workout_payload",
            return_value=({**_SAMPLE_EXISTING_WORKOUT, "workoutName": "New Name"}, []),
        )
        mocker.patch(
            "garmin_cli.commands.workouts.update_workout",
            return_value=None,
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"name": "New Name"}))
        result = runner.invoke(cli, ["--json", "workout", "update", "12345", str(f)])
        assert result.exit_code == 0

    def test_update_json_ok_true(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            return_value=_SAMPLE_EXISTING_WORKOUT,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value={"name": "New Name"},
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.merge_workout_payload",
            return_value=({**_SAMPLE_EXISTING_WORKOUT, "workoutName": "New Name"}, []),
        )
        mocker.patch(
            "garmin_cli.commands.workouts.update_workout",
            return_value=None,
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"name": "New Name"}))
        result = runner.invoke(cli, ["--json", "workout", "update", "12345", str(f)])
        parsed = json.loads(result.output)
        assert parsed["ok"] is True

    def test_update_calls_get_and_update(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mock_get = mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            return_value=_SAMPLE_EXISTING_WORKOUT,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value={"name": "New Name"},
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.merge_workout_payload",
            return_value=(_SAMPLE_EXISTING_WORKOUT, []),
        )
        mock_update = mocker.patch(
            "garmin_cli.commands.workouts.update_workout",
            return_value=None,
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"name": "New Name"}))
        runner.invoke(cli, ["workout", "update", "12345", str(f)])
        mock_get.assert_called_once()
        mock_update.assert_called_once()

    def test_update_emits_warnings_to_stderr(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            return_value=_SAMPLE_EXISTING_WORKOUT,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value={"name": "New Name", "workoutId": 99},
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.merge_workout_payload",
            return_value=(_SAMPLE_EXISTING_WORKOUT, ["workoutId is read-only and was ignored"]),
        )
        mocker.patch(
            "garmin_cli.commands.workouts.update_workout",
            return_value=None,
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"name": "New Name", "workoutId": 99}))
        result = runner.invoke(cli, ["workout", "update", "12345", str(f)])
        assert "warning" in result.stderr.lower() or "ignored" in result.stderr.lower()

    def test_update_invalid_workout_id_exit_1(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"name": "New Name"}))
        result = runner.invoke(cli, ["workout", "update", "not-a-number", str(f)])
        assert result.exit_code == 1

    def test_update_not_found_exit_1(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            side_effect=GarminCliError(error="Not found", error_code="NOT_FOUND"),
        )
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value={"name": "New Name"},
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"name": "New Name"}))
        result = runner.invoke(cli, ["workout", "update", "99999", str(f)])
        assert result.exit_code == 1

    def test_update_from_file(self, mocker: Any, tmp_path: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            return_value=_SAMPLE_EXISTING_WORKOUT,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value={"name": "From File"},
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.merge_workout_payload",
            return_value=(_SAMPLE_EXISTING_WORKOUT, []),
        )
        mocker.patch(
            "garmin_cli.commands.workouts.update_workout",
            return_value=None,
        )
        runner = CliRunner(mix_stderr=False)
        f = tmp_path / "update.json"
        f.write_text(json.dumps({"name": "From File"}))
        result = runner.invoke(cli, ["--json", "workout", "update", "12345", str(f)])
        assert result.exit_code == 0

    def test_update_from_stdin(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.get_workout",
            return_value=_SAMPLE_EXISTING_WORKOUT,
        )
        mocker.patch(
            "garmin_cli.commands.workouts.read_workout_input",
            return_value={"name": "From Stdin"},
        )
        mocker.patch(
            "garmin_cli.commands.workouts.validate_workout_input",
            return_value=[],
        )
        mocker.patch(
            "garmin_cli.commands.workouts.merge_workout_payload",
            return_value=(_SAMPLE_EXISTING_WORKOUT, []),
        )
        mocker.patch(
            "garmin_cli.commands.workouts.update_workout",
            return_value=None,
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(
            cli,
            ["--json", "workout", "update", "12345", "--stdin"],
            input=json.dumps({"name": "From Stdin"}),
        )
        assert result.exit_code == 0


# ---------------------------------------------------------------------------
# workout delete command
# ---------------------------------------------------------------------------

class TestWorkoutDeleteCommand:

    def test_delete_exit_code_0_with_confirm_flag(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch("garmin_cli.commands.workouts.delete_workout", return_value=None)
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["--json", "workout", "delete", "12345", "--confirm"])
        assert result.exit_code == 0

    def test_delete_json_ok_true(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch("garmin_cli.commands.workouts.delete_workout", return_value=None)
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["--json", "workout", "delete", "12345", "--confirm"])
        parsed = json.loads(result.output)
        assert parsed["ok"] is True

    def test_delete_confirmation_prompt_shown(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands._options.stdin_is_tty", return_value=True)
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mock_delete = mocker.patch(
            "garmin_cli.commands.workouts.delete_workout", return_value=None
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "delete", "12345"], input="y\n")
        assert "Delete workout 12345?" in result.stderr
        assert result.exit_code == 0
        mock_delete.assert_called_once()

    def test_delete_aborted_on_no_confirmation(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands._options.stdin_is_tty", return_value=True)
        auth = mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mock_delete = mocker.patch(
            "garmin_cli.commands.workouts.delete_workout", return_value=None
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "delete", "12345"], input="n\n")
        assert result.exit_code == 1
        assert result.stderr.rstrip().endswith("Aborted.")
        assert mock_delete.call_count == 0
        auth.assert_not_called()

    def test_delete_json_requires_confirm_without_prompting(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands._options.stdin_is_tty", return_value=True)
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mock_delete = mocker.patch("garmin_cli.commands.workouts.delete_workout")
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["--json", "workout", "delete", "12345"], input="y\n")
        assert result.exit_code == 1
        assert json.loads(result.stdout)["error_code"] == "INVALID_INPUT"
        assert "Delete workout" not in result.stderr
        mock_delete.assert_not_called()

    def test_delete_not_found_exit_1(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.delete_workout",
            side_effect=GarminCliError(error="Not found", error_code="NOT_FOUND"),
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "delete", "99999", "--confirm"])
        assert result.exit_code == 1

    def test_delete_invalid_id_exit_1(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "delete", "not-a-number", "--confirm"])
        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# workout schedule command
# ---------------------------------------------------------------------------

class TestWorkoutScheduleCommand:

    @pytest.fixture(autouse=True)
    def _empty_calendar(self, mocker: Any) -> Any:
        return mocker.patch("garmin_cli.services.schedule_writes.get_calendar_range", return_value=[])

    def test_already_scheduled_is_no_op(self, mocker: Any, _empty_calendar: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        _empty_calendar.return_value = [
            {"id": 777, "itemType": "workout", "workoutId": 12345, "date": "2026-04-01"}
        ]
        schedule = mocker.patch("garmin_cli.services.workouts.schedule_workout")
        result = CliRunner(mix_stderr=False).invoke(
            cli, ["--json", "workout", "schedule", "12345", "2026-04-01"]
        )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["data"] == [
            {"workout_schedule_id": 777, "date": "2026-04-01", "status": "no_op"}
        ]
        schedule.assert_not_called()

    def test_date_with_other_workout_is_refused(self, mocker: Any, _empty_calendar: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        _empty_calendar.return_value = [
            {"id": 778, "itemType": "workout", "workoutId": 999, "date": "2026-04-01"}
        ]
        schedule = mocker.patch("garmin_cli.services.workouts.schedule_workout")
        result = CliRunner(mix_stderr=False).invoke(
            cli, ["--json", "workout", "schedule", "12345", "2026-04-01"]
        )
        assert result.exit_code == 1
        assert "INVALID_INPUT" in result.output + result.stderr
        schedule.assert_not_called()

    def test_allow_multiple_schedules_next_to_other_workout(self, mocker: Any, _empty_calendar: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        _empty_calendar.return_value = [
            {"id": 778, "itemType": "workout", "workoutId": 999, "date": "2026-04-01"}
        ]
        schedule = mocker.patch(
            "garmin_cli.services.workouts.schedule_workout", return_value=_SAMPLE_SCHEDULE_RESPONSE
        )
        result = CliRunner(mix_stderr=False).invoke(
            cli, ["--json", "workout", "schedule", "12345", "2026-04-01", "--allow-multiple"]
        )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["data"][0]["status"] == "scheduled"
        schedule.assert_called_once_with(12345, date(2026, 4, 1))

    def test_schedule_exit_code_0(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.services.workouts.schedule_workout",
            return_value=_SAMPLE_SCHEDULE_RESPONSE,
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["--json", "workout", "schedule", "12345", "2026-04-01"])
        assert result.exit_code == 0

    def test_schedule_json_ok_true(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.services.workouts.schedule_workout",
            return_value=_SAMPLE_SCHEDULE_RESPONSE,
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["--json", "workout", "schedule", "12345", "2026-04-01"])
        parsed = json.loads(result.output)
        assert parsed["ok"] is True

    def test_schedule_passes_correct_date(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mock_schedule = mocker.patch(
            "garmin_cli.services.workouts.schedule_workout",
            return_value=_SAMPLE_SCHEDULE_RESPONSE,
        )
        runner = CliRunner(mix_stderr=False)
        runner.invoke(cli, ["workout", "schedule", "12345", "2026-04-01"])
        mock_schedule.assert_called_once_with(12345, date(2026, 4, 1))

    def test_schedule_invalid_date_exit_1(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "schedule", "12345", "not-a-date"])
        assert result.exit_code == 1

    def test_schedule_not_found_exit_1(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.services.workouts.schedule_workout",
            side_effect=GarminCliError(error="Not found", error_code="NOT_FOUND"),
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "schedule", "99999", "2026-04-01"])
        assert result.exit_code == 1

    def test_schedule_response_has_schedule_id(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.services.workouts.schedule_workout",
            return_value=_SAMPLE_SCHEDULE_RESPONSE,
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["--json", "workout", "schedule", "12345", "2026-04-01"])
        parsed = json.loads(result.output)
        row = parsed["data"][0]
        assert row["workout_schedule_id"] == _SAMPLE_SCHEDULE_RESPONSE["workoutScheduleId"]
        assert "workoutScheduleId" not in row


# ---------------------------------------------------------------------------
# workout unschedule command
# ---------------------------------------------------------------------------

class TestWorkoutUnscheduleCommand:

    def test_unschedule_exit_code_0_with_confirm_flag(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mock_unschedule = mocker.patch(
            "garmin_cli.commands.workouts.unschedule_workout", return_value=None
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["--json", "workout", "unschedule", "555", "--confirm"])
        assert result.exit_code == 0
        mock_unschedule.assert_called_once_with("555")

    def test_unschedule_json_ok_true(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch("garmin_cli.commands.workouts.unschedule_workout", return_value=None)
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["--json", "workout", "unschedule", "555", "--confirm"])
        parsed = json.loads(result.output)
        assert parsed["ok"] is True
        assert parsed["data"][0]["status"] == "unscheduled"

    def test_unschedule_confirmation_prompt_shown(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands._options.stdin_is_tty", return_value=True)
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mock_unschedule = mocker.patch(
            "garmin_cli.commands.workouts.unschedule_workout", return_value=None
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "unschedule", "555"], input="y\n")
        assert "Unschedule workout schedule 555?" in result.stderr
        assert result.exit_code == 0
        mock_unschedule.assert_called_once()

    def test_unschedule_aborted_on_no_confirmation(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands._options.stdin_is_tty", return_value=True)
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mock_unschedule = mocker.patch(
            "garmin_cli.commands.workouts.unschedule_workout", return_value=None
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "unschedule", "555"], input="n\n")
        assert result.exit_code == 1
        assert mock_unschedule.call_count == 0

    @pytest.mark.parametrize(
        ("args", "tty"),
        [
            (["--json", "workout", "unschedule", "555"], True),
            (["workout", "unschedule", "555", "--json"], True),
            (["workout", "unschedule", "555"], False),
        ],
    )
    def test_unschedule_never_prompts_for_scripts(
        self, mocker: Any, args: list[str], tty: bool
    ) -> None:
        mocker.patch("garmin_cli.commands._options.stdin_is_tty", return_value=tty)
        auth = mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        unschedule = mocker.patch("garmin_cli.commands.workouts.unschedule_workout")
        result = CliRunner(mix_stderr=False).invoke(cli, args, input="y\n")
        assert result.exit_code == 1
        assert "Unschedule workout" not in result.stderr + result.stdout
        assert "--confirm" in result.stderr + result.stdout
        unschedule.assert_not_called()
        auth.assert_not_called()

    @pytest.mark.parametrize("flag", ["--yes", "-y"])
    def test_unschedule_yes_alias_skips_prompt(self, mocker: Any, flag: str) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        unschedule = mocker.patch("garmin_cli.commands.workouts.unschedule_workout")
        result = CliRunner(mix_stderr=False).invoke(
            cli, ["--json", "workout", "unschedule", "555", flag]
        )
        assert result.exit_code == 0
        unschedule.assert_called_once_with("555")

    def test_unschedule_not_found_exit_1(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.unschedule_workout",
            side_effect=GarminCliError(error="Not found", error_code="NOT_FOUND"),
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "unschedule", "99999", "--confirm"])
        assert result.exit_code == 1

    def test_unschedule_invalid_id_exit_1(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.commands.workouts.ensure_authenticated")
        mocker.patch(
            "garmin_cli.commands.workouts.unschedule_workout",
            side_effect=GarminCliError(
                error="scheduled_workout_id must be a valid integer",
                error_code="INVALID_INPUT",
            ),
        )
        runner = CliRunner(mix_stderr=False)
        result = runner.invoke(cli, ["workout", "unschedule", "not-a-number", "--confirm"])
        assert result.exit_code == 1
