"""Tests for garmin_cli.endpoints.activities."""
from __future__ import annotations

import threading
from copy import deepcopy
from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest
from garminconnect import Garmin

from garmin_cli.endpoints.activities import (
    delete_activity,
    download_activity,
    extension_for_format,
    get_activity,
    get_activity_details,
    get_activity_hr_in_timezones,
    get_activity_splits,
    get_activity_typed_splits,
    get_activity_weather,
    get_activity_types,
    get_multisport_children,
    is_multisport_parent,
    list_activities,
    set_activity_name,
    set_activity_type,
    upload_activity,
)
from garmin_cli.exceptions import GarminCliError
from tests.helpers import make_http_error as _http_error


@pytest.mark.parametrize(
    ("fetch", "kwargs"),
    [
        (list_activities, {"limit": 10, "start": 0, "activity_type": None, "search": None}),
        (get_activity, {"activity_id": 99999999}),
        (get_activity_weather, {"activity_id": 99999999}),
    ],
    ids=["list_activities", "get_activity", "get_activity_weather"],
)
def test_http_404_raises_not_found_error_code(mocker: Any, fetch: Any, kwargs: dict[str, Any]) -> None:
    mock_garth = MagicMock()
    mock_garth.connectapi.side_effect = _http_error(404)
    mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

    with pytest.raises(GarminCliError) as exc_info:
        fetch(**kwargs)
    assert exc_info.value.error_code == "NOT_FOUND"


@pytest.mark.parametrize("invalid", [-1, "abc", "12.5", "not_a_number"])
@pytest.mark.parametrize(
    ("fetch", "backend_method"),
    [
        (get_activity_typed_splits, "get_activity_typed_splits"),
        (get_activity_hr_in_timezones, "get_activity_hr_in_timezones"),
        (get_activity_details, "get_activity_details"),
    ],
    ids=["typed_splits", "hr_in_timezones", "details"],
)
def test_invalid_id_raises_invalid_input_without_api_call(
    mocker: Any, fetch: Any, backend_method: str, invalid: Any
) -> None:
    mock_garth = MagicMock()
    mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

    with pytest.raises(GarminCliError) as exc_info:
        fetch(invalid)
    assert exc_info.value.error_code == "INVALID_INPUT"
    getattr(mock_garth, backend_method).assert_not_called()


def _assert_plain_get(mock_garth: MagicMock, path: str) -> None:
    """One request to *path* without query params, whether omitted or passed as None."""
    mock_garth.connectapi.assert_called_once()
    call = mock_garth.connectapi.call_args
    assert call.args[0] == path
    assert call.kwargs.get("params") is None


