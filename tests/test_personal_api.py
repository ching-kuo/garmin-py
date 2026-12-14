"""Personal API transport, key-only routing, and the switches into and out of key-only mode."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest
import requests

from garmin_cli import auth, backend, personal_api
from garmin_cli.auth import ensure_authenticated, probe_session_status, resume_and_probe
from garmin_cli.config import CliConfig
from garmin_cli.endpoints._base import _make_request
from garmin_cli.exceptions import GarminCliError, SessionRequiredError
from tests.helpers import make_requests_http_error

KEY = "key-1"
SERVED = "/hrv-service/hrv/2026-07-01"
UNSERVED = "/metrics-service/metrics/trainingstatus/aggregated/2026-07-01"


def _response(status: int, body: bytes | str = b"") -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = body.encode() if isinstance(body, str) else body
    response.url = "https://personal.connectapi.garmin.com/test"
    response.reason = "test"
    return response


class FakeHttp:
    """Answers the token exchange with tok-1, tok-2, ... unless told otherwise."""

    def __init__(self) -> None:
        self.posts: list[dict[str, Any]] = []
        self.gets: list[dict[str, Any]] = []
        self.exchanges: list[requests.Response] = []
        self.data: Callable[[str], requests.Response] = lambda _token: _response(200, b'{"ok": true}')
        self.exchange_delay = 0.0
        self._lock = threading.Lock()

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        auth: Any,
        timeout: float,
        allow_redirects: bool,
        params: Any = None,
    ) -> requests.Response:
        sent = {"url": url, "headers": headers, "auth": auth, "allow_redirects": allow_redirects}
        if method == "POST":
            threading.Event().wait(self.exchange_delay)
            with self._lock:
                self.posts.append(sent)
                return self.exchanges.pop(0) if self.exchanges else _response(200, f"tok-{len(self.posts)}\n")
        token = headers["Authorization"].removeprefix("Bearer ")
        with self._lock:
            self.gets.append({**sent, "params": params, "token": token})
        return self.data(token)


@pytest.fixture()
def http(monkeypatch: pytest.MonkeyPatch) -> FakeHttp:
    fake = FakeHttp()
    monkeypatch.setenv(personal_api.API_KEY_ENV, KEY)
    monkeypatch.setattr(personal_api.requests, "request", fake.request)
    monkeypatch.setattr("garmin_cli.endpoints._base.time.sleep", lambda _seconds: None)
    return fake


def _request(path: str = SERVED) -> Any:
    """A read as the endpoints make it: through _make_request's retry loop."""
    return _make_request(personal_api.get, path)


