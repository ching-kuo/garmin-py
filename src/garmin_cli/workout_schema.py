"""Constants and validation for the simplified LLM-friendly workout input schema."""
from __future__ import annotations

import math
from typing import Any, TypeGuard

# Ids per Garmin's /workout-service/workout/types catalog (live 2026-12-25),
# which garminconnect's SportType matches. Garmin stores a workout by id and
# ignores the key sent (live creates, 2026-12-26). Garmin rejected a
# multi_sport create (400).
SPORT_TYPES: dict[str, int] = {
    "running": 1,
    "cycling": 2,
    "swimming": 4,
    "multi_sport": 10,
    "cardio_training": 6,
    "other": 3,
}

# Not workout sports in that catalog: sport -> (what Garmin stored it as with
# its old id 4, 7 or 6, the sport to use instead).
_UNSTORABLE_SPORTS: dict[str, tuple[str, str]] = {
    "walking": ("swimming", "other"),
    "hiking": ("yoga", "other"),
    "fitness_equipment": ("cardio_training", "cardio_training"),
}

STEP_TYPES: dict[str, int] = {
    "warmup": 1,
    "cooldown": 2,
    "interval": 3,
    "recovery": 4,
    "rest": 5,
    "repeat": 6,
}

END_CONDITIONS: dict[str, int] = {
    "distance": 3,
    "time": 2,
    "iterations": 7,
}

# User-facing target name -> (Garmin wire key, Garmin type id), per upstream
# garminconnect TargetType and the server's workoutTargetTypes catalog.
# speed.zone is sent as pace.zone (m/s), Garmin's cadence key is "cadence",
# and Garmin has no "open" target, so it is sent as no.target.
TARGET_TYPES: dict[str, tuple[str, int]] = {
    "no.target": ("no.target", 1),
    "power.zone": ("power.zone", 2),
    "cadence.zone": ("cadence", 3),
    "heart.rate.zone": ("heart.rate.zone", 4),
    "speed.zone": ("pace.zone", 6),
    "open": ("no.target", 1),
}

_VALID_DURATION_TYPES = {"time", "distance"}

# Zone-based target types (use zoneNumber, or min/max for a custom range)
ZONE_TARGETS = frozenset({"heart.rate.zone", "power.zone"})

# Range-based target types (use targetValueOne / targetValueTwo)
RANGE_TARGETS = frozenset({"speed.zone", "cadence.zone"})

# Custom bpm / watt ranges on a zone target are sent as targetValueOne/Two with
# zoneNumber null. Live Garmin-authored custom power ranges use power.3s (id 10);
# custom HR ranges keep heart.rate.zone's TARGET_TYPES entry (2026-11-25 probe).
CUSTOM_RANGE_WIRE_TYPES: dict[str, tuple[str, int]] = {"power.zone": ("power.3s", 10)}
# Upper sanity bound and unit per custom range, to catch unit mistakes.
_CUSTOM_RANGE_LIMITS = {"heart.rate.zone": (250, "bpm"), "power.zone": (2500, "W")}


def is_custom_range(target: dict) -> bool:
    """Whether a user-facing zone target is a custom min/max range, not a zone number."""
    return target.get("type") in ZONE_TARGETS and ("min" in target or "max" in target)

WORKOUT_FIELDS = frozenset({"name", "sport", "description", "steps"})
# Garmin-owned fields: tolerated in partial updates, where the merge warns and
# keeps the existing value, but never accepted on create.
READ_ONLY_FIELDS = frozenset(
    {"workoutId", "ownerId", "createdDate", "updatedDate", "consumer", "atpPlanId"}
)
_REPEAT_STEP_FIELDS = frozenset({"type", "count", "steps"})
_STEP_FIELDS = frozenset({"type", "duration", "target"})
_DURATION_FIELDS = frozenset({"type", "value"})
# Garmin documents no workout description limit; this bounds the payload.
_MAX_DESCRIPTION_LENGTH = 1024

_ZONE_LIMITS = {
    "heart.rate.zone": 5,
    "power.zone": 7,
}

