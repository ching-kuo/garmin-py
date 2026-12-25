"""Tests for garmin_cli.serializers — all serialize_* functions and COLUMNS."""
from __future__ import annotations

from typing import Any

import pytest

from garmin_cli.serializers import (
    COLUMNS_ACTIVITY_SUMMARY,
    COLUMNS_BODY_BATTERY,
    COLUMNS_CALENDAR_WORKOUT,
    COLUMNS_HRV,
    COLUMNS_MULTISPORT_CHILDREN,
    COLUMNS_PERSONAL_RECORDS,
    COLUMNS_READINESS,
    COLUMNS_RESTING_HR,
    COLUMNS_SLEEP,
    COLUMNS_SPO2,
    COLUMNS_STATUS,
    COLUMNS_STRESS,
    COLUMNS_THRESHOLDS,
    COLUMNS_VO2MAX,
    COLUMNS_WEIGHT,
    COLUMNS_ZONES,
    serialize_activity_summary,
    serialize_body_battery,
    serialize_calendar_workout,
    serialize_hrv,
    serialize_multisport_children,
    serialize_personal_records,
    serialize_resting_hr,
    serialize_sleep,
    serialize_spo2,
    serialize_stress,
    serialize_thresholds,
    serialize_training_readiness,
    serialize_training_status,
    serialize_vo2max,
    serialize_weight,
    serialize_workout_detail,
    serialize_workout_summary,
    select_latest_dated_rows,
    serialize_zones,
)


# ---------------------------------------------------------------------------
# select_latest_dated_rows
# ---------------------------------------------------------------------------


class TestSelectLatestDatedRows:

    def test_returns_only_latest_date_rows(self) -> None:
        rows: list[dict[str, object]] = [
            {"date": "2026-03-10", "vo2max": 54.0, "sport": "generic"},
            {"date": "2026-03-10", "vo2max": 55.0, "sport": "cycling"},
            {"date": "2026-03-08", "vo2max": 52.0, "sport": "generic"},
        ]
        assert select_latest_dated_rows(rows) == rows[:2]

    def test_empty_input_returns_empty(self) -> None:
        assert select_latest_dated_rows([]) == []

    def test_no_dated_rows_returns_first(self) -> None:
        rows: list[dict[str, object]] = [{"vo2max": 52.0}, {"vo2max": 50.0}]
        assert select_latest_dated_rows(rows) == [rows[0]]

    def test_single_row_returned(self) -> None:
        rows: list[dict[str, object]] = [{"date": "2026-03-11", "vo2max": 52.0}]
        assert select_latest_dated_rows(rows) == rows


# ---------------------------------------------------------------------------
# serialize_sleep
# ---------------------------------------------------------------------------

class TestSerializeSleep:

    def test_single_day_result(self, sample_sleep_raw: Any) -> None:
        result = serialize_sleep(sample_sleep_raw)
        assert isinstance(result, list)
        assert len(result) == 1
        row = result[0]
        assert row["date"] == "2026-03-11"
        # 27000 seconds / 3600 = 7.5 hours
        assert row["duration_hours"] == pytest.approx(7.5, rel=0.01)
        # 5400 seconds / 60 = 90 minutes
        assert row["deep_min"] == pytest.approx(90, rel=0.01)
        assert row["score"] == 82
        assert row["bedtime"] == "2026-03-10T23:00:00"
        assert row["wake_time"] == "2026-03-11T06:30:00"

    def test_missing_score_returns_none(self) -> None:
        raw = {"dailySleepDTO": {"calendarDate": "2026-03-11", "sleepTimeSeconds": 3600}}
        result = serialize_sleep(raw)
        assert result[0]["score"] is None
        assert result[0]["bedtime"] is None
        assert result[0]["wake_time"] is None

    def test_missing_keys_return_none_not_crash(self) -> None:
        result = serialize_sleep({})
        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0]["date"] is None or result[0].get("date") is None

    def test_multi_day_result(self, sample_sleep_multi_raw: Any) -> None:
        result = serialize_sleep(sample_sleep_multi_raw)
        assert len(result) == 2
        for item in result:
            for key in ("date", "bedtime", "wake_time", "duration_hours", "deep_min", "light_min", "rem_min", "awake_min", "score"):
                assert key in item

# ---------------------------------------------------------------------------
# serialize_hrv
# ---------------------------------------------------------------------------

class TestSerializeHrv:

    def test_single_summary_result(self, sample_hrv_raw: Any) -> None:
        result = serialize_hrv(sample_hrv_raw)
        row = result[0]
        assert row["date"] == "2026-03-11"
        assert row["weekly_avg"] == 52
        assert row["last_night"] == 48
        assert row["status"] == "BALANCED"

    @pytest.mark.parametrize("raw", ({}, {"foo": "bar"}), ids=("empty_dict", "no_hrv_summaries_key"))
    def test_missing_hrv_data_returns_empty_list(self, raw: dict) -> None:
        assert serialize_hrv(raw) == []

    @pytest.mark.parametrize(
        ("raw", "expected"),
        (
            (
                {
                    "hrvSummaries": [
                        {
                            "calendarDate": "2026-03-10",
                            "weeklyAvg": 50,
                            "lastNight": 48,
                            "status": "BALANCED",
                        },
                        {
                            "calendarDate": "2026-03-11",
                            "weeklyAvg": 51,
                            "lastNight": 49,
                            "status": "BALANCED",
                        },
                    ]
                },
                [
                    {"date": "2026-03-10", "weekly_avg": 50, "last_night": 48, "status": "BALANCED"},
                    {"date": "2026-03-11", "weekly_avg": 51, "last_night": 49, "status": "BALANCED"},
                ],
            ),
            (
                # lastNightAvg is the modern key and takes precedence over lastNight.
                {
                    "hrvSummaries": [
                        {
                            "calendarDate": "2026-03-10",
                            "weeklyAvg": 50,
                            "lastNightAvg": 47,
                            "status": "BALANCED",
                        }
                    ]
                },
                [{"date": "2026-03-10", "weekly_avg": 50, "last_night": 47, "status": "BALANCED"}],
            ),
        ),
        ids=("multi_row", "last_night_avg_precedence"),
    )
    def test_range_payload(self, raw: dict, expected: list) -> None:
        assert serialize_hrv(raw) == expected

# ---------------------------------------------------------------------------
# serialize_weight
# ---------------------------------------------------------------------------

class TestSerializeWeight:

    def test_single_day_result(self, sample_weight_raw: Any) -> None:
        result = serialize_weight(sample_weight_raw)
        row = result[0]
        assert row["date"] == "2026-03-11"
        # 75000g -> 75.0 kg
        assert row["weight_kg"] == pytest.approx(75.0, rel=0.01)
        assert row["bmi"] == pytest.approx(23.5, rel=0.01)
        assert row["body_fat_pct"] == pytest.approx(18.2, rel=0.01)

    def test_missing_weight_list_returns_empty(self) -> None:
        result = serialize_weight({})
        assert isinstance(result, list)

# ---------------------------------------------------------------------------
# serialize_activity_summary
# ---------------------------------------------------------------------------

class TestSerializeActivitySummary:

    def test_single_activity_result(self, sample_activity_raw: Any) -> None:
        result = serialize_activity_summary(sample_activity_raw)
        assert len(result) == 1
        row = result[0]
        assert row["id"] == 12345678
        assert "date" in row
        assert row["name"] == "Morning Run"
        assert row["type"] == "running"
        # 10000m -> 10.0 km
        assert row["distance_km"] == pytest.approx(10.0, rel=0.01)
        # 3600s -> 60.0 min
        assert row["duration_min"] == pytest.approx(60.0, rel=0.01)
        assert row["avg_hr"] == 155

    def test_list_input_returns_multiple(self, sample_activities_list_raw: Any) -> None:
        result = serialize_activity_summary(sample_activities_list_raw)
        assert len(result) == 2

    def test_missing_keys_return_none(self) -> None:
        result = serialize_activity_summary({})
        assert isinstance(result, list)
        assert result[0].get("id") is None

    def test_training_load_from_search_list_item(self) -> None:
        # Search-list items carry activityTrainingLoad top-level.
        row = serialize_activity_summary(
            {"activityId": 1, "activityTrainingLoad": 174.67}
        )[0]
        assert row["training_load"] == pytest.approx(174.67)
        assert "training_load" in COLUMNS_ACTIVITY_SUMMARY

    @pytest.mark.parametrize(
        ("raw", "expected"),
        (
            (
                # Child activities fetched directly should use summaryDTO fallback.
                {
                    "activityId": 18878956185,
                    "activityName": "Running",
                    "activityType": {"typeKey": "running"},
                    "summaryDTO": {
                        "startTimeLocal": "2026-04-06T14:30:00",
                        "distance": 35049.1,
                        "duration": 11888.1,
                        "averageHR": 160,
                    },
                },
                {
                    "id": 18878956185,
                    "date": "2026-04-06T14:30:00",
                    "distance_km": pytest.approx(35.0491, rel=0.01),
                    "duration_min": pytest.approx(198.135, rel=0.01),
                    "avg_hr": 160,
                },
            ),
            (
                # Top-level fields take precedence over summaryDTO.
                {
                    "activityId": 1,
                    "startTimeLocal": "2026-04-06T06:00:00",
                    "distance": 10000.0,
                    "duration": 3600.0,
                    "averageHR": 150,
                    "summaryDTO": {
                        "startTimeLocal": "2026-04-06T06:00:01",
                        "distance": 9999.0,
                        "duration": 3599.0,
                        "averageHR": 149,
                    },
                },
                {
                    "date": "2026-04-06T06:00:00",
                    "distance_km": pytest.approx(10.0, rel=0.01),
                    "duration_min": pytest.approx(60.0, rel=0.01),
                    "avg_hr": 150,
                },
            ),
            (
                # Per-field coalescing uses top-level when present, summaryDTO otherwise.
                {
                    "activityId": 2,
                    "startTimeLocal": "2026-04-06T14:00:00",
                    "averageHR": 162,
                    "activityType": {"typeKey": "running"},
                    "summaryDTO": {
                        "distance": 35049.1,
                        "duration": 11888.1,
                        "averageHR": 999,
                    },
                },
                {
                    "date": "2026-04-06T14:00:00",
                    "distance_km": pytest.approx(35.0491, rel=0.01),
                    "duration_min": pytest.approx(198.135, rel=0.01),
                    "avg_hr": 162,
                },
            ),
        ),
        ids=("summary_dto_fallback", "top_level_preferred", "hybrid_coalescing"),
    )
    def test_summary_dto_and_top_level_coalescing(self, raw: dict, expected: dict) -> None:
        row = serialize_activity_summary(raw)[0]
        for key, value in expected.items():
            assert row[key] == value


