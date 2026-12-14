"""Shared fixtures for garmin-cli test suite."""
from __future__ import annotations

import inspect
from typing import Any
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner


if "mix_stderr" not in inspect.signature(CliRunner.__init__).parameters:
    _cli_runner_init = CliRunner.__init__

    def _compat_cli_runner_init(
        self: CliRunner,
        *args: Any,
        mix_stderr: bool | None = None,
        **kwargs: Any,
    ) -> None:
        _ = mix_stderr
        _cli_runner_init(self, *args, **kwargs)

    CliRunner.__init__ = _compat_cli_runner_init


# ---------------------------------------------------------------------------
# E2E skip gating (registered at root so --e2e works from any collection path)
# ---------------------------------------------------------------------------

def pytest_addoption(parser):
    parser.addoption(
        "--e2e",
        action="store_true",
        default=False,
        help=(
            "run end-to-end tests against real Garmin Connect API; some live "
            "tests expect an account with HRV, VO2 max, and threshold data"
        ),
    )
    parser.addoption(
        "--record-fixtures",
        action="store_true",
        default=False,
        help="record sanitized backend fixtures (requires --e2e)",
    )
    parser.addoption(
        "--e2e-writes",
        action="store_true",
        default=False,
        help="allow explicitly marked e2e tests that perform live Garmin writes",
    )


def pytest_configure(config):
    if config.getoption("--record-fixtures") and not config.getoption("--e2e"):
        raise pytest.UsageError("--record-fixtures is only valid together with --e2e")


def pytest_collection_modifyitems(config, items):
    run_e2e = config.getoption("--e2e", default=False)
    allow_writes = config.getoption("--e2e-writes", default=False)
    skip_e2e = pytest.mark.skip(reason="need --e2e option to run")
    skip_writes = pytest.mark.skip(reason="need --e2e and --e2e-writes options to run live writes")
    for item in items:
        if "e2e" in item.keywords and not run_e2e:
            item.add_marker(skip_e2e)
        if "e2e_writes" in item.keywords and not (run_e2e and allow_writes):
            item.add_marker(skip_writes)


@pytest.fixture(autouse=True)
def _reset_login_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the process-wide failed-login backoff from leaking across tests."""
    from garmin_cli import login_backoff

    monkeypatch.setattr(login_backoff, "_failure", None)
    monkeypatch.setattr(login_backoff, "_generations", {})


@pytest.fixture(autouse=True)
def _reset_personal_api(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test in session mode with no cached Personal API token.

    Only e2e tests may see a real GARMIN_API_KEY from the environment.
    """
    from garmin_cli import backend, personal_api

    monkeypatch.setattr(backend, "_key_only", False)
    monkeypatch.setattr(personal_api, "_cached", None)
    if "e2e" not in request.keywords:
        monkeypatch.delenv(personal_api.API_KEY_ENV, raising=False)


# ---------------------------------------------------------------------------
# Garth mock
# ---------------------------------------------------------------------------

@pytest.fixture()
def mock_garth(mocker: Any) -> MagicMock:
    """Patch the entire garth module with a MagicMock."""
    mock = mocker.MagicMock(name="garth")
    mocker.patch.dict("sys.modules", {"garth": mock})
    return mock


# ---------------------------------------------------------------------------
# Sample API payloads (raw, as returned by garth / Garmin Connect)
# ---------------------------------------------------------------------------

@pytest.fixture()
def sample_sleep_raw() -> dict:
    return {
        "dailySleepDTO": {
            "calendarDate": "2026-03-11",
            "sleepStartTimestampLocal": 1773183600000,
            "sleepEndTimestampLocal": 1773210600000,
            "sleepTimeSeconds": 27000,
            "deepSleepSeconds": 5400,
            "lightSleepSeconds": 10800,
            "remSleepSeconds": 7200,
            "awakeSleepSeconds": 3600,
            "sleepScores": {"overall": {"value": 82}},
        }
    }


@pytest.fixture()
def sample_sleep_multi_raw() -> list[dict]:
    return [
        {
            "dailySleepDTO": {
                "calendarDate": "2026-03-10",
                "sleepTimeSeconds": 25200,
                "deepSleepSeconds": 4800,
                "lightSleepSeconds": 9600,
                "remSleepSeconds": 6000,
                "awakeSleepSeconds": 4800,
                "sleepScores": {"overall": {"value": 75}},
            }
        },
        {
            "dailySleepDTO": {
                "calendarDate": "2026-03-11",
                "sleepTimeSeconds": 27000,
                "deepSleepSeconds": 5400,
                "lightSleepSeconds": 10800,
                "remSleepSeconds": 7200,
                "awakeSleepSeconds": 3600,
                "sleepScores": {"overall": {"value": 82}},
            }
        },
    ]


