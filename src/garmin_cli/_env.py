"""Environment-variable parsing helpers shared across low-level modules."""
from __future__ import annotations

import os


def _env_float(name: str, default: float, *, allow_zero: bool = True) -> float:
    """Read *name* from the environment as a float, falling back to *default*.

    A parse error, a negative value, or a zero value when ``allow_zero`` is
    False, is ignored and *default* is returned. This is the shared core of the
    per-knob resolvers (HTTP timeout, auth probe TTL, daily-call delay).
    """
    raw = os.environ.get(name, "")
    if raw:
        try:
            value = float(raw)
            if value > 0 or (allow_zero and value == 0):
                return value
        except ValueError:
            pass
    return default


_DEFAULT_HTTP_TIMEOUT: float = 30.0


def _resolve_http_timeout() -> float:
    """Return the configured HTTP timeout in seconds (both Garmin transports).

    Reads ``GARMIN_CLI_HTTP_TIMEOUT`` from the environment.  Invalid or
    non-positive values are silently ignored and the default (30 s) is used.
    """
    return _env_float("GARMIN_CLI_HTTP_TIMEOUT", _DEFAULT_HTTP_TIMEOUT, allow_zero=False)