# ---------------------------------------------------------------------------
# serialize_multisport_children
# ---------------------------------------------------------------------------

class TestSerializeMultisportChildren:

    def test_returns_child_rows(self, sample_multisport_children_raw: Any) -> None:
        result = serialize_multisport_children(sample_multisport_children_raw)
        assert len(result) == 3
        assert result[0]["sport"] == "open_water_swimming"
        assert result[1]["sport"] == "cycling"
        assert result[2]["sport"] == "running"
        assert result[0]["distance_km"] == pytest.approx(1.5, rel=0.01)
        assert result[1]["distance_km"] == pytest.approx(40.0, rel=0.01)
        assert result[0]["duration_min"] == pytest.approx(30.0, rel=0.01)
        assert result[1]["duration_min"] == pytest.approx(70.0, rel=0.01)
        assert result[0]["avg_hr"] == 145
        assert result[0]["calories"] == 350

    @pytest.mark.parametrize("children", ([], [None, "bad", 123]), ids=("empty_list", "non_dict_items"))
    def test_empty_or_non_dict_items_returns_empty(self, children: list) -> None:
        assert serialize_multisport_children(children) == []

    def test_summary_dto_fallback(self) -> None:
        children = [
            {
                "activityId": 1,
                "activityName": "Swim",
                "activityType": {"typeKey": "swimming"},
                "summaryDTO": {
                    "distance": 1500.0,
                    "duration": 1800.0,
                    "averageHR": 140,
                    "averageSpeed": 0.833,
                    "calories": 300,
                },
            }
        ]
        result = serialize_multisport_children(children)
        assert result[0]["distance_km"] == pytest.approx(1.5, rel=0.01)
        assert result[0]["avg_hr"] == 140

# ---------------------------------------------------------------------------
# serialize_calendar_workout
# ---------------------------------------------------------------------------

class TestSerializeCalendarWorkout:

    def test_returns_multiple_items(self, sample_calendar_raw: Any) -> None:
        result = serialize_calendar_workout(sample_calendar_raw)
        assert len(result) == 2
        row = result[0]
        assert row["date"] == "2026-03-12"
        assert row["id"] == 987654
        assert row["workout_id"] == 987654
        assert row["workout_schedule_id"] == 7654321
        assert row["name"] == "Tempo Run"
        assert row["type"] == "running"
        # 3600s -> 60 min
        assert row["duration_min"] == pytest.approx(60.0, rel=0.01)
        assert row["description"] == "Hard effort"

    @pytest.mark.parametrize(
        "raw", ({"calendarItems": []}, {}), ids=("empty_calendar_items", "missing_calendar_items_key")
    )
    def test_no_calendar_items_returns_empty_list(self, raw: dict) -> None:
        assert serialize_calendar_workout(raw) == []

    def test_race_event_fields(self) -> None:
        # Calendar items include races/events, not just scheduled workouts.
        rows = serialize_calendar_workout(
            {
                "calendarItems": [
                    {
                        # "id" on event rows is an event id, not a schedule id;
                        # workout_schedule_id must stay None without a workoutId.
                        "id": 555,
                        "date": "2026-09-20",
                        "itemType": "event",
                        "title": "City Half Marathon",
                        "isRace": True,
                        "primaryEvent": True,
                        "eventTimeLocal": "07:30",
                        "location": "Taipei",
                    }
                ]
            }
        )
        row = rows[0]
        assert row["item_type"] == "event"
        assert row["is_race"] is True
        assert row["primary_event"] is True
        assert row["event_time"] == "07:30"
        assert row["location"] == "Taipei"
        assert row["name"] == "City Half Marathon"
        assert row["workout_id"] is None
        assert row["workout_schedule_id"] is None


