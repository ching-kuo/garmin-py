"""Tests for garmin_cli.workout_builder — build_garmin_payload and merge_workout_payload."""
from __future__ import annotations

import copy

import pytest

from garmin_cli.workout_builder import build_garmin_payload, merge_workout_payload


def _running_workout(steps: list | None = None) -> dict:
    return {
        "name": "Morning Run",
        "sport": "running",
        "steps": steps
        or [
            {
                "type": "warmup",
                "duration": {"type": "time", "value": 300},
            }
        ],
    }


def _existing_workout(workout_id: int = 12345, owner_id: int = 9999) -> dict:
    return {
        "workoutId": workout_id,
        "ownerId": owner_id,
        "workoutName": "Old Name",
        "description": "Old description",
        "sportType": {"sportTypeId": 1, "sportTypeKey": "running"},
        "estimatedDurationInSecs": 1800,
        "estimatedDistanceInMeters": 5000,
        "workoutSegments": [
            {
                "segmentOrder": 1,
                "sportType": {"sportTypeId": 1, "sportTypeKey": "running"},
                "workoutSteps": [],
            }
        ],
    }


class TestBuildGarminPayload:

    def test_sets_workout_name(self) -> None:
        payload = build_garmin_payload(_running_workout())
        assert payload["workoutName"] == "Morning Run"

    def test_sets_sport_type_for_running(self) -> None:
        payload = build_garmin_payload(_running_workout())
        sport = payload["sportType"]
        assert sport["sportTypeKey"] == "running"
        assert isinstance(sport["sportTypeId"], int)

    def test_has_workout_segments(self) -> None:
        payload = build_garmin_payload(_running_workout())
        assert "workoutSegments" in payload
        assert isinstance(payload["workoutSegments"], list)
        assert len(payload["workoutSegments"]) >= 1

    def test_step_order_starts_at_1(self) -> None:
        payload = build_garmin_payload(_running_workout())
        segments = payload["workoutSegments"]
        steps = segments[0]["workoutSteps"]
        assert steps[0]["stepOrder"] == 1

    def test_warmup_step_type_id(self) -> None:
        workout = _running_workout(steps=[
            {"type": "warmup", "duration": {"type": "time", "value": 300}}
        ])
        payload = build_garmin_payload(workout)
        step = payload["workoutSegments"][0]["workoutSteps"][0]
        assert step["stepType"]["stepTypeKey"] == "warmup"
        assert step["stepType"]["stepTypeId"] == 1

    @pytest.mark.parametrize(
        ("duration_type", "value", "type_id"), [("time", 600, 2), ("distance", 1000, 3)]
    )
    def test_duration_end_condition(self, duration_type: str, value: int, type_id: int) -> None:
        workout = _running_workout(steps=[
            {"type": "interval", "duration": {"type": duration_type, "value": value}}
        ])
        payload = build_garmin_payload(workout)
        step = payload["workoutSegments"][0]["workoutSteps"][0]
        ec = step["endCondition"]
        assert ec["conditionTypeKey"] == duration_type
        assert ec["conditionTypeId"] == type_id
        assert step["endConditionValue"] == value

    @pytest.mark.parametrize(
        ("target_field", "type_id", "type_key", "extra"),
        [
            pytest.param({}, 1, "no.target", {}, id="absent"),
            pytest.param({"target": {"type": "no.target"}}, 1, "no.target", {}, id="no.target"),
            # Garmin has no "open" target; id 6 is pace.zone.
            pytest.param({"target": {"type": "open"}}, 1, "no.target", {}, id="open"),
            pytest.param(
                {"target": {"type": "heart.rate.zone", "zone": 3}}, 4, "heart.rate.zone", {"zoneNumber": 3},
                id="heart.rate.zone",
            ),
            pytest.param(
                {"target": {"type": "power.zone", "zone": 3}}, 2, "power.zone", {"zoneNumber": 3}, id="power.zone"
            ),
            # user-facing "speed.zone" maps to Garmin "pace.zone" (ID 6)
            pytest.param(
                {"target": {"type": "speed.zone", "min": 3.0, "max": 4.0}}, 6, "pace.zone",
                {"targetValueOne": 3.0, "targetValueTwo": 4.0}, id="speed.zone",
            ),
            # Garmin's catalog key for type 3 is "cadence" (no "cadence.zone").
            pytest.param(
                {"target": {"type": "cadence.zone", "min": 170, "max": 180}}, 3, "cadence",
                {"targetValueOne": 170, "targetValueTwo": 180}, id="cadence.zone",
            ),
        ],
    )
    def test_target_maps_to_wire_type(
        self, target_field: dict, type_id: int, type_key: str, extra: dict
    ) -> None:
        workout = _running_workout(steps=[
            {"type": "interval", "duration": {"type": "time", "value": 300}, **target_field}
        ])
        step = build_garmin_payload(workout)["workoutSegments"][0]["workoutSteps"][0]
        assert step["targetType"] == {"workoutTargetTypeId": type_id, "workoutTargetTypeKey": type_key}
        value_keys = ("zoneNumber", "targetValueOne", "targetValueTwo")
        assert {key: step[key] for key in value_keys if key in step} == extra

    @pytest.mark.parametrize(
        ("target", "wire_type"),
        [
            # Live custom ranges: heart.rate.zone (4) in bpm, power.3s (10) in W.
            ({"type": "heart.rate.zone", "min": 140, "max": 155}, {"workoutTargetTypeId": 4, "workoutTargetTypeKey": "heart.rate.zone"}),
            ({"type": "power.zone", "min": 106, "max": 130}, {"workoutTargetTypeId": 10, "workoutTargetTypeKey": "power.3s"}),
        ],
    )
    def test_custom_range_targets_use_target_values_with_null_zone(self, target: dict, wire_type: dict) -> None:
        payload = build_garmin_payload(_running_workout(steps=[
            {"type": "interval", "duration": {"type": "time", "value": 300}, "target": target}
        ]))
        step = payload["workoutSegments"][0]["workoutSteps"][0]
        assert step["targetType"] == wire_type
        assert (step["targetValueOne"], step["targetValueTwo"]) == (target["min"], target["max"])
        assert "zoneNumber" in step and step["zoneNumber"] is None

    @pytest.mark.parametrize(
        "target",
        [
            {"type": "heart.rate.zone", "min": 140, "max": 155},
            {"type": "power.zone", "min": 106, "max": 130},
            {"type": "power.zone", "zone": 4},
            {"type": "heart.rate.zone", "zone": 2},
        ],
    )
    def test_targets_round_trip_through_workout_detail(self, target: dict) -> None:
        from garmin_cli.serializers import serialize_workout_detail

        workout = _running_workout(steps=[
            {"type": "interval", "duration": {"type": "time", "value": 300}, "target": target}
        ])
        row = serialize_workout_detail(build_garmin_payload(workout))[0]
        assert row["segments"][0]["steps"][0]["target"] == target
        assert row["write_projection"]["steps"] == workout["steps"]

    @pytest.mark.parametrize(("interval_s", "recovery_s"), [(240, 120), (300, 90)])
    def test_repeat_step_has_fields_garmin_requires(self, interval_s: int, recovery_s: int) -> None:
        workout = _running_workout(steps=[
            {
                "type": "repeat",
                "count": 4,
                "steps": [
                    {"type": "interval", "duration": {"type": "time", "value": interval_s}},
                    {"type": "recovery", "duration": {"type": "time", "value": recovery_s}},
                ],
            }
        ])
        payload = build_garmin_payload(workout)
        step = payload["workoutSegments"][0]["workoutSteps"][0]
        assert step["type"] == "RepeatGroupDTO"
        assert len(step["workoutSteps"]) == 2
        assert step["endCondition"]["conditionTypeKey"] == "iterations"
        assert step["endConditionValue"] == 4
        assert step["stepType"] == {"stepTypeId": 6, "stepTypeKey": "repeat"}
        assert step["numberOfIterations"] == 4
        assert step["smartRepeat"] is False
        assert step["skipLastRestStep"] is False

    def test_repeat_step_count_in_end_condition(self) -> None:
        workout = _running_workout(steps=[
            {
                "type": "repeat",
                "count": 4,
                "steps": [
                    {"type": "interval", "duration": {"type": "time", "value": 300}},
                ],
            }
        ])
        payload = build_garmin_payload(workout)
        step = payload["workoutSegments"][0]["workoutSteps"][0]
        ec = step["endCondition"]
        assert ec["conditionTypeKey"] == "iterations"
        assert step["endConditionValue"] == 4

    def test_step_order_is_sequential_across_repeat_children(self) -> None:
        workout = _running_workout(steps=[
            {"type": "warmup", "duration": {"type": "time", "value": 600}},
            {
                "type": "repeat",
                "count": 4,
                "steps": [
                    {"type": "interval", "duration": {"type": "time", "value": 240}},
                    {"type": "recovery", "duration": {"type": "time", "value": 120}},
                ],
            },
            {"type": "cooldown", "duration": {"type": "time", "value": 600}},
        ])
        steps = build_garmin_payload(workout)["workoutSegments"][0]["workoutSteps"]
        repeat = steps[1]
        assert [s["stepOrder"] for s in steps] == [1, 2, 5]
        assert [c["stepOrder"] for c in repeat["workoutSteps"]] == [3, 4]
        assert repeat["childStepId"] == 1
        assert [c["childStepId"] for c in repeat["workoutSteps"]] == [1, 1]
        assert "childStepId" not in steps[0]
        assert "childStepId" not in steps[2]

    def test_each_repeat_group_gets_its_own_child_step_id(self) -> None:
        group = {
            "type": "repeat",
            "count": 2,
            "steps": [{"type": "interval", "duration": {"type": "time", "value": 60}}],
        }
        workout = _running_workout(steps=[group, copy.deepcopy(group)])
        steps = build_garmin_payload(workout)["workoutSegments"][0]["workoutSteps"]
        assert [s["stepOrder"] for s in steps] == [1, 3]
        assert [s["childStepId"] for s in steps] == [1, 2]
        assert steps[1]["workoutSteps"][0]["childStepId"] == 2

    def test_input_not_mutated(self) -> None:
        original = _running_workout()
        original_copy = copy.deepcopy(original)
        build_garmin_payload(original)
        assert original == original_copy

    def test_step_has_executable_step_dto_type(self) -> None:
        workout = _running_workout(steps=[
            {"type": "interval", "duration": {"type": "time", "value": 300}}
        ])
        payload = build_garmin_payload(workout)
        step = payload["workoutSegments"][0]["workoutSteps"][0]
        assert step["type"] == "ExecutableStepDTO"

    def test_cycling_sport_type_id(self) -> None:
        workout = {**_running_workout(), "sport": "cycling"}
        payload = build_garmin_payload(workout)
        assert payload["sportType"]["sportTypeId"] == 2

    def test_description_included_when_present(self) -> None:
        workout = {**_running_workout(), "description": "Easy recovery run"}
        payload = build_garmin_payload(workout)
        assert payload.get("description") == "Easy recovery run"

    def test_time_steps_contribute_estimated_duration(self) -> None:
        workout = _running_workout(steps=[
            {"type": "warmup", "duration": {"type": "time", "value": 300}},
            {"type": "interval", "duration": {"type": "time", "value": 600}},
        ])
        payload = build_garmin_payload(workout)
        assert payload["estimatedDurationInSecs"] == 900
        assert "estimatedDistanceInMeters" not in payload

    def test_distance_steps_contribute_estimated_distance(self) -> None:
        workout = _running_workout(steps=[
            {"type": "interval", "duration": {"type": "distance", "value": 400}},
            {"type": "interval", "duration": {"type": "distance", "value": 1000}},
        ])
        payload = build_garmin_payload(workout)
        assert payload["estimatedDistanceInMeters"] == 1400
        assert "estimatedDurationInSecs" not in payload

    def test_repeat_steps_contribute_estimated_metadata(self) -> None:
        workout = _running_workout(steps=[
            {
                "type": "repeat",
                "count": 3,
                "steps": [
                    {"type": "interval", "duration": {"type": "time", "value": 120}},
                    {"type": "interval", "duration": {"type": "distance", "value": 400}},
                ],
            }
        ])
        payload = build_garmin_payload(workout)
        assert payload["estimatedDurationInSecs"] == 360
        assert payload["estimatedDistanceInMeters"] == 1200


