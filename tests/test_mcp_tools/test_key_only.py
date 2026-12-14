"""MCP tools in key-only mode: no session, no credentials, only GARMIN_API_KEY."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import requests

from tests.helpers import require_mcp

require_mcp()

from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from garmin_cli import personal_api  # noqa: E402
from garmin_cli.mcp_server import create_mcp_server  # noqa: E402
from tests.test_mcp_tools.support import _call, _config  # noqa: E402

_FIXTURES = Path(__file__).parents[1] / "fixtures" / "backend" / "connectapi"


def _fixture(name: str) -> Any:
    return json.loads((_FIXTURES / f"connectapi__{name}.json").read_text())


_DAY = "endDate=2026-07-01,startDate=2026-07-01"
# Path fragment -> payload the Personal API returns for it.
_PAYLOADS: list[tuple[str, Any]] = [
    ("/hrv-service/", _fixture("hrv-service-hrv-2026-07-01")),
    ("/usersummary-service/stats/steps/", _fixture("usersummary-service-stats-steps-daily-2026-07-01-2026-07-03")),
    ("/bodyBattery/", _fixture(f"wellness-service-wellness-bodyBattery-reports-daily__{_DAY}")),
    ("/sleep-service/", _fixture(f"sleep-service-sleep-dailySleepSummariesByDate__{_DAY}")),
    (
        "/activitylist-service/",
        _fixture(
            "activitylist-service-activities-search-activities__endDate=2026-07-14,limit=20,start=0,startDate=2026-07-01"
        ),
    ),
    ("/activity-service/activity/", _fixture("activity-service-activity-id-d98672ba")),
    ("/usersummary-service/v2/dailysummaries", _fixture(f"usersummary-service-v2-dailysummaries__{_DAY}")),
    ("/weight-service/weight/range/", _fixture("weight-service-weight-range-2026-07-01-2026-07-01__includeAll=true")),
    ("/spo2acclimation/", _fixture("wellness-service-wellness-daily-spo2acclimation-2026-07-01")),
    ("/wellness-service/wellness/dailyHeartRate", {"calendarDate": "2026-07-01", "restingHeartRate": 49}),
    (
        "/metrics-service/metrics/maxmet/",
        [{"generic": {"calendarDate": "2026-07-01", "vo2MaxValue": 54.0, "vo2MaxPreciseValue": 54.1}}],
    ),
    (
        "/biometric-service/heartRateZones/v2",
        [{"sport": "DEFAULT", "trainingMethod": "HR_RESERVE", "zone1Floor": 118, "zone2Floor": 143,
          "zone3Floor": 163, "zone4Floor": 172, "zone5Floor": 181, "maxHeartRateUsed": 194}],
    ),
]


def _personal_get(path: str, params: dict[str, Any] | None = None) -> Any:
    for fragment, payload in _PAYLOADS:
        if fragment in path:
            return payload
    raise AssertionError(f"unexpected Personal API path {path}")


@pytest.fixture()
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv(personal_api.API_KEY_ENV, "key-1")
    monkeypatch.setattr(personal_api, "get", _personal_get)
    return create_mcp_server(_config(garth_home=str(tmp_path / "no-home"), email=None, password=None))


DAY = {"start_date": "2026-07-01", "end_date": "2026-07-01"}


def _tool_error(exc_info: pytest.ExceptionInfo[ToolError]) -> dict[str, Any]:
    """The JSON error contract after the SDK's "Error executing tool" prefix."""
    text = str(exc_info.value)
    return json.loads(text[text.index("{"):])


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("health_hrv", DAY),
        ("health_steps", {"start_date": "2026-07-01", "end_date": "2026-07-03"}),
        ("health_body_battery", DAY),
        ("health_sleep", DAY),
        ("health_daily_summary", DAY),
        ("health_stress", DAY),
        ("health_resting_hr", DAY),
        ("health_spo2", DAY),
        ("health_weight", DAY),
        ("activity_list", {"limit": 20, "start_date": "2026-07-01", "end_date": "2026-07-14"}),
        ("activity_get", {"activity_id": 2001}),
        ("performance_vo2max", {"date": "2026-07-01"}),
        ("performance_zones", {}),
    ],
)
def test_tools_on_served_paths_return_rows(server: Any, tool: str, args: dict[str, Any]) -> None:
    assert _call(server, tool, args)["count"] >= 1


@pytest.mark.parametrize(
    ("tool", "args"),
    [("workout_list", {"limit": 5}), ("health_training_status", {"date": "2026-07-01"}), ("device_list", {})],
)
def test_uncovered_tools_say_a_login_is_needed(server: Any, tool: str, args: dict[str, Any]) -> None:
    with pytest.raises(ToolError) as exc_info:
        _call(server, tool, args)

    error = _tool_error(exc_info)
    assert error["error_code"] == "AUTH_MISSING"
    assert "GARMIN_API_KEY" in error["message"]


def test_a_rejected_key_points_at_a_new_key_not_at_a_login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rejected = requests.Response()
    rejected.status_code = 401
    rejected._content = b""
    monkeypatch.setenv(personal_api.API_KEY_ENV, "key-1")
    monkeypatch.setattr(personal_api.requests, "request", lambda *_args, **_kwargs: rejected)
    server = create_mcp_server(_config(garth_home=str(tmp_path / "no-home"), email=None, password=None))

    with pytest.raises(ToolError) as exc_info:
        _call(server, "health_hrv", DAY)

    error = _tool_error(exc_info)
    assert error["error_code"] == "AUTH_FAILED"
    assert personal_api.KEY_SETTINGS_URL in error["recovery_hint"]
    assert "key-1" not in str(exc_info.value)


def test_zones_keep_hr_zones_without_power_tables(server: Any) -> None:
    rows = _call(server, "performance_zones")["rows"]
    assert {row["kind"] for row in rows} == {"heart_rate"}


def test_report_snapshot_lists_uncovered_sections_as_requiring_a_session(server: Any) -> None:
    result = _call(server, "report_snapshot", {"kind": "morning", "date": "2026-07-01"})

    assert result["sections"]["hrv"] and result["sections"]["sleep"]
    assert {"section": "readiness", "reason": "requires_session"} in result["unavailable"]


def test_coach_snapshot_is_incomplete_with_uncovered_sections_marked(server: Any) -> None:
    result = _call(server, "coach_snapshot", {"date": "2026-07-01"})

    assert result["complete"] is False
    requires_session = {entry["section"] for entry in result["unavailable"] if entry["reason"] == "requires_session"}
    assert requires_session == {"training_readiness", "training_status", "calendar"}
    assert result["errors"] == []