class TestSerializeWorkoutDetailStructure:

    def test_preserves_repeat_tree_and_exposes_write_projection(self) -> None:
        raw = {
            "workoutId": 7,
            "workoutName": "Intervals",
            "sportType": {"sportTypeKey": "running"},
            "workoutSegments": [{
                "segmentOrder": 1,
                "sportType": {"sportTypeKey": "running"},
                "workoutSteps": [{
                    "type": "RepeatGroupDTO",
                    "stepOrder": 1,
                    "endCondition": {"conditionTypeKey": "iterations"},
                    "endConditionValue": 3,
                    "workoutSteps": [{
                        "type": "ExecutableStepDTO",
                        "stepOrder": 1,
                        "stepType": {"stepTypeKey": "interval"},
                        "endCondition": {"conditionTypeKey": "time"},
                        "endConditionValue": 60,
                        "targetType": {"workoutTargetTypeKey": "no.target"},
                    }],
                }],
            }],
        }

        row = serialize_workout_detail(raw)[0]

        assert row["segments"][0]["segment_order"] == 1
        repeat = row["segments"][0]["steps"][0]
        assert repeat["step_type"] == "repeat"
        assert repeat["steps"][0]["step_type"] == "interval"
        assert repeat["raw"]["workoutSteps"][0]["endConditionValue"] == 60
        assert row["write_compatible"] is True
        assert row["write_projection"]["steps"][0]["count"] == 3

    def test_repeat_count_read_back_from_garmin_floats(self) -> None:
        # Garmin's GET returns numeric fields as floats (endConditionValue 4.0).
        raw = {
            "workoutId": 9,
            "workoutName": "4x4",
            "sportType": {"sportTypeKey": "running"},
            "workoutSegments": [{
                "segmentOrder": 1,
                "sportType": {"sportTypeKey": "running"},
                "workoutSteps": [{
                    "type": "RepeatGroupDTO",
                    "stepOrder": 1,
                    "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat"},
                    "numberOfIterations": 4,
                    "endCondition": {"conditionTypeKey": "iterations"},
                    "endConditionValue": 4.0,
                    "workoutSteps": [{
                        "type": "ExecutableStepDTO",
                        "stepOrder": 2,
                        "stepType": {"stepTypeKey": "interval"},
                        "endCondition": {"conditionTypeKey": "time"},
                        "endConditionValue": 240.0,
                        "targetType": {"workoutTargetTypeKey": "no.target"},
                    }],
                }],
            }],
        }

        row = serialize_workout_detail(raw)[0]

        assert row["segments"][0]["steps"][0]["repeat_count"] == 4
        assert row["write_compatible"] is True
        assert row["write_incompatibilities"] == []
        assert row["write_projection"]["steps"][0]["count"] == 4

    def test_repeat_count_falls_back_to_integral_end_condition_value(self) -> None:
        raw = {
            "workoutId": 10,
            "workoutName": "3x1",
            "sportType": {"sportTypeKey": "running"},
            "workoutSegments": [{
                "segmentOrder": 1,
                "sportType": {"sportTypeKey": "running"},
                "workoutSteps": [{
                    "type": "RepeatGroupDTO",
                    "stepOrder": 1,
                    "endCondition": {"conditionTypeKey": "iterations"},
                    "endConditionValue": 3.0,
                    "workoutSteps": [{
                        "type": "ExecutableStepDTO",
                        "stepOrder": 2,
                        "stepType": {"stepTypeKey": "interval"},
                        "endCondition": {"conditionTypeKey": "time"},
                        "endConditionValue": 60,
                        "targetType": {"workoutTargetTypeKey": "no.target"},
                    }],
                }],
            }],
        }

        row = serialize_workout_detail(raw)[0]

        assert row["write_projection"]["steps"][0]["count"] == 3

    def test_live_custom_power_range_reads_as_power_zone_range(self) -> None:
        # Live Garmin-authored custom power range: power.3s (id 10), zoneNumber null.
        raw = {
            "workoutName": "Sweet spot",
            "sportType": {"sportTypeKey": "cycling"},
            "workoutSegments": [{
                "segmentOrder": 1,
                "sportType": {"sportTypeKey": "cycling"},
                "workoutSteps": [{
                    "type": "ExecutableStepDTO",
                    "stepOrder": 1,
                    "stepType": {"stepTypeKey": "interval"},
                    "endCondition": {"conditionTypeKey": "time"},
                    "endConditionValue": 600.0,
                    "targetType": {"workoutTargetTypeId": 10, "workoutTargetTypeKey": "power.3s"},
                    "targetValueOne": 106.0,
                    "targetValueTwo": 130.0,
                    "targetValueUnit": None,
                    "zoneNumber": None,
                }],
            }],
        }

        row = serialize_workout_detail(raw)[0]

        target = {"type": "power.zone", "min": 106.0, "max": 130.0}
        assert row["segments"][0]["steps"][0]["target"] == target
        assert row["write_projection"]["steps"][0]["target"] == target

    @pytest.mark.parametrize(
        ("wire", "target", "reason"),
        [
            # A zone number wins over stored values.
            ({"workoutTargetTypeKey": "power.zone", "zoneNumber": 3, "targetValueOne": 1.0, "targetValueTwo": 2.0},
             {"type": "power.zone", "zone": 3}, None),
            # zoneNumber null never falls back to targetValueOne as the zone.
            ({"workoutTargetTypeKey": "heart.rate.zone", "zoneNumber": None, "targetValueOne": 140.0},
             {"type": "heart.rate.zone", "min": 140.0, "max": None}, "missing_target_bounds"),
            ({"workoutTargetTypeKey": "heart.rate.zone", "zoneNumber": None},
             {"type": "heart.rate.zone", "zone": None}, "missing_zone"),
            # power.3s with a zone number is not a custom range.
            ({"workoutTargetTypeKey": "power.3s", "zoneNumber": 3},
             {"type": "power.3s"}, "unsupported_target"),
            # A unit (for example percent of FTP) is never rewritten as watts.
            ({"workoutTargetTypeKey": "power.zone", "zoneNumber": None, "targetValueOne": 60.0,
              "targetValueTwo": 80.0, "targetValueUnit": "percent"},
             {"type": "power.zone", "min": 60.0, "max": 80.0, "unit": "percent"}, "unsupported_target_unit"),
            # Pace ranges keep ignoring a unit.
            ({"workoutTargetTypeKey": "pace.zone", "targetValueOne": 2.6, "targetValueTwo": 2.8, "targetValueUnit": "kph"},
             {"type": "speed.zone", "min": 2.6, "max": 2.8}, None),
            # Legacy payloads without a zoneNumber key keep the zone in targetValueOne.
            ({"workoutTargetTypeKey": "heart.rate.zone", "targetValueOne": 3},
             {"type": "heart.rate.zone", "zone": 3}, None),
            # A secondary target would be lost on rewrite.
            ({"workoutTargetTypeKey": "power.3s", "zoneNumber": None, "targetValueOne": 200.0, "targetValueTwo": 250.0,
              "secondaryTargetType": {"workoutTargetTypeKey": "cadence"}, "secondaryTargetValueOne": 85.0,
              "secondaryTargetValueTwo": 95.0},
             {"type": "power.zone", "min": 200.0, "max": 250.0}, "unsupported_secondary_target"),
        ],
    )
    def test_target_read_back_edge_cases(self, wire: dict, target: dict, reason: str | None) -> None:
        wire = dict(wire)
        raw = {
            "workoutName": "W",
            "sportType": {"sportTypeKey": "cycling"},
            "workoutSegments": [{
                "segmentOrder": 1,
                "sportType": {"sportTypeKey": "cycling"},
                "workoutSteps": [{
                    "type": "ExecutableStepDTO",
                    "stepOrder": 1,
                    "stepType": {"stepTypeKey": "interval"},
                    "endCondition": {"conditionTypeKey": "time"},
                    "endConditionValue": 600.0,
                    "targetType": {"workoutTargetTypeKey": wire.pop("workoutTargetTypeKey")},
                    **wire,
                }],
            }],
        }

        row = serialize_workout_detail(raw)[0]

        assert row["segments"][0]["steps"][0]["target"] == target
        if reason is None:
            assert row["write_projection"]["steps"][0]["target"] == target
        else:
            assert row["write_projection"] is None
            assert reason in {item["reason"] for item in row["write_incompatibilities"]}

    def test_long_stored_description_keeps_write_projection(self) -> None:
        # The 1024-char cap is for write input only; reconciliation reads
        # write_projection from stored workouts of any description length.
        raw = {
            "workoutName": "Easy Run",
            "description": "x" * 1025,
            "sportType": {"sportTypeKey": "running"},
            "workoutSegments": [{
                "segmentOrder": 1,
                "sportType": {"sportTypeKey": "running"},
                "workoutSteps": [{
                    "type": "ExecutableStepDTO",
                    "stepOrder": 1,
                    "stepType": {"stepTypeKey": "interval"},
                    "endCondition": {"conditionTypeKey": "time"},
                    "endConditionValue": 300,
                }],
            }],
        }

        projection = serialize_workout_detail(raw)[0]["write_projection"]

        assert projection is not None
        assert len(projection["description"]) == 1025
        assert projection["steps"] == [{"type": "interval", "duration": {"type": "time", "value": 300}}]

    def test_supported_builder_shape_has_a_write_projection(self) -> None:
        raw = {
            "workoutId": 8,
            "workoutName": "Easy Run",
            "sportType": {"sportTypeKey": "running"},
            "workoutSegments": [{
                "segmentOrder": 1,
                "sportType": {"sportTypeKey": "running"},
                "workoutSteps": [{
                    "type": "ExecutableStepDTO",
                    "stepOrder": 1,
                    "stepType": {"stepTypeKey": "interval"},
                    "endCondition": {"conditionTypeKey": "time"},
                    "endConditionValue": 300,
                    "targetType": {"workoutTargetTypeKey": "heart.rate.zone"},
                    "zoneNumber": 2,
                }],
            }],
        }

        row = serialize_workout_detail(raw)[0]

        assert row["write_compatible"] is True
        assert row["write_projection"] == {
            "name": "Easy Run",
            "sport": "running",
            "steps": [{
                "type": "interval",
                "duration": {"type": "time", "value": 300},
                "target": {"type": "heart.rate.zone", "zone": 2},
            }],
        }

    @pytest.mark.parametrize(
        ("note", "blocked"), [(None, False), ("", False), (" ", False), ("Keep it relaxed", True)]
    )
    def test_step_note_blocks_write_projection(self, note: str | None, blocked: bool) -> None:
        # The write schema has no step note; a rewrite would erase it.
        def step(description: str | None) -> dict[str, Any]:
            return {
                "type": "ExecutableStepDTO",
                "stepType": {"stepTypeKey": "interval"},
                "endCondition": {"conditionTypeKey": "time"},
                "endConditionValue": 300,
                "description": description,
            }

        raw = {
            "workoutName": "Easy Run",
            "sportType": {"sportTypeKey": "running"},
            "workoutSegments": [{"workoutSteps": [
                step(note),
                {
                    "type": "RepeatGroupDTO",
                    "stepType": {"stepTypeKey": "repeat"},
                    "numberOfIterations": 2,
                    "workoutSteps": [step(None), step(note)],
                },
            ]}],
        }
        simple = {"type": "interval", "duration": {"type": "time", "value": 300}}
        projection = {
            "name": "Easy Run",
            "sport": "running",
            "steps": [simple, {"type": "repeat", "count": 2, "steps": [simple, simple]}],
        }

        row = serialize_workout_detail(raw)[0]

        assert row["write_compatible"] is (not blocked)
        assert row["write_projection"] == (None if blocked else projection)
        assert row["write_incompatibilities"] == ([
            {"path": "segments[0].steps[0].description", "reason": "unsupported_step_note"},
            {"path": "segments[0].steps[1].steps[1].description", "reason": "unsupported_step_note"},
        ] if blocked else [])
        # Read-only comparisons can opt out: a note does not change the prescription.
        assert serialize_workout_detail(raw, ignore_step_notes=True)[0]["write_projection"] == projection

    def test_live_cadence_key_and_null_rest_target_round_trip(self) -> None:
        def step(order: int, step_type: str, **extra: Any) -> dict[str, Any]:
            return {
                "type": "ExecutableStepDTO",
                "stepOrder": order,
                "stepType": {"stepTypeKey": step_type},
                "endCondition": {"conditionTypeKey": "time"},
                "endConditionValue": 120.0,
                **extra,
            }

        raw = {
            "workoutId": 9,
            "workoutName": "Cadence",
            "sportType": {"sportTypeKey": "running"},
            "workoutSegments": [{"workoutSteps": [
                step(
                    1,
                    "interval",
                    targetType={"workoutTargetTypeId": 3, "workoutTargetTypeKey": "cadence"},
                    targetValueOne=170.0,
                    targetValueTwo=180.0,
                    zoneNumber=None,
                ),
                # Live rest steps carry targetType null, not a no.target object.
                step(2, "rest", targetType=None),
            ]}],
        }

        projection = serialize_workout_detail(raw)[0]["write_projection"]

        assert projection["steps"] == [
            {
                "type": "interval",
                "duration": {"type": "time", "value": 120.0},
                "target": {"type": "cadence.zone", "min": 170.0, "max": 180.0},
            },
            {"type": "rest", "duration": {"type": "time", "value": 120.0}},
        ]

# ---------------------------------------------------------------------------
# serialize_thresholds
# ---------------------------------------------------------------------------

class TestSerializeThresholds:

    def test_returns_two_items(self, sample_all_thresholds_raw: Any) -> None:
        result = serialize_thresholds(sample_all_thresholds_raw)
        assert len(result) == 2
        assert result[0]["sport"] == "running"
        assert result[0]["lt_hr_bpm"] == 168
        assert result[0]["lt_pace"] == "5:12"
        assert result[0]["weight_kg"] == 75.0
        cycling = next(r for r in result if r["sport"] == "cycling")
        assert cycling["ftp_watts"] == 280
        running = next(r for r in result if r["sport"] == "running")
        assert running["ftp_watts"] is None

    def test_missing_keys_return_none(self) -> None:
        result = serialize_thresholds({"thresholds": [{}]})
        assert isinstance(result, list)
        assert result[0].get("sport") is None

    def test_numeric_lt_pace_is_formatted(self) -> None:
        result = serialize_thresholds(
            {
                "thresholds": [
                    {
                        "sport": "running",
                        "lactateThresholdHeartRate": 168,
                        "lactateThresholdPace": 250,
                        "functionalThresholdPower": None,
                        "weight": 75.0,
                    }
                ]
            }
        )
        assert result[0]["lt_pace"] == "4:10"

class TestWorkoutSerializers:

    def test_workout_summary_uses_display_name_and_estimated_duration(
        self,
        sample_workout_alt_raw: Any,
    ) -> None:
        result = serialize_workout_summary(sample_workout_alt_raw)
        assert result == [
            {
                "id": 987654,
                "name": "Tempo Run",
                "sport": "Running",
                "duration_min": 60.0,
                "description": "4x10min at threshold pace",
            }
        ]

    def test_workout_detail_includes_steps_and_summary(
        self,
        sample_workout_detail_raw: Any,
    ) -> None:
        result = serialize_workout_detail(sample_workout_detail_raw)
        assert result[0]["steps_summary"] == "warmup > interval > cooldown"
        assert result[0]["steps"] == [
            {
                "step_order": 1,
                "step_type": "warmup",
                "duration_type": "time",
                "duration_value": 600,
                "target_type": None,
                "target_value_low": None,
                "target_value_high": None,
            },
            {
                "step_order": 2,
                "step_type": "interval",
                "duration_type": "time",
                "duration_value": 300,
                "target_type": "heart.rate.zone",
                "target_value_low": 160,
                "target_value_high": 170,
            },
            {
                "step_order": 3,
                "step_type": "cooldown",
                "duration_type": "time",
                "duration_value": 600,
                "target_type": None,
                "target_value_low": None,
                "target_value_high": None,
            },
        ]

    def test_workout_detail_handles_missing_segments(self, sample_workout_raw: Any) -> None:
        result = serialize_workout_detail(sample_workout_raw)
        assert result[0]["steps"] == []
        assert result[0]["steps_summary"] == ""


