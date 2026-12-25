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


def _errors(data: dict, partial: bool = False) -> list:
    return validate_workout_input(data, partial=partial)


class TestValidateWorkoutInput:

    def test_valid_minimal_workout_no_errors(self) -> None:
        errors = _errors(_minimal_workout())
        assert errors == []

    def test_missing_name_returns_error(self) -> None:
        data = _minimal_workout()
        del data["name"]
        errors = _errors(data)
        assert len(errors) >= 1

    def test_empty_name_returns_error(self) -> None:
        data = {**_minimal_workout(), "name": ""}
        errors = _errors(data)
        assert len(errors) >= 1

    def test_name_too_long_returns_error(self) -> None:
        data = {**_minimal_workout(), "name": "x" * 257}
        errors = _errors(data)
        assert len(errors) >= 1

    def test_missing_sport_returns_error(self) -> None:
        data = _minimal_workout()
        del data["sport"]
        errors = _errors(data)
        assert len(errors) >= 1

    def test_invalid_sport_returns_error(self) -> None:
        data = {**_minimal_workout(), "sport": "skydiving"}
        errors = _errors(data)
        assert len(errors) >= 1

    @pytest.mark.parametrize(
        "sport",
        [
            "running",
            "cycling",
            "swimming",
            "walking",
            "hiking",
            "fitness_equipment",
            "multi_sport",
            "other",
        ],
    )
    def test_valid_all_sports(self, sport: str) -> None:
        data = {**_minimal_workout(), "sport": sport}
        errors = _errors(data)
        assert errors == [], f"Expected no errors for sport={sport!r}, got: {errors}"

    @pytest.mark.parametrize("sport", ["running", "cycling", "swimming", "multi_sport", "other"])
    def test_sport_ids_match_garmin_catalog(self, sport: str) -> None:
        # garminconnect's table agrees with the live /workout-service/workout/types
        # catalog (probed 2026-12-25); walking, hiking and fitness_equipment are not in it.
        from garminconnect.workout import SportType

        assert SPORT_TYPES[sport] == getattr(SportType, sport.upper())

    def test_missing_steps_returns_error(self) -> None:
        data = _minimal_workout()
        del data["steps"]
        errors = _errors(data)
        assert len(errors) >= 1

    def test_empty_steps_returns_error(self) -> None:
        data = {**_minimal_workout(), "steps": []}
        errors = _errors(data)
        assert len(errors) >= 1

    def test_invalid_step_type_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {"type": "sprint", "duration": {"type": "time", "value": 60}}
            ],
        }
        errors = _errors(data)
        assert len(errors) >= 1

    @pytest.mark.parametrize(
        "step_type",
        ["warmup", "cooldown", "interval", "recovery", "rest", "repeat"],
    )
    def test_valid_step_types(self, step_type: str) -> None:
        if step_type == "repeat":
            step = {
                "type": "repeat",
                "count": 3,
                "steps": [
                    {"type": "interval", "duration": {"type": "time", "value": 60}},
                ],
            }
        else:
            step = {"type": step_type, "duration": {"type": "time", "value": 60}}
        data = {**_minimal_workout(), "steps": [step]}
        errors = _errors(data)
        assert errors == [], f"Expected no errors for step_type={step_type!r}, got: {errors}"

    def test_step_missing_duration_returns_error(self) -> None:
        data = {**_minimal_workout(), "steps": [{"type": "interval"}]}
        errors = _errors(data)
        assert len(errors) >= 1

    def test_repeat_step_missing_count_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "repeat",
                    "steps": [
                        {"type": "interval", "duration": {"type": "time", "value": 60}}
                    ],
                }
            ],
        }
        errors = _errors(data)
        assert len(errors) >= 1

    def test_repeat_step_count_zero_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "repeat",
                    "count": 0,
                    "steps": [
                        {"type": "interval", "duration": {"type": "time", "value": 60}}
                    ],
                }
            ],
        }
        errors = _errors(data)
        assert len(errors) >= 1

    def test_repeat_step_count_100_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "repeat",
                    "count": 100,
                    "steps": [
                        {"type": "interval", "duration": {"type": "time", "value": 60}}
                    ],
                }
            ],
        }
        errors = _errors(data)
        assert len(errors) >= 1

    def test_repeat_step_count_99_valid(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "repeat",
                    "count": 99,
                    "steps": [
                        {"type": "interval", "duration": {"type": "time", "value": 60}}
                    ],
                }
            ],
        }
        errors = _errors(data)
        assert errors == []

    def test_repeat_step_missing_nested_steps_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [{"type": "repeat", "count": 3}],
        }
        errors = _errors(data)
        assert len(errors) >= 1

    def test_duration_invalid_type_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "laps", "value": 2},
                }
            ],
        }
        errors = _errors(data)
        assert len(errors) >= 1

    def test_duration_missing_value_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "time"},
                }
            ],
        }
        errors = _errors(data)
        assert len(errors) >= 1

    def test_target_invalid_type_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "time", "value": 300},
                    "target": {"type": "invalid.target.type"},
                }
            ],
        }
        errors = _errors(data)
        assert len(errors) >= 1

    def test_zone_target_missing_zone_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "time", "value": 300},
                    "target": {"type": "heart.rate.zone"},
                }
            ],
        }
        errors = _errors(data)
        assert any("missing required field 'zone'" in error for error in errors)

    def test_zone_target_non_int_zone_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "time", "value": 300},
                    "target": {"type": "power.zone", "zone": "3"},
                }
            ],
        }
        errors = _errors(data)
        assert any("'zone' must be an integer" in error for error in errors)

    def test_speed_zone_target_missing_min_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "time", "value": 300},
                    "target": {"type": "speed.zone", "max": 4.0},
                }
            ],
        }
        errors = _errors(data)
        assert any("missing required field 'min'" in error for error in errors)

    def test_speed_zone_target_missing_max_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "time", "value": 300},
                    "target": {"type": "speed.zone", "min": 3.5},
                }
            ],
        }
        errors = _errors(data)
        assert any("missing required field 'max'" in error for error in errors)

    def test_speed_zone_target_non_numeric_bound_returns_error(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "time", "value": 300},
                    "target": {"type": "speed.zone", "min": "3.5", "max": 4.0},
                }
            ],
        }
        errors = _errors(data)
        assert any("'min' must be a number" in error for error in errors)

    def test_cadence_zone_target_with_range_is_valid(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "time", "value": 300},
                    "target": {"type": "cadence.zone", "min": 170, "max": 180},
                }
            ],
        }
        errors = _errors(data)
        assert errors == []

    def test_target_defaults_to_no_target_when_absent(self) -> None:
        data = {
            **_minimal_workout(),
            "steps": [
                {
                    "type": "interval",
                    "duration": {"type": "time", "value": 300},
                }
            ],
        }
        errors = _errors(data)
        assert errors == []

    def test_partial_mode_allows_missing_name(self) -> None:
        data = _minimal_workout()
        del data["name"]
        errors = _errors(data, partial=True)
        assert errors == []

    def test_partial_mode_allows_missing_sport(self) -> None:
        data = _minimal_workout()
        del data["sport"]
        errors = _errors(data, partial=True)
        assert errors == []

    def test_partial_mode_still_validates_present_fields(self) -> None:
        data = {**_minimal_workout(), "sport": "invalid_sport"}
        errors = _errors(data, partial=True)
        assert len(errors) >= 1

    def test_returns_multiple_errors(self) -> None:
        data = _minimal_workout()
        del data["name"]
        del data["sport"]
        errors = _errors(data)
        assert len(errors) >= 2

    @pytest.mark.parametrize("value", [True, False, 0, -1, float("inf"), float("nan")])
    def test_duration_requires_positive_finite_non_boolean_number(self, value: object) -> None:
        data = _minimal_workout()
        data["steps"][0]["duration"]["value"] = value
        assert any("positive finite number" in error for error in _errors(data))

    @pytest.mark.parametrize(
        ("target_type", "zone"),
        [("heart.rate.zone", 0), ("heart.rate.zone", 6), ("power.zone", 0), ("power.zone", 8), ("power.zone", True)],
    )
    def test_zone_target_bounds_are_enforced(self, target_type: str, zone: object) -> None:
        data = _minimal_workout()
        data["steps"][0]["target"] = {"type": target_type, "zone": zone}
        assert any("zone" in error and "between" in error for error in _errors(data))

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
        assert _errors(data)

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
        assert any("nested repeat" in error for error in _errors(data))

    def test_aggregate_workout_limits_are_enforced(self) -> None:
        data = _minimal_workout()
        data["steps"] = [{
            "type": "repeat",
            "count": 99,
            "steps": [{"type": "interval", "duration": {"type": "time", "value": 1000}}],
        }]
        assert any("total duration" in error for error in _errors(data))


def test_live_verified_end_condition_ids() -> None:
    assert END_CONDITIONS["time"] == 2
    assert END_CONDITIONS["distance"] == 3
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
    ],
)
def test_custom_hr_and_power_ranges_are_valid(target: dict) -> None:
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
    ],
)
def test_custom_hr_and_power_range_errors(target: dict, message: str) -> None:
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
    data = _minimal_workout()
    data["steps"][0]["duration"]["value"] = 10**309
    assert any("positive finite number" in error for error in validate_workout_input(data))


def test_description_is_capped() -> None:
    data = _minimal_workout()
    data["description"] = "x" * 1024
    assert validate_workout_input(data) == []
    data["description"] = "x" * 1025
    assert any("at most 1024" in error for error in validate_workout_input(data))


def test_description_must_be_a_string_when_supplied() -> None:
    errors = validate_workout_input(
        {
            "name": "Run",
            "sport": "running",
            "description": 5,
            "steps": [{"type": "interval", "duration": {"type": "time", "value": 300}}],
        }
    )
    assert any("'description' must be a string" in error for error in errors)
