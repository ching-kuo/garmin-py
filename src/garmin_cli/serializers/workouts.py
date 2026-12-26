"""Serializers for workout-domain Garmin Connect payloads.

Covers the workout list/get/detail surface, scheduled-calendar workouts, and
create/update mutation responses, plus their COLUMNS_* constants.
"""
from __future__ import annotations

import copy
from typing import Any

from garmin_cli.metrics import FieldEntry, FieldTable
from garmin_cli.serializers._common import (
    _coalesce,
    _get_nested,
    _listify,
    _minutes,
)
from garmin_cli.workout_schema import (
    CUSTOM_RANGE_WIRE_TYPES,
    RANGE_TARGETS,
    SPORT_TYPES,
    STEP_TYPES,
    TARGET_TYPES,
    ZONE_TARGETS,
    calendar_schedule_id,
    is_custom_range,
    validate_workout_input,
)

COLUMNS_WORKOUT = ("id", "name", "sport", "duration_min", "description")
COLUMNS_WORKOUT_DETAIL = (
    "id",
    "name",
    "sport",
    "duration_min",
    "description",
    "steps_summary",
)
COLUMNS_WORKOUT_MUTATE = ("id", "name", "sport", "duration_min", "status")


def _normalize_workout_base(workout: dict[str, Any]) -> dict[str, Any]:
    duration_seconds = _coalesce(
        workout.get("estimatedDurationInSecs"),
        workout.get("estimatedDuration"),
        workout.get("duration"),
    )
    raw_sport_type = workout.get("sportType")
    sport_type = raw_sport_type if isinstance(raw_sport_type, dict) else {}
    return {
        "id": _coalesce(workout.get("workoutId"), workout.get("id")),
        "name": _coalesce(workout.get("workoutName"), workout.get("name")),
        "sport": _coalesce(
            sport_type.get("sportTypeKey"),
            sport_type.get("displayName"),
            sport_type.get("key"),
            workout.get("sport"),
            workout.get("type"),
        ),
        "duration_min": _minutes(duration_seconds),
        "description": workout.get("description"),
    }


# Calendar items are a union of scheduled workouts, races/events, and logged
# entries; itemType + the race/event flags let coaching consumers find target
# races on the calendar.
_CALENDAR_WORKOUT_TABLE = FieldTable(
    entries=(
        FieldEntry("date", (("date",),)),
        FieldEntry("id", (("workoutId",), ("id",))),
        FieldEntry("workout_id", (("workoutId",),)),
        # Overwritten by calendar_schedule_id(), which also drops non-schedule rows.
        FieldEntry("workout_schedule_id", (("workoutScheduleId",), ("id",))),
        FieldEntry("name", (("title",),)),
        # Live calendar workout items carry only ``sportTypeKey`` (verified
        # 2026-11-09); ``workoutTypeKey`` is kept for older payloads.
        FieldEntry("type", (("workoutTypeKey",), ("sportTypeKey",))),
        FieldEntry("duration_min", (("durationInSeconds",),), _minutes),
        FieldEntry("description", (("note",),)),
        FieldEntry("item_type", (("itemType",),)),
        FieldEntry("is_race", (("isRace",),)),
        FieldEntry("primary_event", (("primaryEvent",),)),
        FieldEntry("event_time", (("eventTimeLocal",),)),
        FieldEntry("location", (("location",),)),
    ),
)
COLUMNS_CALENDAR_WORKOUT = _CALENDAR_WORKOUT_TABLE.columns


def serialize_calendar_workout(raw: Any) -> list[dict[str, Any]]:
    items = raw.get("calendarItems") if isinstance(raw, dict) else None
    dict_items = [item for item in items or [] if isinstance(item, dict)]
    rows = _CALENDAR_WORKOUT_TABLE.project_all(dict_items)
    # Live calendar items have no ``workoutScheduleId`` (verified 2026-07-27); see calendar_schedule_id.
    for item, row in zip(dict_items, rows, strict=True):
        row["workout_schedule_id"] = calendar_schedule_id(item)
    return rows


def serialize_workout_summary(raw: Any) -> list[dict[str, Any]]:
    return [_normalize_workout_base(item) for item in _listify(raw)]


def _step_type_key(step: dict[str, Any]) -> Any:
    step_type = _coalesce(
        _get_nested(step, "stepType", "stepTypeKey"),
        step.get("stepTypeKey"),
        step.get("type"),
    )
    return "repeat" if step_type == "RepeatGroupDTO" else step_type