class TestPerformanceSerializers:

    def test_serialize_vo2max_supports_flat_and_wrapped_payloads(
        self,
        sample_vo2max_raw: Any,
        sample_vo2max_wrapped_raw: Any,
    ) -> None:
        expected = [{"date": "2026-03-11", "vo2max": 52.0, "sport": "running"}]
        assert serialize_vo2max(sample_vo2max_raw) == expected
        assert serialize_vo2max(sample_vo2max_wrapped_raw) == expected

    def test_serialize_vo2max_flattens_live_wrapper_payload(self, sample_vo2max_live_raw: Any) -> None:
        assert serialize_vo2max(sample_vo2max_live_raw) == [
            {"date": "2026-03-10", "vo2max": 54.0, "sport": "generic"},
            {"date": "2026-03-10", "vo2max": 55.0, "sport": "cycling"},
        ]
        assert COLUMNS_VO2MAX == ("date", "vo2max", "sport")

    def test_serialize_zones_gives_each_zone_low_and_high(self, sample_zone_tables_raw: Any) -> None:
        rows = serialize_zones(sample_zone_tables_raw)

        assert COLUMNS_ZONES == ("kind", "sport", "zone", "low", "high", "unit")
        hr = [(row["zone"], row["low"], row["high"]) for row in rows if row["kind"] == "heart_rate"]
        # The top HR zone ends at maxHeartRateUsed (194).
        assert hr == [(1, 118, 143), (2, 143, 163), (3, 163, 172), (4, 172, 181), (5, 181, 194)]
        no_max = {**sample_zone_tables_raw["heart_rate"][0], "maxHeartRateUsed": 181}
        assert serialize_zones({"heart_rate": [no_max]})[-1]["high"] is None
        assert {row["sport"] for row in rows if row["kind"] == "heart_rate"} == {"default"}
        cycling = [(row["zone"], row["low"], row["high"]) for row in rows if row["sport"] == "cycling"]
        assert cycling[0] == (1, 0.0, 130.0)
        assert cycling[-1] == (7, 351.0, None)
        # RUNNING power zones 6-7 read 0.0 (unused), so the table stops at zone 5.
        running = [(row["zone"], row["low"], row["high"]) for row in rows if row["sport"] == "running"]
        assert running[-1] == (5, 372.0, None) and len(running) == 5
        assert {row["unit"] for row in rows} == {"bpm", "W"}

    def test_serialize_zones_skips_missing_tables(self) -> None:
        assert serialize_zones({"heart_rate": [], "power": [None]}) == []
        assert serialize_zones(None) == []

    @pytest.mark.parametrize(
        "floors",
        [
            (0, 0, 0, 0, 0),  # unconfigured table
            (float("nan"), 130.0, 176.0),
            (-5.0, 130.0, 176.0),
            (150.0, float("inf")),
            (150.0,),  # one floor cannot bound a zone
            (0.0, 130.0, None, 211.0),  # a gap before a later floor is not a verified end
        ],
    )
    def test_serialize_zones_drops_unconfigured_tables(self, floors: tuple) -> None:
        item = {"sport": "CYCLING", **{f"zone{n}Floor": floor for n, floor in enumerate(floors, 1)}}
        assert serialize_zones({"heart_rate": [item], "power": [item]}) == []

    def test_parse_flat_lactate_merges_live_lactate_payload(
        self,
        sample_lactate_threshold_live_raw: Any,
    ) -> None:
        from garmin_cli.units import parse_flat_lactate

        # 3.75 m/s is 266.67 s/km, which rounds to 4:27.
        assert parse_flat_lactate(sample_lactate_threshold_live_raw)["running"] == {
            "lactateThresholdHeartRate": 177,
            "lactateThresholdPace": "4:27",
        }


@pytest.mark.parametrize(
    ("serializer", "payload_fixture", "expected", "columns"),
    [
        (
            serialize_body_battery,
            "sample_body_battery_raw",
            {"date": "2026-03-11", "start_level": 85, "end_level": 60, "max_level": 85},
            COLUMNS_BODY_BATTERY,
        ),
        (
            serialize_stress,
            "sample_stress_raw",
            {"date": "2026-03-11", "avg_stress": 35, "max_stress": 72},
            COLUMNS_STRESS,
        ),
        (
            serialize_spo2,
            "sample_spo2_raw",
            {"date": "2026-03-11", "avg_spo2": 97, "lowest_spo2": 93},
            COLUMNS_SPO2,
        ),
        (
            serialize_resting_hr,
            "sample_resting_hr_raw",
            {"date": "2026-03-11", "resting_hr": 52},
            COLUMNS_RESTING_HR,
        ),
        (
            serialize_training_readiness,
            "sample_training_readiness_raw",
            {"date": "2026-03-11", "score": 68, "level": "MODERATE", "latest_score": 70, "latest_level": "HIGH"},
            COLUMNS_READINESS,
        ),
        (
            serialize_training_status,
            "sample_training_status_raw",
            {
                "date": "2026-03-11",
                "training_status": "PRODUCTIVE_2",
                "acute_load": 964,
                "chronic_load": 772,
                "acwr": 1.2,
                "acwr_status": "OPTIMAL",
                "load_tunnel_min": 617.6,
                "load_tunnel_max": 1158.0,
                "monthly_load_aerobic_low": 968.64,
                "monthly_load_aerobic_high": 1659.36,
                "monthly_load_anaerobic": 151.26,
                "aerobic_low_target_min": 661,
                "aerobic_low_target_max": 1499,
                "aerobic_high_target_min": 873,
                "aerobic_high_target_max": 1711,
                "anaerobic_target_min": 279,
                "anaerobic_target_max": 837,
                "load_balance_status": "ANAEROBIC_SHORTAGE",
            },
            COLUMNS_STATUS,
        ),
    ],
)
def test_additional_health_serializers(
    request: pytest.FixtureRequest,
    serializer: Any,
    payload_fixture: str,
    expected: dict[str, Any],
    columns: tuple[str, ...],
) -> None:
    payload = request.getfixturevalue(payload_fixture)
    assert serializer(payload) == [expected]
    # expected enumerates the full row, so this also guards column order drift.
    assert columns == tuple(expected)


class TestSerializeTrainingStatusDeviceSelection:

    def test_prefers_primary_training_device(self) -> None:
        raw = {
            "mostRecentTrainingStatus": {
                "latestTrainingStatusData": {
                    "111": {"calendarDate": "2026-03-10", "trainingStatusFeedbackPhrase": "OLD"},
                    "222": {
                        "calendarDate": "2026-03-11",
                        "trainingStatusFeedbackPhrase": "PRODUCTIVE_2",
                        "primaryTrainingDevice": True,
                    },
                }
            }
        }
        row = serialize_training_status(raw)[0]
        assert row["training_status"] == "PRODUCTIVE_2"
        assert row["date"] == "2026-03-11"

    def test_balance_entry_matched_by_status_device_id(self) -> None:
        # Balance entries may lack the primaryTrainingDevice flag; the entry
        # keyed by the status device's deviceId must win over dict order.
        raw = {
            "mostRecentTrainingStatus": {
                "latestTrainingStatusData": {
                    "222": {
                        "calendarDate": "2026-03-11",
                        "deviceId": 222,
                        "trainingStatusFeedbackPhrase": "PRODUCTIVE_2",
                        "primaryTrainingDevice": True,
                    },
                }
            },
            "mostRecentTrainingLoadBalance": {
                "metricsTrainingLoadBalanceDTOMap": {
                    "111": {"trainingBalanceFeedbackPhrase": "STALE_DEVICE"},
                    "222": {"trainingBalanceFeedbackPhrase": "BALANCED"},
                }
            },
        }
        row = serialize_training_status(raw)[0]
        assert row["load_balance_status"] == "BALANCED"

    def test_balance_matched_by_map_key_when_inner_device_id_missing(self) -> None:
        # Live status entries may omit the inner deviceId field; the map key
        # the entry was selected under must still drive the balance lookup.
        raw = {
            "mostRecentTrainingStatus": {
                "latestTrainingStatusData": {
                    "222": {
                        "calendarDate": "2026-03-11",
                        "trainingStatusFeedbackPhrase": "PRODUCTIVE_2",
                        "primaryTrainingDevice": True,
                    },
                }
            },
            "mostRecentTrainingLoadBalance": {
                "metricsTrainingLoadBalanceDTOMap": {
                    "111": {"trainingBalanceFeedbackPhrase": "STALE_DEVICE"},
                    "222": {"trainingBalanceFeedbackPhrase": "BALANCED"},
                }
            },
        }
        row = serialize_training_status(raw)[0]
        assert row["load_balance_status"] == "BALANCED"

    def test_unmatched_balance_device_yields_no_balance_data(self) -> None:
        # A balance map with no entry for the status device must not leak
        # another device's balance row into the merge.
        raw = {
            "mostRecentTrainingStatus": {
                "latestTrainingStatusData": {
                    "222": {
                        "calendarDate": "2026-03-11",
                        "trainingStatusFeedbackPhrase": "PRODUCTIVE_2",
                        "primaryTrainingDevice": True,
                    },
                }
            },
            "mostRecentTrainingLoadBalance": {
                "metricsTrainingLoadBalanceDTOMap": {
                    "111": {"trainingBalanceFeedbackPhrase": "OTHER_DEVICE"},
                }
            },
        }
        row = serialize_training_status(raw)[0]
        assert row["training_status"] == "PRODUCTIVE_2"
        assert row["load_balance_status"] is None

    def test_falls_back_to_first_device_without_primary_flag(self) -> None:
        raw = {
            "mostRecentTrainingStatus": {
                "latestTrainingStatusData": {
                    "111": {"calendarDate": "2026-03-11", "trainingStatusFeedbackPhrase": "RECOVERY_1"},
                }
            }
        }
        row = serialize_training_status(raw)[0]
        assert row["training_status"] == "RECOVERY_1"

    def test_empty_payload_yields_all_none_row(self) -> None:
        row = serialize_training_status({})[0]
        assert all(value is None for value in row.values())
        assert tuple(row) == COLUMNS_STATUS


