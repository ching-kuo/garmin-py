"""Maintained Garmin backend compatibility boundary."""
from __future__ import annotations

import logging
import os
import threading
import types
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

import requests
from garminconnect import Garmin

from garmin_cli import personal_api
from garmin_cli._env import _resolve_http_timeout
from garmin_cli.exceptions import (
    TRANSIENT_KINDS,
    GarminCliError,
    SessionRequiredError,
    extract_status_code,
    failure_kind,
)
from garmin_cli.token_store import (
    ensure_secure_directory,
    has_tokenstore,
    secure_token_file,
    tokenstore_path,
    validate_garmin_home,
)

logger = logging.getLogger(__name__)

# Upstream retries 5xx/network itself (default 3) under endpoints._base._retry_loop,
# which multiplied attempts (16 per failing read); keep _retry_loop the only layer.
_UPSTREAM_RETRY_ATTEMPTS: int = 0

# RLock so that the same thread can re-acquire (e.g. login -> _set_backend).
_backend_lock: threading.RLock = threading.RLock()


def _apply_timeout(garmin: Garmin) -> None:
    """Wrap *garmin.client._run_request* to enforce the configured timeout.

    The upstream ``garminconnect.client.Client._run_request`` injects
    ``timeout=15`` when the caller omits it.  We replace that default with
    our configurable value by wrapping the bound method at the instance level
    so every API call inherits it without touching the installed package.
    """
    timeout = _resolve_http_timeout()
    inner_client = garmin.client
    original_run_request = inner_client._run_request.__func__  # type: ignore[attr-defined]

    def _patched_run_request(self: Any, method: str, path: str, **kwargs: Any) -> Any:
        if "timeout" not in kwargs:
            kwargs["timeout"] = timeout
        return original_run_request(self, method, path, **kwargs)

    inner_client._run_request = types.MethodType(_patched_run_request, inner_client)  # type: ignore[method-assign]


# Process-wide: under parallel fan-out several worker threads can hit a 401
# simultaneously. Since 0.3.10 upstream serializes refreshes under its
# per-client _token_lock (an RLock taken before this one, so no lock-order
# inversion), but it still runs one refresh per 401'd thread back to back,
# which can burn a rotated (single-use) refresh token. The request-start
# generation guard below collapses those into one refresh.
_refresh_lock: threading.Lock = threading.Lock()


def _serialize_refresh(garmin: Garmin) -> None:
    """Wrap *garmin.client._refresh_session* so only one refresh runs at a time.

    A thread skips its refresh when a refresh completed after it built the
    auth headers of its rejected request: the 401 answered a token that has
    already been replaced, and upstream re-sends with fresh headers. A
    generation counter (not token identity) detects this, so the guard also
    covers legacy jwt_web sessions, whose refresh never touches ``di_token``.

    The snapshot is taken in ``get_api_headers`` (the token actually sent),
    not when the refresh starts: upstream (0.3.10+) already serializes
    refreshes under its ``_token_lock``, so a queued thread would otherwise
    always see an advanced generation. It is scoped to ``_run_request`` so a
    refresh called outside a request (upstream login paths) is never skipped.
    """
    inner_client = garmin.client
    original_refresh = inner_client._refresh_session.__func__  # type: ignore[attr-defined]
    original_run_request = inner_client._run_request
    original_headers = inner_client.get_api_headers
    sent = threading.local()
    inner_client._garmin_cli_refresh_generation = 0  # type: ignore[attr-defined]

    def _tracked_run_request(self: Any, method: str, path: str, **kwargs: Any) -> Any:
        try:
            return original_run_request(method, path, **kwargs)
        finally:
            sent.__dict__.pop("generation", None)

    def _tracked_headers(self: Any) -> Any:
        sent.generation = self._garmin_cli_refresh_generation
        return original_headers()

    def _locked_refresh(self: Any) -> None:
        with _refresh_lock:
            current = self._garmin_cli_refresh_generation
            if getattr(sent, "generation", current) != current:
                return
            original_refresh(self)
            self._garmin_cli_refresh_generation = current + 1

    inner_client._run_request = types.MethodType(_tracked_run_request, inner_client)  # type: ignore[method-assign]
    inner_client.get_api_headers = types.MethodType(_tracked_headers, inner_client)  # type: ignore[method-assign]
    inner_client._refresh_session = types.MethodType(_locked_refresh, inner_client)  # type: ignore[method-assign]