def _target_type_key(step: dict[str, Any]) -> Any:
    target_type = step.get("targetType")
    if isinstance(target_type, dict):
        return _coalesce(
            target_type.get("workoutTargetTypeKey"),
            target_type.get("targetTypeKey"),
        )
    return _coalesce(target_type, _get_nested(step, "target", "targetType"))


# Garmin wire key -> user-facing write-schema name, for keys that differ
# (pace.zone -> speed.zone, cadence -> cadence.zone); no.target stays itself.
_TARGET_NAMES_BY_WIRE_KEY = {
    wire_key: name for name, (wire_key, _type_id) in TARGET_TYPES.items() if wire_key not in TARGET_TYPES
}
# Wire keys used only for custom ranges (power.3s -> power.zone).
_RANGE_NAMES_BY_WIRE_KEY = {wire_key: name for name, (wire_key, _type_id) in CUSTOM_RANGE_WIRE_TYPES.items()}


def _normalize_target(step: dict[str, Any]) -> dict[str, Any] | None:
    wire_type = _target_type_key(step)
    if wire_type is None:
        return None
    low = _coalesce(step.get("targetValueOne"), step.get("targetValueLow"))
    high = _coalesce(step.get("targetValueTwo"), step.get("targetValueHigh"))
    # Legacy payloads without a zoneNumber key kept the zone in targetValueOne.
    legacy_zone = "zoneNumber" not in step and high is None
    # Wire-side custom range: explicit null zone number, at least one bound.
    wire_range = not legacy_zone and step.get("zoneNumber") is None and (low is not None or high is not None)
    range_name = _RANGE_NAMES_BY_WIRE_KEY.get(wire_type) if wire_range else None
    target_type = range_name or _TARGET_NAMES_BY_WIRE_KEY.get(wire_type, wire_type)
    target: dict[str, Any] = {"type": target_type}
    if target_type in ZONE_TARGETS and not wire_range:
        target["zone"] = low if legacy_zone else step.get("zoneNumber")
    elif target_type in RANGE_TARGETS | ZONE_TARGETS:
        target["min"] = low
        target["max"] = high
        # A unit (for example percent of FTP or max HR) changes what a custom
        # bpm/watt range means; pace and cadence ranges ignore it as before.
        if target_type in ZONE_TARGETS and step.get("targetValueUnit") is not None:
            target["unit"] = step["targetValueUnit"]
    return target


def _has_secondary_target(step: dict[str, Any]) -> bool:
    secondary = step.get("secondaryTargetType")
    key = secondary.get("workoutTargetTypeKey") if isinstance(secondary, dict) else secondary
    return key not in (None, "no.target") or any(
        step.get(field) is not None
        for field in ("secondaryTargetValueOne", "secondaryTargetValueTwo", "secondaryZoneNumber")
    )


def _has_exercise(step: dict[str, Any]) -> bool:
    return bool(step.get("category") or step.get("exerciseName")) or step.get("weightValue") is not None


def _repeat_count(step: dict[str, Any]) -> Any:
    """Return a repeat group's iteration count as an ``int`` when possible.

    Garmin returns ``endConditionValue`` as a float (``4.0``) on reads, so
    prefer ``numberOfIterations`` and normalize integral floats.
    """
    count = _coalesce(step.get("numberOfIterations"), step.get("endConditionValue"))
    if isinstance(count, float) and count.is_integer():
        return int(count)
    return count


def _normalize_workout_step(step: dict[str, Any]) -> dict[str, Any]:
    """Normalize one Garmin step while retaining every original field.

    Garmin represents repeat groups as a step with nested ``workoutSteps``;
    preserving that tree prevents an update client from mistaking a repeat for
    a flat sequence. ``raw`` is intentionally retained because Garmin adds
    step variants faster than the simplified write schema can support them.
    """
    end_condition = step.get("endCondition")
    if not isinstance(end_condition, dict):
        end_condition = {}
    duration_type = _coalesce(
        step.get("durationType"),
        end_condition.get("conditionTypeKey"),
    )
    duration_value = _coalesce(step.get("durationValue"), step.get("endConditionValue"))
    nested = step.get("workoutSteps")
    nested_steps = [
        _normalize_workout_step(child)
        for child in nested
        if isinstance(child, dict)
    ] if isinstance(nested, list) else []
    target = _normalize_target(step)
    step_type = _step_type_key(step)
    result: dict[str, Any] = {
        "step_order": _coalesce(step.get("stepOrder"), step.get("order")),
        "step_type": step_type,
        "duration": {"type": duration_type, "value": duration_value},
        "target": target,
        "repeat_count": _repeat_count(step) if step_type == "repeat" else None,
        "steps": nested_steps,
        "raw": copy.deepcopy(step),
        # Compatibility keys retained for consumers of the original flattened
        # projection.
        "duration_type": duration_type,
        "duration_value": duration_value,
        "target_type": target.get("type") if target else None,
        "target_value_low": target.get("min") if target else None,
        "target_value_high": target.get("max") if target else None,
    }
    return result


