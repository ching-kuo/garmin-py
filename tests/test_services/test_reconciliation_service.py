"""Tests for stateless planned-versus-actual matching."""

from __future__ import annotations

from datetime import date

import pytest

from garmin_cli.serializers import serialize_activity_hr_zones
from garmin_cli.services.reconciliation import reconcile_plan
from garmin_cli.services.reconciliation_targets import compare_activity_targets, required_stream_metrics


def _reconcile(calendar: list[dict], activities: list[dict], today: date | None = None) -> dict:
    return reconcile_plan(
        calendar,
        activities,
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 14),
        detail="summary",
        activities_examined=len(activities),
        detail_requests=len(activities),
        max_activities=50,
        truncated=False,
        today=today or date(2026, 7, 15),
    )


def test_exact_workout_association_wins_over_date_sport() -> None:
    result = _reconcile(
        [{"date": "2026-07-10", "workout_id": 10, "type": "running"}],
        [
            {"id": 1, "date": "2026-07-10T08:00:00", "type": "running", "workout_id": 10},
            {"id": 2, "date": "2026-07-10T09:00:00", "type": "running", "workout_id": None},
        ],
    )
    row = result["entries"][0]
    assert row["state"] == "completed_exact"
    assert row["match_method"] == "workout_id"
    assert row["actual"]["activity_id"] == 1


def test_activity_calendar_item_with_workout_id_is_not_a_plan() -> None:
    result = _reconcile(
        [{"date": "2026-07-10", "workout_id": 10, "type": "running", "item_type": "activity"}],
        [{"id": 1, "date": "2026-07-10T08:00:00", "type": "running", "workout_id": 10}],
    )
    assert [row["state"] for row in result["entries"]] == ["unplanned_activity"]


def test_same_day_multiple_candidates_remain_ambiguous() -> None:
    result = _reconcile(
        [{"date": "2026-07-10", "workout_id": 10, "type": "running"}],
        [
            {"id": 1, "date": "2026-07-10T08:00:00", "type": "running", "workout_id": None},
            {"id": 2, "date": "2026-07-10T09:00:00", "type": "running", "workout_id": None},
        ],
    )
    row = result["entries"][0]
    assert row["state"] == "ambiguous"
    assert row["match_confidence"] == "ambiguous"


def test_single_date_sport_candidate_is_inferred_and_unmatched_is_unplanned() -> None:
    result = _reconcile(
        [{"date": "2026-07-10", "workout_id": 10, "type": "running"}],
        [
            {"id": 1, "date": "2026-07-10T08:00:00", "type": "running", "workout_id": None},
            {"id": 2, "date": "2026-07-11T08:00:00", "type": "cycling", "workout_id": None},
        ],
    )
    assert result["entries"][0]["state"] == "completed_inferred"
    assert result["entries"][1]["state"] == "unplanned_activity"
    assert result["provenance"]["detail_requests"] == 2


def test_reused_workout_id_is_disambiguated_by_date_without_reusing_activity() -> None:
    result = _reconcile(
        [
            {"date": "2026-07-09", "workout_id": 10, "type": "running"},
            {"date": "2026-07-10", "workout_id": 10, "type": "running"},
        ],
        [
            {"id": 1, "date": "2026-07-09T08:00:00", "type": "running", "workout_id": 10},
            {"id": 2, "date": "2026-07-10T08:00:00", "type": "running", "workout_id": 10},
        ],
    )
    assert [entry["actual"]["activity_id"] for entry in result["entries"]] == [1, 2]


def test_fallback_never_steals_an_activity_with_a_different_workout_id() -> None:
    result = _reconcile(
        [
            {"date": "2026-07-10", "workout_id": 10, "workout_schedule_id": 1, "type": "running"},
        ],
        [{"id": 5, "date": "2026-07-10T08:00:00", "type": "running", "workout_id": 99}],
    )
    planned = [row for row in result["entries"] if row["planned"] is not None]
    assert planned[0]["state"] == "skipped"


