"""Unit and CLI tests for diagnostics."""
from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from collections import namedtuple
from importlib.metadata import PackageNotFoundError
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from garmin_cli.auth import SessionProbeResult
from garmin_cli.exceptions import GarminCliError
from tests.helpers import make_requests_http_error
from garmin_cli.bearer_token import BEARER_ENV, BEARER_TOKEN_HINT, MIN_BEARER_TOKEN_LENGTH
from garmin_cli.cli import cli
from garmin_cli.config import CliConfig
from garmin_cli.doctor import (
    MCP_MAJOR_CEILING,
    MIN_MCP_VERSION,
    CheckResult,
    check_config,
    check_legacy_garth,
    check_mcp_extra,
    check_python_version,
    check_versions,
    check_session,
    check_token_store,
    check_write_surface,
    run_checks,
)


def _secure_home(path: Path, *, token: bool = True) -> None:
    path.mkdir(mode=0o700)
    path.chmod(0o700)
    if token:
        (path / "garmin_tokens.json").write_text("{}")
        (path / "garmin_tokens.json").chmod(0o600)


def test_fast_checks_skip_network(tmp_path: Path, mocker: Any) -> None:
    home = tmp_path / "garmin"
    _secure_home(home)
    probe = mocker.patch("garmin_cli.doctor.probe_session_status")

    results = run_checks(CliConfig(garth_home=str(home)), fast=True)

    probe.assert_not_called()
    session = next(result for result in results if result.name == "session")
    assert session.ok is True
    assert "Skipped" in session.detail


def test_missing_token_store_has_auth_missing_hint(tmp_path: Path) -> None:
    home = tmp_path / "garmin"
    _secure_home(home, token=False)

    results = run_checks(CliConfig(garth_home=str(home)), fast=True)
    token = next(result for result in results if result.name == "token_store")

    assert token.ok is False
    assert token.error_code == "AUTH_MISSING"
    assert "garmin-cli login" in (token.recovery_hint or "")


def test_legacy_garth_files_are_just_a_missing_token_store(tmp_path: Path) -> None:
    home = tmp_path / "garmin"
    _secure_home(home, token=False)
    (home / "oauth1_token.json").write_text("{}")

    results = run_checks(CliConfig(garth_home=str(home)), fast=True)
    token = next(result for result in results if result.name == "token_store")

    assert token.ok is False
    assert token.error_code == "AUTH_MISSING"
    assert "No token store was found" in token.detail


_UNUSED_LEGACY_NOTE = (
    "~/.garth/garmin_tokens.json is not used (GARMIN_HOME points elsewhere); set GARMIN_HOME=~/.garth to use it."
)


def _legacy_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("GARTH_HOME", raising=False)
    legacy = tmp_path / ".garth"
    legacy.mkdir()
    (legacy / "garmin_tokens.json").write_text("{}")
    return legacy


def test_legacy_garth_settings_are_noted_without_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _legacy_home(tmp_path, monkeypatch)
    monkeypatch.setenv("GARTH_HOME", "/old/garth")

    result = check_legacy_garth(CliConfig())

    assert result.ok is True
    assert result.detail == f"GARTH_HOME is no longer read; set GARMIN_HOME. {_UNUSED_LEGACY_NOTE}"


def test_garth_home_note_only_applies_to_the_default_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GARTH_HOME", "/old/garth")

    result = check_legacy_garth(CliConfig(garth_home=str(tmp_path / "chosen")))

    assert result == CheckResult("legacy_garth", True, "No legacy garth settings found.")


@pytest.mark.parametrize("spelling", ["{home}/.garth/", "{home}/x/../.garth", "~/.garth"])
def test_selected_legacy_home_in_any_spelling_is_not_flagged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spelling: str
) -> None:
    _legacy_home(tmp_path, monkeypatch)
    (tmp_path / "x").mkdir()

    result = check_legacy_garth(CliConfig(garth_home=spelling.format(home=tmp_path)))

    assert result == CheckResult("legacy_garth", True, "No legacy garth settings found.")