# Guardrails for payload size and accidental unit mistakes in AI-generated
# workouts. Values are deliberately generous enough for ultra-endurance plans
# while preventing a malformed repeat from producing an unbounded payload.
_MAX_EXPANDED_STEPS = 1_000
_MAX_TOTAL_DURATION_SECONDS = 86_400
_MAX_TOTAL_DISTANCE_METERS = 1_000_000


# Live calendar item types that are never workout schedules (2026-11-25 probe).
NON_SCHEDULE_ITEM_TYPES = frozenset({"activity", "weight", "nap"})


def calendar_schedule_id(item: dict) -> Any:
    """The schedule id of a raw calendar item, or None when it is not a schedule.

    A schedule names a workout (live items of every type carry ``workoutId``,
    null except on workouts) and is not a known non-schedule type; unknown
    types such as Garmin Coach sessions count. The id is ``workoutScheduleId``
    (schedule-write and legacy shapes) or else ``id`` (live calendar items).
    """
    if item.get("workoutId") is None or item.get("itemType") in NON_SCHEDULE_ITEM_TYPES:
        return None
    schedule_id = item.get("workoutScheduleId")
    return item.get("id") if schedule_id is None else schedule_id


def is_positive_id(value: object) -> TypeGuard[int]:
    """Return whether ``value`` is a positive ``int`` identifier (not ``bool``)."""
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_finite_number(value: object) -> TypeGuard[int | float]:
    """Return whether ``value`` is a finite numeric scalar (not ``bool``).

    An int too large for a float (JSON allows 10**309) is not finite here.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def unknown_key_errors(value: dict, allowed: frozenset[str], path: str) -> list[str]:
    """Name each key outside *allowed*, so a misspelling is not silently ignored."""
    where = f"{path}: " if path else ""
    return [
        f"{where}unknown key {key!r}; allowed keys: {sorted(allowed)}"
        for key in sorted(set(value) - allowed, key=str)
    ]


def _shown(value: object) -> str:
    """The repr of a scalar, else the type name: YAML anchors can make a container's repr huge."""
    return repr(value) if value is None or isinstance(value, (str, int, float)) else f"<{type(value).__name__}>"


def _validate_target(target: object, index: int, prefix: str) -> list[str]:
    errors: list[str] = []

    if not isinstance(target, dict):
        errors.append(f"{prefix}[{index}]: 'target' must be a dict")
        return errors

    target_type = target.get("type")
    if not isinstance(target_type, str) or target_type not in TARGET_TYPES:
        errors.append(
            f"{prefix}[{index}]: invalid target type {_shown(target_type)}; "
            f"must be one of {sorted(TARGET_TYPES)}"
        )
        return errors

    allowed = {"type"} | ({"zone"} if target_type in ZONE_TARGETS else set())
    allowed |= {"min", "max"} if target_type in RANGE_TARGETS | ZONE_TARGETS else set()
    errors.extend(unknown_key_errors(target, frozenset(allowed), f"{prefix}[{index}].target"))

    custom_range = is_custom_range(target)
    if custom_range and "zone" in target:
        errors.append(f"{prefix}[{index}]: target uses either 'zone' or 'min'/'max', not both")
    elif custom_range:
        errors.extend(_range_errors(target, f"{prefix}[{index}]", _CUSTOM_RANGE_LIMITS[target_type]))
    elif target_type in ZONE_TARGETS:
        zone = target.get("zone")
        if zone is None:
            errors.append(f"{prefix}[{index}]: target missing required field 'zone'")
        elif not isinstance(zone, int):
            errors.append(f"{prefix}[{index}]: target 'zone' must be an integer")
        elif isinstance(zone, bool) or not 1 <= zone <= _ZONE_LIMITS[target_type]:
            errors.append(
                f"{prefix}[{index}]: target 'zone' must be between 1 and "
                f"{_ZONE_LIMITS[target_type]}"
            )

    if target_type in RANGE_TARGETS:
        errors.extend(_range_errors(target, f"{prefix}[{index}]", None))

    return errors


