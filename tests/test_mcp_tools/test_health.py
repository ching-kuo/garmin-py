"""Health MCP tool tests."""
from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest

from tests.helpers import require_mcp

require_mcp()

from garmin_cli.endpoints import health as health_endpoints  # noqa: E402
from garmin_cli.exceptions import GarminCliError  # noqa: E402
from garmin_cli.mcp_server import create_mcp_server  # noqa: E402
from garmin_cli.serializers import serialize_daily_summary  # noqa: E402
from tests.helpers import make_http_error as _http_error  # noqa: E402
from tests.test_mcp_tools.support import _call, _config  # noqa: E402


class TestHealthEndpoints:
    def test_get_daily_summary_range_is_one_v2_call(self, mocker: Any) -> None:
        mock_request = mocker.patch(
            "garmin_cli.endpoints.health._request",
            return_value={"data": [{"calendarDate": "2026-01-01"}, {"calendarDate": "2026-01-02"}]},
        )
        result = health_endpoints.get_daily_summary_range(date(2026, 1, 1), date(2026, 1, 2))
        assert [row["calendarDate"] for row in result] == ["2026-01-01", "2026-01-02"]
        mock_request.assert_called_once_with(
            "/usersummary-service/v2/dailysummaries",
            params={"startDate": "2026-01-01", "endDate": "2026-01-02"},
        )

    def test_get_daily_summary_range_coalesces_missing_data(self, mocker: Any) -> None:
        mocker.patch("garmin_cli.endpoints.health._request", return_value=None)
        assert health_endpoints.get_daily_summary_range(date(2026, 1, 1), date(2026, 1, 1)) == []

    def test_serialize_daily_summary_maps_v2_nested_shape(self) -> None:
        # Shape verified against the live v2 dailysummaries endpoint (2026-11-09).
        item = {
            "calendarDate": "2026-01-01",
            "movement": {
                "steps": {"goal": 10000, "value": 12345, "distanceInMeters": 9876.0},
                "floorsAscended": {"goal": 10, "value": 12},
                "floorsDescended": {"value": 11},
            },
            "calories": {"burnedResting": 1800, "burnedActive": 650, "burnedTotal": 2450},
            "heartRate": {"minValue": 45, "maxValue": 160, "restingValue": 48},
            "intensityMinutes": {"goal": 150, "moderate": 20, "vigorous": 30},
        }
        assert serialize_daily_summary([item]) == [{
            "date": "2026-01-01",
            "total_steps": 12345,
            "distance_km": 9.876,
            "active_kilocalories": 650,
            "floors_ascended": 12,
            "floors_descended": 11,
            "moderate_intensity_minutes": 20,
            "vigorous_intensity_minutes": 30,
            "resting_heart_rate": 48,
        }]

    @pytest.mark.parametrize(
        ("getter", "end", "payload", "expected"),
        [
            pytest.param(
                health_endpoints.get_steps_range,
                date(2026, 1, 7),
                [{"calendarDate": "2026-01-01", "totalSteps": 12345}],
                [{"calendarDate": "2026-01-01", "totalSteps": 12345}],
                id="steps_list",
            ),
            pytest.param(
                health_endpoints.get_steps_range,
                date(2026, 1, 1),
                {"calendarDate": "2026-01-01", "totalSteps": 99},
                [{"calendarDate": "2026-01-01", "totalSteps": 99}],
                id="steps_dict_wrapped",
            ),
            pytest.param(health_endpoints.get_steps_range, date(2026, 1, 7), None, [], id="steps_none"),
            pytest.param(health_endpoints.get_intensity_minutes_range, date(2026, 1, 7), None, [], id="intensity_none"),
        ],
    )
    def test_stats_range_returns_a_list(
        self, mocker: Any, getter: Any, end: date, payload: Any, expected: list[dict[str, Any]]
    ) -> None:
        mocker.patch("garmin_cli.endpoints.health._request", return_value=payload)
        assert getter(date(2026, 1, 1), end) == expected

    def test_get_intensity_minutes_range(self, mocker: Any) -> None:
        mock_request = mocker.patch(
            "garmin_cli.endpoints.health._request",
            return_value=[{"calendarDate": "2026-01-01", "moderateValue": 30}],
        )
        result = health_endpoints.get_intensity_minutes_range(
            date(2026, 1, 1),
            date(2026, 1, 7),
        )
        assert result[0]["moderateValue"] == 30
        mock_request.assert_called_once_with(
            "/usersummary-service/stats/im/daily/2026-01-01/2026-01-07"
        )

    def test_get_steps_range_not_found(self, mocker: Any) -> None:
        mocker.patch(
            "garmin_cli.endpoints.health._request",
            side_effect=GarminCliError(error="Not found", error_code="NOT_FOUND"),
        )
        with pytest.raises(GarminCliError, match="Not found"):
            health_endpoints.get_steps_range(date(2026, 1, 1), date(2026, 1, 7))

    def test_get_resting_hr_range_reads_the_daily_summaries(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.connectapi.return_value = {
            "data": [{"calendarDate": "2026-01-01", "heartRate": {"restingValue": 45.0}}]
        }
        mocker.patch("garmin_cli.endpoints.health.garth", mock_garth)

        result = health_endpoints.get_resting_hr_range(date(2026, 1, 1), date(2026, 1, 1))
        assert result == [{"calendarDate": "2026-01-01", "restingHeartRate": 45}]
        mock_garth.connectapi.assert_called_once_with(
            "/usersummary-service/v2/dailysummaries",
            params={"startDate": "2026-01-01", "endDate": "2026-01-01"},
        )

    @pytest.mark.parametrize(("status", "code"), [(404, "NOT_FOUND"), (403, "AUTH_FAILED")])
    def test_get_resting_hr_range_maps_http_errors(self, mocker: Any, status: int, code: str) -> None:
        mock_garth = MagicMock()
        mock_garth.connectapi.side_effect = _http_error(status)
        mocker.patch("garmin_cli.endpoints.health.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            health_endpoints.get_resting_hr_range(date(2026, 1, 1), date(2026, 1, 1))
        assert exc_info.value.error_code == code


class TestHealthTools:
    @pytest.mark.parametrize(
        ("tool", "endpoint", "end_date", "payload", "expected"),
        [
            (
                "health_daily_summary",
                "get_daily_summary_range",
                "2026-01-01",
                [{"calendarDate": "2026-01-01", "movement": {"steps": {"value": 12345, "distanceInMeters": 7500}}}],
                {"total_steps": 12345},
            ),
            (
                "health_steps",
                "get_steps_range",
                "2026-01-07",
                [{"calendarDate": "2026-01-01", "totalSteps": 12345, "stepGoal": 10000}],
                {"step_goal": 10000},
            ),
            (
                "health_intensity_minutes",
                "get_intensity_minutes_range",
                "2026-01-07",
                [{"calendarDate": "2026-01-01", "moderateValue": 45, "vigorousValue": 15}],
                {"moderate_value": 45},
            ),
            (
                "health_sleep",
                "get_sleep",
                "2026-01-01",
                [{"dailySleepDTO": {"calendarDate": "2026-01-01", "sleepTimeSeconds": 28800}}],
                {"date": "2026-01-01"},
            ),
            (
                "health_hrv",
                "get_hrv",
                "2026-01-01",
                {"hrvSummaries": [{"calendarDate": "2026-01-01", "weeklyAvg": 45, "lastNightAvg": 42, "status": "BALANCED"}]},
                {"weekly_avg": 45},
            ),
            (
                "health_weight",
                "get_weight",
                "2026-01-01",
                {"dateWeightList": [{"calendarDate": "2026-01-01", "weight": 75000, "bmi": 23.5, "bodyFat": 15.0}]},
                {"weight_kg": 75.0},
            ),
            (
                "health_body_battery",
                "get_body_battery_range",
                "2026-01-01",
                [{"calendarDate": "2026-01-01", "bodyBatteryValuesArray": [[1735689600, 80], [1735775999, 30]]}],
                {},
            ),
            (
                "health_stress",
                "get_stress_range",
                "2026-01-01",
                [{"calendarDate": "2026-01-01", "avgStressLevel": 35, "maxStressLevel": 70}],
                {"avg_stress": 35},
            ),
            (
                "health_spo2",
                "get_spo2_range",
                "2026-01-01",
                [{"calendarDate": "2026-01-01", "averageSpO2": 97, "lowestSpO2": 94}],
                {"avg_spo2": 97},
            ),
            (
                "health_resting_hr",
                "get_resting_hr_range",
                "2026-01-01",
                [{"calendarDate": "2026-01-01", "restingHeartRate": 55}],
                {"resting_hr": 55},
            ),
            (
                "health_readiness",
                "get_training_readiness_range",
                "2026-01-01",
                [{"calendarDate": "2026-01-01", "score": 75, "level": "MODERATE"}],
                {"score": 75},
            ),
        ],
        ids=[
            "daily_summary", "steps", "intensity_minutes", "sleep", "hrv", "weight",
            "body_battery", "stress", "spo2", "resting_hr", "readiness",
        ],
    )
    def test_health_range_tool(
        self, mocker: Any, tool: str, endpoint: str, end_date: str, payload: Any, expected: dict[str, Any]
    ) -> None:
        mocker.patch("garmin_cli.mcp_tools._shared.ensure_authenticated")
        mocker.patch(f"garmin_cli.mcp_tools.health.{endpoint}", return_value=payload)
        server = create_mcp_server(_config())
        result = _call(server, tool, {"start_date": "2026-01-01", "end_date": end_date})
        assert result["count"] == 1
        row = result["rows"][0]
        assert {key: row[key] for key in expected} == expected

    def test_health_training_status(self, mocker: Any) -> None:

        mocker.patch("garmin_cli.mcp_tools._shared.ensure_authenticated")
        mocker.patch(
            "garmin_cli.mcp_tools.health.get_training_status",
            return_value={
                "mostRecentTrainingStatus": {
                    "latestTrainingStatusData": {
                        "123": {
                            "calendarDate": "2026-01-01",
                            "trainingStatusFeedbackPhrase": "PRODUCTIVE_2",
                            "acuteTrainingLoadDTO": {"dailyTrainingLoadAcute": 964},
                        }
                    }
                },
            },
        )
        server = create_mcp_server(_config())
        result = _call(server, "health_training_status", {"date": "2026-01-01"})
        assert result["count"] == 1
        assert result["rows"][0]["training_status"] == "PRODUCTIVE_2"
        assert result["rows"][0]["acute_load"] == 964