class TestMergeWorkoutPayload:

    @pytest.mark.parametrize(
        ("field", "value"), [("workoutId", 12345), ("ownerId", 9999), ("_unknownField", "preserved")]
    )
    def test_preserves_existing_field(self, field: str, value: object) -> None:
        existing = {**_existing_workout(), field: value}
        result, _ = merge_workout_payload(existing, {"name": "New Name"})
        assert result[field] == value

    def test_overwrites_sport_when_provided(self) -> None:
        existing = _existing_workout()
        result, _ = merge_workout_payload(existing, {"sport": "cycling"})
        assert result["sportType"]["sportTypeKey"] == "cycling"
        assert result["workoutSegments"][0]["sportType"]["sportTypeKey"] == "cycling"

    def test_preserves_multi_segment_sport_types_on_sport_only_update(self) -> None:
        existing = _existing_workout()
        existing["sportType"] = {"sportTypeId": 10, "sportTypeKey": "multi_sport"}
        existing["workoutSegments"] = [
            {
                "segmentOrder": 1,
                "sportType": {"sportTypeId": 1, "sportTypeKey": "running"},
                "workoutSteps": [],
            },
            {
                "segmentOrder": 2,
                "sportType": {"sportTypeId": 2, "sportTypeKey": "cycling"},
                "workoutSteps": [],
            },
        ]
        result, _ = merge_workout_payload(existing, {"sport": "multi_sport"})
        assert result["workoutSegments"][0]["sportType"]["sportTypeKey"] == "running"
        assert result["workoutSegments"][1]["sportType"]["sportTypeKey"] == "cycling"

    def test_overwrites_description_when_provided(self) -> None:
        existing = _existing_workout()
        result, _ = merge_workout_payload(existing, {"description": "New description"})
        assert result.get("description") == "New description"

    def test_replaces_segments_when_steps_provided(self) -> None:
        existing = _existing_workout()
        new_input = {
            "steps": [
                {"type": "interval", "duration": {"type": "time", "value": 300}}
            ]
        }
        result, _ = merge_workout_payload(existing, new_input)
        segments = result["workoutSegments"]
        assert len(segments) >= 1

    def test_recomputes_estimated_duration_when_steps_change(self) -> None:
        existing = _existing_workout()
        result, _ = merge_workout_payload(
            existing,
            {
                "steps": [
                    {"type": "interval", "duration": {"type": "time", "value": 300}},
                    {"type": "cooldown", "duration": {"type": "time", "value": 120}},
                ]
            },
        )
        assert result["estimatedDurationInSecs"] == 420
        assert "estimatedDistanceInMeters" not in result

    def test_clears_stale_distance_when_steps_change_to_time_only(self) -> None:
        existing = _existing_workout()
        result, _ = merge_workout_payload(
            existing,
            {"steps": [{"type": "interval", "duration": {"type": "time", "value": 300}}]},
        )
        assert "estimatedDistanceInMeters" not in result

    def test_recomputes_estimated_distance_when_steps_change(self) -> None:
        existing = _existing_workout()
        result, _ = merge_workout_payload(
            existing,
            {"steps": [{"type": "interval", "duration": {"type": "distance", "value": 1600}}]},
        )
        assert result["estimatedDistanceInMeters"] == 1600

    def test_preserves_existing_segments_when_no_steps(self) -> None:
        existing = _existing_workout()
        original_segments = copy.deepcopy(existing["workoutSegments"])
        result, _ = merge_workout_payload(existing, {"name": "New Name"})
        assert result["workoutSegments"] == original_segments

    def test_read_only_field_from_existing_preserved_when_user_supplies_it(self) -> None:
        existing = _existing_workout(workout_id=12345)
        # User tries to override workoutId — must be ignored, existing value preserved
        user_input = {"name": "New Name", "workoutId": 99999}
        result, warnings = merge_workout_payload(existing, user_input)
        assert result["workoutId"] == 12345
        assert len(warnings) >= 1

    def test_no_warnings_for_clean_input(self) -> None:
        existing = _existing_workout()
        user_input = {"name": "New Name", "sport": "cycling"}
        _, warnings = merge_workout_payload(existing, user_input)
        assert warnings == []

    def test_steps_update_keeps_sub_sport_outside_sport_types(self) -> None:
        existing = _existing_workout()
        trail = {"sportTypeId": 1, "sportTypeKey": "trail_running", "displayOrder": 1}
        existing["sportType"] = dict(trail)
        steps = [{"type": "interval", "duration": {"type": "time", "value": 300}}]
        result, _ = merge_workout_payload(existing, {"steps": steps})
        assert result["sportType"] == trail
        assert result["workoutSegments"][0]["sportType"] == trail

    def test_steps_update_without_stored_sport_requires_sport(self) -> None:
        import pytest

        from garmin_cli.exceptions import GarminCliError

        existing = _existing_workout()
        del existing["sportType"]
        steps = [{"type": "interval", "duration": {"type": "time", "value": 300}}]
        with pytest.raises(GarminCliError, match="include 'sport'") as excinfo:
            merge_workout_payload(existing, {"steps": steps})
        assert excinfo.value.error_code == "INVALID_INPUT"
        result, _ = merge_workout_payload(existing, {"steps": steps, "sport": "cycling"})
        assert result["workoutSegments"][0]["sportType"]["sportTypeKey"] == "cycling"

    @pytest.mark.parametrize("extra", [{}, {"sport": "running"}])
    def test_steps_update_rejects_multi_segment_workout(self, extra: dict) -> None:
        from garmin_cli.exceptions import GarminCliError

        existing = _existing_workout()
        existing["sportType"] = {"sportTypeId": 10, "sportTypeKey": "multi_sport"}
        existing["workoutSegments"] = [
            {"segmentOrder": 1, "sportType": {"sportTypeId": 1, "sportTypeKey": "running"}, "workoutSteps": []},
            {"segmentOrder": 2, "sportType": {"sportTypeId": 2, "sportTypeKey": "cycling"}, "workoutSteps": []},
        ]
        before = copy.deepcopy(existing)
        steps = [{"type": "interval", "duration": {"type": "time", "value": 300}}]
        with pytest.raises(GarminCliError, match="2 segments") as excinfo:
            merge_workout_payload(existing, {"steps": steps, **extra})
        assert excinfo.value.error_code == "INVALID_INPUT"
        assert existing == before
        # Fields other than steps stay editable, with every segment kept.
        result, _ = merge_workout_payload(existing, {"name": "Brick"})
        assert result["workoutSegments"] == before["workoutSegments"]

    def test_steps_update_replaces_the_only_segment(self) -> None:
        steps = [{"type": "interval", "duration": {"type": "time", "value": 300}}]
        result, warnings = merge_workout_payload(_existing_workout(), {"steps": steps})
        (segment,) = result["workoutSegments"]
        assert [step["endConditionValue"] for step in segment["workoutSteps"]] == [300]
        assert warnings == []

    def test_projected_steps_only_update_of_stored_fixture(self) -> None:
        import json
        from pathlib import Path

        from garmin_cli.serializers import serialize_workout_detail
        from garmin_cli.workout_schema import validate_workout_input

        fixture = Path(__file__).parent / "fixtures/backend/get_workout/get_workout__workout_id=id-a20c2562.json"
        existing = json.loads(fixture.read_text())
        # The stored sportType has a key but no id; the id is filled from SPORT_TYPES.
        update = {"steps": serialize_workout_detail(existing)[0]["write_projection"]["steps"]}
        assert validate_workout_input(update, partial=True) == []
        result, _ = merge_workout_payload(existing, update)
        assert result["sportType"] == {"sportTypeId": 1, "sportTypeKey": "running"}
        assert result["workoutSegments"][0]["sportType"] == result["sportType"]

    def test_steps_update_backfills_invalid_id_for_known_sport(self) -> None:
        steps = [{"type": "interval", "duration": {"type": "time", "value": 300}}]
        for bad_id in (0, "1", None, True):
            existing = {**_existing_workout(), "sportType": {"sportTypeId": bad_id, "sportTypeKey": "cycling"}}
            result, _ = merge_workout_payload(existing, {"steps": steps})
            assert result["sportType"] == {"sportTypeId": 2, "sportTypeKey": "cycling"}

    def test_steps_update_rejects_unusable_stored_sport(self) -> None:
        import pytest

        from garmin_cli.exceptions import GarminCliError

        steps = [{"type": "interval", "duration": {"type": "time", "value": 300}}]
        for sport_type in ({"sportTypeKey": ""}, {"sportTypeKey": "trail_running"}, {"sportTypeId": 1}):
            existing = {**_existing_workout(), "sportType": sport_type}
            with pytest.raises(GarminCliError, match="include 'sport'"):
                merge_workout_payload(existing, {"steps": steps})

    def test_overwrites_name_when_provided(self) -> None:
        existing = _existing_workout()
        result, _ = merge_workout_payload(existing, {"name": "Updated Name"})
        assert result["workoutName"] == "Updated Name"

    def test_partial_update_name_only(self) -> None:
        existing = _existing_workout()
        result, _ = merge_workout_payload(existing, {"name": "Only Name Changed"})
        assert result["workoutName"] == "Only Name Changed"
        assert result["sportType"]["sportTypeKey"] == "running"