def _range_errors(target: dict, where: str, limit: tuple[int, str] | None) -> list[str]:
    """Check min/max: present, finite, non-negative, ordered, and at most *limit*."""
    errors: list[str] = []
    bounds: dict[str, float] = {}
    for key in ("min", "max"):
        value = target.get(key)
        if value is None:
            errors.append(f"{where}: target missing required field '{key}'")
        elif not _is_finite_number(value):
            errors.append(f"{where}: target '{key}' must be a number")
        elif value < 0:
            errors.append(f"{where}: target '{key}' must be non-negative")
        elif limit is not None and value > limit[0]:
            errors.append(f"{where}: target '{key}' must be at most {limit[0]} {limit[1]}")
        else:
            bounds[key] = value
    if len(bounds) == 2 and bounds["min"] >= bounds["max"]:
        errors.append(f"{where}: target 'min' must be less than 'max'")
    return errors


def _validate_step(
    step: object,
    index: int,
    prefix: str,
    repeat_depth: int = 0,
) -> list[str]:
    errors: list[str] = []

    if not isinstance(step, dict):
        errors.append(f"{prefix}[{index}]: step must be a dict")
        return errors

    step_type = step.get("type")
    if not isinstance(step_type, str) or step_type not in STEP_TYPES:
        errors.append(
            f"{prefix}[{index}]: invalid step type {_shown(step_type)}; "
            f"must be one of {sorted(STEP_TYPES)}"
        )
    step_fields = _REPEAT_STEP_FIELDS if step_type == "repeat" else _STEP_FIELDS
    errors.extend(unknown_key_errors(step, step_fields, f"{prefix}[{index}]"))

    if step_type == "repeat":
        if repeat_depth:
            errors.append(f"{prefix}[{index}]: nested repeat steps are not supported")
        count = step.get("count")
        if count is None:
            errors.append(f"{prefix}[{index}]: repeat step missing required field 'count'")
        elif isinstance(count, bool) or not isinstance(count, int) or count < 1 or count > 99:
            errors.append(
                f"{prefix}[{index}]: repeat 'count' must be an integer between 1 and 99, got {_shown(count)}"
            )

        nested_steps = step.get("steps")
        if nested_steps is None:
            errors.append(f"{prefix}[{index}]: repeat step missing required field 'steps'")
        elif not isinstance(nested_steps, list) or len(nested_steps) == 0:
            errors.append(f"{prefix}[{index}]: repeat 'steps' must be a non-empty list")
        else:
            for j, nested in enumerate(nested_steps):
                errors.extend(
                    _validate_step(
                        nested,
                        j,
                        f"{prefix}[{index}].steps",
                        repeat_depth + 1,
                    )
                )
    else:
        duration = step.get("duration")
        if duration is None:
            errors.append(f"{prefix}[{index}]: non-repeat step missing required field 'duration'")
        elif isinstance(duration, dict):
            errors.extend(unknown_key_errors(duration, _DURATION_FIELDS, f"{prefix}[{index}].duration"))
            dur_type = duration.get("type")
            if not isinstance(dur_type, str) or dur_type not in _VALID_DURATION_TYPES:
                errors.append(
                    f"{prefix}[{index}]: duration type {_shown(dur_type)} invalid; "
                    f"must be one of {sorted(_VALID_DURATION_TYPES)}"
                )
            if "value" not in duration:
                errors.append(f"{prefix}[{index}]: duration missing required field 'value'")
            elif not _is_finite_number(duration["value"]) or duration["value"] <= 0:
                errors.append(
                    f"{prefix}[{index}]: duration 'value' must be a positive finite number"
                )
        else:
            errors.append(f"{prefix}[{index}]: 'duration' must be a dict")

    target = step.get("target")
    if target is not None:
        errors.extend(_validate_target(target, index, prefix))

    return errors