def test_cross_date_exact_is_not_assigned_when_template_recurs() -> None:
    result = _reconcile(
        [
            {"date": "2026-07-08", "workout_id": 10, "workout_schedule_id": 1, "type": "running"},
            {"date": "2026-07-10", "workout_id": 10, "workout_schedule_id": 2, "type": "running"},
        ],
        [{"id": 5, "date": "2026-07-09T08:00:00", "type": "running", "workout_id": 10}],
    )
    planned = [row for row in result["entries"] if row["planned"] is not None]
    assert all(row["state"] != "completed_exact" for row in planned)
    assert any(
        {"reason": "cross_date_exact_ambiguous"} in row["data_quality"] for row in planned
    )


def test_todays_unmatched_workout_stays_planned() -> None:
    result = _reconcile(
        [{"date": "2026-07-10", "workout_id": 10, "workout_schedule_id": 1, "type": "running"}],
        [],
        today=date(2026, 7, 10),
    )
    assert result["entries"][0]["state"] == "planned_future"


def test_activities_without_ids_surface_with_a_data_quality_note() -> None:
    result = _reconcile(
        [],
        [{"id": None, "date": "2026-07-10T08:00:00", "type": "running"}],
    )
    assert result["entries"][0]["state"] == "unplanned_activity"
    assert result["entries"][0]["data_quality"] == [{"reason": "missing_activity_id"}]


def _target_workout(steps: list[dict], sport: str = "running") -> dict:
    return {
        "sport": sport,
        "write_projection": {
            "name": "Target workout",
            "sport": sport,
            "steps": steps,
        },
    }


def _step(
    step_type: str,
    target: dict,
    *,
    duration_type: str = "time",
) -> dict:
    return {
        "type": step_type,
        "duration": {"type": duration_type, "value": 60},
        "target": target,
    }


def test_targets_maps_interval_laps_and_reports_high_time_in_band() -> None:
    workout = _target_workout([{
        "type": "repeat",
        "count": 2,
        "steps": [
            _step("interval", {"type": "speed.zone", "min": 2.5, "max": 3.5}),
            _step("recovery", {"type": "speed.zone", "min": 1.0, "max": 2.0}),
        ],
    }])
    laps = [
        {"lap_index": 1, "duration_min": 1.0, "distance_km": 0.18},
        {"lap_index": 2, "duration_min": 1.0, "distance_km": 0.09},
        {"lap_index": 3, "duration_min": 1.0, "distance_km": 0.18},
        {"lap_index": 4, "duration_min": 1.0, "distance_km": 0.09},
    ]

    result = compare_activity_targets(
        sport="running",
        workout=workout,
        laps=laps,
        hr_zones=[],
        samples=[],
    )

    assert result["state"] == "completed"
    assert [target["time_in_band_pct"] for target in result["targets"]] == [100.0, 100.0]
    assert all(target["quality"] == "lap_summary" for target in result["targets"])
    assert result["interval_mapping"]["state"] == "mapped"
    assert len(result["interval_mapping"]["intervals"]) == 4
    assert all(
        interval["state"] == "completed" and interval["in_band"] is True
        for interval in result["interval_mapping"]["intervals"]
    )


def test_targets_keep_hr_result_when_prescribed_pace_data_is_missing() -> None:
    workout = _target_workout([
        _step("interval", {"type": "heart.rate.zone", "zone": 3}),
        _step("interval", {"type": "speed.zone", "min": 2.5, "max": 3.5}),
    ])

    result = compare_activity_targets(
        sport="running",
        workout=workout,
        laps=[],
        hr_zones=[
            {"zone": 2, "seconds_in_zone": 60},
            {"zone": 3, "seconds_in_zone": 240},
        ],
        samples=[],
    )

    by_type = {target["target_type"]: target for target in result["targets"]}
    assert by_type["hr"]["state"] == "completed"
    assert by_type["hr"]["time_in_band_pct"] == 80.0
    assert by_type["pace"]["state"] == "insufficient_data"
    assert by_type["pace"]["reason"] == "missing_pace_sensor_data"
    assert result["state"] == "insufficient_data"