class TestListActivities:

    def test_returns_list(self, mocker: Any, sample_activities_list_raw: Any) -> None:
        expected = deepcopy(sample_activities_list_raw)
        mock_garth = MagicMock()
        mock_garth.connectapi.return_value = sample_activities_list_raw
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = list_activities(limit=10, start=0, activity_type=None, search=None)
        assert isinstance(result, list)
        assert result == expected
        mock_garth.connectapi.assert_called_once_with(
            "/activitylist-service/activities/search/activities", params={"start": 0, "limit": 10}
        )

    def test_empty_result_returns_empty_list(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.connectapi.return_value = []
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = list_activities(limit=10, start=0, activity_type=None, search=None)
        assert result == []

    @pytest.mark.parametrize(
        ("dates", "expected"),
        [
            ({"start_date": date(2026, 3, 1), "end_date": None}, {"startDate": "2026-03-01"}),
            (
                {"start_date": date(2026, 3, 1), "end_date": date(2026, 3, 10)},
                {"startDate": "2026-03-01", "endDate": "2026-03-10"},
            ),
            ({}, {}),
        ],
        ids=["start_only", "both", "default"],
    )
    def test_date_params(self, mocker: Any, dates: dict[str, Any], expected: dict[str, str]) -> None:
        mock_garth = MagicMock()
        mock_garth.connectapi.return_value = []
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        list_activities(limit=10, start=0, activity_type=None, search=None, **dates)
        call_kwargs = mock_garth.connectapi.call_args
        params = call_kwargs[1]["params"] if "params" in call_kwargs[1] else call_kwargs[0][1]
        assert {key: params[key] for key in ("startDate", "endDate") if key in params} == expected


class TestGetActivity:

    def test_returns_dict(self, mocker: Any, sample_activity_raw: Any) -> None:
        expected = deepcopy(sample_activity_raw)
        mock_garth = MagicMock()
        mock_garth.connectapi.return_value = sample_activity_raw
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = get_activity(12345678)
        assert result == expected
        _assert_plain_get(mock_garth, "/activity-service/activity/12345678")

    def test_string_activity_id_handled(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.connectapi.return_value = {}
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        get_activity("12345678")
        call_str = str(mock_garth.connectapi.call_args)
        assert "12345678" in call_str


class TestGetActivityWeather:

    def test_returns_weather_data(self, mocker: Any, sample_activity_weather_raw: Any) -> None:
        expected = deepcopy(sample_activity_weather_raw)
        mock_garth = MagicMock()
        mock_garth.connectapi.return_value = sample_activity_weather_raw
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = get_activity_weather(12345678)
        assert result == expected
        _assert_plain_get(mock_garth, "/activity-service/activity/12345678/weather")


class TestGetActivitySplits:

    def test_returns_splits_data(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.connectapi.return_value = {"lapDTOs": []}
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = get_activity_splits(12345678)
        assert isinstance(result, dict)
        assert result == {"lapDTOs": []}
        _assert_plain_get(mock_garth, "/activity-service/activity/12345678/splits")

    def test_returns_empty_dict_on_none(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.connectapi.return_value = None
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = get_activity_splits(12345678)
        assert result == {}


class TestGetActivityTypedSplits:

    def test_invokes_typed_method_not_raw_url(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_typed_splits.return_value = {"lengthDTOs": []}
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = get_activity_typed_splits("12345")

        mock_garth.get_activity_typed_splits.assert_called_once_with(12345)
        mock_garth.connectapi.assert_not_called()
        assert result == {"lengthDTOs": []}

    def test_returns_response_dict_with_length_dtos(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_typed_splits.return_value = {
            "lengthDTOs": [{"swolf": 38, "strokes": 12}],
            "lapDTOs": [],
        }
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = get_activity_typed_splits(123)
        assert "lengthDTOs" in result
        assert result["lengthDTOs"][0]["swolf"] == 38

    @pytest.mark.parametrize("response", [None, {}])
    def test_returns_empty_dict_for_empty_response(self, mocker: Any, response: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_typed_splits.return_value = response
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        assert get_activity_typed_splits(1) == {}

    def test_http_404_raises_not_found(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_typed_splits.side_effect = _http_error(404)
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            get_activity_typed_splits(99999999)
        assert exc_info.value.error_code == "NOT_FOUND"


class TestGetActivityHrInTimezones:

    def test_invokes_typed_method(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_hr_in_timezones.return_value = [
            {"zoneNumber": 1, "secsInZone": 600, "zoneLowBoundary": 100, "zoneHighBoundary": 120},
        ]
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = get_activity_hr_in_timezones(123)
        mock_garth.get_activity_hr_in_timezones.assert_called_once_with(123)
        mock_garth.connectapi.assert_not_called()
        assert isinstance(result, list)
        assert result[0]["zoneNumber"] == 1

    @pytest.mark.parametrize("response", [None, {}])
    def test_returns_empty_list_when_no_zones(self, mocker: Any, response: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_hr_in_timezones.return_value = response
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        assert get_activity_hr_in_timezones(1) == []

    @pytest.mark.parametrize(("wrapper_key", "seconds"), [("timeInZones", 120), ("zones", 60)])
    def test_unwraps_dict_with_wrapper_key(self, mocker: Any, wrapper_key: str, seconds: int) -> None:
        """Some upstream releases wrap zones under a key such as ``timeInZones``."""
        mock_garth = MagicMock()
        mock_garth.get_activity_hr_in_timezones.return_value = {
            wrapper_key: [{"zoneNumber": 1, "secsInZone": seconds}]
        }
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = get_activity_hr_in_timezones(1)
        assert result == [{"zoneNumber": 1, "secsInZone": seconds}]


class TestGetActivityDetails:

    def test_invokes_typed_method(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_details.return_value = {
            "metricDescriptors": [{"key": "directHeartRate", "unit": {"key": "bpm"}}],
        }
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = get_activity_details("123")
        mock_garth.get_activity_details.assert_called_once_with(123)
        mock_garth.connectapi.assert_not_called()
        assert "metricDescriptors" in result

    def test_returns_empty_dict_when_none(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_details.return_value = None
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        assert get_activity_details(1) == {}


@pytest.mark.parametrize(
    ("activity", "expected"),
    [
        ({"isMultiSportParent": True, "activityType": {"typeKey": "running"}}, True),
        ({"metadataDTO": {"isMultiSportParent": True}, "activityType": {"typeKey": "running"}}, True),
        ({"activityType": {"typeKey": "multi_sport"}}, True),
        ({"activityType": {"typeKey": "multisport"}}, True),
        ({"childIds": [111, 222], "activityType": {"typeKey": "running"}}, True),
        ({"metadataDTO": {"childIds": [111, 222]}}, True),
        ({"activityType": {"typeKey": "running"}, "isMultiSportParent": False}, False),
        ({}, False),
    ],
    ids=[
        "top_level_flag", "metadata_flag", "multi_sport_type_key", "multisport_type_key",
        "child_ids_only", "metadata_child_ids_only", "regular_activity", "empty",
    ],
)
def test_is_multisport_parent(activity: dict[str, Any], expected: bool) -> None:
    assert is_multisport_parent(activity) is expected


class TestGetMultisportChildren:

    def test_fetches_children_from_child_ids(
        self, mocker: Any, sample_multisport_parent_raw: Any, sample_multisport_children_raw: Any,
    ) -> None:
        # Keyed by the requested URL (not an ordered side_effect list): children
        # are fetched concurrently, only the result order is guaranteed.
        by_id = {child["activityId"]: child for child in sample_multisport_children_raw}
        mock_garth = MagicMock()
        mock_garth.connectapi.side_effect = lambda url, **kwargs: by_id[int(url.rsplit("/", 1)[-1])]
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        children = get_multisport_children(sample_multisport_parent_raw)
        assert len(children) == 3
        assert children[0]["activityName"] == "Swim"
        assert children[2]["activityName"] == "Run"

    def test_fetches_children_from_metadata_child_ids(self, mocker: Any) -> None:
        parent = {
            "metadataDTO": {"childIds": [111, 222]},
        }
        by_id = {
            111: {"activityId": 111, "activityName": "Swim"},
            222: {"activityId": 222, "activityName": "Bike"},
        }
        mock_garth = MagicMock()
        mock_garth.connectapi.side_effect = lambda url, **kwargs: by_id[int(url.rsplit("/", 1)[-1])]
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        children = get_multisport_children(parent)
        assert len(children) == 2
        assert [child["activityName"] for child in children] == ["Swim", "Bike"]

    def test_children_keep_id_order_despite_completion_order(
        self, mocker: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Child fetches run concurrently; the first child is forced to finish
        last and must still be returned first."""
        monkeypatch.setenv("GARMIN_CLI_FETCH_CONCURRENCY", "4")
        gate = threading.Event()

        def _child(url: str, **kwargs: Any) -> dict:
            child_id = int(url.rsplit("/", 1)[-1])
            if child_id == 333:
                gate.set()
            elif child_id == 111:
                assert gate.wait(timeout=10), "last child never started"
            return {"activityId": child_id}

        mock_garth = MagicMock()
        mock_garth.connectapi.side_effect = _child
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        children = get_multisport_children({"childIds": [111, 222, 333]})
        assert [child["activityId"] for child in children] == [111, 222, 333]

    def test_returns_empty_for_no_children(self) -> None:
        parent = {"activityType": {"typeKey": "running"}}
        assert get_multisport_children(parent) == []

    def test_skips_failed_child_fetch(self, mocker: Any) -> None:
        parent = {"childIds": [111, 222]}

        def _child_or_404(url: str, **kwargs: Any) -> dict:
            if url.endswith("/111"):
                return {"activityId": 111, "activityName": "Swim"}
            raise _http_error(404)

        mock_garth = MagicMock()
        mock_garth.connectapi.side_effect = _child_or_404
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        children = get_multisport_children(parent)
        assert len(children) == 1

    def test_reraises_auth_error(self, mocker: Any) -> None:
        parent = {"childIds": [111]}
        mock_garth = MagicMock()
        # 401 is mapped to GarminCliError(AUTH_FAILED) by _make_request and
        # propagates through get_multisport_children with that code.
        mock_garth.connectapi.side_effect = _http_error(401)
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            get_multisport_children(parent)
        assert exc_info.value.error_code == "AUTH_FAILED"

    def test_reraises_garmin_auth_error(self, mocker: Any) -> None:
        parent = {"childIds": [111]}
        mocker.patch(
            "garmin_cli.endpoints.activities.get_activity",
            side_effect=GarminCliError(error="Auth failed", error_code="AUTH_FAILED"),
        )

        with pytest.raises(GarminCliError) as exc_info:
            get_multisport_children(parent)
        assert exc_info.value.error_code == "AUTH_FAILED"

    def test_reraises_rate_limited_error(self, mocker: Any) -> None:
        parent = {"childIds": [111]}
        mocker.patch(
            "garmin_cli.endpoints.activities.get_activity",
            side_effect=GarminCliError(error="Rate limited", error_code="RATE_LIMITED"),
        )

        with pytest.raises(GarminCliError) as exc_info:
            get_multisport_children(parent)
        assert exc_info.value.error_code == "RATE_LIMITED"


class TestDownloadActivity:

    @pytest.mark.parametrize(
        ("fmt", "dl_fmt"),
        [
            ("original", Garmin.ActivityDownloadFormat.ORIGINAL),
            ("tcx", Garmin.ActivityDownloadFormat.TCX),
            ("gpx", Garmin.ActivityDownloadFormat.GPX),
            ("kml", Garmin.ActivityDownloadFormat.KML),
            ("csv", Garmin.ActivityDownloadFormat.CSV),
        ],
    )
    def test_returns_bytes_and_invokes_typed_method(self, mocker: Any, fmt: str, dl_fmt: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.download_activity.return_value = b"FITDATA"
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = download_activity("12345", fmt)

        assert result == b"FITDATA"
        mock_garth.download_activity.assert_called_once_with(12345, dl_fmt)

    def test_invalid_format_raises_invalid_input_without_api_call(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc:
            download_activity("12345", "pdf")

        assert exc.value.error_code == "INVALID_INPUT"
        mock_garth.download_activity.assert_not_called()

    def test_non_bytes_response_raises_server_error(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.download_activity.return_value = {"unexpected": "json"}
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc:
            download_activity(1, "gpx")

        assert exc.value.error_code == "SERVER_ERROR"

    def test_bytearray_is_coerced_to_bytes(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.download_activity.return_value = bytearray(b"abc")
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = download_activity(7, "tcx")
        assert result == b"abc"
        assert isinstance(result, bytes)


class TestExtensionForFormat:

    def test_known_formats(self) -> None:
        assert extension_for_format("original") == ".zip"
        assert extension_for_format("tcx") == ".tcx"
        assert extension_for_format("gpx") == ".gpx"
        assert extension_for_format("kml") == ".kml"
        assert extension_for_format("csv") == ".csv"

    def test_case_insensitive(self) -> None:
        assert extension_for_format("GPX") == ".gpx"

    def test_unknown_format_falls_back_to_dotted_name(self) -> None:
        assert extension_for_format("xyz") == ".xyz"


class TestUploadActivity:

    def test_happy_path_invokes_typed_method(self, mocker: Any, tmp_path: Any) -> None:
        f = tmp_path / "ride.fit"
        f.write_bytes(b"FIT")
        mock_garth = MagicMock()
        mock_garth.upload_activity.return_value = {"detailedImportResult": {"successes": [{"internalId": 99}]}}
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        result = upload_activity(str(f))

        mock_garth.upload_activity.assert_called_once_with(str(f))
        assert result["detailedImportResult"]["successes"][0]["internalId"] == 99

    def test_server_error_is_not_retried(self, mocker: Any, tmp_path: Any) -> None:
        f = tmp_path / "ride.fit"
        f.write_bytes(b"FIT")
        mock_garth = MagicMock()
        mock_garth.upload_activity.side_effect = _http_error(502)
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)
        mocker.patch("time.sleep")

        with pytest.raises(GarminCliError) as exc_info:
            upload_activity(str(f))

        assert exc_info.value.error_code == "SERVER_ERROR"
        assert mock_garth.upload_activity.call_count == 1

    @pytest.mark.parametrize(
        ("name", "message"),
        [("nope.fit", "File not found"), ("", "not a file"), ("data.csv", "Unsupported file extension")],
        ids=["missing_file", "directory", "unsupported_extension"],
    )
    def test_bad_path_raises_invalid_input(self, mocker: Any, tmp_path: Any, name: str, message: str) -> None:
        if name == "data.csv":
            (tmp_path / name).write_text("x")
        mock_garth = MagicMock()
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError, match=message) as exc:
            upload_activity(str(tmp_path / name))

        assert exc.value.error_code == "INVALID_INPUT"
        mock_garth.upload_activity.assert_not_called()


class TestDeleteActivity:

    def test_invokes_typed_method_with_validated_id(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.delete_activity.return_value = None
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        delete_activity("12345")

        mock_garth.delete_activity.assert_called_once_with(12345)

    def test_409_raises_invalid_input(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.delete_activity.side_effect = _http_error(409)
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            delete_activity(12345)
        assert exc_info.value.error_code == "INVALID_INPUT"


_ACTIVITY_TYPES = [
    {"typeId": 1, "typeKey": "running", "parentTypeId": 17},
    {"typeId": 2, "typeKey": "cycling", "parentTypeId": 17},
]


class TestSetActivityName:

    def test_invokes_typed_method_with_validated_id(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.set_activity_name.return_value = None
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        set_activity_name("12345", "Morning Run")

        mock_garth.set_activity_name.assert_called_once_with(12345, "Morning Run")

    def test_invalid_id_raises_invalid_input(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            set_activity_name("not-a-number", "Morning Run")
        assert exc_info.value.error_code == "INVALID_INPUT"
        mock_garth.set_activity_name.assert_not_called()

    @pytest.mark.parametrize("bad_name", ["", "   "])
    def test_empty_name_raises_invalid_input(self, mocker: Any, bad_name: str) -> None:
        mock_garth = MagicMock()
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            set_activity_name("12345", bad_name)
        assert exc_info.value.error_code == "INVALID_INPUT"
        mock_garth.set_activity_name.assert_not_called()

    def test_400_raises_invalid_input(self, mocker: Any) -> None:
        # A Garmin payload rejection must surface as a classified error, not
        # escape the retry loop raw (writes use the 400/409 immediate map).
        mock_garth = MagicMock()
        mock_garth.set_activity_name.side_effect = _http_error(400)
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            set_activity_name("12345", "Morning Run")
        assert exc_info.value.error_code == "INVALID_INPUT"


class TestSetActivityType:

    def test_resolves_key_and_invokes_typed_method(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_types.return_value = _ACTIVITY_TYPES
        mock_garth.set_activity_type.return_value = None
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        set_activity_type("12345", "Cycling")

        mock_garth.set_activity_type.assert_called_once_with(12345, 2, "cycling", 17)

    def test_unknown_key_raises_invalid_input_without_write(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_types.return_value = _ACTIVITY_TYPES
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            set_activity_type("12345", "quidditch")
        assert exc_info.value.error_code == "INVALID_INPUT"
        mock_garth.set_activity_type.assert_not_called()

    def test_blank_key_raises_invalid_input_without_lookup(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            set_activity_type("12345", "   ")
        assert exc_info.value.error_code == "INVALID_INPUT"
        mock_garth.get_activity_types.assert_not_called()

    def test_invalid_id_raises_invalid_input(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            set_activity_type("not-a-number", "running")
        assert exc_info.value.error_code == "INVALID_INPUT"

    @pytest.mark.parametrize(
        "bad_row",
        (
            {"typeId": "2", "typeKey": "cycling", "parentTypeId": 17},
            {"typeId": True, "typeKey": "cycling", "parentTypeId": 17},
            {"typeKey": "cycling", "parentTypeId": 17},
        ),
        ids=("string_type_id", "bool_type_id", "missing_type_id"),
    )
    def test_known_key_with_malformed_ids_raises_server_error(
        self, mocker: Any, bad_row: dict
    ) -> None:
        # A key that exists in the table but carries malformed id fields must
        # not be reported as "unknown key" (misleading) and must not write.
        mock_garth = MagicMock()
        mock_garth.get_activity_types.return_value = [bad_row]
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        with pytest.raises(GarminCliError) as exc_info:
            set_activity_type("12345", "cycling")
        assert exc_info.value.error_code == "SERVER_ERROR"
        assert "malformed" in exc_info.value.error
        mock_garth.set_activity_type.assert_not_called()


class TestGetActivityTypes:

    def test_returns_list(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_types.return_value = _ACTIVITY_TYPES
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        assert get_activity_types() == _ACTIVITY_TYPES

    def test_non_list_response_coerced_to_empty(self, mocker: Any) -> None:
        mock_garth = MagicMock()
        mock_garth.get_activity_types.return_value = None
        mocker.patch("garmin_cli.endpoints.activities.garth", mock_garth)

        assert get_activity_types() == []