class TestSerializePersonalRecords:

    def test_mapped_running_record(self) -> None:
        rows = serialize_personal_records(
            [
                {
                    "typeId": 3,
                    "value": 1260.51,
                    "activityType": "running",
                    "activityId": 23229354391,
                    "activityName": "Morning Run",
                    "activityStartDateTimeLocalFormatted": "2026-05-01T06:30:00.0",
                }
            ]
        )
        assert rows == [
            {
                "type_id": 3,
                "label": "fastest_5km_s",
                "value": 1260.51,
                "activity_type": "running",
                "date": "2026-05-01",
                "activity_id": 23229354391,
                "activity_name": "Morning Run",
            }
        ]
        assert tuple(rows[0]) == COLUMNS_PERSONAL_RECORDS

    def test_unmapped_type_id_keeps_raw_value_with_null_label(self) -> None:
        # Swim/steps record ids (16-22) are not confidently mapped yet.
        row = serialize_personal_records([{"typeId": 18, "value": 36.19}])[0]
        assert row["type_id"] == 18
        assert row["label"] is None
        assert row["value"] == 36.19

    def test_aggregate_record_date_falls_back_to_pr_start(self) -> None:
        # Steps/goal records carry no activity timestamps.
        row = serialize_personal_records(
            [{"typeId": 13, "value": 208522.0, "prStartTimeGmtFormatted": "2026-02-02T00:00:00.0"}]
        )[0]
        assert row["label"] == "most_steps_week"
        assert row["date"] == "2026-02-02"
        assert row["activity_id"] is None

    def test_empty_input(self) -> None:
        assert serialize_personal_records([]) == []
        assert serialize_personal_records(None) == []

    def test_non_list_payload_yields_no_rows(self) -> None:
        # A wrapper/error dict must not project as one all-null record.
        assert serialize_personal_records({}) == []
        assert serialize_personal_records({"error": "not found"}) == []
        assert serialize_personal_records(["not-a-dict", 42]) == []


# ---------------------------------------------------------------------------
# serialize_activity_detail
# ---------------------------------------------------------------------------

class TestSerializeActivityDetail:

    def test_training_response_from_detail_payload_shape(self) -> None:
        # The single-activity detail payload stores the aerobic value under
        # summaryDTO.trainingEffect (not aerobicTrainingEffect) and the workout
        # link under metadataDTO.associatedWorkoutId (verified live 2026-07-07).
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 23507942205,
            "activityType": {"typeKey": "lap_swimming"},
            "metadataDTO": {"associatedWorkoutId": 1621266179},
            "summaryDTO": {
                "trainingEffect": 3.1,
                "anaerobicTrainingEffect": 0.9,
                "trainingEffectLabel": "AEROBIC_BASE",
                "activityTrainingLoad": 102.45,
            },
        }
        row = serialize_activity_detail(raw)[0]
        assert row["aerobic_training_effect"] == 3.1
        assert row["anaerobic_training_effect"] == 0.9
        assert row["training_effect_label"] == "AEROBIC_BASE"
        assert row["training_load"] == pytest.approx(102.45)
        assert row["workout_id"] == 1621266179

    def test_training_response_from_search_list_shape(self) -> None:
        # Search-list items spell the aerobic value aerobicTrainingEffect at
        # top level and carry no metadataDTO.
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 23496797066,
            "activityType": {"typeKey": "virtual_ride"},
            "aerobicTrainingEffect": 2.8,
            "trainingEffectLabel": "LACTATE_THRESHOLD",
            "activityTrainingLoad": 174.67,
        }
        row = serialize_activity_detail(raw)[0]
        assert row["aerobic_training_effect"] == 2.8
        assert row["training_effect_label"] == "LACTATE_THRESHOLD"
        assert row["training_load"] == pytest.approx(174.67)
        assert row["workout_id"] is None

    def test_cycling_all_power_cadence_elevation(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 1,
            "startTimeLocal": "2026-04-01T08:00:00",
            "activityName": "Morning Ride",
            "activityType": {"typeKey": "cycling"},
            "distance": 50000.0,
            "duration": 5400.0,
            "averageHR": 145,
            "maxHR": 178,
            "calories": 850,
            "elevationGain": 600.0,
            "elevationLoss": 580.0,
            "averageSpeed": 9.259,
            "maxSpeed": 15.0,
            "averageBikingCadenceInRevPerMinute": 85.0,
            "averagePower": 210.0,
            "maxPower": 650.0,
            "normPower": 230.0,
            "trainingStressScore": 120.5,
            "intensityFactor": 0.92,
        }
        result = serialize_activity_detail(raw)
        assert len(result) == 1
        row = result[0]
        # base fields
        assert row["id"] == 1
        assert row["name"] == "Morning Ride"
        assert row["type"] == "cycling"
        assert row["distance_km"] == pytest.approx(50.0, rel=0.01)
        assert row["duration_min"] == pytest.approx(90.0, rel=0.01)
        assert row["avg_hr"] == 145
        # extended fields
        assert row["max_hr"] == 178
        assert row["calories"] == 850
        assert row["elevation_gain_m"] == pytest.approx(600.0, rel=0.01)
        assert row["elevation_loss_m"] == pytest.approx(580.0, rel=0.01)
        assert row["avg_speed_kmh"] == pytest.approx(9.259 * 3.6, rel=0.01)
        assert row["max_speed_kmh"] == pytest.approx(15.0 * 3.6, rel=0.01)
        assert row["avg_cadence_rpm"] == pytest.approx(85.0, rel=0.01)
        assert row["avg_cadence_spm"] is None
        assert row["avg_power_w"] == pytest.approx(210.0, rel=0.01)
        assert row["max_power_w"] == pytest.approx(650.0, rel=0.01)
        assert row["norm_power_w"] == pytest.approx(230.0, rel=0.01)
        assert row["tss"] == pytest.approx(120.5, rel=0.01)
        assert row["intensity_factor"] == pytest.approx(0.92, rel=0.01)

    def test_running_cadence_spm_no_power(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 2,
            "startTimeLocal": "2026-04-02T06:00:00",
            "activityName": "Easy Run",
            "activityType": {"typeKey": "running"},
            "distance": 10000.0,
            "duration": 3600.0,
            "averageHR": 150,
            "maxHR": 170,
            "calories": 600,
            "averageRunningCadenceInStepsPerMinute": 180.0,
        }
        result = serialize_activity_detail(raw)
        row = result[0]
        assert row["avg_cadence_spm"] == pytest.approx(180.0, rel=0.01)
        assert row["avg_cadence_rpm"] is None
        assert row["avg_power_w"] is None
        assert row["max_power_w"] is None
        assert row["norm_power_w"] is None

    def test_no_extended_fields_returns_nulls(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 3,
            "startTimeLocal": "2026-04-03T10:00:00",
            "activityName": "Walk",
            "activityType": {"typeKey": "walking"},
        }
        result = serialize_activity_detail(raw)
        assert len(result) == 1
        row = result[0]
        assert row["max_hr"] is None
        assert row["calories"] is None
        assert row["elevation_gain_m"] is None
        assert row["elevation_loss_m"] is None
        assert row["avg_speed_kmh"] is None
        assert row["max_speed_kmh"] is None
        assert row["avg_cadence_spm"] is None
        assert row["avg_cadence_rpm"] is None
        assert row["avg_power_w"] is None
        assert row["max_power_w"] is None
        assert row["norm_power_w"] is None
        assert row["tss"] is None
        assert row["intensity_factor"] is None

    def test_summary_dto_fallback_for_extended_fields(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 4,
            "activityName": "Ride",
            "activityType": {"typeKey": "cycling"},
            "summaryDTO": {
                "startTimeLocal": "2026-04-04T07:00:00",
                "distance": 20000.0,
                "duration": 3600.0,
                "averageHR": 140,
                "maxHR": 175,
                "calories": 500,
                "elevationGain": 200.0,
                "elevationLoss": 190.0,
                "averageSpeed": 5.556,
                "maxSpeed": 12.0,
                "averageBikingCadenceInRevPerMinute": 80.0,
                "averagePower": 180.0,
                "maxPower": 400.0,
                "normPower": 200.0,
                "trainingStressScore": 80.0,
                "intensityFactor": 0.85,
            },
        }
        result = serialize_activity_detail(raw)
        row = result[0]
        assert row["max_hr"] == 175
        assert row["calories"] == 500
        assert row["elevation_gain_m"] == pytest.approx(200.0, rel=0.01)
        assert row["avg_speed_kmh"] == pytest.approx(5.556 * 3.6, rel=0.01)
        assert row["avg_power_w"] == pytest.approx(180.0, rel=0.01)
        assert row["tss"] == pytest.approx(80.0, rel=0.01)

    def test_top_level_preferred_over_summary_dto_for_extended(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 10,
            "activityType": {"typeKey": "cycling"},
            "maxHR": 185,
            "calories": 900,
            "elevationGain": 300.0,
            "averageSpeed": 8.0,
            "averagePower": 250.0,
            "summaryDTO": {
                "maxHR": 170,
                "calories": 800,
                "elevationGain": 200.0,
                "averageSpeed": 6.0,
                "averagePower": 200.0,
            },
        }
        result = serialize_activity_detail(raw)
        row = result[0]
        assert row["max_hr"] == 185
        assert row["calories"] == 900
        assert row["elevation_gain_m"] == pytest.approx(300.0, rel=0.01)
        assert row["avg_speed_kmh"] == pytest.approx(8.0 * 3.6, rel=0.01)
        assert row["avg_power_w"] == pytest.approx(250.0, rel=0.01)

    def test_hybrid_top_level_and_summary_dto_for_extended(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 11,
            "activityType": {"typeKey": "cycling"},
            "maxHR": 185,
            "averagePower": 250.0,
            "summaryDTO": {
                "calories": 800,
                "elevationGain": 200.0,
                "averageSpeed": 6.0,
            },
        }
        result = serialize_activity_detail(raw)
        row = result[0]
        assert row["max_hr"] == 185
        assert row["calories"] == 800
        assert row["elevation_gain_m"] == pytest.approx(200.0, rel=0.01)
        assert row["avg_speed_kmh"] == pytest.approx(6.0 * 3.6, rel=0.01)
        assert row["avg_power_w"] == pytest.approx(250.0, rel=0.01)

    def test_speed_zero_converts_to_zero(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 5,
            "activityType": {"typeKey": "running"},
            "averageSpeed": 0.0,
            "maxSpeed": 0.0,
        }
        result = serialize_activity_detail(raw)
        assert result[0]["avg_speed_kmh"] == pytest.approx(0.0)
        assert result[0]["max_speed_kmh"] == pytest.approx(0.0)

    def test_speed_null_stays_null(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 6,
            "activityType": {"typeKey": "running"},
        }
        result = serialize_activity_detail(raw)
        assert result[0]["avg_speed_kmh"] is None
        assert result[0]["max_speed_kmh"] is None

    def test_columns_activity_detail_exists(self) -> None:
        from garmin_cli.serializers import COLUMNS_ACTIVITY_DETAIL
        for col in (
            "id", "date", "name", "type", "distance_km", "duration_min", "avg_hr",
            "max_hr", "calories", "elevation_gain_m", "elevation_loss_m",
            "avg_speed_kmh", "max_speed_kmh",
            "avg_cadence_spm", "avg_cadence_rpm",
            "avg_power_w", "max_power_w", "norm_power_w",
            "tss", "intensity_factor",
        ):
            assert col in COLUMNS_ACTIVITY_DETAIL