@pytest.mark.parametrize("link", ["dir", "file"])
def test_symlinked_legacy_garth_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, link: str
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("GARTH_HOME", raising=False)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "garmin_tokens.json").write_text("{}")
    if link == "dir":
        (tmp_path / ".garth").symlink_to(elsewhere)
    else:
        (tmp_path / ".garth").mkdir()
        (tmp_path / ".garth" / "garmin_tokens.json").symlink_to(elsewhere / "garmin_tokens.json")

    result = check_legacy_garth(CliConfig())

    assert result.detail == "No legacy garth settings found."


@pytest.mark.skipif(
    os.name != "posix" or os.geteuid() == 0, reason="needs POSIX permissions as a non-root user"
)
def test_unreadable_legacy_garth_is_noted_without_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = _legacy_home(tmp_path, monkeypatch)
    legacy.chmod(0o000)
    try:
        result = check_legacy_garth(CliConfig())
    finally:
        legacy.chmod(0o700)

    assert result == CheckResult("legacy_garth", True, "Could not inspect ~/.garth.")


def test_token_file_with_loose_mode_is_reported(tmp_path: Path) -> None:
    home = tmp_path / "garmin"
    _secure_home(home)
    (home / "garmin_tokens.json").chmod(0o644)

    token = check_token_store(CliConfig(garth_home=str(home)))

    assert token.ok is False
    assert token.error_code == "AUTH_FAILED"
    assert "0644" in token.detail
    assert token.recovery_hint == "Restrict garmin_tokens.json to owner read/write (mode 600)."


def test_symlinked_token_file_is_reported(tmp_path: Path) -> None:
    home = tmp_path / "garmin"
    _secure_home(home, token=False)
    real = tmp_path / "real.json"
    real.write_text("{}")
    real.chmod(0o600)
    (home / "garmin_tokens.json").symlink_to(real)

    token = check_token_store(CliConfig(garth_home=str(home)))

    assert token.ok is False
    assert token.error_code == "AUTH_FAILED"
    assert "symlink" in token.detail


def test_dangling_token_symlink_is_reported_as_symlink(tmp_path: Path) -> None:
    home = tmp_path / "garmin"
    _secure_home(home, token=False)
    (home / "garmin_tokens.json").symlink_to(tmp_path / "missing.json")

    token = check_token_store(CliConfig(garth_home=str(home)))

    assert token.error_code == "AUTH_FAILED"
    assert "symlink" in token.detail


def test_non_regular_token_file_is_reported(tmp_path: Path) -> None:
    home = tmp_path / "garmin"
    _secure_home(home, token=False)
    (home / "garmin_tokens.json").mkdir()

    token = check_token_store(CliConfig(garth_home=str(home)))

    assert token.error_code == "AUTH_FAILED"
    assert "regular file" in token.detail


def test_uninspectable_token_store_is_a_failure_not_internal_error(
    tmp_path: Path, mocker: Any
) -> None:
    home = tmp_path / "garmin"
    _secure_home(home)
    mocker.patch.object(Path, "lstat", side_effect=PermissionError("denied"))

    token = check_token_store(CliConfig(garth_home=str(home)))

    assert token.ok is False
    assert token.error_code == "AUTH_FAILED"


def test_json_garmin_home_is_invalid_input(tmp_path: Path) -> None:
    config = check_config(CliConfig(garth_home=str(tmp_path / "tokens.json")))

    assert config.error_code == "INVALID_INPUT"
    assert "must be a directory" in config.detail


def test_symlinked_home_component_is_named_in_config_failure(tmp_path: Path) -> None:
    (tmp_path / "real" / "garmin").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "real")

    config = check_config(CliConfig(garth_home=str(tmp_path / "link" / "garmin")))

    assert config.error_code == "AUTH_FAILED"
    assert str(tmp_path / "link") in config.detail