def _surface_refresh_failures(garmin: Garmin) -> None:
    """Report a transient token-refresh failure instead of the 401 it leads to.

    Upstream swallows refresh errors and replays the request with the stale
    token; that 401 would read as a rejected session and start a credential
    login while Garmin is only throttling, failing or unreachable.
    """
    inner_client = garmin.client
    original_post = inner_client._di_token_post
    original_run_request = inner_client._run_request
    failures = threading.local()

    def _remember(exc: Exception) -> None:
        if failure_kind(exc) in TRANSIENT_KINDS:
            failures.last = exc

    def _recorded_post(self: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            response = original_post(*args, **kwargs)
        except Exception as exc:
            _remember(exc)
            raise
        if not response.ok:
            _remember(requests.HTTPError("DI token refresh failed", response=response))
        return response

    def _surfacing_run_request(self: Any, method: str, path: str, **kwargs: Any) -> Any:
        failures.last = None
        try:
            return original_run_request(method, path, **kwargs)
        except Exception as exc:
            refresh_failure = failures.last
            if refresh_failure is not None and extract_status_code(exc) == 401:
                raise refresh_failure from None
            raise

    inner_client._di_token_post = types.MethodType(_recorded_post, inner_client)  # type: ignore[method-assign]
    inner_client._run_request = types.MethodType(_surfacing_run_request, inner_client)  # type: ignore[method-assign]


_backend: Garmin | None = None
_garth_home: str | None = None
# Set by auth.ensure_authenticated when no session works and only the Personal
# API key is configured. Explicit, not "no backend": resume() publishes a
# client before its probe passes, and status probes call resume().
_key_only: bool = False


def _session_client() -> Garmin:
    """The published session client, even in key-only mode (session probes)."""
    with _backend_lock:
        if _backend is None:
            raise RuntimeError("Garmin backend is not authenticated")
        return _backend


def _require_backend() -> Garmin:
    with _backend_lock:
        if _key_only:
            raise SessionRequiredError()
        return _session_client()


def _set_backend(client: Garmin, garth_home: str | None = None) -> None:
    global _backend, _garth_home
    with _backend_lock:
        _backend = client
        _garth_home = garth_home


def set_key_only(enabled: bool) -> None:
    """Read through the Personal API key (True) or the login session (False)."""
    global _key_only
    with _backend_lock:
        _key_only = enabled


def profile_today() -> date | None:
    """Today in the Garmin profile timezone, or None when it is unknown.

    Best effort: None without an active session (key-only mode included),
    when the profile has no valid timezone, or when the lookup fails. Upstream
    caches the lookup per client, and clients are rebuilt on auth-probe cache
    misses, so a failed lookup or a changed profile timezone is picked up by
    the next client.
    """
    with _backend_lock:
        client = None if _key_only else _backend
    if client is None:
        return None
    try:
        timezone = client.get_user_timezone()
        if not isinstance(timezone, str) or not timezone:
            return None
        return datetime.now(ZoneInfo(timezone)).date()
    except Exception as exc:  # never block a read on the timezone lookup
        logger.debug("Garmin profile timezone unavailable: %s", type(exc).__name__)
        return None


def _normalize_home(path: str | None = None) -> str | None:
    if path is None:
        with _backend_lock:
            return _garth_home
    return str(ensure_secure_directory(path))


@dataclass(frozen=True)
class PendingMFA:
    """A login halted by Garmin awaiting an MFA code.

    Holds the half-authenticated client and the opaque SSO state needed by
    :func:`resume_mfa_login`. Never persisted; lives only in process memory.
    """

    client: Garmin
    client_state: dict[str, Any]
    garth_home: str | None


def login(
    email: str,
    password: str,
    *,
    garth_home: str | None = None,
    prompt_mfa: Any = None,
    return_on_mfa: bool = False,
) -> PendingMFA | Garmin:
    """Authenticate with Garmin Connect without persisting or publishing yet.

    With ``return_on_mfa=True`` an MFA challenge does not block on
    ``prompt_mfa``; instead the half-finished login is returned as a
    :class:`PendingMFA` for the caller to complete via
    :func:`resume_mfa_login`. Otherwise returns the authenticated client,
    which :func:`save` persists and then publishes as the process backend.
    """
    normalized_home = _normalize_home(garth_home)
    client = Garmin(
        email,
        password,
        prompt_mfa=prompt_mfa,
        return_on_mfa=return_on_mfa,
        retry_attempts=_UPSTREAM_RETRY_ATTEMPTS,
    )
    _apply_timeout(client)
    _serialize_refresh(client)
    _surface_refresh_failures(client)
    previous_env = os.environ.pop("GARMINTOKENS", None)
    try:
        result = client.login()
    finally:
        if previous_env is not None:
            os.environ["GARMINTOKENS"] = previous_env
    if return_on_mfa:
        if result is not None and result[0] == "needs_mfa":
            logger.debug("Garmin login halted awaiting an MFA code")
            return PendingMFA(client=client, client_state=result[1], garth_home=normalized_home)
        # Upstream's return_on_mfa mode early-returns even on a clean login,
        # skipping the profile/settings load that displayName-scoped endpoints
        # need. Replay login from the in-memory tokens to load them.
        client.login(tokenstore=client.client.dumps())
    logger.debug("Garmin login succeeded for configured account")
    return client


def resume_mfa_login(pending: PendingMFA, mfa_code: str) -> Garmin:
    """Complete a login previously halted for MFA; :func:`save` publishes it."""
    pending.client.resume_login(pending.client_state, mfa_code)
    logger.debug("Garmin MFA login completed")
    return pending.client


def _refuse_symlinked_token_file(garth_home: str | Path) -> None:
    if tokenstore_path(str(garth_home)).is_symlink():  # dangling links included
        raise OSError(f"Token file in '{garth_home}' is a symlink — refusing for security")


def resume(garth_home: str, *, read_only: bool = False) -> None:
    """Restore an authenticated client from the configured Garmin home.

    ``read_only=True`` is for status surfaces: it never repairs permissions.
    Both modes refuse symlinks (home path and token file). The loaded client
    becomes the process backend either way, so later calls use it and a token
    refresh is never split across two clients.
    """
    if read_only:
        validate_garmin_home(garth_home)
    else:
        ensure_secure_directory(garth_home)
    _refuse_symlinked_token_file(garth_home)

    if not has_tokenstore(garth_home):
        raise FileNotFoundError("No garmin_tokens.json found in the Garmin home directory")

    client = Garmin(retry_attempts=_UPSTREAM_RETRY_ATTEMPTS)
    _apply_timeout(client)
    _serialize_refresh(client)
    _surface_refresh_failures(client)
    client.login(tokenstore=garth_home)
    _set_backend(client, garth_home)
    logger.debug("Garmin session resumed from %s", garth_home)


def save(garth_home: str, client: Garmin) -> None:
    """Persist a freshly authenticated *client*, then publish it as the backend.

    The client is passed explicitly: a concurrent status resume may have
    swapped the process backend since this login finished.
    """
    with _backend_lock:
        directory = ensure_secure_directory(garth_home, create=True)
        _refuse_symlinked_token_file(directory)
        client.client._tokenstore_path = str(directory)
        client.client.dump(str(directory))
        secure_token_file(str(directory))
        _set_backend(client, str(directory))
        set_key_only(False)
    logger.debug("Garmin session saved to %s", garth_home)


def connectapi(path: str, *, params: dict[str, Any] | None = None, **kwargs: Any) -> Any:
    """GET *path* on the Garmin Connect API (the old ``garth.connectapi`` surface).

    In key-only mode the paths the Personal API serves go through it; any
    other path raises SessionRequiredError. Writes go through the typed
    upstream helpers below.
    """
    with _backend_lock:  # one decision, so a concurrent mode switch cannot split it
        client = None if _key_only and personal_api.serves(path) else _require_backend()
    if client is None:
        return personal_api.get(path, params=params)
    return client.connectapi(path, params=params, **kwargs)


def session_connectapi(path: str, *, params: dict[str, Any] | None = None) -> Any:
    """GET *path* through the login session even in key-only mode (session probes)."""
    return _session_client().connectapi(path, params=params)


def list_workouts(limit: int) -> list[dict[str, Any]]:
    """Use the typed upstream workout listing helper."""
    client = _require_backend()
    return client.get_workouts(start=0, limit=limit)


def get_workout(workout_id: int | str) -> dict[str, Any]:
    """Use the typed upstream single-workout helper."""
    client = _require_backend()
    return client.get_workout_by_id(workout_id)


def create_workout(payload: dict[str, Any]) -> dict[str, Any]:
    """Use the typed upstream workout upload helper."""
    client = _require_backend()
    return client.upload_workout(payload)


def update_workout(workout_id: int | str, payload: dict[str, Any]) -> dict[str, Any]:
    """Use the typed upstream workout update helper (PUT, keeps the workout id)."""
    client = _require_backend()
    return client.update_workout(workout_id, payload)


def delete_workout(workout_id: int | str) -> Any:
    """Use the typed upstream workout delete helper."""
    client = _require_backend()
    return client.delete_workout(workout_id)


def schedule_workout(workout_id: int | str, schedule_date: date | str) -> dict[str, Any]:
    """Use the typed upstream workout schedule helper."""
    client = _require_backend()
    date_str = schedule_date if isinstance(schedule_date, str) else schedule_date.isoformat()
    return client.schedule_workout(workout_id, date_str)


def send_workout_message(workout_id: int, workout_name: str | None, device_id: int) -> None:
    """POST the device message upstream ``push_workout_to_device`` builds, without its unretried GET.

    Any 2xx means Garmin queued it; the body is not parsed (it may be empty).
    Upstream raises for 4xx/5xx; anything else outside 2xx (a 3xx) is a
    failure too. Upstream replays the POST once after a 401 and a token
    refresh, which is safe: Garmin did not process the unauthenticated attempt.
    """
    client = _require_backend()
    payload = [{
        "deviceId": device_id,
        "messageUrl": f"workout-service/workout/FIT/{workout_id}",
        "messageType": "workouts",
        "groupName": None,
        "messageName": workout_name,
        "priority": 1,
        "fileType": "FIT",
        "metaDataId": workout_id,
    }]
    response = client.client.post("connectapi", client.garmin_connect_devicemessage_url, json=payload)
    status = getattr(response, "status_code", None)
    if not isinstance(status, int) or not 200 <= status < 300:
        raise GarminCliError(
            error=f"Garmin did not accept the workout message (HTTP {status}).", error_code="SERVER_ERROR"
        )


def get_activity_types() -> list[dict[str, Any]]:
    """Use the typed upstream activity-types helper (sport typeKey/typeId table)."""
    client = _require_backend()
    # Upstream annotates dict; the endpoint actually returns a list.
    return cast(list[dict[str, Any]], client.get_activity_types())


def set_activity_name(activity_id: int | str, name: str) -> Any:
    """Use the typed upstream activity-rename helper (PUT title)."""
    client = _require_backend()
    return client.set_activity_name(str(activity_id), name)


def set_activity_type(
    activity_id: int | str,
    type_id: int,
    type_key: str,
    parent_type_id: int,
) -> Any:
    """Use the typed upstream activity-type helper (PUT activityTypeDTO)."""
    client = _require_backend()
    return client.set_activity_type(str(activity_id), type_id, type_key, parent_type_id)


def unschedule_workout(scheduled_workout_id: int | str) -> Any:
    """Use the typed upstream unschedule helper (removes a calendar entry)."""
    client = _require_backend()
    return client.unschedule_workout(scheduled_workout_id)


def get_activity_typed_splits(activity_id: int | str) -> Any:
    """Use the typed upstream typed-splits helper (per-pool-length swim data)."""
    client = _require_backend()
    return client.get_activity_typed_splits(str(activity_id))


def get_activity_details(activity_id: int | str) -> Any:
    """Use the typed upstream activity-details helper (metric stream + descriptors)."""
    client = _require_backend()
    return client.get_activity_details(str(activity_id))


def get_activity_hr_in_timezones(activity_id: int | str) -> Any:
    """Use the typed upstream HR-time-in-zone helper."""
    client = _require_backend()
    return client.get_activity_hr_in_timezones(str(activity_id))


def download_activity(activity_id: int | str, dl_fmt: Any) -> bytes:
    """Use the typed upstream activity-download helper.

    *dl_fmt* must be a ``Garmin.ActivityDownloadFormat`` enum member.
    Returns raw bytes — caller is responsible for writing to disk.
    """
    client = _require_backend()
    return client.download_activity(str(activity_id), dl_fmt=dl_fmt)


def upload_activity(activity_path: str) -> Any:
    """Use the typed upstream activity-upload helper.

    *activity_path* must exist on disk and have a FIT, GPX, or TCX extension.
    Returns the upstream response payload (shape varies by file format).
    """
    client = _require_backend()
    return client.upload_activity(activity_path)


def delete_activity(activity_id: int | str) -> Any:
    """Use the typed upstream activity-delete helper."""
    client = _require_backend()
    return client.delete_activity(str(activity_id))


def get_race_predictions() -> dict[str, Any]:
    """Use the typed upstream race-predictions helper (displayName-scoped, latest).

    The bare ``/metrics-service/metrics/racepredictions`` path now 404s;
    upstream scopes the same endpoint under the account displayName.
    """
    client = _require_backend()
    return client.get_race_predictions()


def get_personal_records() -> Any:
    """Use the typed upstream personal-records helper (displayName-scoped)."""
    client = _require_backend()
    return client.get_personal_record()