def _expanded_metrics(steps: list[object]) -> tuple[int, float, float]:
    """Return expanded step count, seconds, and meters for valid-shaped input."""
    count = 0
    duration_seconds = 0.0
    distance_meters = 0.0
    for step in steps:
        if not isinstance(step, dict):
            continue
        if step.get("type") == "repeat":
            nested = step.get("steps")
            multiplier = step.get("count")
            if isinstance(nested, list) and isinstance(multiplier, int) and not isinstance(multiplier, bool):
                nested_count, nested_seconds, nested_meters = _expanded_metrics(nested)
                count += nested_count * multiplier
                duration_seconds += nested_seconds * multiplier
                distance_meters += nested_meters * multiplier
            continue
        count += 1
        duration = step.get("duration")
        if not isinstance(duration, dict):
            continue
        value = duration.get("value")
        if not _is_finite_number(value) or value <= 0:
            continue
        if duration.get("type") == "time":
            duration_seconds += value
        elif duration.get("type") == "distance":
            distance_meters += value
    return count, duration_seconds, distance_meters


def validate_workout_input(data: dict, partial: bool = False, *, cap_description: bool = True) -> list[str]:
    """Validate simplified workout input.

    Args:
        data: Workout input dict.
        partial: When True, only fields present are validated (missing top-level
                 fields are not reported as errors).
        cap_description: Enforce the description length cap. Only write input
                 is capped; projections of stored Garmin workouts pass False.

    Returns:
        List of error strings. Empty list means valid.
    """
    errors = unknown_key_errors(data, (WORKOUT_FIELDS | READ_ONLY_FIELDS) if partial else WORKOUT_FIELDS, "")
    if partial and not WORKOUT_FIELDS & set(data):
        errors.append(f"update must include at least one of {sorted(WORKOUT_FIELDS)}")

    name = data.get("name")
    if not partial or "name" in data:
        if name is None:
            errors.append("'name' is required")
        elif not isinstance(name, str) or len(name) == 0:
            errors.append("'name' must be a non-empty string")
        elif len(name) > 256:
            errors.append("'name' must be at most 256 characters")

    description = data.get("description")
    if description is not None and not isinstance(description, str):
        errors.append("'description' must be a string when supplied")
    elif cap_description and description is not None and len(description) > _MAX_DESCRIPTION_LENGTH:
        errors.append(f"'description' must be at most {_MAX_DESCRIPTION_LENGTH} characters")

    sport = data.get("sport")
    if not partial or "sport" in data:
        if sport is None:
            errors.append("'sport' is required")
        elif isinstance(sport, str) and sport in _UNSTORABLE_SPORTS:
            stored_as, use = _UNSTORABLE_SPORTS[sport]
            errors.append(
                f"'sport' {sport!r} is not a Garmin workout sport (Garmin stores it as {stored_as}); use {use!r}"
            )
        elif not isinstance(sport, str) or sport not in SPORT_TYPES:
            errors.append(
                f"'sport' {_shown(sport)} is invalid; must be one of {sorted(SPORT_TYPES)}"
            )

    steps = data.get("steps")
    if not partial or "steps" in data:
        if steps is None:
            errors.append("'steps' is required")
        elif not isinstance(steps, list) or len(steps) == 0:
            errors.append("'steps' must be a non-empty list")
        else:
            for i, step in enumerate(steps):
                errors.extend(_validate_step(step, i, "steps"))
            expanded_count, total_duration, total_distance = _expanded_metrics(steps)
            if expanded_count > _MAX_EXPANDED_STEPS:
                errors.append(
                    f"expanded step count must not exceed {_MAX_EXPANDED_STEPS} (got {expanded_count})"
                )
            if total_duration > _MAX_TOTAL_DURATION_SECONDS:
                errors.append(
                    "total duration must not exceed "
                    f"{_MAX_TOTAL_DURATION_SECONDS} seconds (got {total_duration:g})"
                )
            if total_distance > _MAX_TOTAL_DISTANCE_METERS:
                errors.append(
                    "total distance must not exceed "
                    f"{_MAX_TOTAL_DISTANCE_METERS} meters (got {total_distance:g})"
                )

    return errors
