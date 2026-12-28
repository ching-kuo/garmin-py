"""Tests for garmin_cli.workout_schema.validate_workout_input."""
from __future__ import annotations

import pytest

from garmin_cli.workout_schema import END_CONDITIONS, SPORT_TYPES, validate_workout_input


def _minimal_workout() -> dict:
    return {
        "name": "Morning Run",
        "sport": "running",
        "steps": [
            {
                "type": "interval",
                "duration": {"type": "time", "value": 300},
            }
        ],
    }


class TestValidateWorkoutInput:

    def test_valid_minimal_workout_no_errors(self) -> None:
        errors = validate_workout_input(_minimal_workout())
        assert errors == []

    @pytest.mark.parametrize(
        ("field", "message"),
        [("name", "'name' is required"), ("sport", "'sport' is required"), ("steps", "'steps' is required")],
    )
    def test_missing_top_level_field_returns_error(self, field: str, message: str) -> None:
        data = _minimal_workout()
        del data[field]
        errors = validate_workout_input(data)
        assert any(message in error for error in errors), errors

    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [
            pytest.param("name", "", "'name' must be a non-empty string", id="empty-name"),
            pytest.param("name", "x" * 257, "'name' must be at most 256 characters", id="name-too-long"),
            pytest.param("sport", "skydiving", "'sport' 'skydiving' is invalid", id="invalid-sport"),
            pytest.param("sport", ["running"], "'sport' <list> is invalid; must be one of", id="list-sport"),
            pytest.param("sport", {"a": 1}, "'sport' <dict> is invalid; must be one of", id="dict-sport"),
            pytest.param("steps", [], "'steps' must be a non-empty list", id="empty-steps"),
        ],
    )
    def test_invalid_top_level_field_returns_error(self, field: str, value: object, message: str) -> None:
        errors = validate_workout_input({**_minimal_workout(), field: value})
        assert any(message in error for error in errors), errors

    @pytest.mark.parametrize(
        "sport",
        [
            "running",
            "cycling",
            "swimming",
            "cardio_training",
            "mobility",
            "multi_sport",
            "other",
        ],
    )
    def test_valid_all_sports(self, sport: str) -> None:
        data = {**_minimal_workout(), "sport": sport}
        errors = validate_workout_input(data)
        assert errors == [], f"Expected no errors for sport={sport!r}, got: {errors}"

    @pytest.mark.parametrize(
        ("sport", "stored_as", "use"),
        [
            ("walking", "swimming", "other"),
            ("hiking", "yoga", "other"),
            ("fitness_equipment", "cardio_training", "cardio_training"),
        ],
    )
    @pytest.mark.parametrize("partial", [False, True])
    def test_sports_garmin_cannot_store_are_rejected(self, sport: str, stored_as: str, use: str, partial: bool) -> None:
        data = {"sport": sport} if partial else {**_minimal_workout(), "sport": sport}
        (error,) = validate_workout_input(data, partial=partial)
        assert sport in error
        assert f"stores it as {stored_as}" in error
        assert f"use '{use}'" in error

    @pytest.mark.parametrize("sport", SPORT_TYPES)
    def test_sport_ids_match_garmin_catalog(self, sport: str) -> None:
        # garminconnect's table agrees with the live /workout-service/workout/types
        # catalog (probed 2026-12-25).
        from garminconnect.workout import SportType

        assert SPORT_TYPES[sport] == getattr(SportType, sport.upper())

    @pytest.mark.parametrize(
        "step_type",
        ["warmup", "cooldown", "interval", "recovery", "rest"],
    )
    def test_valid_step_types(self, step_type: str) -> None:
        step = {"type": step_type, "duration": {"type": "time", "value": 60}}
        data = {**_minimal_workout(), "steps": [step]}
        errors = validate_workout_input(data)
        assert errors == [], f"Expected no errors for step_type={step_type!r}, got: {errors}"

    @pytest.mark.parametrize("count", [3, 99])
    def test_repeat_step_count_valid(self, count: int) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "repeat",
                    "count": count,
                    "steps": [
                        {"type": "interval", "duration": {"type": "time", "value": 60}}
                    ],
                }
            ],
        }
        errors = validate_workout_input(data)
        assert errors == []

    @pytest.mark.parametrize(
        ("step", "message"),
        [
            pytest.param(
                {"type": "sprint", "duration": {"type": "time", "value": 60}},
                "invalid step type 'sprint'",
                id="invalid-step-type",
            ),
            pytest.param({"type": "interval"}, "missing required field 'duration'", id="missing-duration"),
            pytest.param(
                {"type": "repeat", "steps": [{"type": "interval", "duration": {"type": "time", "value": 60}}]},
                "missing required field 'count'",
                id="repeat-missing-count",
            ),
            pytest.param(
                {"type": "repeat", "count": 0, "steps": [{"type": "interval", "duration": {"type": "time", "value": 60}}]},
                "between 1 and 99, got 0",
                id="repeat-count-0",
            ),
            pytest.param(
                {"type": "repeat", "count": 100, "steps": [{"type": "interval", "duration": {"type": "time", "value": 60}}]},
                "between 1 and 99, got 100",
                id="repeat-count-100",
            ),
            pytest.param({"type": "repeat", "count": 3}, "missing required field 'steps'", id="repeat-missing-steps"),
            pytest.param(
                {"type": "interval", "duration": {"type": "laps", "value": 2}},
                "duration type 'laps' invalid",
                id="invalid-duration-type",
            ),
            pytest.param(
                {"type": "interval", "duration": {"type": "time"}},
                "duration missing required field 'value'",
                id="duration-missing-value",
            ),
            pytest.param(
                {
                    "type": "interval",
                    "duration": {"type": "time", "value": 300},
                    "target": {"type": "invalid.target.type"},
                },
                "invalid target type 'invalid.target.type'",
                id="invalid-target-type",
            ),
            pytest.param(
                {"type": ["rest"], "duration": {"type": "time", "value": 60}},
                "invalid step type <list>",
                id="list-step-type",
            ),
            pytest.param(
                {"type": "interval", "duration": {"type": ["time"], "value": 60}},
                "duration type <list> invalid",
                id="list-duration-type",
            ),
            pytest.param(
                {"type": "interval", "duration": {"type": "time", "value": 300}, "target": {"type": ["open"]}},
                "invalid target type <list>",
                id="list-target-type",
            ),
        ],
    )
    def test_invalid_step_returns_error(self, step: dict, message: str) -> None:
        errors = validate_workout_input({**_minimal_workout(), "steps": [step]})
        assert any(message in error for error in errors), errors

    def test_shared_nested_value_gives_short_messages(self) -> None:
        # YAML anchors build this from a few lines; its repr doubles per level.
        value: list = ["x"]
        for _ in range(12):
            value = [value, value]
        duration = {"type": "time", "value": 60}
        steps = [
            {"type": value, "duration": duration},
            {"type": "interval", "duration": {**duration, "type": value}, "target": {"type": value}},
            {"type": "repeat", "count": value, "steps": [{"type": "interval", "duration": duration}]},
        ]

        lengths = [len(error) for error in validate_workout_input({"name": "W", "sport": value, "steps": steps})]

        assert len(lengths) == 5
        assert max(lengths) < 300, lengths

    @pytest.mark.parametrize("field", ["name", "sport"])
    def test_partial_mode_allows_missing_field(self, field: str) -> None:
        data = _minimal_workout()
        del data[field]
        errors = validate_workout_input(data, partial=True)
        assert errors == []

    def test_partial_mode_still_validates_present_fields(self) -> None:
        data = {**_minimal_workout(), "sport": "invalid_sport"}
        errors = validate_workout_input(data, partial=True)
        assert len(errors) >= 1

    def test_returns_multiple_errors(self) -> None:
        data = _minimal_workout()
        del data["name"]
        del data["sport"]
        errors = validate_workout_input(data)
        assert len(errors) >= 2

    @pytest.mark.parametrize("value", [True, False, 0, -1, float("inf"), float("nan"), 10**309])
    def test_duration_requires_positive_finite_non_boolean_number(self, value: object) -> None:
        data = _minimal_workout()
        data["steps"][0]["duration"]["value"] = value
        assert any("positive finite number" in error for error in validate_workout_input(data))

    @pytest.mark.parametrize(
        ("target_type", "zone"),
        [("heart.rate.zone", 0), ("heart.rate.zone", 6), ("power.zone", 0), ("power.zone", 8), ("power.zone", True)],
    )
    def test_zone_target_bounds_are_enforced(self, target_type: str, zone: object) -> None:
        data = _minimal_workout()
        data["steps"][0]["target"] = {"type": target_type, "zone": zone}
        assert any("zone" in error and "between" in error for error in validate_workout_input(data))

    @pytest.mark.parametrize(
        "target",
        [
            {"type": "speed.zone", "min": 4.0, "max": 4.0},
            {"type": "speed.zone", "min": 4.1, "max": 4.0},
            {"type": "cadence.zone", "min": -1, "max": 180},
            {"type": "cadence.zone", "min": 170, "max": float("inf")},
        ],
    )
    def test_range_target_bounds_must_be_finite_non_negative_and_ordered(self, target: dict) -> None:
        data = _minimal_workout()
        data["steps"][0]["target"] = target
        assert validate_workout_input(data)

    def test_nested_repeat_is_rejected(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [{
                "type": "repeat",
                "count": 2,
                "steps": [{
                    "type": "repeat",
                    "count": 2,
                    "steps": [{"type": "interval", "duration": {"type": "time", "value": 60}}],
                }],
            }],
        }
        assert any("nested repeat" in error for error in validate_workout_input(data))

    def test_aggregate_workout_limits_are_enforced(self) -> None:
        data = _minimal_workout()
        data["steps"] = [{
            "type": "repeat",
            "count": 99,
            "steps": [{"type": "interval", "duration": {"type": "time", "value": 1000}}],
        }]
        assert any("total duration" in error for error in validate_workout_input(data))