def test_targets_fall_back_to_whole_activity_samples_when_laps_are_absent() -> None:
    workout = _target_workout([
        _step("interval", {"type": "speed.zone", "min": 2.5, "max": 3.5}),
    ])

    result = compare_activity_targets(
        sport="running",
        workout=workout,
        laps=[],
        hr_zones=[],
        samples=[
            {"directSpeed": 3.0},
            {"directSpeed": 4.0},
            {"directSpeed": None},
        ],
    )

    target = result["targets"][0]
    assert target["state"] == "completed"
    assert target["time_in_band_pct"] == 50.0
    assert target["coverage_pct"] == 66.7
    assert target["quality"] == "sampled_stream"


def test_distance_step_sample_fallback_is_labelled_time_weighted() -> None:
    """Equal-weight samples cannot claim distance weighting for distance steps."""
    workout = _target_workout([
        _step(
            "interval",
            {"type": "speed.zone", "min": 2.5, "max": 3.5},
            duration_type="distance",
        ),
    ])

    result = compare_activity_targets(
        sport="running",
        workout=workout,
        laps=[],
        hr_zones=[],
        samples=[{"directSpeed": 3.0}, {"directSpeed": 4.0}],
    )

    target = result["targets"][0]
    assert target["quality"] == "sampled_stream"
    assert target["time_in_band_pct"] == 50.0
    assert "distance_in_band_pct" not in target


def test_targets_leave_lap_structure_mismatch_at_summary_level() -> None:
    workout = _target_workout([
        _step("interval", {"type": "cadence.zone", "min": 160, "max": 180}),
        _step("recovery", {"type": "cadence.zone", "min": 130, "max": 150}),
    ])

    result = compare_activity_targets(
        sport="running",
        workout=workout,
        laps=[{"lap_index": 1, "duration_min": 1, "avg_cadence_spm": 170}],
        hr_zones=[],
        samples=[],
    )

    assert result["interval_mapping"] == {
        "state": "ambiguous",
        "reason": "lap_structure_mismatch",
        "planned_steps": 2,
        "actual_laps": 1,
    }
    assert {"reason": "lap_structure_mismatch"} in result["data_quality"]
    # Per-step laps cannot be attributed to either target, so both are scored
    # against the whole activity and must be labeled as aggregates.
    assert [target["quality"] for target in result["targets"]] == ["lap_summary_aggregate"] * 2


def test_running_cadence_samples_use_full_step_rate() -> None:
    # Live: directRunCadence is per-foot (~half); directDoubleCadence is full steps/min.
    workout = _target_workout([_step("interval", {"type": "cadence.zone", "min": 170, "max": 180})])

    assert required_stream_metrics(workout, []) == ("directDoubleCadence",)
    result = compare_activity_targets(
        sport="running",
        workout=workout,
        laps=[],
        hr_zones=[],
        samples=[{"directRunCadence": 88.0, "directDoubleCadence": 177.0}, {"directRunCadence": 86.0}],
    )

    assert result["targets"][0]["time_in_band_pct"] == 100.0


@pytest.mark.parametrize(
    "run_cadence",
    [[88.0, 86.0, 89.0], [175.0, 172.0, 178.0]],  # per-foot stream, full-rate stream
)
def test_run_cadence_only_stream_is_doubled_only_when_per_foot(run_cadence: list[float]) -> None:
    workout = _target_workout([_step("interval", {"type": "cadence.zone", "min": 170, "max": 180})])

    result = compare_activity_targets(
        sport="running",
        workout=workout,
        laps=[],
        hr_zones=[],
        samples=[{"directRunCadence": value} for value in run_cadence],
    )

    assert result["targets"][0]["time_in_band_pct"] == 100.0


