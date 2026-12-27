"""Shared helpers for the MCP tool tests."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from garmin_cli.config import CliConfig

# The tools that existed when the tools/list size budget was set; later tools stay out.
# Removing a name means re-measuring _TOOLS_LIST_CHARS_BEFORE in test_mcp_ux.py.
_BASELINE_TOOLS = frozenset({
    "health_sleep", "health_hrv", "health_weight", "health_daily_summary", "health_steps",
    "health_intensity_minutes", "health_body_battery", "health_stress", "health_spo2",
    "health_resting_hr", "health_readiness", "health_training_status",
    "activity_list", "activity_get", "activity_weather", "activity_laps", "activity_hr_zones",
    "activity_metrics_describe", "activity_detail_metrics", "activity_download", "activity_upload",
    "activity_delete", "activity_rename", "activity_set_type",
    "workout_list", "workout_get", "workout_calendar", "workout_create", "workout_schedule",
    "workout_update", "workout_delete", "workout_unschedule",
    "coach_snapshot", "training_plan_reconcile", "training_plan_preview", "training_plan_apply",
    "training_plan_reschedule",
    "performance_race_predictions", "performance_personal_records", "performance_endurance_score",
    "performance_hill_score", "performance_thresholds", "performance_vo2max", "performance_zones",
    "performance_ftp_history", "performance_acclimation", "performance_cycling_ability",
    "performance_power_curve", "performance_fastest_splits",
    "device_list", "login_status", "server_doctor", "submit_mfa_code", "report_snapshot",
})


def _config(**overrides: Any) -> CliConfig:
    defaults = {"email": "test@example.com", "password": "test_password", "garth_home": "/tmp/garth"}
    defaults.update(overrides)
    return CliConfig(**defaults)


def _call(mcp_server: Any, tool_name: str, args: dict[str, Any] | None = None) -> Any:
    """Call an MCP tool and parse the JSON text result."""
    result = asyncio.run(mcp_server.call_tool(tool_name, args or {}))
    return json.loads(result.content[0].text)


def _tools(server: Any) -> dict[str, Any]:
    """Return the registered tools by name as clients see them."""
    return {tool.name: tool for tool in asyncio.run(server.list_tools())}


def _tool_annotations(server: Any, tool_name: str) -> Any:
    return _tools(server)[tool_name].annotations