def test_failed_session_probe_is_captured(mocker: Any) -> None:
    mocker.patch(
        "garmin_cli.doctor.probe_session_status",
        return_value=SessionProbeResult(
            authenticated=False,
            garmin_home="~/.garminconnect",
            latency_ms=12.5,
            error_code="AUTH_FAILED",
            detail="The saved Garmin session was rejected.",
        ),
    )

    result = check_session(CliConfig())

    assert result.ok is False
    assert result.error_code == "AUTH_FAILED"
    assert "12.5 ms" in result.detail


def test_write_surface_reports_bearer_token_state(monkeypatch: Any) -> None:
    monkeypatch.delenv(BEARER_ENV, raising=False)
    without_token = check_write_surface(CliConfig())
    monkeypatch.setenv(BEARER_ENV, "x" * MIN_BEARER_TOKEN_LENGTH)
    with_token = check_write_surface(CliConfig())

    assert without_token.ok is True
    assert "Bearer token configured: false" in without_token.detail
    assert with_token.ok is True
    assert "Bearer token configured: true" in with_token.detail


def test_write_surface_reports_read_only_mode(monkeypatch: Any) -> None:
    monkeypatch.delenv(BEARER_ENV, raising=False)
    monkeypatch.setenv("GARMIN_MCP_READ_ONLY", "1")
    from_env = check_write_surface(CliConfig())
    monkeypatch.delenv("GARMIN_MCP_READ_ONLY")

    assert "read-only" in from_env.detail
    assert "--read-only flag" in from_env.detail
    assert "write tools are enabled" in check_write_surface(CliConfig()).detail
    assert "read-only" in check_write_surface(CliConfig(), read_only=True).detail


def test_read_only_vocabulary_matches_click() -> None:
    import click

    from garmin_cli.read_only import READ_ONLY_FALSE, READ_ONLY_TRUE

    states = getattr(click.types.BoolParamType(), "bool_states", None)
    if states is None:
        pytest.skip("this click version does not expose bool_states")
    assert {word for word, value in states.items() if value} == READ_ONLY_TRUE
    assert {word for word, value in states.items() if not value} == READ_ONLY_FALSE


def test_write_surface_flags_an_invalid_read_only_value(monkeypatch: Any) -> None:
    monkeypatch.delenv(BEARER_ENV, raising=False)
    monkeypatch.setenv("GARMIN_MCP_READ_ONLY", "maybe")
    result = check_write_surface(CliConfig())

    assert result.ok is False
    assert result.error_code == "INVALID_INPUT"
    assert "GARMIN_MCP_READ_ONLY" in result.detail


def test_write_surface_reports_both_read_only_and_bearer_problems(monkeypatch: Any) -> None:
    monkeypatch.setenv("GARMIN_MCP_READ_ONLY", "maybe")
    monkeypatch.setenv(BEARER_ENV, "x" * (MIN_BEARER_TOKEN_LENGTH - 1))
    result = check_write_surface(CliConfig())

    assert result.ok is False
    assert "GARMIN_MCP_READ_ONLY" in result.detail
    assert f"at least {MIN_BEARER_TOKEN_LENGTH}" in result.detail
    assert BEARER_ENV in (result.recovery_hint or "")
    assert "GARMIN_MCP_READ_ONLY" in (result.recovery_hint or "")


def test_write_surface_flags_short_bearer_token(monkeypatch: Any) -> None:
    monkeypatch.setenv(BEARER_ENV, "x" * (MIN_BEARER_TOKEN_LENGTH - 1))
    short = check_write_surface(CliConfig())

    assert short.ok is False
    assert f"at least {MIN_BEARER_TOKEN_LENGTH}" in short.detail
    assert BEARER_TOKEN_HINT in short.detail


@pytest.mark.parametrize(
    "token", ["", "  \t ", "ä" * MIN_BEARER_TOKEN_LENGTH, "a b" * MIN_BEARER_TOKEN_LENGTH]
)
def test_write_surface_flags_blank_or_invalid_bearer_token(
    monkeypatch: Any, token: str
) -> None:
    monkeypatch.setenv(BEARER_ENV, token)

    assert check_write_surface(CliConfig()).ok is False


_VersionInfo = namedtuple("_VersionInfo", "major minor micro releaselevel serial")


