"""Metric registry: declarative source-of-truth for all activity metrics."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from collections.abc import Callable, Mapping

from garmin_cli.units import to_km, to_kmh, to_minutes


# Sport typeKey families. These mirror the values Garmin Connect emits in
# ``activityType.typeKey``.
RUNNING_TYPE_KEYS: frozenset[str] = frozenset({
    "running",
    "trail_running",
    "treadmill_running",
    "track_running",
    "indoor_running",
})
CYCLING_TYPE_KEYS: frozenset[str] = frozenset({
    "cycling",
    "road_biking",
    "mountain_biking",
    "gravel_cycling",
    "virtual_ride",
    "indoor_cycling",
    "ebike_mountain_biking",
    "cyclocross",
})
LAP_SWIM_TYPE_KEYS: frozenset[str] = frozenset({"lap_swimming"})
OW_SWIM_TYPE_KEYS: frozenset[str] = frozenset({"open_water_swimming", "swimming"})


@dataclass(frozen=True)
class MetricEntry:
    """Declarative definition of a single metric.

    ``key`` is the existing serializer output key (e.g. ``avg_power_w``); Garmin
    wire names live only inside ``source_paths``. ``sports=None`` marks a
    universal metric. ``formatter`` is applied only when the resolved value is
    not None.
    """

    key: str
    source_paths: tuple[tuple[str, ...], ...]
    sports: frozenset[str] | None
    formatter: Callable[[Any], Any] | None = None


def _walk(value: Any, path: tuple[str, ...]) -> Any:
    current: Any = value
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def activity_type_key(activity: Any) -> str | None:
    """Return the sport ``typeKey`` from an activity payload, or None.

    Garmin nulls the top-level ``activityType`` on some detail payloads and
    carries the real sport under ``activityTypeDTO``; both are checked so
    sport routing (lap columns, capability flags) never silently defaults.
    """
    return resolve(REGISTRY["type"], activity)


def resolve(
    entry: MetricEntry,
    activity: dict[str, Any],
    summary_dto: dict[str, Any] | None = None,
) -> Any:
    """Resolve a metric value from an activity payload.

    Walks ``entry.source_paths`` in declared precedence and returns the first
    non-None value (after applying ``entry.formatter``). When ``summary_dto`` is
    passed separately, paths beginning with ``"summaryDTO"`` are tried against
    it first so callers that have already unpacked ``summaryDTO`` need not
    re-nest it.
    """
    for path in entry.source_paths:
        if summary_dto is not None and path and path[0] == "summaryDTO":
            value = _walk(summary_dto, path[1:])
            if value is not None:
                return entry.formatter(value) if entry.formatter else value
        value = _walk(activity, path)
        if value is not None:
            return entry.formatter(value) if entry.formatter else value
    return None


def _top_or_summary(key: str) -> tuple[tuple[str, ...], ...]:
    return ((key,), ("summaryDTO", key))


_ENTRIES: tuple[MetricEntry, ...] = (
    MetricEntry(
        key="id",
        source_paths=(("activityId",),),
        sports=None,
    ),
    MetricEntry(
        key="date",
        source_paths=_top_or_summary("startTimeLocal"),
        sports=None,
    ),
    MetricEntry(
        key="name",
        source_paths=(("activityName",),),
        sports=None,
    ),
    MetricEntry(
        key="type",
        source_paths=(
            ("activityType", "typeKey"),
            ("activityTypeDTO", "typeKey"),
        ),
        sports=None,
    ),
    MetricEntry(
        key="distance_km",
        source_paths=_top_or_summary("distance"),
        sports=None,
        formatter=to_km,
    ),
    MetricEntry(
        key="duration_min",
        source_paths=_top_or_summary("duration"),
        sports=None,
        formatter=to_minutes,
    ),
    MetricEntry(
        # Total wall-clock time including pauses/stops. ``duration_min`` is
        # moving time, so elapsed - moving == time stopped.
        key="elapsed_time_min",
        source_paths=_top_or_summary("elapsedDuration"),
        sports=None,
        formatter=to_minutes,
    ),
    MetricEntry(
        key="avg_hr",
        source_paths=_top_or_summary("averageHR"),
        sports=None,
    ),
    MetricEntry(
        key="max_hr",
        source_paths=_top_or_summary("maxHR"),
        sports=None,
    ),
    MetricEntry(
        key="calories",
        source_paths=_top_or_summary("calories"),
        sports=None,
    ),
    MetricEntry(
        key="elevation_gain_m",
        source_paths=_top_or_summary("elevationGain"),
        sports=None,
    ),
    MetricEntry(
        key="elevation_loss_m",
        source_paths=_top_or_summary("elevationLoss"),
        sports=None,
    ),
    MetricEntry(
        key="avg_speed_kmh",
        source_paths=_top_or_summary("averageSpeed"),
        sports=None,
        formatter=to_kmh,
    ),
    MetricEntry(
        key="max_speed_kmh",
        source_paths=_top_or_summary("maxSpeed"),
        sports=None,
        formatter=to_kmh,
    ),
    MetricEntry(
        key="avg_cadence_spm",
        source_paths=_top_or_summary("averageRunningCadenceInStepsPerMinute"),
        sports=RUNNING_TYPE_KEYS,
    ),
    MetricEntry(
        key="avg_ground_contact_time",
        source_paths=_top_or_summary("avgGroundContactTime"),
        sports=RUNNING_TYPE_KEYS,
    ),
    MetricEntry(
        key="avg_vertical_oscillation",
        source_paths=_top_or_summary("avgVerticalOscillation"),
        sports=RUNNING_TYPE_KEYS,
    ),
    MetricEntry(
        key="avg_vertical_ratio",
        source_paths=_top_or_summary("avgVerticalRatio"),
        sports=RUNNING_TYPE_KEYS,
    ),
    MetricEntry(
        key="avg_stride_length",
        source_paths=_top_or_summary("avgStrideLength"),
        sports=RUNNING_TYPE_KEYS,
    ),
    MetricEntry(
        key="avg_cadence_rpm",
        source_paths=(
            ("averageBikeCadence",),
            ("summaryDTO", "averageBikeCadence"),
            ("averageBikingCadenceInRevPerMinute",),
            ("summaryDTO", "averageBikingCadenceInRevPerMinute"),
        ),
        sports=CYCLING_TYPE_KEYS,
    ),
    MetricEntry(
        key="avg_power_w",
        source_paths=_top_or_summary("averagePower"),
        sports=CYCLING_TYPE_KEYS,
    ),
    MetricEntry(
        key="max_power_w",
        source_paths=_top_or_summary("maxPower"),
        sports=CYCLING_TYPE_KEYS,
    ),
    MetricEntry(
        key="norm_power_w",
        source_paths=(
            ("normPower",),
            ("normalizedPower",),
            ("summaryDTO", "normPower"),
            ("summaryDTO", "normalizedPower"),
        ),
        sports=CYCLING_TYPE_KEYS,
    ),
    MetricEntry(
        key="tss",
        source_paths=_top_or_summary("trainingStressScore"),
        sports=CYCLING_TYPE_KEYS,
    ),
    MetricEntry(
        key="intensity_factor",
        source_paths=_top_or_summary("intensityFactor"),
        sports=CYCLING_TYPE_KEYS,
    ),
    # --- Training response (Garmin emits these for swims too) ----------------
    MetricEntry(
        key="aerobic_training_effect",
        source_paths=(
            ("aerobicTrainingEffect",),
            ("summaryDTO", "aerobicTrainingEffect"),
            # The single-activity detail payload carries the aerobic value
            # under summaryDTO.trainingEffect (verified live 2026-07-07); the
            # aerobicTrainingEffect spelling only appears in the search-list
            # shape.
            ("summaryDTO", "trainingEffect"),
        ),
        sports=None,
    ),
    MetricEntry(
        key="anaerobic_training_effect",
        source_paths=_top_or_summary("anaerobicTrainingEffect"),
        sports=None,
    ),
    MetricEntry(
        key="training_effect_label",
        source_paths=_top_or_summary("trainingEffectLabel"),
        sports=None,
    ),
    MetricEntry(
        # Garmin's per-activity training load (the "dose" feeding acute/
        # chronic load and ACWR in the training-status surface).
        key="training_load",
        source_paths=_top_or_summary("activityTrainingLoad"),
        sports=None,
    ),
    MetricEntry(
        # Links an executed activity back to the scheduled structured workout
        # it was run from (calendar workoutId); null for free activities.
        key="workout_id",
        source_paths=(("metadataDTO", "associatedWorkoutId"),),
        sports=None,
    ),
    MetricEntry(
        key="vo2max",
        source_paths=_top_or_summary("vO2MaxValue"),
        sports=RUNNING_TYPE_KEYS | CYCLING_TYPE_KEYS,
    ),
    MetricEntry(
        key="recovery_time_h",
        source_paths=_top_or_summary("recoveryTime"),
        sports=RUNNING_TYPE_KEYS | CYCLING_TYPE_KEYS,
        formatter=lambda minutes: None if minutes is None else minutes / 60,
    ),
    MetricEntry(
        key="swolf",
        source_paths=_top_or_summary("avgSwolf"),
        sports=LAP_SWIM_TYPE_KEYS,
    ),
    MetricEntry(
        key="total_strokes",
        source_paths=(
            ("strokes",),
            ("summaryDTO", "strokes"),
            ("totalNumberOfStrokes",),
            ("summaryDTO", "totalNumberOfStrokes"),
        ),
        sports=LAP_SWIM_TYPE_KEYS,
    ),
    MetricEntry(
        key="avg_stroke_rate",
        source_paths=(
            ("averageStrokeRate",),
            ("summaryDTO", "averageStrokeRate"),
            ("avgStrokeRate",),
            ("summaryDTO", "avgStrokeRate"),
        ),
        sports=LAP_SWIM_TYPE_KEYS,
    ),
    MetricEntry(
        key="distance_per_stroke",
        source_paths=_top_or_summary("avgStrokeDistance"),
        sports=LAP_SWIM_TYPE_KEYS,
    ),
)


REGISTRY: Mapping[str, MetricEntry] = {entry.key: entry for entry in _ENTRIES}