def test_live_verified_end_condition_ids() -> None:
    assert END_CONDITIONS["iterations"] == 7


def test_misspelled_top_level_key_is_rejected_with_allowed_keys() -> None:
    errors = validate_workout_input({"title": "New Name"}, partial=True)
    assert any("unknown key 'title'" in error and "'name'" in error for error in errors)


def test_empty_partial_update_is_rejected() -> None:
    assert any("at least one of" in error for error in validate_workout_input({}, partial=True))
    # Read-only Garmin fields alone are not an update either.
    assert any("at least one of" in error for error in validate_workout_input({"workoutId": 1}, partial=True))


def test_read_only_fields_are_tolerated_only_on_partial_update() -> None:
    assert validate_workout_input({"name": "Run", "workoutId": 1}, partial=True) == []
    data = _minimal_workout()
    data["workoutId"] = 1
    assert any("unknown key 'workoutId'" in error for error in validate_workout_input(data))


@pytest.mark.parametrize(
    ("step", "path"),
    [
        ({"type": "interval", "duration": {"type": "time", "value": 60}, "notes": "x"}, "steps[0]: unknown key 'notes'"),
        ({"type": "interval", "duration": {"type": "time", "value": 60, "units": "s"}}, "steps[0].duration: unknown key 'units'"),
        (
            {"type": "interval", "duration": {"type": "time", "value": 60}, "target": {"type": "speed.zone", "zone": 2, "min": 1, "max": 2}},
            "steps[0].target: unknown key 'zone'",
        ),
        ({"type": "repeat", "count": 2, "duration": {}, "steps": [{"type": "rest", "duration": {"type": "time", "value": 60}}]}, "steps[0]: unknown key 'duration'"),
    ],
)
def test_unknown_nested_keys_are_rejected(step: dict, path: str) -> None:
    errors = validate_workout_input({"steps": [step]}, partial=True)
    assert any(path in error for error in errors), errors