_STEP_NOTE_REASON = "unsupported_step_note"
_SKIP_LAST_REST_REASON = "unsupported_skip_last_rest"
_EXERCISE_REASON = "unsupported_exercise"


def _workout_step_to_write_input(
    step: dict[str, Any], path: str, reasons: list[dict[str, str]], repeat_depth: int = 0
) -> dict[str, Any] | None:
    step_type = step.get("step_type")
    if step_type not in STEP_TYPES:
        reasons.append({"path": path, "reason": "unsupported_step_type"})
        return None
    raw = step.get("raw")
    if not isinstance(raw, dict):
        raw = {}
    if str(raw.get("description") or "").strip():
        # The write schema has no step note; a rewrite would drop it.
        reasons.append({"path": f"{path}.description", "reason": _STEP_NOTE_REASON})
    if _has_exercise(raw):
        # The write schema has no exercise or weight; a rewrite would drop them.
        reasons.append({"path": f"{path}.exercise", "reason": _EXERCISE_REASON})
    if step_type == "repeat":
        if raw.get("skipLastRestStep") is True:
            # The builder always sends False; a rewrite would add a final rest.
            reasons.append({"path": f"{path}.skip_last_rest", "reason": _SKIP_LAST_REST_REASON})
        if repeat_depth:
            reasons.append({"path": path, "reason": "nested_repeat"})
            return None
        count = step.get("repeat_count")
        if not isinstance(count, int) or isinstance(count, bool):
            reasons.append({"path": path, "reason": "invalid_repeat_count"})
            return None
        nested = step.get("steps")
        if not isinstance(nested, list) or not nested:
            reasons.append({"path": path, "reason": "repeat_missing_steps"})
            return None
        children = [
            _workout_step_to_write_input(child, f"{path}.steps[{index}]", reasons, repeat_depth + 1)
            for index, child in enumerate(nested)
        ]
        if any(child is None for child in children):
            return None
        return {"type": "repeat", "count": count, "steps": children}

    duration = step.get("duration")
    if not isinstance(duration, dict) or duration.get("type") not in {"time", "distance"}:
        reasons.append({"path": f"{path}.duration", "reason": "unsupported_duration"})
        return None
    value = duration.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        reasons.append({"path": f"{path}.duration.value", "reason": "invalid_duration"})
        return None

    if _has_secondary_target(raw):
        # The write schema has no secondary target; a rewrite would drop it.
        reasons.append({"path": f"{path}.secondary_target", "reason": "unsupported_secondary_target"})
        return None

    result: dict[str, Any] = {
        "type": step_type,
        "duration": {"type": duration["type"], "value": value},
    }
    target = step.get("target")
    if target is not None:
        if not isinstance(target, dict) or target.get("type") not in TARGET_TYPES:
            reasons.append({"path": f"{path}.target", "reason": "unsupported_target"})
            return None
        target_type = target["type"]
        simplified_target: dict[str, Any] = {"type": target_type}
        if "unit" in target:
            reasons.append({"path": f"{path}.target.unit", "reason": "unsupported_target_unit"})
            return None
        custom_range = is_custom_range(target)
        if target_type in ZONE_TARGETS and not custom_range:
            if not isinstance(target.get("zone"), int) or isinstance(target.get("zone"), bool):
                reasons.append({"path": f"{path}.target.zone", "reason": "missing_zone"})
                return None
            simplified_target["zone"] = target["zone"]
        if target_type in RANGE_TARGETS or custom_range:
            if target.get("min") is None or target.get("max") is None:
                reasons.append({"path": f"{path}.target", "reason": "missing_target_bounds"})
                return None
            simplified_target["min"] = target["min"]
            simplified_target["max"] = target["max"]
        result["target"] = simplified_target
    return result