def test_hr_zone_intervals_derive_high_bound_from_next_zone_low() -> None:
    # Live hrTimeInZones carries zoneLowBoundary only (no zoneHighBoundary).
    hr_zones = serialize_activity_hr_zones([
        {"zoneNumber": number, "secsInZone": 60.0, "zoneLowBoundary": low}
        for number, low in ((1, 110), (2, 135), (3, 155), (4, 165), (5, 175))
    ])
    workout = _target_workout([
        _step("interval", {"type": "heart.rate.zone", "zone": 3}),
        _step("interval", {"type": "heart.rate.zone", "zone": 3}),
        _step("interval", {"type": "heart.rate.zone", "zone": 5}),
    ])
    laps = [
        {"lap_index": 1, "duration_min": 1.0, "avg_hr": 164.5},
        {"lap_index": 2, "duration_min": 1.0, "avg_hr": 165},
        {"lap_index": 3, "duration_min": 1.0, "avg_hr": 199},
    ]

    result = compare_activity_targets(sport="running", workout=workout, laps=laps, hr_zones=hr_zones, samples=[])

    intervals = result["interval_mapping"]["intervals"]
    assert [interval["state"] for interval in intervals] == ["completed"] * 3
    # The derived ceiling is exclusive: 164.5 is zone 3, 165 is zone 4's floor.
    assert [interval["in_band"] for interval in intervals] == [True, False, True]


@pytest.mark.parametrize(
    "floors",
    [
        {3: 155},  # zone-3-only payload: no ceiling
        {1: 110, 2: 135, 3: 155, 5: 175},  # zone 4 missing
    ],
)
def test_hr_zone_interval_without_adjacent_floor_is_insufficient(floors: dict[int, int]) -> None:
    hr_zones = serialize_activity_hr_zones([
        {"zoneNumber": number, "secsInZone": 60.0, "zoneLowBoundary": low} for number, low in floors.items()
    ])
    workout = _target_workout([_step("interval", {"type": "heart.rate.zone", "zone": 3})])
    laps = [{"lap_index": 1, "duration_min": 1.0, "avg_hr": 160}]

    result = compare_activity_targets(sport="running", workout=workout, laps=laps, hr_zones=hr_zones, samples=[])

    interval = result["interval_mapping"]["intervals"][0]
    assert (interval["state"], interval["reason"]) == ("insufficient_data", "missing_hr_target_boundaries")


def test_explicit_hr_zone_ceiling_stays_inclusive() -> None:
    hr_zones = [{"zone": 3, "zone_low_bpm": 155, "zone_high_bpm": 164, "seconds_in_zone": 60}]
    workout = _target_workout([_step("interval", {"type": "heart.rate.zone", "zone": 3})])
    laps = [{"lap_index": 1, "duration_min": 1.0, "avg_hr": 164}]

    result = compare_activity_targets(sport="running", workout=workout, laps=laps, hr_zones=hr_zones, samples=[])

    assert result["interval_mapping"]["intervals"][0]["in_band"] is True


def test_targets_report_stream_budget_exhaustion_and_unsupported_sports() -> None:
    workout = _target_workout([
        _step("interval", {"type": "speed.zone", "min": 2.5, "max": 3.5}),
    ])
    exhausted = compare_activity_targets(
        sport="running",
        workout=workout,
        laps=[],
        hr_zones=[],
        samples=[],
        stream_unavailable_reason="stream_request_limit_reached",
    )
    unsupported = compare_activity_targets(
        sport="pool_swimming",
        workout=workout,
        laps=[],
        hr_zones=[],
        samples=[],
    )

    assert exhausted["targets"][0]["reason"] == "stream_request_limit_reached"
    assert unsupported["state"] == "insufficient_data"
    assert unsupported["reason"] == "unsupported_sport"