@pytest.mark.parametrize(
    "target",
    [
        {"type": "heart.rate.zone", "min": 140, "max": 155},
        {"type": "power.zone", "min": 240, "max": 260.5},
        {"type": "heart.rate.zone", "min": 40, "max": 250},
        {"type": "power.zone", "min": 1, "max": 2500},
        # Garmin's "stay below" ranges start at 0.
        {"type": "power.zone", "min": 0, "max": 150},
        {"type": "heart.rate.zone", "min": 0, "max": 130},
        {"type": "cadence.zone", "min": 170, "max": 180},
    ],
)
def test_target_ranges_are_valid(target: dict) -> None:
    data = _minimal_workout()
    data["steps"][0]["target"] = target
    assert validate_workout_input(data) == []


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ({"type": "heart.rate.zone", "min": 140}, "missing required field 'max'"),
        ({"type": "power.zone", "max": 260}, "missing required field 'min'"),
        ({"type": "heart.rate.zone", "min": -1, "max": 150}, "'min' must be non-negative"),
        ({"type": "power.zone", "min": 240, "max": 10**309}, "'max' must be a number"),
        ({"type": "power.zone", "min": 260, "max": 240}, "'min' must be less than 'max'"),
        ({"type": "power.zone", "min": 250, "max": 250}, "'min' must be less than 'max'"),
        ({"type": "heart.rate.zone", "min": 140, "max": 251}, "at most 250"),
        ({"type": "power.zone", "min": 240, "max": 2501}, "at most 2500"),
        ({"type": "power.zone", "min": "240", "max": 260}, "'min' must be a number"),
        ({"type": "heart.rate.zone", "zone": 3, "min": 140, "max": 155}, "either 'zone' or 'min'/'max'"),
        ({"type": "power.zone"}, "missing required field 'zone'"),
        ({"type": "heart.rate.zone"}, "missing required field 'zone'"),
        ({"type": "power.zone", "zone": "3"}, "'zone' must be an integer"),
        ({"type": "speed.zone", "max": 4.0}, "missing required field 'min'"),
        ({"type": "speed.zone", "min": 3.5}, "missing required field 'max'"),
        ({"type": "speed.zone", "min": "3.5", "max": 4.0}, "'min' must be a number"),
    ],
)
def test_target_errors_name_the_problem(target: dict, message: str) -> None:
    data = _minimal_workout()
    data["steps"][0]["target"] = target
    errors = validate_workout_input(data)
    assert any(message in error for error in errors), errors


@pytest.mark.parametrize(
    "target",
    [{"type": "speed.zone", "min": 3.0, "max": 10**309}, {"type": "cadence.zone", "min": -(10**309), "max": 180}],
)
def test_oversized_integers_are_validation_errors(target: dict) -> None:
    data = _minimal_workout()
    data["steps"][0]["target"] = target
    assert validate_workout_input(data)


def test_description_is_capped() -> None:
    data = _minimal_workout()
    data["description"] = "x" * 1024
    assert validate_workout_input(data) == []
    data["description"] = "x" * 1025
    assert any("at most 1024" in error for error in validate_workout_input(data))


def test_description_must_be_a_string_when_supplied() -> None:
    errors = validate_workout_input({**_minimal_workout(), "description": 5})
    assert any("'description' must be a string" in error for error in errors)
