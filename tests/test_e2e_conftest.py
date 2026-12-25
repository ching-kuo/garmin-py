from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.e2e.conftest import RateLimiter, fetch_first_resource_id, _invoke_cli_json
from tests.helpers import require_mcp


@pytest.mark.parametrize(
    "module",
    ["test_calendar_probe_e2e.py", "test_mcp_workout_writes_e2e.py", "test_workout_crud_e2e.py"],
)
def test_every_test_in_write_modules_needs_the_write_opt_in(module: str) -> None:
    if "mcp" in module:
        require_mcp()
    # Collection only: nothing in the module runs, so nothing reaches Garmin.
    result = subprocess.run(
        [
            sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
            "-m", "not e2e_writes", f"tests/e2e/{module}",
        ],
        cwd=Path(__file__).parents[1],
        # The caller's -k/-m options must not change what is collected here.
        env={k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"},
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == pytest.ExitCode.NO_TESTS_COLLECTED, (
        f"tests without the e2e_writes marker:\n{result.stdout}{result.stderr}"
    )
    assert "deselected" in result.stdout, "the module collected no tests at all"


class _FakeServer:
    """Answers ``call_tool`` the way an mcp 2.x server does."""

    def __init__(self, payload: dict[str, Any], *, fail_on: str = "") -> None:
        self._payload = payload
        self._fail_on = fail_on
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call_tool(self, name: str, args: dict[str, Any]) -> Any:
        from mcp_types import CallToolResult, TextContent

        self.calls.append((name, args))
        if name == self._fail_on:
            raise RuntimeError("upstream down")
        content = [TextContent(type="text", text=json.dumps(self._payload))]
        return CallToolResult(content=content)


def test_call_tool_json_reads_a_call_tool_result() -> None:
    require_mcp()
    from tests.e2e.test_mcp_e2e import _call_tool_json

    payload = {"count": 1, "rows": [{"id": 7}]}
    server = _FakeServer(payload)

    assert _call_tool_json(server, RateLimiter(0), "workout_list", {"limit": 1}) == payload
    assert server.calls == [("workout_list", {"limit": 1})]


def test_reap_orphans_deletes_only_e2e_workouts() -> None:
    require_mcp()
    from tests.e2e.test_mcp_workout_writes_e2e import _reap_orphans

    server = _FakeServer({"rows": [
        {"id": 1, "name": "Tempo run"},
        {"id": 2, "name": "__e2e_workout_mcp_left"},
        {"id": 3, "name": None},
    ]})

    _reap_orphans(server, RateLimiter(0))

    assert server.calls == [("workout_list", {"limit": 100}), ("workout_delete", {"workout_id": 2})]


def test_reap_orphans_warns_when_the_list_fails() -> None:
    require_mcp()
    from tests.e2e.test_mcp_workout_writes_e2e import _reap_orphans

    with pytest.warns(UserWarning, match="workout_list failed.*upstream down"):
        _reap_orphans(_FakeServer({}, fail_on="workout_list"), RateLimiter(0))


def test_safe_delete_warns_with_the_workout_id_on_failure() -> None:
    require_mcp()
    from tests.e2e.test_mcp_workout_writes_e2e import _safe_delete

    with pytest.warns(UserWarning, match="workout 42 .*upstream down"):
        _safe_delete(_FakeServer({}, fail_on="workout_delete"), RateLimiter(0), 42)


def test_rate_limiter_wait_uses_last_completed_timestamp(mocker):
    limiter = RateLimiter(min_delay=5.0)

    mocker.patch("tests.e2e.conftest.time.monotonic", side_effect=[10.0, 13.0])
    sleep = mocker.patch("tests.e2e.conftest.time.sleep")

    limiter.mark_complete()
    limiter.wait()

    sleep.assert_called_once_with(2.0)


def test__invoke_cli_json_marks_completion_after_invoke(mocker):
    events: list[str] = []
    cli_runner = mocker.Mock()
    rate_limiter = mocker.Mock()

    rate_limiter.wait.side_effect = lambda extra_delay=0.0: events.append(
        f"wait:{extra_delay}"
    )
    rate_limiter.mark_complete.side_effect = lambda: events.append("mark_complete")
    cli_runner.invoke.side_effect = lambda *args, **kwargs: (
        events.append("invoke")
        or SimpleNamespace(output='{"ok": true, "data": []}', exit_code=0)
    )

    result, parsed = _invoke_cli_json(
        cli_runner,
        rate_limiter,
        ["activity", "list", "--limit", "1"],
        extra_delay=10.0,
    )

    assert result.exit_code == 0
    assert parsed == {"ok": True, "data": []}
    assert events == ["wait:10.0", "invoke", "mark_complete"]


def test_fetch_first_resource_id_returns_none_for_empty_success(mocker):
    cli_runner = mocker.Mock()
    rate_limiter = mocker.Mock()
    cli_runner.invoke.return_value = SimpleNamespace(
        output='{"ok": true, "data": []}',
        exit_code=0,
    )

    resource_id = fetch_first_resource_id(cli_runner, rate_limiter, "activity")

    assert resource_id is None


def test_fetch_first_resource_id_fails_for_error_envelope(mocker):
    cli_runner = mocker.Mock()
    rate_limiter = mocker.Mock()
    cli_runner.invoke.return_value = SimpleNamespace(
        output='{"ok": false, "error_code": "RATE_LIMITED"}',
        exit_code=1,
    )

    with pytest.raises(pytest.fail.Exception, match="activity list bootstrap failed"):
        fetch_first_resource_id(cli_runner, rate_limiter, "activity")


def test_fetch_first_resource_id_fails_for_non_json_output(mocker):
    cli_runner = mocker.Mock()
    rate_limiter = mocker.Mock()
    cli_runner.invoke.return_value = SimpleNamespace(
        output="not json",
        exit_code=1,
    )

    with pytest.raises(
        pytest.fail.Exception,
        match="activity list bootstrap returned non-JSON output",
    ):
        fetch_first_resource_id(cli_runner, rate_limiter, "activity")
