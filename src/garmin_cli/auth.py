"""Authentication via the maintained Garmin backend."""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

from garmin_cli import backend as garth
from garmin_cli import login_backoff, personal_api
from garmin_cli._env import _env_float
from garmin_cli.backend import PendingMFA
from garmin_cli.config import GARTH_HOME_HINT, CliConfig, garth_home_ignored
from garmin_cli.exceptions import (
    TRANSIENT_ERROR_CODES,
    GarminCliError,
    login_error,
    probe_error,
    raise_unless_rejected,
    resume_error,
)
from garmin_cli.token_store import ensure_secure_directory, expand_garmin_home, token_file_identity

logger = logging.getLogger(__name__)

# --- Probe-TTL cache --------------------------------------------------------

_DEFAULT_PROBE_TTL: float = 600.0

_probe_cache_lock: threading.Lock = threading.Lock()
# Map of garth_home -> (monotonic time of the last successful probe, token
# file identity then); a login or logout in any process changes the identity.
_last_probe_ok: dict[str, tuple[float, tuple[int, int, int] | None]] = {}
# The garth_home for which the backend is currently loaded.
_cached_garth_home: str | None = None


@dataclass(frozen=True)
class SessionProbeResult:
    """Non-raising status from validating a saved Garmin session."""

    authenticated: bool
    garmin_home: str
    latency_ms: float
    error_code: str | None = None
    detail: str = ""
    # The session path itself is unusable (see GarminCliError.local_config).
    local_config: bool = False
    # No session, or Garmin rejected it: exactly when ensure_authenticated
    # moves on to credentials or the Personal API key.
    needs_login: bool = False


def _home_key(path: str) -> str:
    """One spelling per Garmin home (no trailing slash) for every per-home cache."""
    return str(expand_garmin_home(path))


def _get_probe_ttl() -> float:
    """``GARMIN_CLI_AUTH_PROBE_TTL`` seconds (0 disables; invalid/negative -> 600)."""
    return _env_float("GARMIN_CLI_AUTH_PROBE_TTL", _DEFAULT_PROBE_TTL)


def _probe_cache_hit(garth_home: str, ttl: float) -> bool:
    """Return True when the entry is valid: TTL > 0, not expired, same token file."""
    if ttl == 0:
        return False
    with _probe_cache_lock:
        if _cached_garth_home != garth_home:
            return False
        entry = _last_probe_ok.get(garth_home)
    if entry is None:
        return False
    last, identity = entry
    if (time.monotonic() - last) >= ttl or token_file_identity(garth_home) != identity:
        return False
    # A session passed its probe within the TTL: undo key-only mode that a
    # concurrent call may have entered from an older failed resume.
    garth.set_key_only(False)
    return True


def _record_probe_ok(garth_home: str) -> None:
    """Record a successful probe for *garth_home* and its current token file."""
    identity = token_file_identity(garth_home)
    with _probe_cache_lock:
        global _cached_garth_home
        _cached_garth_home = garth_home
        _last_probe_ok[garth_home] = (time.monotonic(), identity)


def _invalidate_probe_cache(garth_home: str | None = None) -> None:
    """Drop *garth_home*'s entry, or everything (login replaces any session)."""
    with _probe_cache_lock:
        global _cached_garth_home
        if garth_home is not None:
            _last_probe_ok.pop(garth_home, None)
            if _cached_garth_home == garth_home:
                _cached_garth_home = None
        else:
            _last_probe_ok.clear()
            _cached_garth_home = None


# --- Pending-MFA state ------------------------------------------------------

# One pending login at a time: a new MFA challenge replaces any earlier one,
# matching the single-account model of the rest of the backend.
_pending_mfa_lock: threading.Lock = threading.Lock()
_pending_mfa: PendingMFA | None = None

