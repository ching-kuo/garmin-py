"""Miscellaneous MCP tools: device list, login status, and report_snapshot.

``report_snapshot`` fans out reads across several domains, so this module binds
its own references to the health / activity / workout / metrics endpoints it
composes. Those bindings are independent of the per-domain tool modules: tests
patch ``garmin_cli.mcp_tools.misc.*`` for snapshot behavior.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from garmin_cli import personal_api
from garmin_cli.auth import complete_mfa_login, probe_session_status
from garmin_cli.config import CliConfig
from garmin_cli.date_utils import today
from garmin_cli.endpoints.activities import list_activities
from garmin_cli.endpoints.devices import get_devices
from garmin_cli.endpoints.health import (
    get_body_battery_range,
    get_hrv,
    get_intensity_minutes_range,
    get_resting_hr_range,
    get_sleep,
    get_steps_range,
    get_stress_range,
    get_training_readiness_range,
)
from garmin_cli.endpoints.metrics import get_endurance_score_range, get_race_predictions
from garmin_cli.doctor import run_checks
from garmin_cli.exceptions import TRANSIENT_ERROR_CODES
from garmin_cli.mcp_tools._audit import WriteLogEvent, _emit_audit, _write_audit
from garmin_cli.mcp_tools._shared import (
    ReportSection,
    _authenticated,
    _collect_report_sections,
    _parse_date,
    _run_tool,
)
from garmin_cli.mcp_tools._schemas import Envelope, SessionStatus
from garmin_cli.serializers import (
    serialize_activity_summary,
    serialize_body_battery,
    serialize_device,
    serialize_endurance_score,
    serialize_hrv,
    serialize_intensity_minutes,
    serialize_race_predictions,
    serialize_resting_hr,
    serialize_sleep,
    serialize_steps,
    serialize_stress,
    serialize_training_readiness,
)
from garmin_cli.services.schedule_writes import calendar_rows

# Module-level so tests can patch the sink per domain.
_emit_write_log = _emit_audit


def _report_specs(kind: str, anchor: date) -> tuple[date, list[ReportSection]]:
    """Return the report window start and its section fetchers for ``kind``."""
    if kind == "morning":
        window_from = anchor
        specs: list[ReportSection] = [
            ("sleep", lambda: get_sleep(anchor, anchor), serialize_sleep),
            ("hrv", lambda: get_hrv(anchor, anchor), serialize_hrv),
            ("readiness", lambda: get_training_readiness_range(anchor, anchor), serialize_training_readiness),
            ("body_battery", lambda: get_body_battery_range(anchor, anchor), serialize_body_battery),
            # calendar_rows already serializes; list() only satisfies the spec shape.
            ("planned_today", lambda: calendar_rows(anchor, anchor, strict=False), list),
        ]
    elif kind == "evening":
        window_from = anchor
        tomorrow = anchor + timedelta(days=1)
        specs = [
            ("steps", lambda: get_steps_range(anchor, anchor), serialize_steps),
            ("intensity_minutes", lambda: get_intensity_minutes_range(anchor, anchor), serialize_intensity_minutes),
            ("stress", lambda: get_stress_range(anchor, anchor), serialize_stress),
            ("body_battery", lambda: get_body_battery_range(anchor, anchor), serialize_body_battery),
            ("activities_today", lambda: list_activities(20, 0, None, None, anchor, anchor), serialize_activity_summary),
            ("planned_tomorrow", lambda: calendar_rows(tomorrow, tomorrow, strict=False), list),
        ]
    else:  # weekly
        window_from = anchor - timedelta(days=6)
        specs = [
            ("sleep", lambda: get_sleep(window_from, anchor), serialize_sleep),
            ("hrv", lambda: get_hrv(window_from, anchor), serialize_hrv),
            ("stress", lambda: get_stress_range(window_from, anchor), serialize_stress),
            ("steps", lambda: get_steps_range(window_from, anchor), serialize_steps),
            ("resting_hr", lambda: get_resting_hr_range(window_from, anchor), serialize_resting_hr),
            ("body_battery", lambda: get_body_battery_range(window_from, anchor), serialize_body_battery),
            ("activities", lambda: list_activities(50, 0, None, None, window_from, anchor), serialize_activity_summary),
            ("endurance_score", lambda: get_endurance_score_range(window_from, anchor), serialize_endurance_score),
            ("race_predictions", get_race_predictions, serialize_race_predictions),
        ]
    return window_from, specs


def register_misc_tools(mcp: MCPServer, config: CliConfig, *, read_only: bool = False) -> None:
    """Register device, login-status, and report_snapshot tools on ``mcp``.

    ``read_only`` is the server's mode, reported by ``server_doctor``.
    """

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def device_list() -> Envelope:
        """List registered Garmin devices. Returns device_id, display_name, device_type, last_sync_time, workout_capable."""
        return _run_tool(config, get_devices, serialize_device)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def login_status() -> SessionStatus:
        """Check authentication status. Returns authenticated (bool), garmin_home path, and personal_api_key (bool). Never raises for missing sessions.

        When Garmin could not be asked (throttled, 5xx, unreachable), error_code
        and detail say why; authenticated=false then does not mean logged out.
        With authenticated=false and personal_api_key=true, the reads the
        user's Garmin Personal API key covers still work (detail lists them).
        """
        probe = probe_session_status(config)
        key_set = personal_api.api_key() is not None
        status: SessionStatus = {
            "authenticated": probe.authenticated,
            "garmin_home": probe.garmin_home,
            "personal_api_key": key_set,
        }
        if probe.error_code in TRANSIENT_ERROR_CODES:
            status["error_code"] = probe.error_code
            status["detail"] = probe.detail
        elif key_set and probe.needs_login and not (config.email and config.password):
            # ensure_authenticated falls back to the key: credentials would log in instead.
            status["detail"] = personal_api.KEY_ONLY_NOTE
        return status

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def server_doctor(fast: bool = False) -> Envelope:
        """Run non-raising server diagnostics and return one row per check."""
        results = run_checks(config, fast=fast, include_mcp_extra=False, read_only=read_only)
        return {
            "count": len(results),
            "rows": [result.to_row() for result in results],
        }

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=True))
    def submit_mfa_code(mfa_code: str) -> SessionStatus:
        """Complete a Garmin login that failed with MFA_REQUIRED.

        When any tool reports that Garmin requires a multi-factor
        authentication code, ask the user for the one-time code Garmin sent
        them (email, SMS, or authenticator app) and submit it here. On success
        the session is saved and all other tools work without logging in
        again. Codes are single-use: if verification fails, retry the original
        tool call to trigger a fresh code before submitting a new one.
        """
        code = mfa_code.strip()
        # The code itself is never logged, not even its length.
        with _write_audit(WriteLogEvent(tool="submit_mfa_code", outcome="success"), _emit_write_log) as audit:
            if not code:
                audit.fail_validation(1)
                raise ToolError("mfa_code must be a non-empty string")
            complete_mfa_login(config, code)
            audit.success()
            return {"authenticated": True, "garmin_home": os.path.expanduser(config.garth_home)}

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def report_snapshot(kind: Literal["morning", "evening", "weekly"], date: str | None = None) -> dict[str, Any]:
        """Assemble a multi-section daily or weekly report in a single call, fanning out the underlying reads server-side.

        Use when you want a fixed morning/evening/weekly status report; use coach_snapshot for baselines, load, and plan facts behind coaching advice.

        Sections: morning = sleep, hrv, readiness, body_battery, planned_today; evening = steps, intensity_minutes, stress, body_battery, activities_today, planned_tomorrow; weekly (anchor day plus six before) = sleep, hrv, stress, steps, resting_hr, body_battery, activities, endurance_score, race_predictions.

        ``date`` (YYYY-MM-DD) defaults to today. Returns {kind, date_range, sections, unavailable?}; sections map names to rows shaped like the per-domain tools. A section without data is an empty list named in ``unavailable`` (reason not_found or no_data, or requires_session when only the Personal API key is configured and it does not cover the section). Auth, rate-limit, and server/network failures fail the whole call.
        """
        parsed = _parse_date(date, "date") if date is not None else None

        def produce() -> dict[str, Any]:
            # Default "today" after auth so it follows the profile timezone.
            anchor = parsed if parsed is not None else today()
            window_from, specs = _report_specs(kind, anchor)
            sections, unavailable = _collect_report_sections(specs)
            result: dict[str, Any] = {
                "kind": kind,
                "date_range": {"from": window_from.isoformat(), "to": anchor.isoformat()},
                "sections": sections,
            }
            if unavailable:
                result["unavailable"] = unavailable
            return result

        return _authenticated(config, produce)