@pytest.mark.parametrize(("minor", "ok"), [(11, False), (12, True)])
def test_python_version_minimum_is_3_12(minor: int, ok: bool, mocker: Any) -> None:
    mocker.patch.object(sys, "version_info", _VersionInfo(3, minor, 0, "final", 0))

    result = check_python_version(CliConfig())

    assert result.ok is ok
    if not ok:
        assert "Python 3.12 or newer is required" in result.detail


def test_python_version_hint_says_install_newer_python(mocker: Any) -> None:
    mocker.patch.object(sys, "version_info", _VersionInfo(3, 11, 0, "final", 0))

    result = check_python_version(CliConfig())

    assert "Install Python 3.12" in (result.recovery_hint or "")
    assert "Correct the request" not in (result.recovery_hint or "")


def test_env_credentials_are_a_valid_auth_setup(tmp_path: Path) -> None:
    config = CliConfig(email="a@example.com", password="pw", garth_home=str(tmp_path / "none"))

    results = {r.name: r for r in run_checks(config, fast=True)}

    assert results["config"].ok is True
    assert results["token_store"].ok is True
    assert "credentials not verified (no session yet)" in results["token_store"].detail


def test_missing_session_is_ok_with_env_credentials(mocker: Any) -> None:
    mocker.patch(
        "garmin_cli.doctor.probe_session_status",
        return_value=SessionProbeResult(
            authenticated=False,
            garmin_home="~/.garminconnect",
            latency_ms=1.0,
            error_code="AUTH_MISSING",
            detail="No saved Garmin session.",
        ),
    )

    result = check_session(CliConfig(email="a@example.com", password="pw"))

    assert result.ok is True
    assert "GARMIN_EMAIL" in result.detail


def test_loose_directory_mode_hint_is_prose(tmp_path: Path) -> None:
    home = tmp_path / "garmin"
    _secure_home(home)
    home.chmod(0o755)

    token = check_token_store(CliConfig(garth_home=str(home)))

    assert token.ok is False
    assert token.recovery_hint == (
        "Restrict the Garmin home folder to owner-only access (mode 700)."
    )


def test_versions_are_reported(mocker: Any) -> None:
    mocker.patch(
        "garmin_cli.doctor.metadata.version",
        side_effect=lambda name: {"garmin-py": "3.0.0", "garminconnect": "0.3.20"}[name],
    )

    result = check_versions(CliConfig())

    assert result.ok is True
    assert result.detail == "garmin-py 3.0.0; garminconnect 0.3.20."


@pytest.mark.parametrize(
    ("installed", "ok"),
    [
        ("2.1.9", False),
        ("2.2.0rc1", False),
        ("2.2.0.dev3", False),
        ("1.99", False),
        ("2.2", True),
        ("2.2.0", True),
        ("2.2.0.post1", True),
        ("2.3.0rc1", True),
        ("2.10.1", True),
        ("2.2.0.0.1", True),
        ("3.0.0", False),
        ("3.0.0rc1", False),
        ("3", False),
        ("1!2.1.0", False),
        (None, True),
    ],
)
def test_mcp_extra_supported_range(mocker: Any, installed: str | None, ok: bool) -> None:
    def version(name: str) -> str:
        if installed is None:
            raise PackageNotFoundError(name)
        return installed

    mocker.patch("garmin_cli.doctor.metadata.version", side_effect=version)

    result = check_mcp_extra(CliConfig())

    assert result.ok is ok
    if not ok:
        assert "pip install --upgrade" in (result.recovery_hint or "")
        assert "supports mcp >=2.2.0,<3" in result.detail


def test_mcp_range_matches_pyproject() -> None:
    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    spec = pyproject["project"]["optional-dependencies"]["mcp"][0]
    floor = re.search(r">=([\d.]+)", spec)
    ceiling = re.search(r"<(\d+)", spec)

    assert floor is not None and ceiling is not None
    assert tuple(int(part) for part in floor.group(1).split(".")) == MIN_MCP_VERSION
    assert int(ceiling.group(1)) == MCP_MAJOR_CEILING