@pytest.fixture()
def sample_hrv_raw() -> dict:
    return {
        "hrvSummary": {
            "calendarDate": "2026-03-11",
            "weeklyAvg": 52,
            "lastNightAvg": 48,
            "status": "BALANCED",
        }
    }


@pytest.fixture()
def sample_weight_raw() -> dict:
    return {
        "dateWeightList": [
            {
                "calendarDate": "2026-03-11",
                "weight": 75000,  # grams
                "bmi": 23.5,
                "bodyFat": 18.2,
            }
        ]
    }


@pytest.fixture()
def sample_body_battery_raw() -> dict:
    return {
        "bodyBatteryValuesArray": [
            ["2026-03-11T08:00:00", 85, "CHARGED"],
            ["2026-03-11T14:00:00", 60, "DRAINING"],
        ]
    }


@pytest.fixture()
def sample_stress_raw() -> dict:
    # The row shape get_stress_range builds from daily summaries.
    return {"calendarDate": "2026-03-11", "avgStressLevel": 35, "maxStressLevel": 72}


@pytest.fixture()
def sample_spo2_raw() -> dict:
    return {
        "calendarDate": "2026-03-11",
        "averageSpO2": 97,
        "lowestSpO2": 93,
    }


@pytest.fixture()
def sample_resting_hr_raw() -> dict:
    # The row shape get_resting_hr_range builds from the resting-HR range.
    return {
        "restingHeartRate": 52,
        "calendarDate": "2026-03-11",
    }


@pytest.fixture()
def sample_training_readiness_raw() -> dict:
    return {
        "calendarDate": "2026-03-11",
        "score": 68,
        "level": "MODERATE",
        "latest_score": 70,
        "latest_level": "HIGH",
    }


@pytest.fixture()
def sample_training_status_raw() -> dict:
    # Aggregated /metrics-service/metrics/trainingstatus/aggregated shape:
    # status and load balance are nested one level down in deviceId-keyed maps.
    return {
        "mostRecentTrainingStatus": {
            "latestTrainingStatusData": {
                "3617502513": {
                    "calendarDate": "2026-03-11",
                    "trainingStatusFeedbackPhrase": "PRODUCTIVE_2",
                    "primaryTrainingDevice": True,
                    "acuteTrainingLoadDTO": {
                        "acwrPercent": 52,
                        "acwrStatus": "OPTIMAL",
                        "dailyTrainingLoadAcute": 964,
                        "dailyTrainingLoadChronic": 772,
                        "maxTrainingLoadChronic": 1158.0,
                        "minTrainingLoadChronic": 617.6,
                        "dailyAcuteChronicWorkloadRatio": 1.2,
                    },
                }
            }
        },
        "mostRecentTrainingLoadBalance": {
            "metricsTrainingLoadBalanceDTOMap": {
                "3617502513": {
                    "calendarDate": "2026-03-11",
                    "monthlyLoadAerobicLow": 968.64,
                    "monthlyLoadAerobicHigh": 1659.36,
                    "monthlyLoadAnaerobic": 151.26,
                    "monthlyLoadAerobicLowTargetMin": 661,
                    "monthlyLoadAerobicLowTargetMax": 1499,
                    "monthlyLoadAerobicHighTargetMin": 873,
                    "monthlyLoadAerobicHighTargetMax": 1711,
                    "monthlyLoadAnaerobicTargetMin": 279,
                    "monthlyLoadAnaerobicTargetMax": 837,
                    "trainingBalanceFeedbackPhrase": "ANAEROBIC_SHORTAGE",
                    "primaryTrainingDevice": True,
                }
            }
        },
    }


@pytest.fixture()
def sample_activity_raw() -> dict:
    return {
        "activityId": 12345678,
        "startTimeLocal": "2026-03-11T07:30:00",
        "activityName": "Morning Run",
        "activityType": {"typeKey": "running"},
        "distance": 10000.0,
        "duration": 3600.0,
        "averageHR": 155,
        "calories": 650,
        "elevationGain": 120.0,
    }


@pytest.fixture()
def sample_activities_list_raw() -> list[dict]:
    return [
        {
            "activityId": 12345678,
            "startTimeLocal": "2026-03-11T07:30:00",
            "activityName": "Morning Run",
            "activityType": {"typeKey": "running"},
            "distance": 10000.0,
            "duration": 3600.0,
            "averageHR": 155,
            "calories": 650,
            "elevationGain": 120.0,
        },
        {
            "activityId": 12345679,
            "startTimeLocal": "2026-03-10T06:00:00",
            "activityName": "Afternoon Ride",
            "activityType": {"typeKey": "cycling"},
            "distance": 35000.0,
            "duration": 5400.0,
            "averageHR": 140,
            "calories": 900,
            "elevationGain": 350.0,
        },
    ]


