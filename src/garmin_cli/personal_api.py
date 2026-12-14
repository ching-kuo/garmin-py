"""Garmin Connect Personal API: a read-only transport keyed by GARMIN_API_KEY.

Used only when there is no working login session and no credentials to log in
with (see ``auth.ensure_authenticated`` and ``backend.connectapi``). The key is
exchanged for a 24-hour bearer token that lives in process memory only.
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from typing import Any

import requests

from garmin_cli._env import _resolve_http_timeout
from garmin_cli.exceptions import TRANSIENT_KINDS, GarminCliError, failure_kind

API_KEY_ENV = "GARMIN_API_KEY"
KEY_SETTINGS_URL = "https://connect.garmin.com/app/settings/personalApiToken"
# What _SERVED covers, for status text and docs; keep the two in step.
COVERED_READS = (
    "sleep, HRV, stress, resting heart rate, SpO2, weight, steps, body battery, "
    "daily summaries, the activity list and single activities (not laps), VO2 max, and heart-rate zones"
)
KEY_ONLY_NOTE = (
    f"{API_KEY_ENV} is set, so reads it covers ({COVERED_READS}) work without a login; "
    "everything else needs one."
)
KEY_REJECTED_HINT = (
    f"Create a new Garmin Personal API key at {KEY_SETTINGS_URL} and set it as {API_KEY_ENV}, "
    "or sign in instead (Garmin email and password, or garmin-cli login)."
)
_BASE_URL = "https://personal.connectapi.garmin.com"
_TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"

# Paths the key serves, matched in full (verified live 2026-12-13). Everything
# else, including activity sub-paths such as /splits, needs a login session.
_SERVED = re.compile(
    r"/hrv-service/hrv/[^/]+"
    r"|/hrv-service/hrv/daily/[^/]+/[^/]+"
    r"|/usersummary-service/v2/dailysummaries"
    r"|/usersummary-service/stats/steps/daily/[^/]+/[^/]+"
    r"|/wellness-service/wellness/bodyBattery/reports/daily"
    r"|/wellness-service/wellness/dailyHeartRate"
    r"|/wellness-service/wellness/daily/spo2acclimation/[^/]+"
    r"|/weight-service/weight/range/[^/]+/[^/]+"
    r"|/sleep-service/sleep/dailySleepSummariesByDate"
    r"|/activitylist-service/activities/search/activities"
    r"|/activity-service/activity/\d+"
    r"|/metrics-service/metrics/maxmet/daily/[^/]+/[^/]+"
    r"|/biometric-service/heartRateZones/v2"
)
# Visible ASCII only: requests echoes a header value it rejects in its error.
_HEADER_SAFE = re.compile(r"[\x21-\x7e]+")


@dataclass(frozen=True, repr=False)
class _Token:
    """A bearer token and the key it came from; repr hides both."""

    key: str
    bearer: str


_lock = threading.Lock()
_cached: _Token | None = None


def api_key() -> str | None:
    """The configured key, stripped; None when unset or blank."""
    return os.environ.get(API_KEY_ENV, "").strip() or None


def serves(path: str) -> bool:
    return _SERVED.fullmatch(path) is not None


def _keep_authorization(request: requests.PreparedRequest) -> requests.PreparedRequest:
    # An explicit auth handler stops requests from swapping in ~/.netrc credentials.
    return request


def _status_error(status: int, what: str) -> requests.HTTPError:
    """An HTTPError carrying only *status*: the real response's request holds the secret header."""
    bare = requests.Response()
    bare.status_code = status
    return requests.HTTPError(f"{what}: HTTP {status}", response=bare)


def _http(method: str, path: str, authorization: str, **kwargs: Any) -> requests.Response:
    try:
        return requests.request(
            method,
            _BASE_URL + path,
            headers={"Accept": "*/*" if method == "POST" else "application/json", "Authorization": authorization},
            auth=_keep_authorization,
            timeout=_resolve_http_timeout(),
            allow_redirects=False,
            **kwargs,
        )
    except requests.RequestException as exc:
        exc.request = exc.response = None  # both hold the Authorization header
        raise


def _exchange(key: str) -> str:
    response = _http("POST", _TOKEN_PATH, f"ApiKey {key}")
    status = response.status_code
    if status in (401, 403):
        raise GarminCliError(
            error=(
                f"Garmin rejected {API_KEY_ENV} (HTTP {status}): the key is invalid, expired "
                f"or deleted. Create a new one at {KEY_SETTINGS_URL}."
            ),
            error_code="AUTH_FAILED",
            api_key_rejected=True,
        )
    if status != 200:
        error = _status_error(status, "Personal API token exchange failed")
        if failure_kind(error) in TRANSIENT_KINDS:
            raise error  # _retry_loop retries it
    token = response.text.strip().strip('"') if status == 200 else ""
    if _HEADER_SAFE.fullmatch(token) is None:
        raise GarminCliError(
            error=f"Garmin's Personal API token exchange returned an unusable response (HTTP {status}).",
            error_code="SERVER_ERROR",
        )
    return token


def _bearer(stale: str | None = None) -> str:
    """The token for the current key; exchanged when missing, for another key, or *stale*."""
    global _cached
    key = api_key()
    if key is None:
        raise GarminCliError(error=f"{API_KEY_ENV} is not set.", error_code="AUTH_MISSING")
    if _HEADER_SAFE.fullmatch(key) is None:
        raise GarminCliError(
            error=f"{API_KEY_ENV} contains spaces or control characters; copy it again from {KEY_SETTINGS_URL}.",
            error_code="AUTH_FAILED",
            api_key_rejected=True,
        )
    # Held across the exchange, so concurrent callers share one exchange.
    with _lock:
        if _cached is None or _cached.key != key or _cached.bearer == stale:
            _cached = None  # a failed exchange must not leave the stale token in use
            _cached = _Token(key, _exchange(key))
        return _cached.bearer


def verify_key() -> None:
    """Exchange the key once, refreshing the cached token (doctor)."""
    with _lock:
        cached = _cached.bearer if _cached else None
    _bearer(stale=cached)


def get(path: str, params: dict[str, Any] | None = None) -> Any:
    """GET *path*; one re-exchange when Garmin rejects the token (it lives 24 hours)."""
    token = _bearer()
    response = _http("GET", path, f"Bearer {token}", params=params)
    if response.status_code == 401:
        response = _http("GET", path, f"Bearer {_bearer(stale=token)}", params=params)
        if response.status_code == 401:
            raise GarminCliError(
                error=f"Garmin rejected a fresh token from {API_KEY_ENV}; create a new key at {KEY_SETTINGS_URL}.",
                error_code="AUTH_FAILED",
                api_key_rejected=True,
            )
    if response.status_code == 403:
        raise GarminCliError(
            error=f"Garmin refused {path} for {API_KEY_ENV} (HTTP 403).", error_code="AUTH_FAILED", api_key_rejected=True
        )
    if 300 <= response.status_code < 400:
        raise GarminCliError(
            error=f"Garmin redirected {path} (HTTP {response.status_code}).", error_code="SERVER_ERROR"
        )
    if response.status_code >= 400:
        raise _status_error(response.status_code, f"Personal API GET {path}")
    if response.status_code == 204 or not response.content:
        return {}  # as the session client returns for an empty body
    try:
        return response.json()
    except ValueError:
        raise GarminCliError(
            error=f"Garmin returned a non-JSON response for {path}.", error_code="SERVER_ERROR"
        ) from None