# Serializes every authentication transition (credential login and MFA
# completion) so concurrent tool calls cannot start competing logins — each
# Garmin login on an MFA account sends the user a fresh one-time code and
# invalidates the previous challenge.
_login_lock: threading.Lock = threading.Lock()

_MFA_REQUIRED_MESSAGE = (
    "MFA_REQUIRED: Garmin requires a multi-factor authentication code to finish "
    "logging in. Ask the user for the one-time code Garmin just sent them, then "
    "submit it with the submit_mfa_code MCP tool (or run 'garmin-cli login' in a "
    "terminal)."
)


def _stash_pending_mfa(pending: PendingMFA | None) -> None:
    global _pending_mfa
    with _pending_mfa_lock:
        _pending_mfa = pending


def _take_pending_mfa() -> PendingMFA | None:
    global _pending_mfa
    with _pending_mfa_lock:
        pending, _pending_mfa = _pending_mfa, None
        return pending


def _has_pending_mfa() -> bool:
    with _pending_mfa_lock:
        return _pending_mfa is not None


def complete_mfa_login(config: CliConfig, mfa_code: str) -> None:
    """Finish a login that :func:`ensure_authenticated` left pending on MFA.

    Consumes the pending state either way: Garmin MFA challenges are
    single-use, so a wrong code requires restarting the login (any
    authenticated call re-triggers it and sends a fresh code).

    Raises:
        GarminCliError: INVALID_INPUT when no login is awaiting a code;
            RATE_LIMITED when throttled (challenge kept); NETWORK_ERROR when
            Garmin is unreachable; AUTH_FAILED when Garmin rejects the code or
            the session cannot be persisted.
    """
    with _login_lock:
        pending = _take_pending_mfa()
        if pending is None:
            raise GarminCliError(
                error=(
                    "No Garmin login is awaiting an MFA code. Retry the original "
                    "request first; when it reports MFA_REQUIRED, submit the code."
                ),
                error_code="INVALID_INPUT",
            )
        garth_home = _home_key(pending.garth_home or config.garth_home)
        try:
            # Local preconditions (a repairable path problem, a backoff window
            # after a 429) must not burn the still-valid challenge.
            login_backoff.raise_if_backing_off(config)
            _secure_directory(garth_home)
        except GarminCliError:
            _stash_pending_mfa(pending)
            raise
        try:
            client = garth.resume_mfa_login(pending, mfa_code)
        except Exception as exc:
            error = login_error(
                exc,
                "MFA verification failed. Retry the original request to "
                "receive a fresh code, then submit it again.",
            )
            if error.error_code in TRANSIENT_ERROR_CODES:
                # Throttled, failing or unreachable, not rejected: the
                # challenge may still be valid.
                _stash_pending_mfa(pending)
            # Back off so the next call does not instantly send another code.
            raise login_backoff.record_if_counted(config, exc, error, mfa=True) from exc
        _persist_session(garth_home, client)
        login_backoff.record_success(garth_home)
        _record_probe_ok(garth_home)


def _persist_session(garth_home: str, client: Any, garth_client: Any | None = None) -> None:
    """Save and publish a freshly authenticated client, reporting persistence failures.

    Callers may pass their patched garth module, as with :func:`_probe_session`.
    """
    try:
        os.makedirs(garth_home, mode=0o700, exist_ok=True)
        (garth_client or garth).save(garth_home, client)
    except Exception as exc:
        raise GarminCliError(
            error=f"Authenticated, but saving the session to {garth_home} failed: {exc}",
            error_code="AUTH_FAILED",
            local_config=True,
        ) from exc


def _secure_directory(path: str) -> None:
    """Validate *path* (symlinks, non-directory) and repair it to owner-only mode."""
    try:
        ensure_secure_directory(path)
    except OSError as exc:
        raise GarminCliError(
            error=f"garmin_home directory has insecure permissions and cannot be repaired: {exc}",
            error_code="AUTH_FAILED",
            local_config=True,
        ) from exc


