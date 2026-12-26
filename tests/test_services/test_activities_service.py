"""Unit tests for the front-end-agnostic activity service layer.

These exercise :mod:`garmin_cli.services.activities` directly, with the
endpoint/serializer names it imports patched to fakes, independent of the CLI
and MCP front-ends. The real :func:`profile_for` / ``LAP_SWIM_TYPE_KEYS``
routing is used, so the swim-vs-raw split is verified end to end.
"""
from __future__ import annotations

from typing import Any

import pytest

from garmin_cli.metrics.sport_profile import SportProfile
from garmin_cli.services.activities import (
    build_capability_manifest,
    fetch_laps_for_activity,
    fetch_one_activity_laps,
)

_SERVICE = "garmin_cli.services.activities"


def _type_key(activity: dict[str, Any]) -> str | None:
    activity_type = activity.get("activityType")
    if isinstance(activity_type, dict):
        return activity_type.get("typeKey")
    return None


class _Recorder:
    """Records which splits endpoint each activity id was routed to."""

    def __init__(self) -> None:
        self.splits_calls: list[Any] = []
        self.typed_calls: list[Any] = []

    def splits(self, activity_id: Any) -> dict[str, Any]:
        self.splits_calls.append(activity_id)
        return {"lapDTOs": [{"id": activity_id, "src": "splits"}]}

    def typed(self, activity_id: Any) -> dict[str, Any]:
        self.typed_calls.append(activity_id)
        return {"lengthDTOs": [{"id": activity_id, "src": "typed"}]}


def _serialize_laps(
    activity: dict[str, Any], payload: Any, profile: SportProfile
) -> list[dict[str, Any]]:
    """Echo the payload rows so tests can assert which endpoint fed them."""
    rows = payload.get("lapDTOs") or payload.get("lengthDTOs") or []
    return [dict(row) for row in rows]


@pytest.fixture
def rec(mocker: Any) -> _Recorder:
    recorder = _Recorder()
    mocker.patch(f"{_SERVICE}.activity_type_key", _type_key)
    mocker.patch(f"{_SERVICE}.get_activity_splits", recorder.splits)
    mocker.patch(f"{_SERVICE}.get_activity_typed_splits", recorder.typed)
    mocker.patch(f"{_SERVICE}.serialize_activity_laps", _serialize_laps)
    return recorder


def _multisport(mocker: Any, parent: bool, children: list[dict[str, Any]]) -> Any:
    mocker.patch(f"{_SERVICE}.is_multisport_parent", return_value=parent)
    return mocker.patch(f"{_SERVICE}.get_multisport_children", return_value=children)


class TestFetchOneActivityLaps:
    @pytest.mark.parametrize(
        ("sport", "activity_id", "src"),
        [
            ("running", 1, "splits"),
            ("cycling", 4, "splits"),
            ("open_water_swimming", 3, "splits"),
            ("lap_swimming", 2, "typed"),
        ],
    )
    def test_sport_routes_to_its_splits_endpoint(
        self, rec: _Recorder, sport: str, activity_id: int, src: str
    ) -> None:
        rows, profile = fetch_one_activity_laps({"activityType": {"typeKey": sport}}, activity_id)
        assert rec.splits_calls == ([activity_id] if src == "splits" else [])
        assert rec.typed_calls == ([activity_id] if src == "typed" else [])
        assert rows == [{"id": activity_id, "src": src}]
        assert isinstance(profile, SportProfile)
        assert sport in profile.type_keys