class TestTransport:
    def test_exchanges_lazily_once_and_reuses_the_token(self, http: FakeHttp) -> None:
        assert http.posts == []

        assert _request() == {"ok": True}
        _make_request(personal_api.get, SERVED, params={"date": "2026-07-01"})

        assert http.posts == [{
            "url": "https://personal.connectapi.garmin.com/personalapitoken-service/personal-api/personal-api-key/token",
            "headers": {"Accept": "*/*", "Authorization": f"ApiKey {KEY}"},
            "auth": personal_api._keep_authorization,
            "allow_redirects": False,
        }]
        assert [(g["url"], g["params"], g["token"]) for g in http.gets] == [
            (f"https://personal.connectapi.garmin.com{SERVED}", None, "tok-1"),
            (f"https://personal.connectapi.garmin.com{SERVED}", {"date": "2026-07-01"}, "tok-1"),
        ]
        assert all(g["allow_redirects"] is False and g["auth"] is personal_api._keep_authorization for g in http.gets)

    def test_netrc_credentials_cannot_replace_the_authorization_header(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # requests applies ~/.netrc only when no auth handler is passed.
        monkeypatch.setattr(requests.sessions, "get_netrc_auth", lambda *_args, **_kwargs: ("user", "netrc-pass"))
        request = requests.Request(
            "GET", "https://personal.connectapi.garmin.com/x",
            headers={"Authorization": "Bearer tok"}, auth=personal_api._keep_authorization,
        )

        prepared = requests.Session().prepare_request(request)

        assert prepared.headers["Authorization"] == "Bearer tok"

    def test_secrets_stay_out_of_cached_state_and_error_objects(self, http: FakeHttp) -> None:
        def refused(_token: str) -> requests.Response:
            raise requests.ConnectionError("refused", request=requests.Request(headers={"Authorization": "x"}))

        _request()
        assert KEY not in repr(personal_api._cached) and "tok-1" not in repr(personal_api._cached)
        for data in (lambda _token: _response(503), refused):
            http.data = data
            with pytest.raises(GarminCliError) as exc_info:
                _request()
            cause = exc_info.value.__cause__
            assert getattr(cause, "request", None) is None
            assert getattr(getattr(cause, "response", None), "request", None) is None

    def test_a_changed_key_forces_a_new_exchange(self, http: FakeHttp, monkeypatch: pytest.MonkeyPatch) -> None:
        _request()
        monkeypatch.setenv(personal_api.API_KEY_ENV, "key-2")
        _request()

        assert [p["headers"]["Authorization"] for p in http.posts] == ["ApiKey key-1", "ApiKey key-2"]
        assert [g["token"] for g in http.gets] == ["tok-1", "tok-2"]

    def test_a_rejected_token_is_exchanged_again_once(self, http: FakeHttp) -> None:
        http.data = lambda token: _response(401) if token == "tok-1" else _response(200, b"[1]")

        assert _request() == [1]
        assert (len(http.posts), [g["token"] for g in http.gets]) == (2, ["tok-1", "tok-2"])

    def test_a_failed_re_exchange_drops_the_expired_token(self, http: FakeHttp) -> None:
        _request()
        http.data = lambda token: _response(401) if token == "tok-1" else _response(200, b"{}")
        http.exchanges = [_response(503)] * 4  # the first attempt and every retry

        with pytest.raises(GarminCliError):
            _request()

        assert personal_api._cached is None
        assert [g["token"] for g in http.gets] == ["tok-1", "tok-1"]  # not resent on each retry

    def test_a_token_rejected_twice_points_at_the_key(self, http: FakeHttp) -> None:
        http.data = lambda _token: _response(401)

        with pytest.raises(GarminCliError) as exc_info:
            _request()

        assert (exc_info.value.error_code, exc_info.value.api_key_rejected) == ("AUTH_FAILED", True)
        assert (len(http.posts), len(http.gets)) == (2, 2)

    def test_a_forbidden_read_points_at_the_key_without_re_exchange(self, http: FakeHttp) -> None:
        http.data = lambda _token: _response(403)

        with pytest.raises(GarminCliError) as exc_info:
            _request()

        assert (exc_info.value.error_code, exc_info.value.api_key_rejected) == ("AUTH_FAILED", True)
        assert (len(http.posts), len(http.gets)) == (1, 1)

    def test_a_non_json_body_is_a_server_error(self, http: FakeHttp) -> None:
        http.data = lambda _token: _response(200, b"<html>maintenance</html>")

        with pytest.raises(GarminCliError) as exc_info:
            _request()

        assert exc_info.value.error_code == "SERVER_ERROR"

    def test_concurrent_cold_callers_share_one_exchange(self, http: FakeHttp) -> None:
        http.exchange_delay = 0.05

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: _request(), range(4)))

        assert len(http.posts) == 1

    def test_an_expired_token_is_exchanged_once_under_fan_out(self, http: FakeHttp) -> None:
        _request()
        barrier = threading.Barrier(4)

        def data(token: str) -> requests.Response:
            if token == "tok-1":
                barrier.wait(timeout=5)  # all four sent the expired token
                return _response(401)
            return _response(200, b"{}")

        http.data = data
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: _request(), range(4)))

        assert len(http.posts) == 2

    @pytest.mark.parametrize(("status", "body"), [(204, b""), (200, b"")])
    def test_an_empty_body_is_an_empty_dict_as_from_the_session(self, http: FakeHttp, status: int, body: bytes) -> None:
        http.data = lambda _token: _response(status, body)
        assert _request() == {}

    @pytest.mark.parametrize(
        ("status", "code"),
        [(404, "NOT_FOUND"), (429, "RATE_LIMITED"), (503, "SERVER_ERROR"), (400, "INVALID_INPUT"), (302, "SERVER_ERROR")],
    )
    def test_data_errors_classify_as_for_the_session(self, http: FakeHttp, status: int, code: str) -> None:
        http.data = lambda _token: _response(status)

        with pytest.raises(GarminCliError) as exc_info:
            _request()

        assert exc_info.value.error_code == code

    @pytest.mark.parametrize(
        "error", [requests.Timeout("read timed out"), requests.exceptions.ContentDecodingError("bad gzip")]
    )
    def test_transport_failures_are_network_errors(self, http: FakeHttp, error: Exception) -> None:
        def data(_token: str) -> requests.Response:
            raise error

        http.data = data
        with pytest.raises(GarminCliError) as exc_info:
            _request()
        assert exc_info.value.error_code == "NETWORK_ERROR"