# ---------------------------------------------------------------------------
# Sport-aware activity detail (U4): union schema + sport-specific projection
# ---------------------------------------------------------------------------


class TestSportAwareActivityDetail:
    """Detail rows must contain every UNION_COLUMNS key regardless of sport."""

    def test_cycling_row_has_union_keys_with_running_swim_as_none(self) -> None:
        from garmin_cli.serializers import COLUMNS_ACTIVITY_DETAIL, serialize_activity_detail
        raw = {
            "activityId": 100,
            "activityType": {"typeKey": "cycling"},
            "averagePower": 220.0,
            "normPower": 240.0,
        }
        row = serialize_activity_detail(raw)[0]
        # every union column is present
        assert set(row.keys()) == set(COLUMNS_ACTIVITY_DETAIL)
        # cycling values populated
        assert row["avg_power_w"] == pytest.approx(220.0)
        assert row["norm_power_w"] == pytest.approx(240.0)
        # running-only & swim-only keys are present but null
        for key in ("avg_ground_contact_time", "avg_vertical_oscillation",
                    "avg_stride_length", "swolf", "total_strokes"):
            assert key in row
            assert row[key] is None

    def test_running_projects_running_dynamics(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 200,
            "activityType": {"typeKey": "running"},
            "averageRunningCadenceInStepsPerMinute": 180.0,
            "avgGroundContactTime": 240,
            "avgVerticalOscillation": 8.4,
            "avgVerticalRatio": 6.5,
            "avgStrideLength": 132.0,
            "aerobicTrainingEffect": 3.2,
            "anaerobicTrainingEffect": 1.4,
        }
        row = serialize_activity_detail(raw)[0]
        assert row["avg_cadence_spm"] == pytest.approx(180.0)
        assert row["avg_ground_contact_time"] == 240
        assert row["avg_vertical_oscillation"] == pytest.approx(8.4)
        assert row["avg_vertical_ratio"] == pytest.approx(6.5)
        assert row["avg_stride_length"] == pytest.approx(132.0)
        assert row["aerobic_training_effect"] == pytest.approx(3.2)
        assert row["anaerobic_training_effect"] == pytest.approx(1.4)
        # cycling power should remain null
        assert row["avg_power_w"] is None
        assert row["norm_power_w"] is None
        assert row["tss"] is None

    def test_lap_swim_projects_swim_metrics(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 300,
            "activityType": {"typeKey": "lap_swimming"},
            "avgSwolf": 38,
            "strokes": 720,
            "averageStrokeRate": 28.5,
            "avgStrokeDistance": 1.85,
        }
        row = serialize_activity_detail(raw)[0]
        assert row["swolf"] == 38
        assert row["total_strokes"] == 720
        assert row["avg_stroke_rate"] == pytest.approx(28.5)
        assert row["distance_per_stroke"] == pytest.approx(1.85)
        # cycling/running keys remain null
        assert row["avg_power_w"] is None
        assert row["avg_ground_contact_time"] is None

    def test_summary_dto_fallback_for_running_dynamics(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 201,
            "activityType": {"typeKey": "running"},
            "summaryDTO": {
                "avgGroundContactTime": 250,
                "avgVerticalOscillation": 9.0,
            },
        }
        row = serialize_activity_detail(raw)[0]
        assert row["avg_ground_contact_time"] == 250
        assert row["avg_vertical_oscillation"] == pytest.approx(9.0)

    def test_unknown_sport_falls_back_to_universal_only(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {
            "activityId": 999,
            "activityType": {"typeKey": "weightlifting"},
            "calories": 200,
            "maxHR": 150,
        }
        row = serialize_activity_detail(raw)[0]
        # universal keys populated
        assert row["calories"] == 200
        assert row["max_hr"] == 150
        # sport-specific keys remain null
        assert row["avg_power_w"] is None
        assert row["avg_ground_contact_time"] is None
        assert row["swolf"] is None

    def test_missing_activity_type_uses_default(self) -> None:
        from garmin_cli.serializers import serialize_activity_detail
        raw = {"activityId": 1, "calories": 100}
        row = serialize_activity_detail(raw)[0]
        assert row["calories"] == 100
        # all sport-specific keys are present and null
        assert row["avg_power_w"] is None
        assert row["swolf"] is None


class TestColumnsForSportInSerializers:

    def test_columns_for_sport_importable_from_serializers(self) -> None:
        from garmin_cli.serializers import columns_for_sport
        cycling_cols = columns_for_sport("cycling")
        assert "avg_power_w" in cycling_cols
        assert "avg_ground_contact_time" not in cycling_cols


# ---------------------------------------------------------------------------
# Activity laps serializer (U7)
# ---------------------------------------------------------------------------


class TestSerializeActivityLaps:

    def test_cycling_laps_populate_power_columns(self) -> None:
        from garmin_cli.serializers import serialize_activity_laps
        activity = {"activityType": {"typeKey": "cycling"}}
        splits = {
            "lapDTOs": [
                {
                    "duration": 600.0, "distance": 5000.0,
                    "averageHR": 145, "maxHR": 165,
                    "averagePower": 220, "maxPower": 480, "normalizedPower": 235,
                },
                {
                    "duration": 540.0, "distance": 4500.0,
                    "averageHR": 152, "maxHR": 172,
                    "averagePower": 240, "maxPower": 510, "normalizedPower": 250,
                },
            ],
        }
        rows = serialize_activity_laps(activity, splits)
        assert len(rows) == 2
        assert rows[0]["lap_index"] == 1
        assert rows[1]["lap_index"] == 2
        assert rows[0]["avg_power_w"] == 220
        assert rows[0]["norm_power_w"] == 235
        assert rows[0]["distance_km"] == pytest.approx(5.0, rel=0.01)
        assert rows[0]["duration_min"] == pytest.approx(10.0, rel=0.01)
        # running fields are present but null for cycling laps
        for key in ("avg_ground_contact_time", "avg_vertical_oscillation",
                    "avg_vertical_ratio", "avg_stride_length"):
            assert key in rows[0]
            assert rows[0][key] is None

    def test_running_laps_populate_dynamics_columns(self) -> None:
        from garmin_cli.serializers import serialize_activity_laps
        activity = {"activityType": {"typeKey": "running"}}
        splits = {
            "lapDTOs": [
                {
                    "duration": 480.0, "distance": 1000.0,
                    "averageHR": 162, "maxHR": 175,
                    "avgGroundContactTime": 235, "avgVerticalOscillation": 8.2,
                    "avgVerticalRatio": 6.1, "avgStrideLength": 130.0,
                },
            ],
        }
        rows = serialize_activity_laps(activity, splits)
        assert len(rows) == 1
        row = rows[0]
        assert row["avg_ground_contact_time"] == 235
        assert row["avg_vertical_oscillation"] == pytest.approx(8.2)
        assert row["avg_vertical_ratio"] == pytest.approx(6.1)
        assert row["avg_stride_length"] == pytest.approx(130.0)
        # cycling power fields present but null
        assert row["avg_power_w"] is None
        assert row["norm_power_w"] is None

    def test_lap_swimming_returns_per_pool_length_rows(self) -> None:
        from garmin_cli.serializers import serialize_activity_laps
        activity = {"activityType": {"typeKey": "lap_swimming"}}
        typed_splits = {
            "lengthDTOs": [
                {"duration": 25.0, "distance": 25.0, "swolf": 38, "swimStroke": "FREESTYLE",
                 "strokes": 14, "averageSwimCadenceInStrokesPerMinute": 30.0},
                {"duration": 26.0, "distance": 25.0, "swolf": 39, "swimStroke": "FREESTYLE",
                 "strokes": 15, "averageSwimCadenceInStrokesPerMinute": 31.0},
                {"duration": 28.0, "distance": 25.0, "swolf": 40, "swimStroke": "BACKSTROKE",
                 "strokes": 16, "averageSwimCadenceInStrokesPerMinute": 33.0},
            ],
        }
        rows = serialize_activity_laps(activity, typed_splits)
        assert len(rows) == 3
        assert rows[0]["lap_index"] == 1
        assert rows[0]["swolf"] == 38
        assert rows[0]["stroke_type"] == "FREESTYLE"
        assert rows[0]["strokes"] == 14
        assert rows[0]["avg_stroke_rate"] == 30.0
        assert rows[2]["stroke_type"] == "BACKSTROKE"

    def test_open_water_swim_uses_lap_dtos_not_length_dtos(self) -> None:
        from garmin_cli.serializers import serialize_activity_laps
        activity = {"activityType": {"typeKey": "open_water_swimming"}}
        splits = {
            "lapDTOs": [
                {"duration": 600.0, "distance": 1000.0, "averageHR": 140},
            ],
        }
        rows = serialize_activity_laps(activity, splits)
        assert len(rows) == 1
        assert rows[0]["distance_km"] == pytest.approx(1.0)
        assert rows[0]["avg_hr"] == 140
        # OWS uses run/bike shape (no swolf/strokes columns)
        assert "swolf" not in rows[0]

    def test_empty_payload_returns_empty_list(self) -> None:
        from garmin_cli.serializers import serialize_activity_laps
        assert serialize_activity_laps({"activityType": {"typeKey": "cycling"}}, {}) == []
        assert serialize_activity_laps({}, None) == []
        assert serialize_activity_laps({}, {"lapDTOs": []}) == []

    def test_missing_power_fields_are_null(self) -> None:
        from garmin_cli.serializers import serialize_activity_laps
        activity = {"activityType": {"typeKey": "cycling"}}
        splits = {"lapDTOs": [{"duration": 600.0, "distance": 5000.0, "averageHR": 145}]}
        row = serialize_activity_laps(activity, splits)[0]
        assert row["avg_power_w"] is None
        assert row["max_power_w"] is None
        assert row["norm_power_w"] is None
        # base fields populated
        assert row["avg_hr"] == 145

    def test_unknown_sport_falls_through_to_lap_dtos(self) -> None:
        from garmin_cli.serializers import serialize_activity_laps
        activity = {"activityType": {"typeKey": "weightlifting"}}
        splits = {"lapDTOs": [{"duration": 60.0, "distance": 0.0, "averageHR": 130}]}
        rows = serialize_activity_laps(activity, splits)
        assert len(rows) == 1
        assert rows[0]["avg_hr"] == 130


# ---------------------------------------------------------------------------
# Activity HR zones serializer
# ---------------------------------------------------------------------------


class TestSerializeActivityHrZones:

    def test_returns_one_row_per_zone(self) -> None:
        from garmin_cli.serializers import serialize_activity_hr_zones
        zones = [
            {"zoneNumber": 1, "zoneLowBoundary": 90, "zoneHighBoundary": 109, "secsInZone": 600},
            {"zoneNumber": 2, "zoneLowBoundary": 110, "zoneHighBoundary": 129, "secsInZone": 1200},
            {"zoneNumber": 3, "zoneLowBoundary": 130, "zoneHighBoundary": 149, "secsInZone": 1800},
            {"zoneNumber": 4, "zoneLowBoundary": 150, "zoneHighBoundary": 169, "secsInZone": 900},
            {"zoneNumber": 5, "zoneLowBoundary": 170, "zoneHighBoundary": 200, "secsInZone": 300},
        ]
        rows = serialize_activity_hr_zones(zones)
        assert len(rows) == 5
        assert rows[0]["zone"] == 1
        assert rows[0]["zone_low_bpm"] == 90
        assert rows[0]["zone_high_bpm"] == 109
        assert rows[0]["minutes_in_zone"] == pytest.approx(10.0)
        assert rows[0]["seconds_in_zone"] == 600

    def test_sorts_by_zone_number(self) -> None:
        from garmin_cli.serializers import serialize_activity_hr_zones
        zones = [
            {"zoneNumber": 3, "secsInZone": 900},
            {"zoneNumber": 1, "secsInZone": 300},
            {"zoneNumber": 2, "secsInZone": 600},
        ]
        rows = serialize_activity_hr_zones(zones)
        assert [r["zone"] for r in rows] == [1, 2, 3]

    def test_empty_returns_empty(self) -> None:
        from garmin_cli.serializers import serialize_activity_hr_zones
        assert serialize_activity_hr_zones([]) == []
        assert serialize_activity_hr_zones(None) == []

    def test_zero_seconds_emits_row_with_zero_minutes(self) -> None:
        from garmin_cli.serializers import serialize_activity_hr_zones
        rows = serialize_activity_hr_zones([{"zoneNumber": 5, "secsInZone": 0}])
        assert len(rows) == 1
        assert rows[0]["minutes_in_zone"] == 0.0

    def test_missing_boundaries_yield_none(self) -> None:
        from garmin_cli.serializers import serialize_activity_hr_zones
        rows = serialize_activity_hr_zones([{"zoneNumber": 1, "secsInZone": 60}])
        assert rows[0]["zone_low_bpm"] is None
        assert rows[0]["zone_high_bpm"] is None
        assert rows[0]["minutes_in_zone"] == pytest.approx(1.0)

    def test_columns_lockstep_with_row_keys(self) -> None:
        """Guard against COLUMNS_ACTIVITY_HR_ZONES drifting from the row shape
        (regression: seconds_in_zone was emitted but missing from the column
        tuple, so table/CSV output silently dropped it)."""
        from garmin_cli.serializers import (
            COLUMNS_ACTIVITY_HR_ZONES,
            serialize_activity_hr_zones,
        )
        rows = serialize_activity_hr_zones(
            [{"zoneNumber": 1, "zoneLowBoundary": 90, "zoneHighBoundary": 109, "secsInZone": 600}]
        )
        assert tuple(rows[0].keys()) == COLUMNS_ACTIVITY_HR_ZONES


# ---------------------------------------------------------------------------
# Metrics descriptors (U12)
# ---------------------------------------------------------------------------


class TestSerializeCapabilityManifest:
    """U11: capability manifest covers full registry union with two reasons."""

    def test_cycling_with_power_omits_power_from_manifest(self) -> None:
        from garmin_cli.serializers import (
            MANIFEST_REASON_ABSENT,
            MANIFEST_REASON_NOT_APPLICABLE,
            serialize_activity_detail,
            serialize_capability_manifest,
        )
        raw = {
            "activityId": 1, "activityType": {"typeKey": "cycling"},
            "averagePower": 220.0, "normPower": 240.0, "maxPower": 600.0,
            "trainingStressScore": 95.0, "intensityFactor": 0.88,
        }
        projected = serialize_activity_detail(raw)[0]
        manifest = serialize_capability_manifest(raw, projected)
        fields = {entry["field"]: entry["reason"] for entry in manifest}
        # cycling values present → not in manifest
        for key in ("avg_power_w", "norm_power_w", "tss", "intensity_factor"):
            assert key not in fields
        # running and swim metrics tagged not_applicable_to_sport
        for key in ("avg_ground_contact_time", "avg_stride_length", "swolf", "total_strokes"):
            assert fields.get(key) == MANIFEST_REASON_NOT_APPLICABLE

    def test_cycling_without_ftp_marks_tss_absent(self) -> None:
        from garmin_cli.serializers import (
            MANIFEST_REASON_ABSENT,
            serialize_activity_detail,
            serialize_capability_manifest,
        )
        raw = {
            "activityId": 1, "activityType": {"typeKey": "cycling"},
            "averagePower": 220.0,  # NP, IF, TSS unset (no FTP)
        }
        projected = serialize_activity_detail(raw)[0]
        manifest = serialize_capability_manifest(raw, projected)
        fields = {entry["field"]: entry["reason"] for entry in manifest}
        # NP, IF, TSS are cycling-applicable but absent
        assert fields.get("norm_power_w") == MANIFEST_REASON_ABSENT
        assert fields.get("tss") == MANIFEST_REASON_ABSENT
        assert fields.get("intensity_factor") == MANIFEST_REASON_ABSENT

    def test_lap_swim_marks_run_and_bike_metrics_not_applicable(self) -> None:
        from garmin_cli.serializers import (
            MANIFEST_REASON_NOT_APPLICABLE,
            serialize_activity_detail,
            serialize_capability_manifest,
        )
        raw = {
            "activityId": 1, "activityType": {"typeKey": "lap_swimming"},
            "avgSwolf": 38, "strokes": 720,
        }
        projected = serialize_activity_detail(raw)[0]
        manifest = serialize_capability_manifest(raw, projected)
        fields = {entry["field"]: entry["reason"] for entry in manifest}
        for key in ("avg_power_w", "norm_power_w", "tss", "intensity_factor",
                    "avg_cadence_rpm", "avg_ground_contact_time",
                    "avg_vertical_oscillation", "avg_stride_length",
                    "avg_cadence_spm"):
            assert fields.get(key) == MANIFEST_REASON_NOT_APPLICABLE

    def test_running_without_hrm_pro_marks_dynamics_absent(self) -> None:
        from garmin_cli.serializers import (
            MANIFEST_REASON_ABSENT,
            serialize_activity_detail,
            serialize_capability_manifest,
        )
        raw = {
            "activityId": 1, "activityType": {"typeKey": "running"},
            "averageRunningCadenceInStepsPerMinute": 175,
            # GCT/VO/VR/stride absent
        }
        projected = serialize_activity_detail(raw)[0]
        manifest = serialize_capability_manifest(raw, projected)
        fields = {entry["field"]: entry["reason"] for entry in manifest}
        assert fields.get("avg_ground_contact_time") == MANIFEST_REASON_ABSENT
        assert fields.get("avg_vertical_oscillation") == MANIFEST_REASON_ABSENT
        assert fields.get("avg_stride_length") == MANIFEST_REASON_ABSENT

    def test_universal_entry_only_emits_absent_never_not_applicable(self) -> None:
        from garmin_cli.serializers import (
            MANIFEST_REASON_NOT_APPLICABLE,
            serialize_activity_detail,
            serialize_capability_manifest,
        )
        # max_hr is universal (sports=None); for any sport it should never be
        # tagged not_applicable. Test for cycling, running, swim.
        for type_key in ("cycling", "running", "lap_swimming", "open_water_swimming"):
            raw = {"activityId": 1, "activityType": {"typeKey": type_key}, "maxHR": 180}
            projected = serialize_activity_detail(raw)[0]
            manifest = serialize_capability_manifest(raw, projected)
            for entry in manifest:
                if entry["field"] == "max_hr":
                    assert entry["reason"] != MANIFEST_REASON_NOT_APPLICABLE

    def test_empty_when_all_applicable_and_present(self) -> None:
        from garmin_cli.metrics.registry import REGISTRY
        from garmin_cli.serializers import serialize_capability_manifest
        # Build a "perfect cycling" payload that populates every cycling-applicable
        # metric so manifest should only contain not_applicable_to_sport entries
        # for non-cycling fields.
        raw = {
            "activityId": 1, "activityType": {"typeKey": "cycling"},
            "averageHR": 145, "maxHR": 180, "calories": 800,
            "elevationGain": 200.0, "elevationLoss": 200.0,
            "averageSpeed": 8.0, "maxSpeed": 15.0,
            "averageBikingCadenceInRevPerMinute": 85.0,
            "averagePower": 220, "maxPower": 600, "normPower": 235,
            "trainingStressScore": 90, "intensityFactor": 0.88,
            "aerobicTrainingEffect": 3.5, "anaerobicTrainingEffect": 1.2,
            "vO2MaxValue": 55.0, "recoveryTime": 1440,
            "startTimeLocal": "2026-04-01", "activityName": "Ride",
            "distance": 50000.0, "duration": 5400.0,
        }
        from garmin_cli.serializers import serialize_activity_detail
        projected = serialize_activity_detail(raw)[0]
        manifest = serialize_capability_manifest(raw, projected)
        # cycling-specific present-and-populated keys do not appear
        for key in ("avg_power_w", "norm_power_w", "tss", "intensity_factor",
                    "avg_cadence_rpm", "aerobic_training_effect", "vo2max"):
            assert all(e["field"] != key for e in manifest)

    def test_leg_index_set_when_provided(self) -> None:
        from garmin_cli.serializers import serialize_capability_manifest
        raw = {"activityId": 1, "activityType": {"typeKey": "running"}}
        manifest = serialize_capability_manifest(raw, leg_index=2)
        assert manifest, "expected non-empty manifest for running activity"
        for entry in manifest:
            assert entry["leg_index"] == 2

    def test_leg_index_none_by_default(self) -> None:
        from garmin_cli.serializers import serialize_capability_manifest
        raw = {"activityId": 1, "activityType": {"typeKey": "running"}}
        manifest = serialize_capability_manifest(raw)
        for entry in manifest:
            assert entry["leg_index"] is None

    def test_unknown_sport_marks_all_sport_specific_not_applicable(self) -> None:
        from garmin_cli.serializers import (
            MANIFEST_REASON_NOT_APPLICABLE,
            serialize_capability_manifest,
        )
        raw = {"activityId": 1, "activityType": {"typeKey": "weightlifting"}}
        manifest = serialize_capability_manifest(raw)
        # every sport-specific metric (sports != None) should be tagged
        sport_specific = [e for e in manifest if e["reason"] == MANIFEST_REASON_NOT_APPLICABLE]
        assert len(sport_specific) >= 5  # at least running + cycling + swim metrics

    def test_manifest_summary_counts(self) -> None:
        from garmin_cli.serializers import (
            MANIFEST_REASON_ABSENT,
            MANIFEST_REASON_NOT_APPLICABLE,
            manifest_summary_counts,
        )
        manifest = [
            {"field": "a", "reason": MANIFEST_REASON_NOT_APPLICABLE, "leg_index": None},
            {"field": "b", "reason": MANIFEST_REASON_NOT_APPLICABLE, "leg_index": None},
            {"field": "c", "reason": MANIFEST_REASON_ABSENT, "leg_index": None},
        ]
        not_app, absent = manifest_summary_counts(manifest)
        assert not_app == 2
        assert absent == 1


class TestSerializeMetricsDescriptors:

    def test_returns_one_row_per_descriptor(self) -> None:
        from garmin_cli.serializers import serialize_metrics_descriptors
        details = {
            "metricDescriptors": [
                {"key": "directHeartRate", "unit": {"key": "bpm"}, "metricsIndex": 0},
                {"key": "directPower", "unit": {"key": "W"}, "metricsIndex": 1},
                {"key": "directSpeed", "unit": {"key": "mps"}, "metricsIndex": 2},
            ],
        }
        rows = serialize_metrics_descriptors(details)
        assert len(rows) == 3
        assert rows[0] == {"key": "directHeartRate", "unit": "bpm", "metricsIndex": 0}
        assert rows[1] == {"key": "directPower", "unit": "W", "metricsIndex": 1}

    def test_descriptor_with_string_unit(self) -> None:
        from garmin_cli.serializers import serialize_metrics_descriptors
        details = {"metricDescriptors": [{"key": "x", "unit": "raw", "metricsIndex": 0}]}
        rows = serialize_metrics_descriptors(details)
        assert rows[0]["unit"] == "raw"

    def test_missing_unit_emits_none(self) -> None:
        from garmin_cli.serializers import serialize_metrics_descriptors
        details = {"metricDescriptors": [{"key": "x", "metricsIndex": 7}]}
        rows = serialize_metrics_descriptors(details)
        assert rows[0]["unit"] is None
        assert rows[0]["metricsIndex"] == 7

    def test_empty_returns_empty(self) -> None:
        from garmin_cli.serializers import serialize_metrics_descriptors
        assert serialize_metrics_descriptors({}) == []
        assert serialize_metrics_descriptors({"metricDescriptors": []}) == []
        assert serialize_metrics_descriptors(None) == []


class TestSerializeDetailMetrics:

    DETAILS = {
        "metricDescriptors": [
            {"key": "directTimestamp", "unit": None, "metricsIndex": 0},
            {"key": "directHeartRate", "unit": {"key": "bpm"}, "metricsIndex": 1},
            {"key": "directPower", "unit": {"key": "watt"}, "metricsIndex": 2},
        ],
        "activityDetailMetrics": [
            {"metrics": [1000, 120, 200]},
            {"metrics": [2000, 130]},
            "junk",
            {"metrics": [3000, 140, 210]},
        ],
    }

    def test_pivots_samples_to_rows(self) -> None:
        from garmin_cli.serializers import serialize_detail_metrics
        rows = serialize_detail_metrics(self.DETAILS)
        assert len(rows) == 3
        assert rows[0] == {"directTimestamp": 1000, "directHeartRate": 120, "directPower": 200}

    def test_short_sample_pads_none(self) -> None:
        from garmin_cli.serializers import serialize_detail_metrics
        rows = serialize_detail_metrics(self.DETAILS)
        assert rows[1] == {"directTimestamp": 2000, "directHeartRate": 130, "directPower": None}

    def test_metric_filter_selects_and_orders(self) -> None:
        from garmin_cli.serializers import serialize_detail_metrics
        rows = serialize_detail_metrics(self.DETAILS, ("directPower", "directTimestamp"))
        assert list(rows[0].keys()) == ["directPower", "directTimestamp"]
        assert rows[0] == {"directPower": 200, "directTimestamp": 1000}

    def test_unknown_metric_raises_invalid_input(self) -> None:
        from garmin_cli.exceptions import GarminCliError
        from garmin_cli.serializers import serialize_detail_metrics
        with pytest.raises(GarminCliError) as excinfo:
            serialize_detail_metrics(self.DETAILS, ("nope",))
        assert excinfo.value.error_code == "INVALID_INPUT"
        assert "nope" in str(excinfo.value)
        assert "directHeartRate" in str(excinfo.value)

    def test_empty_or_malformed_returns_empty(self) -> None:
        from garmin_cli.serializers import serialize_detail_metrics
        assert serialize_detail_metrics({}) == []
        assert serialize_detail_metrics(None) == []
        assert serialize_detail_metrics({"metricDescriptors": self.DETAILS["metricDescriptors"]}) == []
        assert serialize_detail_metrics({**self.DETAILS, "activityDetailMetrics": "junk"}) == []


class TestSerializeBodyBatteryReportsDaily:
    """reports/daily shape: epoch-millis [timestamp, level] pairs + a "date" field."""

    ITEM = {
        "date": "2026-07-04",
        "charged": 79,
        "drained": 86,
        "bodyBatteryValuesArray": [[1783000000000, 11], [1783010000000, 88], [1783020000000, 5]],
    }

    def test_reports_daily_row(self) -> None:
        assert serialize_body_battery([self.ITEM]) == [
            {"date": "2026-07-04", "start_level": 11, "end_level": 5, "max_level": 88}
        ]

    def test_null_levels_skipped(self) -> None:
        item = {**self.ITEM, "bodyBatteryValuesArray": [[1, None], [2, 40], [3, 70], [4, None]]}
        assert serialize_body_battery([item]) == [
            {"date": "2026-07-04", "start_level": 40, "end_level": 70, "max_level": 70}
        ]

    def test_empty_values_array_skipped(self) -> None:
        assert serialize_body_battery([{"date": "2026-07-04", "bodyBatteryValuesArray": []}]) == []


def test_workout_detail_tolerates_null_segments() -> None:
    rows = serialize_workout_detail({"workoutId": 1, "workoutName": "X", "workoutSegments": None})
    assert rows[0]["steps"] == []


@pytest.mark.parametrize(
    ("speed", "pace"),
    [(2.778, "6:00"), (1000 / 359.4, "5:59"), (1000 / 359.6, "6:00"), (1000 / 299.7, "5:00"), (4.0, "4:10")],
)
def test_pace_from_speed_rounds_to_nearest_second(speed: float, pace: str) -> None:
    from garmin_cli.units import pace_from_speed

    assert pace_from_speed(speed) == pace


@pytest.mark.parametrize(("seconds", "pace"), [(359.6, "6:00"), (359.4, "5:59"), (250, "4:10"), ("299.7", "5:00")])
def test_format_pace_seconds_rounds_to_nearest_second(seconds: Any, pace: str) -> None:
    from garmin_cli.units import format_pace_seconds

    assert format_pace_seconds(seconds) == pace


def test_threshold_pace_rejects_a_boolean_speed() -> None:
    from garmin_cli.units import parse_flat_lactate

    assert parse_flat_lactate([{"speed": True}])["running"]["lactateThresholdPace"] is None


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1.0, True, False])
def test_pace_helpers_reject_non_finite_negative_and_bool(value: Any) -> None:
    from garmin_cli.units import format_pace_seconds, pace_from_speed

    assert pace_from_speed(value) is None
    assert format_pace_seconds(value) is None