@pytest.fixture()
def sample_activity_weather_raw() -> dict:
    # Mirrors the real /activity/{id}/weather wire shape: temp/relativeHumidity/
    # windDirection plus a nested weatherTypeDTO; no icon-code or precip field.
    return {
        "issueDate": "2026-06-12T23:50:00.000+00:00",
        "temp": 74,
        "apparentTemp": 74,
        "dewPoint": 66,
        "relativeHumidity": 72,
        "windDirection": 158,
        "windDirectionCompassPoint": "sse",
        "windSpeed": 10,
        "windGust": None,
        "weatherTypeDTO": {"weatherTypePk": None, "desc": "Partly Cloudy", "image": None},
    }


@pytest.fixture()
def sample_multisport_parent_raw() -> dict:
    return {
        "activityId": 18878956566,
        "startTimeLocal": "2026-04-06T06:00:00",
        "activityName": "Miyakojima City Multisport",
        "activityType": {"typeKey": "multi_sport"},
        "isMultiSportParent": True,
        "childIds": [18878956567, 18878956568, 18878956569],
        "distance": None,
        "duration": None,
        "averageHR": None,
    }


@pytest.fixture()
def sample_multisport_children_raw() -> list[dict]:
    return [
        {
            "activityId": 18878956567,
            "activityName": "Swim",
            "activityType": {"typeKey": "open_water_swimming"},
            "distance": 1500.0,
            "duration": 1800.0,
            "averageHR": 145,
            "averageSpeed": 0.833,
            "calories": 350,
        },
        {
            "activityId": 18878956568,
            "activityName": "Bike",
            "activityType": {"typeKey": "cycling"},
            "distance": 40000.0,
            "duration": 4200.0,
            "averageHR": 155,
            "averageSpeed": 9.524,
            "calories": 900,
        },
        {
            "activityId": 18878956569,
            "activityName": "Run",
            "activityType": {"typeKey": "running"},
            "distance": 10000.0,
            "duration": 3000.0,
            "averageHR": 165,
            "averageSpeed": 3.333,
            "calories": 600,
        },
    ]


@pytest.fixture()
def sample_workout_raw() -> dict:
    return {
        "workoutId": 987654,
        "workoutName": "Tempo Run",
        "sportType": {"sportTypeKey": "running"},
        "estimatedDurationInSecs": 3600,
        "description": "4x10min at threshold pace",
    }


@pytest.fixture()
def sample_workout_alt_raw() -> dict:
    return {
        "workoutId": 987654,
        "workoutName": "Tempo Run",
        "sportType": {"displayName": "Running"},
        "estimatedDuration": 3600,
        "description": "4x10min at threshold pace",
    }


@pytest.fixture()
def sample_workout_detail_raw() -> dict:
    return {
        "workoutId": 987654,
        "workoutName": "Tempo Run",
        "sportType": {"sportTypeKey": "running"},
        "estimatedDurationInSecs": 3600,
        "description": "4x10min at threshold pace",
        "workoutSegments": [
            {
                "workoutSteps": [
                    {
                        "stepOrder": 1,
                        "stepType": {"stepTypeKey": "warmup"},
                        "durationType": "time",
                        "durationValue": 600,
                    },
                    {
                        "stepOrder": 2,
                        "stepType": {"stepTypeKey": "interval"},
                        "durationType": "time",
                        "durationValue": 300,
                        "targetType": "heart.rate.zone",
                        "targetValueOne": 160,
                        "targetValueTwo": 170,
                    },
                    {
                        "stepOrder": 3,
                        "stepType": {"stepTypeKey": "cooldown"},
                        "durationType": "time",
                        "durationValue": 600,
                    },
                ]
            }
        ],
    }


@pytest.fixture()
def sample_workouts_list_raw() -> list[dict]:
    return [
        {
            "workoutId": 987654,
            "workoutName": "Tempo Run",
            "sportType": {"sportTypeKey": "running"},
            "estimatedDurationInSecs": 3600,
            "description": "4x10min at threshold pace",
        },
        {
            "workoutId": 987655,
            "workoutName": "Long Ride",
            "sportType": {"sportTypeKey": "cycling"},
            "estimatedDurationInSecs": 7200,
            "description": "Easy endurance ride",
        },
    ]