def _probe_session(garth_client: Any | None = None) -> None:
    """Verify resumed tokens still authorize a request (callers may pass their patched garth).

    Reads through the session even in key-only mode, which does not serve the
    calendar path; a session that passes ends key-only mode.
    """
    if garth_client is None:
        garth_client = garth
    today = date.today()
    garth_client.session_connectapi(
        f"/calendar-service/year/{today.year}/month/{today.month - 1}/day/{today.day}/start/1"
    )
    garth_client.set_key_only(False)


def probe_session_status(config: CliConfig) -> SessionProbeResult:
    """Resume and validate the saved session without ever raising.

    This is a read-only surface (doctor, login_status, resources): it reports
    problems without repairing directory permissions — that side effect
    belongs to :func:`ensure_authenticated`.

    Error details are intentionally generic: callers may print this result and
    must not leak upstream response bodies, account identifiers, or tokens.
    """
    garmin_home = os.path.expanduser(config.garth_home)
    started = time.monotonic()
    authenticated = False
    error_code: str | None = None
    local_config = False
    needs_login = False
    detail = "Saved Garmin session is unavailable."
    unvalidated = "The saved Garmin session could not be validated."
    try:
        garth.resume(garmin_home, read_only=True)  # validates the home first
    except FileNotFoundError:
        error_code = "AUTH_MISSING"
        needs_login = True
        detail = "No saved Garmin session was found."
    except GarminCliError as exc:
        error_code = exc.error_code
        local_config = exc.local_config
        detail = (
            "The Garmin session path is not usable."
            if exc.error_code in ("AUTH_FAILED", "INVALID_INPUT")
            else unvalidated
        )
    except Exception as exc:
        error = resume_error(exc)  # upstream throttle/5xx/network, or filesystem
        error_code = "AUTH_FAILED" if error is None else error.error_code
        local_config = error is not None and error.local_config
        needs_login = error is None
        detail = (
            "The Garmin session directory cannot be accessed."
            if error is not None and error.error_code == "AUTH_FAILED"
            else unvalidated
        )
    else:
        try:
            _probe_session()
        except Exception as exc:
            error = probe_error(exc)
            error_code = "AUTH_FAILED" if error is None else error.error_code
            needs_login = error is None
            detail = "The saved Garmin session was rejected." if error is None else unvalidated
        else:
            authenticated = True
            detail = "Saved Garmin session is valid."
    return SessionProbeResult(
        authenticated=authenticated,
        garmin_home=garmin_home,
        latency_ms=round((time.monotonic() - started) * 1000, 1),
        error_code=error_code,
        detail=detail,
        local_config=local_config,
        needs_login=needs_login,
    )