class TestExchangeFailures:
    def test_a_rejected_key_names_the_fix_and_is_not_retried(self, http: FakeHttp) -> None:
        http.exchanges = [_response(401)]

        with pytest.raises(GarminCliError) as exc_info:
            _request()

        error = exc_info.value
        assert (error.error_code, error.api_key_rejected) == ("AUTH_FAILED", True)
        assert personal_api.KEY_SETTINGS_URL in error.error
        assert len(http.posts) == 1

    @pytest.mark.parametrize("response", [_response(404), _response(302), _response(200), _response(200, "a b")])
    def test_exchange_failures_never_read_as_missing_data(self, http: FakeHttp, response: requests.Response) -> None:
        http.exchanges = [response]

        with pytest.raises(GarminCliError) as exc_info:
            _request()

        assert exc_info.value.error_code == "SERVER_ERROR"
        assert http.gets == []

    def test_a_throttled_exchange_is_retried(self, http: FakeHttp) -> None:
        http.exchanges = [_response(429)]

        assert _request() == {"ok": True}
        assert len(http.posts) == 2

    @pytest.mark.parametrize("key", ["abc def", "ab\x07cd", "ab\ncd"])
    def test_a_malformed_key_is_rejected_without_echo_or_network(
        self, http: FakeHttp, monkeypatch: pytest.MonkeyPatch, key: str
    ) -> None:
        monkeypatch.setenv(personal_api.API_KEY_ENV, key)

        with pytest.raises(GarminCliError) as exc_info:
            _request()

        assert exc_info.value.api_key_rejected is True
        assert key not in str(exc_info.value)
        assert http.posts == []

    def test_a_blank_key_counts_as_unset(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(personal_api.API_KEY_ENV, "  \n")
        assert personal_api.api_key() is None

    def test_key_and_token_stay_out_of_logs_and_errors(
        self, http: FakeHttp, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.DEBUG)
        texts = [str(_request())]
        http.exchanges = [_response(401)]
        with pytest.raises(GarminCliError) as rejected:
            personal_api.verify_key()
        http.data = lambda _token: _response(503)
        with pytest.raises(GarminCliError) as failed:
            _request()
        texts += [f"{error.value!r} {error.value}" for error in (rejected, failed)]

        for secret in (KEY, "tok-1", "tok-2"):
            assert secret not in caplog.text
            assert not any(secret in text for text in texts)


@pytest.mark.parametrize(
    ("path", "served"),
    [
        ("/hrv-service/hrv/2026-07-01", True),
        ("/hrv-service/hrv/daily/2026-07-01/2026-07-07", True),
        ("/usersummary-service/v2/dailysummaries", True),
        ("/usersummary-service/stats/steps/daily/2026-07-01/2026-07-07", True),
        ("/wellness-service/wellness/bodyBattery/reports/daily", True),
        ("/sleep-service/sleep/dailySleepSummariesByDate", True),
        ("/activitylist-service/activities/search/activities", True),
        ("/activity-service/activity/123", True),
        ("/metrics-service/metrics/maxmet/daily/2026-07-01/2026-07-01", True),
        ("/biometric-service/heartRateZones/v2", True),
        ("/wellness-service/wellness/dailyHeartRate", True),
        ("/wellness-service/wellness/daily/spo2acclimation/2026-07-01", True),
        ("/weight-service/weight/range/2026-07-01/2026-07-07", True),
        ("/wellness-service/wellness/daily/spo2/2026-07-01", False),
        ("/wellness-service/wellness/dailyStress/2026-07-01", False),
        ("/weight-service/weight/dateRange", False),
        ("/activity-service/activity/123/splits", False),
        ("/activity-service/activity/123/weather", False),
        ("/usersummary-service/stats/im/daily/2026-07-01/2026-07-07", False),
        ("/wellness-service/wellness/dailySleeps", False),
        ("/hrv-service/hrv/daily/2026-07-01", False),
        (UNSERVED, False),
        ("/calendar-service/year/2026/month/6", False),
    ],
)
def test_served_paths(path: str, served: bool) -> None:
    assert personal_api.serves(path) is served


# --- key-only routing and mode switches -------------------------------------------------


class _FakeGarmin:
    """A login-session client whose session can be made valid or rejected."""

    session_valid = True
    probe_status = 401  # how the session probe fails while session_valid is False

    def __init__(self, **_kwargs: Any) -> None:
        self.client = SimpleNamespace(dump=self._dump, _tokenstore_path=None)

    @staticmethod
    def _dump(directory: str) -> None:
        (Path(directory) / "garmin_tokens.json").write_text("{}")

    def login(self, tokenstore: str | None = None) -> tuple[None, None]:
        return None, None

    def connectapi(self, path: str, **_kwargs: Any) -> Any:
        if "calendar-service" in path and not _FakeGarmin.session_valid:
            raise make_requests_http_error(_FakeGarmin.probe_status)
        return {"via": "session"}

    def get_workouts(self, start: int, limit: int) -> list[Any]:
        return []


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A saved session in a Garmin home, a key set, no credentials."""
    garmin_home = tmp_path / "garmin"
    garmin_home.mkdir(mode=0o700)
    (garmin_home / "garmin_tokens.json").write_text("{}")
    monkeypatch.setattr(backend, "Garmin", _FakeGarmin)
    for name in ("_apply_timeout", "_serialize_refresh", "_surface_refresh_failures"):
        monkeypatch.setattr(backend, name, lambda _client: None)
    monkeypatch.setattr(backend, "_backend", None)
    monkeypatch.setattr(backend, "_garth_home", None)
    monkeypatch.setattr(_FakeGarmin, "session_valid", True)
    monkeypatch.setattr(_FakeGarmin, "probe_status", 401)
    monkeypatch.setattr(auth, "_last_probe_ok", {})
    monkeypatch.setattr(auth, "_cached_garth_home", None)
    monkeypatch.setenv("GARMIN_CLI_AUTH_PROBE_TTL", "0")
    monkeypatch.setenv(personal_api.API_KEY_ENV, KEY)
    monkeypatch.setattr(personal_api, "get", lambda path, params=None: {"via": "key"})
    return garmin_home


def _via(path: str = SERVED) -> str:
    return backend.connectapi(path)["via"]


class TestKeyOnlyRouting:
    @pytest.mark.parametrize(
        ("key_only", "path", "expected"),
        [(False, SERVED, "session"), (False, UNSERVED, "session"), (True, SERVED, "key"), (True, UNSERVED, None)],
    )
    def test_routing_matrix(self, home: Path, key_only: bool, path: str, expected: str | None) -> None:
        backend.resume(str(home))
        backend.set_key_only(key_only)

        if expected is None:
            with pytest.raises(SessionRequiredError):
                _via(path)
        else:
            assert _via(path) == expected

    def test_key_only_blocks_typed_helpers_and_writes_and_profile_today(self, home: Path) -> None:
        backend.resume(str(home))
        backend.set_key_only(True)

        with pytest.raises(SessionRequiredError) as exc_info:
            backend.list_workouts(5)
        assert exc_info.value.error_code == "AUTH_MISSING"
        assert backend.profile_today() is None
        assert backend.session_connectapi(UNSERVED) == {"via": "session"}

    def test_without_a_key_or_session_the_backend_contract_is_unchanged(self) -> None:
        with pytest.raises(RuntimeError):
            backend.connectapi(SERVED)


class TestKeyOnlyMode:
    def test_no_session_and_no_credentials_reads_through_the_key(self, tmp_path: Path, home: Path) -> None:
        ensure_authenticated(CliConfig(garth_home=str(tmp_path / "no-home")))

        assert _via() == "key"
        with pytest.raises(SessionRequiredError):
            _via(UNSERVED)

    def test_a_rejected_session_falls_back_to_the_key_and_status_probes_keep_it(self, home: Path) -> None:
        _FakeGarmin.session_valid = False
        config = CliConfig(garth_home=str(home))
        ensure_authenticated(config)

        # The status probe republishes the rejected session as the backend.
        assert probe_session_status(config).authenticated is False
        assert _via() == "key"
        with pytest.raises(SessionRequiredError):
            _via(UNSERVED)

    @pytest.mark.parametrize("detect", ["ensure_authenticated", "probe_session_status", "resume_and_probe"])
    def test_a_session_that_became_valid_ends_key_only_mode(self, home: Path, detect: str) -> None:
        _FakeGarmin.session_valid = False
        config = CliConfig(garth_home=str(home))
        ensure_authenticated(config)
        _FakeGarmin.session_valid = True

        if detect == "ensure_authenticated":
            ensure_authenticated(config)
        elif detect == "probe_session_status":
            assert probe_session_status(config).authenticated is True
        else:
            assert resume_and_probe(str(home)) is True

        assert _via() == _via(UNSERVED) == "session"

    @pytest.mark.parametrize(("status", "falls_back"), [(401, True), (404, False)])
    def test_the_status_probe_reports_needs_login_exactly_when_auth_falls_back(
        self, home: Path, status: int, falls_back: bool
    ) -> None:
        _FakeGarmin.session_valid = False
        _FakeGarmin.probe_status = status
        config = CliConfig(garth_home=str(home))

        assert probe_session_status(config).needs_login is falls_back
        if falls_back:
            ensure_authenticated(config)
            assert _via() == "key"
        else:
            with pytest.raises(GarminCliError):  # a probe that was not a rejection says nothing about the session
                ensure_authenticated(config)

    @pytest.mark.parametrize("cache_reader", ["ensure_authenticated", "resource_auth_state"])
    def test_a_probe_cache_hit_undoes_a_stale_key_only_fallback(
        self, home: Path, monkeypatch: pytest.MonkeyPatch, cache_reader: str
    ) -> None:
        # A call whose resume failed earlier can enter key-only mode after a
        # concurrent call has validated and cached a working session.
        monkeypatch.setenv("GARMIN_CLI_AUTH_PROBE_TTL", "600")
        config = CliConfig(garth_home=str(home))
        ensure_authenticated(config)
        backend.set_key_only(True)

        if cache_reader == "ensure_authenticated":
            ensure_authenticated(config)
        else:  # MCP resources check the cache directly, without ensure_authenticated
            assert auth._probe_cache_hit(auth._home_key(config.garth_home), 600) is True

        assert _via(UNSERVED) == "session"

    def test_saving_a_login_ends_key_only_mode(self, home: Path) -> None:
        backend.set_key_only(True)

        backend.save(str(home), _FakeGarmin())

        assert _via(UNSERVED) == "session"

    def test_removing_the_key_mid_process_reports_auth_missing(
        self, tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config = CliConfig(garth_home=str(tmp_path / "no-home"))
        ensure_authenticated(config)
        monkeypatch.delenv(personal_api.API_KEY_ENV)

        with pytest.raises(GarminCliError) as exc_info:
            ensure_authenticated(config)

        assert exc_info.value.error_code == "AUTH_MISSING"
        assert not isinstance(exc_info.value, SessionRequiredError)

    def test_credentials_still_take_the_login_path(
        self, tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def rejected_login(*_args: Any, **_kwargs: Any) -> None:
            raise make_requests_http_error(401)

        monkeypatch.setattr(backend, "login", rejected_login)
        config = CliConfig(garth_home=str(tmp_path / "no-home"), email="a@b.c", password="pw")

        with pytest.raises(GarminCliError) as exc_info:
            ensure_authenticated(config)

        assert exc_info.value.error_code == "AUTH_FAILED"
        assert backend._key_only is False