def _cycling_power_zones() -> list[dict]:
    from garmin_cli.serializers import serialize_zones

    floors = {"sport": "CYCLING", **{f"zone{n}Floor": f for n, f in enumerate((0.0, 130.0, 176.0, 211.0, 246.0, 281.0, 351.0), 1)}}
    return [row for row in serialize_zones({"power": [floors]}) if row["kind"] == "power"]


def test_power_zone_target_resolves_to_watts_from_the_zone_table() -> None:
    workout = _target_workout(
        [_step("interval", {"type": "power.zone", "zone": 3}), _step("interval", {"type": "power.zone", "zone": 3}),
         _step("interval", {"type": "power.zone", "zone": 7})],
        sport="cycling",
    )
    laps = [
        {"lap_index": 1, "duration_min": 1.0, "avg_power_w": 210.9},
        {"lap_index": 2, "duration_min": 1.0, "avg_power_w": 211},
        {"lap_index": 3, "duration_min": 1.0, "avg_power_w": 900},
    ]

    result = compare_activity_targets(
        sport="road_biking", workout=workout, laps=laps, hr_zones=[], samples=[], power_zones=_cycling_power_zones(),
    )

    by_zone = {target["prescribed_band"]["zone"]: target for target in result["targets"]}
    assert by_zone[3]["resolved_band"] == {"min": 176.0, "max": 211.0}
    # The next zone's floor is exclusive: 211 W is zone 4.
    assert by_zone[3]["time_in_band_pct"] == 50.0
    assert by_zone[7]["resolved_band"] == {"min": 351.0, "max": None}
    assert by_zone[7]["time_in_band_pct"] == 100.0
    intervals = result["interval_mapping"]["intervals"]
    assert [interval["in_band"] for interval in intervals] == [True, False, True]


def test_power_zone_target_without_zone_table_stays_insufficient() -> None:
    workout = _target_workout([_step("interval", {"type": "power.zone", "zone": 3})], sport="cycling")
    laps = [{"lap_index": 1, "duration_min": 1.0, "avg_power_w": 200}]

    result = compare_activity_targets(sport="road_biking", workout=workout, laps=laps, hr_zones=[], samples=[])

    assert result["targets"][0]["reason"] == "missing_power_zone_boundaries"
    assert result["interval_mapping"]["intervals"][0]["reason"] == "missing_power_zone_boundaries"


def test_custom_watt_and_bpm_ranges_compare_directly_against_laps() -> None:
    workout = _target_workout(
        [_step("interval", {"type": "power.zone", "min": 240, "max": 260}),
         _step("recovery", {"type": "heart.rate.zone", "min": 110, "max": 130})],
        sport="cycling",
    )
    laps = [
        {"lap_index": 1, "duration_min": 1.0, "avg_power_w": 250, "avg_hr": 150},
        {"lap_index": 2, "duration_min": 1.0, "avg_power_w": 120, "avg_hr": 125},
    ]

    result = compare_activity_targets(sport="road_biking", workout=workout, laps=laps, hr_zones=[], samples=[])

    by_type = {target["target_type"]: target for target in result["targets"]}
    assert by_type["power"]["prescribed_band"] == {"min": 240, "max": 260}
    assert by_type["power"]["time_in_band_pct"] == 100.0
    assert by_type["hr"]["prescribed_band"] == {"min": 110, "max": 130}
    assert by_type["hr"]["time_in_band_pct"] == 100.0
    assert by_type["hr"]["quality"] == "lap_summary"
    assert [interval["in_band"] for interval in result["interval_mapping"]["intervals"]] == [True, True]


def test_custom_range_endpoints_are_inclusive() -> None:
    workout = _target_workout(
        [_step("interval", {"type": "power.zone", "min": 240, "max": 260}),
         _step("interval", {"type": "power.zone", "min": 240, "max": 260})],
        sport="cycling",
    )
    laps = [{"lap_index": 1, "duration_min": 1.0, "avg_power_w": 240}, {"lap_index": 2, "duration_min": 1.0, "avg_power_w": 260}]

    result = compare_activity_targets(sport="road_biking", workout=workout, laps=laps, hr_zones=[], samples=[])

    assert result["targets"][0]["time_in_band_pct"] == 100.0
    assert [interval["in_band"] for interval in result["interval_mapping"]["intervals"]] == [True, True]