def _write_projection(
    workout: dict[str, Any], row: dict[str, Any], ignored_reasons: tuple[str, ...]
) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    reasons: list[dict[str, str]] = []
    segments = row["segments"]
    if len(segments) != 1:
        reasons.append({"path": "segments", "reason": "multiple_segments"})
        return None, reasons
    if row.get("sport") not in SPORT_TYPES:
        reasons.append({"path": "sport", "reason": "unsupported_sport"})
    normalized_steps = segments[0]["steps"]
    steps = [
        _workout_step_to_write_input(step, f"segments[0].steps[{index}]", reasons)
        for index, step in enumerate(normalized_steps)
    ]
    reasons = [item for item in reasons if item["reason"] not in ignored_reasons]
    if reasons or any(step is None for step in steps):
        return None, reasons
    projection: dict[str, Any] = {
        "name": row.get("name"),
        "sport": row.get("sport"),
        "steps": steps,
    }
    if workout.get("description") is not None:
        projection["description"] = workout["description"]
    validation_errors = validate_workout_input(projection, cap_description=False)
    if validation_errors:
        reasons.extend(
            {"path": "write_projection", "reason": error}
            for error in validation_errors
        )
        return None, reasons
    return projection, reasons


def _legacy_flat_step(step: dict[str, Any]) -> dict[str, Any]:
    """Project the flat ``steps`` row shape kept for compatibility (documented in SKILL.md)."""
    raw = step.get("raw")
    raw_step = raw if isinstance(raw, dict) else {}
    return {
        "step_order": step.get("step_order"),
        "step_type": step.get("step_type"),
        "duration_type": step.get("duration_type"),
        "duration_value": step.get("duration_value"),
        "target_type": step.get("target_type"),
        "target_value_low": _coalesce(
            raw_step.get("targetValueOne"), raw_step.get("targetValueLow")
        ),
        "target_value_high": _coalesce(
            raw_step.get("targetValueTwo"), raw_step.get("targetValueHigh")
        ),
    }


def serialize_workout_detail(
    raw: Any, *, ignore_step_notes: bool = False, ignore_rewrite_losses: bool = False
) -> list[dict[str, Any]]:
    """Serialize one stored workout, with a write projection when it can be rewritten without loss.

    *ignore_step_notes* keeps the projection of a workout whose only loss is
    step notes. Use it only to compare the prescription, never to write back.
    *ignore_rewrite_losses* also ignores a skipped last rest and exercise or
    weight data. Use it only to read the targets: the projection may then
    describe a different workout.
    """
    ignored_reasons: tuple[str, ...] = ()
    if ignore_rewrite_losses:
        ignored_reasons = (_STEP_NOTE_REASON, _SKIP_LAST_REST_REASON, _EXERCISE_REASON)
    elif ignore_step_notes:
        ignored_reasons = (_STEP_NOTE_REASON,)
    workout = raw if isinstance(raw, dict) else {}
    row = _normalize_workout_base(workout)
    segments: list[dict[str, Any]] = []
    raw_segments = workout.get("workoutSegments")
    for segment_index, segment in enumerate(raw_segments if isinstance(raw_segments, list) else []):
        if not isinstance(segment, dict):
            continue
        sport_type = segment.get("sportType")
        segment_sport = sport_type.get("sportTypeKey") if isinstance(sport_type, dict) else None
        raw_steps = segment.get("workoutSteps")
        normalized_steps = [
            _normalize_workout_step(step)
            for step in raw_steps
            if isinstance(step, dict)
        ] if isinstance(raw_steps, list) else []
        segments.append({
            "segment_order": _coalesce(segment.get("segmentOrder"), segment_index + 1),
            "sport": segment_sport,
            "steps": normalized_steps,
            "raw": copy.deepcopy(segment),
        })
    row["segments"] = segments
    # Preserve the previous flat compatibility view. New callers should use
    # ``segments`` because flattening cannot represent repeats or multisport
    # workouts without loss.
    structured_steps = [step for segment in segments for step in segment["steps"]]
    row["steps"] = [_legacy_flat_step(step) for step in structured_steps]
    row["steps_summary"] = " > ".join(
        step_type for step in structured_steps if (step_type := step.get("step_type"))
    )
    projection, reasons = _write_projection(workout, row, ignored_reasons)
    row["write_compatible"] = projection is not None
    row["write_projection"] = projection
    row["write_incompatibilities"] = reasons
    return [row]


def serialize_workout_mutate(raw: Any, status: str) -> list[dict[str, Any]]:
    """Serialize a create/update response with a status field."""
    row = _normalize_workout_base(raw if isinstance(raw, dict) else {})
    return [{**row, "status": status}]