class TestFetchLapsForActivity:
    def test_non_multisport_delegates_to_single(self, mocker: Any, rec: _Recorder) -> None:
        _multisport(mocker, False, [])
        activity = {"activityType": {"typeKey": "running"}}
        rows, _profile = fetch_laps_for_activity(activity, 10)
        assert rec.splits_calls == [10]
        assert all("leg_index" not in row for row in rows)

    @pytest.mark.parametrize(
        ("parent_id", "children", "splits_calls", "typed_calls", "leg_indexes"),
        [
            pytest.param(
                100,
                [
                    {"activityId": 101, "activityType": {"typeKey": "open_water_swimming"}},
                    {"activityId": 102, "activityType": {"typeKey": "cycling"}},
                    {"activityId": 103, "activityType": {"typeKey": "running"}},
                ],
                [101, 102, 103], [], {0, 1, 2},
                id="raw-splits-legs",
            ),
            pytest.param(
                200,
                [
                    {"activityId": 201, "activityType": {"typeKey": "lap_swimming"}},
                    {"activityId": 202, "activityType": {"typeKey": "cycling"}},
                ],
                [202], [201], {0, 1},
                id="lap-swim-leg-uses-typed-splits",
            ),
            pytest.param(
                300,
                [
                    {"activityId": 301, "activityType": {"typeKey": "running"}},
                    {"activityType": {"typeKey": "cycling"}},  # no activityId -> skipped
                    {"activityId": 303, "activityType": {"typeKey": "running"}},
                ],
                [301, 303], [], {0, 2},
                id="leg-without-id-skipped",
            ),
        ],
    )
    def test_multisport_fans_out_and_stamps_leg_index(
        self,
        mocker: Any,
        rec: _Recorder,
        parent_id: int,
        children: list[dict[str, Any]],
        splits_calls: list[int],
        typed_calls: list[int],
        leg_indexes: set[int],
    ) -> None:
        parent = {"activityType": {"typeKey": "multi_sport"}}
        _multisport(mocker, True, children)
        rows, _profile = fetch_laps_for_activity(parent, parent_id)
        assert {row["leg_index"] for row in rows} == leg_indexes
        # parent id never fetched; each child fetched once
        assert rec.splits_calls == splits_calls
        assert rec.typed_calls == typed_calls

    def test_multisport_parent_without_children_falls_back_to_single(self, mocker: Any, rec: _Recorder) -> None:
        _multisport(mocker, True, [])
        parent = {"activityType": {"typeKey": "multi_sport"}}
        rows, _profile = fetch_laps_for_activity(parent, 400)
        assert rec.splits_calls == [400]
        assert all("leg_index" not in row for row in rows)

    def test_preresolved_children_skip_get_multisport_children_call(self, mocker: Any, rec: _Recorder) -> None:
        parent = {"activityType": {"typeKey": "multi_sport"}}
        children = [
            {"activityId": 501, "activityType": {"typeKey": "cycling"}},
            {"activityId": 502, "activityType": {"typeKey": "running"}},
        ]
        get_children = _multisport(mocker, True, children)
        rows, _profile = fetch_laps_for_activity(parent, 500, children=children)
        get_children.assert_not_called()
        assert rec.splits_calls == [501, 502]
        assert {row["leg_index"] for row in rows} == {0, 1}


def _serialize_detail(activity: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"id": activity.get("activityId")}]


def _serialize_manifest(
    activity: dict[str, Any],
    projected: dict[str, Any] | None = None,
    *,
    leg_index: int | None = None,
) -> list[dict[str, Any]]:
    return [{
        "field": "x",
        "activity_id": activity.get("activityId"),
        "projected": projected,
        "leg_index": leg_index,
    }]


class TestBuildCapabilityManifest:
    @pytest.fixture(autouse=True)
    def _fake_serializers(self, mocker: Any) -> None:
        mocker.patch(f"{_SERVICE}.serialize_activity_detail", _serialize_detail)
        mocker.patch(f"{_SERVICE}.serialize_capability_manifest", _serialize_manifest)

    def test_single_activity_uses_parent_projection(self) -> None:
        activity = {"activityId": 1}
        rows = [{"id": 1, "value": 7}]
        manifest = build_capability_manifest(activity, rows, [])
        assert manifest == [
            {"field": "x", "activity_id": 1, "projected": {"id": 1, "value": 7}, "leg_index": None}
        ]

    def test_single_activity_with_empty_rows_projects_none(self) -> None:
        manifest = build_capability_manifest({"activityId": 5}, [], [])
        assert manifest[0]["projected"] is None

    def test_multisport_unions_children_with_leg_index(self) -> None:
        children = [
            {"activityId": 101},
            {"activityId": 102},
            {"activityId": 103},
        ]
        manifest = build_capability_manifest({"activityId": 100}, [{"id": 100}], children)
        # one entry per child, leg_index 0..2, parent projection not used
        assert [e["leg_index"] for e in manifest] == [0, 1, 2]
        assert [e["activity_id"] for e in manifest] == [101, 102, 103]
        assert manifest[1]["projected"] == {"id": 102}