def test_all_zero_power_table_reports_missing_boundaries() -> None:
    from garmin_cli.serializers import serialize_zones

    zero_table = serialize_zones({"power": [{"sport": "CYCLING", **{f"zone{n}Floor": 0.0 for n in range(1, 8)}}]})
    workout = _target_workout([_step("interval", {"type": "power.zone", "zone": 1})], sport="cycling")
    laps = [{"lap_index": 1, "duration_min": 1.0, "avg_power_w": 100}]

    result = compare_activity_targets(
        sport="road_biking", workout=workout, laps=laps, hr_zones=[], samples=[], power_zones=zero_table,
    )

    assert result["targets"][0]["reason"] == "missing_power_zone_boundaries"


def test_power_zone_bounds_ignore_heart_rate_rows(sample_zone_tables_raw: dict) -> None:
    from garmin_cli.serializers import serialize_zones

    # A cycling HR table passes the sport filter, and its rows come first.
    cycling_hr = {**sample_zone_tables_raw["heart_rate"][0], "sport": "CYCLING"}
    rows = serialize_zones({**sample_zone_tables_raw, "heart_rate": [cycling_hr]})
    workout = _target_workout([_step("interval", {"type": "power.zone", "zone": 3})], sport="cycling")

    result = compare_activity_targets(
        sport="road_biking", workout=workout, laps=[], hr_zones=[], samples=[{"directPower": 200}], power_zones=rows,
    )

    assert result["targets"][0]["resolved_band"] == {"min": 176.0, "max": 211.0}


def test_running_power_zone_five_is_open_ended_and_six_is_missing(sample_zone_tables_raw: dict) -> None:
    from garmin_cli.serializers import serialize_zones

    running = serialize_zones({"power": [sample_zone_tables_raw["power"][1]]})
    workout = _target_workout(
        [_step("interval", {"type": "power.zone", "zone": 5}), _step("interval", {"type": "power.zone", "zone": 6})],
    )
    laps = [{"lap_index": 1, "duration_min": 1.0, "avg_power_w": 500}, {"lap_index": 2, "duration_min": 1.0, "avg_power_w": 500}]

    result = compare_activity_targets(
        sport="running", workout=workout, laps=laps, hr_zones=[], samples=[], power_zones=running,
    )

    by_zone = {target["prescribed_band"]["zone"]: target for target in result["targets"]}
    assert by_zone[5]["resolved_band"] == {"min": 372.0, "max": None}
    assert by_zone[5]["time_in_band_pct"] == 100.0
    assert by_zone[6]["reason"] == "missing_power_zone_boundaries"


def test_power_zone_target_on_a_different_sport_activity_is_insufficient(sample_zone_tables_raw: dict) -> None:
    from garmin_cli.serializers import serialize_zones
    from garmin_cli.services.reconciliation_targets import power_zone_sport

    workout = _target_workout([_step("interval", {"type": "power.zone", "zone": 3})], sport="running")
    laps = [{"lap_index": 1, "duration_min": 1.0, "avg_power_w": 300}]

    result = compare_activity_targets(
        sport="road_biking", workout=workout, laps=laps, hr_zones=[], samples=[],
        power_zones=serialize_zones({"power": sample_zone_tables_raw["power"]}),
    )

    assert result["targets"][0]["reason"] == "power_zone_sport_mismatch"
    assert power_zone_sport(workout, "road_biking") is None
    assert power_zone_sport(workout, "trail_running") == "RUNNING"
    assert power_zone_sport(_target_workout(workout["write_projection"]["steps"], sport="swimming"), "running") is None