@pytest.mark.parametrize(
    ("installed", "skips"),
    [("2.3.0", False), ("2.1.9", True), ("3.0.0", True), (None, True)],
)
def test_require_mcp_skips_outside_the_pyproject_range(
    mocker: Any, installed: str | None, skips: bool
) -> None:
    # The test-suite gate shares doctor's range, which the test above pins to pyproject.
    from tests import helpers

    mocker.patch("garmin_cli.doctor._installed_version", return_value=installed)
    if skips:
        with pytest.raises(pytest.skip.Exception) as exc_info:
            helpers.require_mcp()
        assert exc_info.value.allow_module_level
    else:
        helpers.require_mcp()


def test_doctor_cli_healthy_fast_path_exits_zero(tmp_path: Path, mocker: Any) -> None:
    home = tmp_path / "garmin"
    _secure_home(home)
    mocker.patch("garmin_cli.doctor.metadata.version", return_value="2.3.0")

    result = CliRunner().invoke(
        cli,
        ["--garmin-home", str(home), "doctor", "--fast", "--format", "json"],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert all(row["ok"] for row in payload["data"])


def test_doctor_cli_missing_token_exits_one(tmp_path: Path) -> None:
    home = tmp_path / "garmin"
    _secure_home(home, token=False)

    result = CliRunner().invoke(
        cli,
        ["--garmin-home", str(home), "doctor", "--fast", "--format", "json"],
    )

    assert result.exit_code == 1
    payload = json.loads(result.output)
    token = next(row for row in payload["data"] if row["name"] == "token_store")
    assert token["error_code"] == "AUTH_MISSING"


# --- Personal API key ----------------------------------------------------------------


def _key_only_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, fast: bool = False) -> dict[str, Any]:
    monkeypatch.setenv("GARMIN_API_KEY", "key-1")
    results = run_checks(CliConfig(garth_home=str(tmp_path / "no-home")), fast=fast)
    return {result.name: result for result in results}


def test_key_only_setup_passes_without_a_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: Any
) -> None:
    verify = mocker.patch("garmin_cli.doctor.personal_api.verify_key")

    rows = _key_only_rows(tmp_path, monkeypatch)

    verify.assert_called_once_with()
    assert all(rows[name].ok for name in ("config", "token_store", "session", "personal_api_key"))
    assert "GARMIN_API_KEY is set" in rows["session"].detail
    assert rows["personal_api_key"].detail == "GARMIN_API_KEY is set and Garmin accepted it."


def test_a_rejected_key_fails_with_a_new_key_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: Any
) -> None:
    mocker.patch(
        "garmin_cli.doctor.personal_api.verify_key",
        side_effect=GarminCliError("Garmin rejected GARMIN_API_KEY.", "AUTH_FAILED", api_key_rejected=True),
    )

    check = _key_only_rows(tmp_path, monkeypatch)["personal_api_key"]

    assert (check.ok, check.error_code) == (False, "AUTH_FAILED")
    assert "personalApiToken" in (check.recovery_hint or "")


def test_a_throttled_key_exchange_is_classified_not_raw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: Any
) -> None:
    mocker.patch("garmin_cli.doctor.personal_api.verify_key", side_effect=make_requests_http_error(429))

    check = _key_only_rows(tmp_path, monkeypatch)["personal_api_key"]

    assert (check.ok, check.error_code) == (False, "RATE_LIMITED")


def test_fast_reports_the_key_without_verifying_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: Any
) -> None:
    verify = mocker.patch("garmin_cli.doctor.personal_api.verify_key")

    check = _key_only_rows(tmp_path, monkeypatch, fast=True)["personal_api_key"]

    verify.assert_not_called()
    assert check.ok and "not verified" in check.detail


def test_an_unset_key_is_optional(tmp_path: Path) -> None:
    home = tmp_path / "garmin"
    _secure_home(home)

    check = next(r for r in run_checks(CliConfig(garth_home=str(home)), fast=True) if r.name == "personal_api_key")

    assert check.ok and "not set" in check.detail