def ensure_authenticated(config: CliConfig) -> None:
    """Resume the saved session, else log in with credentials and save it.

    With no working session and no credentials but GARMIN_API_KEY set, enter
    key-only mode instead (see ``backend.connectapi``).

    A probe-TTL cache hit returns with no disk or network I/O; the directory
    security check waits for the next miss so hot MCP servers skip stat/chmod.

    Raises:
        GarminCliError: AUTH_MISSING with no session, no credentials and no key;
            RATE_LIMITED / SERVER_ERROR / NETWORK_ERROR when validating the
            saved session is throttled or fails upstream (no re-login);
            AUTH_FAILED / RATE_LIMITED / SERVER_ERROR / NETWORK_ERROR when login
            fails (the cached error with ``retry_after_seconds`` while logins
            are paused).
    """
    garth_home = _home_key(config.garth_home)
    generation = login_backoff.generation(garth_home)

    ttl = _get_probe_ttl()
    if _probe_cache_hit(garth_home, ttl):
        logger.debug("Auth probe cache hit for %s — skipping resume+probe", garth_home)
        return

    _secure_directory(garth_home)

    try:
        garth.resume(garth_home)
    except GarminCliError:
        raise
    except Exception as exc:
        _invalidate_probe_cache(garth_home)
        error = resume_error(exc)
        if error is not None:
            raise error from exc
        # Session expired/missing/corrupt — fall through to login. Broad by
        # design: garth/garminconnect exception shapes vary across versions, so
        # any resume failure should re-auth rather than crash. Logged for triage.
        logger.debug("Garmin session resume failed, falling through to login: %s", exc)
    else:
        try:
            _probe_session()
        except Exception as exc:
            _invalidate_probe_cache(garth_home)
            raise_unless_rejected(exc)
        else:
            # A working session makes any outstanding MFA challenge moot;
            # drop it so the half-authenticated client is released.
            _stash_pending_mfa(None)
            login_backoff.clear()
            _record_probe_ok(garth_home)
            return

    if not config.email or not config.password:
        if personal_api.api_key() is not None:
            # Nothing to log in with: read what the Personal API key covers.
            # Not cached, so the next call notices a session saved meanwhile.
            garth.set_key_only(True)
            return
        message = (
            "No saved Garmin session found. Run `garmin-cli login` to sign in, "
            "or set GARMIN_EMAIL and GARMIN_PASSWORD."
        )
        if garth_home_ignored(config.garth_home):
            message = f"{message} {GARTH_HOME_HINT}"
        raise GarminCliError(error=message, error_code="AUTH_MISSING")

    with _login_lock:
        # A peer logged this home in while we waited. Re-resume from what it
        # persisted rather than trusting the live backend, which a concurrent
        # stale resume may have replaced; log in ourselves if that fails.
        if login_backoff.generation(garth_home) != generation and _resumed_session_works(
            garth_home
        ):
            return
        # A challenge is already outstanding (possibly stashed by a concurrent
        # call while we waited for the lock): re-raise instead of starting
        # another login, which would send the user a fresh code and invalidate
        # the one they are about to submit.
        if _has_pending_mfa():
            raise GarminCliError(error=_MFA_REQUIRED_MESSAGE, error_code="MFA_REQUIRED")
        login_backoff.raise_if_backing_off(config)

        _invalidate_probe_cache()  # login replaces the session entirely
        try:
            result = garth.login(
                config.email,
                config.password,
                garth_home=garth_home,
                return_on_mfa=True,
            )
        except GarminCliError:
            raise
        except Exception as exc:
            raise login_backoff.record_if_counted(config, exc, login_error(exc)) from exc
        if isinstance(result, PendingMFA):
            _stash_pending_mfa(result)
            raise GarminCliError(error=_MFA_REQUIRED_MESSAGE, error_code="MFA_REQUIRED")
        _persist_session(garth_home, result)
        login_backoff.record_success(garth_home)


def resume_and_probe(garth_home: str, garth_client: Any = None, *, read_only: bool = False) -> bool:
    """Resume *garth_home* and probe it: True when valid, False when missing or rejected.

    Raises GarminCliError for throttles, 5xx, network and filesystem failures
    and unusable paths. Side effects (probe cache, MFA state) stay with callers;
    *garth_client* lets callers pass their own (patchable) backend module.
    """
    client = garth if garth_client is None else garth_client
    try:
        if read_only:
            client.resume(garth_home, read_only=True)
        else:
            client.resume(garth_home)
    except GarminCliError:
        raise
    except Exception as exc:
        error = resume_error(exc)
        if error is not None:
            raise error from exc
        return False
    try:
        _probe_session(client)
    except Exception as exc:
        raise_unless_rejected(exc)
        return False
    return True


def _resumed_session_works(garth_home: str) -> bool:
    """Resume *garth_home* from disk and probe it; True (and cached) on success.

    False only when nothing resumes or the saved session is rejected (401/403);
    any other failure is reported like the primary resume path.
    """
    if not resume_and_probe(garth_home):
        return False
    _record_probe_ok(garth_home)
    return True