def test_power_zones_come_from_the_workout_sport_table(sample_zone_tables_raw: dict) -> None:
    from garmin_cli.serializers import serialize_zones

    both = serialize_zones({"power": sample_zone_tables_raw["power"]})  # cycling rows first
    workout = _target_workout([_step("interval", {"type": "power.zone", "zone": 3})])

    result = compare_activity_targets(
        sport="running", workout=workout, laps=[], hr_zones=[], samples=[{"directPower": 320}], power_zones=both,
    )

    assert result["targets"][0]["resolved_band"] == {"min": 310.0, "max": 341.0}


def test_unsupported_workout_sport_and_mismatch_reasons_match_interval_mapping(sample_zone_tables_raw: dict) -> None:
    from garmin_cli.serializers import serialize_zones

    zones = serialize_zones({"power": sample_zone_tables_raw["power"]})
    laps = [{"lap_index": 1, "duration_min": 1.0, "avg_power_w": 300}]
    for workout_sport, reason in (("walking", "power_zone_sport_unsupported"), ("cycling", "power_zone_sport_mismatch")):
        workout = _target_workout([_step("interval", {"type": "power.zone", "zone": 3})], sport=workout_sport)

        result = compare_activity_targets(
            sport="running", workout=workout, laps=laps, hr_zones=[], samples=[], power_zones=zones,
        )

        assert result["targets"][0]["reason"] == reason
        assert result["interval_mapping"]["intervals"][0]["reason"] == reason


def test_same_band_on_timed_and_distance_steps_is_scored_separately() -> None:
    target = {"type": "power.zone", "min": 200, "max": 250}
    workout = _target_workout(
        [_step("interval", target), _step("interval", target, duration_type="distance")], sport="cycling",
    )

    result = compare_activity_targets(
        sport="road_biking", workout=workout, laps=[], hr_zones=[], samples=[{"directPower": 220}],
    )

    assert sorted(target_row.get("time_in_band_pct", -1) for target_row in result["targets"]) == [100.0, 100.0]


def test_unscored_stream_result_has_no_scope() -> None:
    workout = _target_workout([_step("interval", {"type": "power.zone", "min": 200, "max": 250})], sport="cycling")

    result = compare_activity_targets(sport="road_biking", workout=workout, laps=[], hr_zones=[], samples=[])

    assert "scope" not in result["targets"][0]


def test_stream_is_requested_only_for_resolvable_power_zones() -> None:
    workout = _target_workout([_step("interval", {"type": "power.zone", "zone": 3})], sport="cycling")

    assert required_stream_metrics(workout, []) == ()
    assert required_stream_metrics(workout, [], _cycling_power_zones()) == ("directPower",)


def test_warmup_lap_hr_does_not_suppress_interval_stream() -> None:
    workout = _target_workout([
        _step("warmup", {"type": "no.target"}),
        _step("interval", {"type": "heart.rate.zone", "min": 150, "max": 160}),
    ])
    laps = [{"lap_index": 1, "duration_min": 1.0, "avg_hr": 120}, {"lap_index": 2, "duration_min": 1.0}]

    assert required_stream_metrics(workout, laps) == ("directHeartRate",)


def test_zero_weight_distance_laps_do_not_suppress_stream() -> None:
    workout = _target_workout(
        [_step("interval", {"type": "power.zone", "min": 200, "max": 250}, duration_type="distance")], sport="cycling",
    )
    laps = [{"lap_index": 1, "duration_min": 1.0, "distance_km": 0.0, "avg_power_w": 220}]

    assert required_stream_metrics(workout, laps) == ("directPower",)


def test_stream_scores_are_labelled_whole_activity() -> None:
    workout = _target_workout([_step("interval", {"type": "power.zone", "min": 200, "max": 250})], sport="cycling")

    result = compare_activity_targets(
        sport="road_biking", workout=workout, laps=[], hr_zones=[], samples=[{"directPower": 220}],
    )

    assert result["targets"][0]["quality"] == "sampled_stream"
    assert result["targets"][0]["scope"] == "whole_activity"