@pytest.fixture()
def sample_calendar_raw() -> dict:
    return {
        "calendarItems": [
            {
                # Live calendar shape (verified 2026-07-27): the schedule id
                # is the plain "id" field; workoutScheduleId is absent.
                "date": "2026-03-12",
                "workoutId": 987654,
                "id": 7654321,
                "title": "Tempo Run",
                "workoutTypeKey": "running",
                "durationInSeconds": 3600,
                "note": "Hard effort",
            },
            {
                "date": "2026-03-14",
                "id": 987655,
                "title": "Long Ride",
                "workoutTypeKey": "cycling",
                "durationInSeconds": 7200,
                "note": "Easy pace",
            },
        ]
    }


@pytest.fixture()
def sample_lactate_threshold_raw() -> dict:
    return {
        "lactateThresholdHeartRate": 168,
        "lactateThresholdSpeed": 3.2,  # m/s
        "sport": "running",
    }


@pytest.fixture()
def sample_lactate_threshold_live_raw() -> list[dict]:
    return [
        {
            "userProfilePK": 75253976,
            "version": 1772777901901,
            "calendarDate": "2026-03-06T15:18:21.866",
            "sequence": 1772777901901,
            "speed": 0.37499895,
            "hearRate": None,
            "heartRateCycling": None,
            "rowSpeed": None,
        },
        {
            "userProfilePK": 75253976,
            "version": 1772777901901,
            "calendarDate": "2026-03-06T15:18:21.866",
            "sequence": 1772777901901,
            "speed": None,
            "hearRate": 177,
            "heartRateCycling": None,
            "rowSpeed": None,
        },
    ]


@pytest.fixture()
def sample_zone_tables_raw() -> dict:
    """get_zone_tables() output built from live 2026-11-25 payload shapes."""
    return {
        "heart_rate": [
            {
                "sport": "DEFAULT",
                "trainingMethod": "LACTATE_THRESHOLD",
                "zone1Floor": 118,
                "zone2Floor": 143,
                "zone3Floor": 163,
                "zone4Floor": 172,
                "zone5Floor": 181,
                "maxHeartRateUsed": 194,
                "lactateThresholdHeartRateUsed": 179,
                "restingHeartRateUsed": 48,
                "restingHrAutoUpdateUsed": False,
                "changeState": "UNCHANGED",
            },
        ],
        "power": [
            {
                "sport": "CYCLING",
                "functionalThresholdPower": 250.0,
                "zone1Floor": 0.0,
                "zone2Floor": 130.0,
                "zone3Floor": 176.0,
                "zone4Floor": 211.0,
                "zone5Floor": 246.0,
                "zone6Floor": 281.0,
                "zone7Floor": 351.0,
                "userLocalTime": None,
            },
            {
                # RUNNING uses zones 1-5 only; zones 6-7 read 0.0.
                "sport": "RUNNING",
                "functionalThresholdPower": 310.0,
                "zone1Floor": 248.0,
                "zone2Floor": 279.0,
                "zone3Floor": 310.0,
                "zone4Floor": 341.0,
                "zone5Floor": 372.0,
                "zone6Floor": 0.0,
                "zone7Floor": 0.0,
                "userLocalTime": None,
            },
        ],
    }


@pytest.fixture()
def sample_vo2max_raw() -> dict:
    return {
        "calendarDate": "2026-03-11",
        "vo2MaxValue": 52.0,
        "sport": "running",
    }


@pytest.fixture()
def sample_vo2max_wrapped_raw() -> dict:
    return {
        "maxMetData": {
            "calendarDate": "2026-03-11",
            "vo2MaxValue": 52.0,
            "sport": "running",
        }
    }


@pytest.fixture()
def sample_vo2max_live_raw() -> list[dict]:
    return [
        {
            "userId": 75253976,
            "generic": {
                "calendarDate": "2026-03-10",
                "vo2MaxPreciseValue": 54.1,
                "vo2MaxValue": 54.0,
                "maxMetCategory": 0,
            },
            "cycling": {
                "calendarDate": "2026-03-10",
                "vo2MaxPreciseValue": 55.0,
                "vo2MaxValue": 55.0,
                "maxMetCategory": 1,
            },
            "heatAltitudeAcclimation": {
                "calendarDate": "2026-03-10",
            },
        }
    ]


@pytest.fixture()
def sample_all_thresholds_raw() -> dict:
    return {
        "thresholds": [
            {
                "sport": "running",
                "lactateThresholdHeartRate": 168,
                "lactateThresholdPace": "5:12",
                "functionalThresholdPower": None,
                "weight": 75.0,
            },
            {
                "sport": "cycling",
                "lactateThresholdHeartRate": 162,
                "lactateThresholdPace": None,
                "functionalThresholdPower": 280,
                "weight": 75.0,
            },
        ]
    }
