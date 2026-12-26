"""Tests for garmin_cli.output — envelope creation and echo functions."""
from __future__ import annotations

import csv
import io
import json
from datetime import date
from typing import Any

import pytest

from garmin_cli.output import (
    _format_cell,
    _sanitize_csv_cell,
    echo_csv,
    echo_json,
    echo_table,
    make_envelope,
    make_error_envelope,
    render_capability_footnote,
)


class TestMakeEnvelope:

    @pytest.mark.parametrize(
        ("command", "data", "count"),
        [
            ("sleep", [], 0),
            ("sleep", [{"date": "2026-03-11"}], 1),
            ("sleep", [{"date": "2026-03-11", "score": 82}], 1),
            ("sleep", [{"a": 1}, {"a": 2}, {"a": 3}], 3),
            ("test", [], 0),
            ("test", [{"a": 1}, {"a": 2}, {"a": 3}], 3),
        ],
        ids=["empty", "date-only-row", "one-row", "three-rows", "test-empty", "test-three-rows"],
    )
    def test_envelope_without_date_range(
        self, command: str, data: list[dict[str, Any]], count: int
    ) -> None:
        env = make_envelope(command, data)
        assert env == {
            "ok": True,
            "command": command,
            "count": count,
            "data": data,
            "date_range": None,
        }
        assert env["date_range"] is None

    def test_date_range_included_when_provided(self) -> None:
        dr = (date(2026, 3, 1), date(2026, 3, 11))
        env = make_envelope("sleep", [], date_range=dr)
        assert "date_range" in env
        assert env["date_range"] is not None

    def test_immutability_data_not_mutated(self) -> None:
        original = [{"a": 1}]
        env = make_envelope("test", original)
        env["data"].append({"a": 2})  # type: ignore[union-attr]
        assert len(original) == 1


class TestMakeErrorEnvelope:

    @pytest.mark.parametrize(
        ("message", "code"),
        [
            ("Not found", "NOT_FOUND"),
            ("Something failed", "SOME_ERROR"),
            ("err", "ERR"),
            ("err", "NOT_FOUND"),
            ("error message", "ERR_CODE"),
        ],
    )
    def test_error_envelope(self, message: str, code: str) -> None:
        env = make_error_envelope("sleep", message, code)
        assert env == {
            "ok": False,
            "command": "sleep",
            "error": message,
            "error_code": code,
        }
        assert env["ok"] is False  # 0 == False would pass the comparison above
        assert "data" not in env
        assert "count" not in env


class TestEchoJson:

    @pytest.mark.parametrize(
        ("row", "printed"),
        [
            ({"key": "value"}, {"key": "value"}),
            ({"date": date(2026, 3, 11)}, {"date": "2026-03-11"}),
            ({"field": None}, {"field": None}),
        ],
        ids=["string", "date", "none"],
    )
    def test_success_envelope_output_valid_json(
        self, capsys: Any, row: dict[str, Any], printed: dict[str, Any]
    ) -> None:
        env = make_envelope("test", [row])
        echo_json(env)
        out = capsys.readouterr().out
        parsed = json.loads(out)
        assert parsed["ok"] is True
        assert parsed["data"] == [printed]

    def test_error_envelope_output_valid_json(self, capsys: Any) -> None:
        env = make_error_envelope("test", "failed", "ERR")
        echo_json(env)
        out = capsys.readouterr().out
        parsed = json.loads(out)
        assert parsed["ok"] is False


class TestEchoTable:

    @pytest.mark.parametrize("name", ["Run", "Morning Run"])
    def test_outputs_header_and_data_values(self, capsys: Any, name: str) -> None:
        data = [{"name": name, "distance_km": 10.5}]
        columns = ("name", "distance_km")
        echo_table(data, columns)
        out = capsys.readouterr().out
        assert "name" in out
        assert "distance_km" in out
        assert name in out

    def test_empty_data_outputs_no_data_placeholder(self, capsys: Any) -> None:
        echo_table([], ("name", "distance_km"))
        out = capsys.readouterr().out
        assert out.strip() == "(no data)"

    def test_multiple_rows_all_present(self, capsys: Any) -> None:
        data = [
            {"name": "Run A", "dist": 5.0},
            {"name": "Run B", "dist": 10.0},
        ]
        echo_table(data, ("name", "dist"))
        out = capsys.readouterr().out
        assert "Run A" in out
        assert "Run B" in out


class TestEchoCsv:

    @pytest.mark.parametrize(
        "name",
        ["Run", "Run, Fast", 'Run "Fast"', "Laufen \u00dc"],
        ids=["plain", "comma", "quotes", "unicode"],
    )
    def test_outputs_header_and_data_row(self, capsys: Any, name: str) -> None:
        data = [{"name": name, "distance_km": 10.0}]
        columns = ("name", "distance_km")
        echo_csv(data, columns)
        out = capsys.readouterr().out
        reader = csv.reader(io.StringIO(out))
        header = next(reader)
        assert "name" in header
        assert "distance_km" in header
        row = next(reader)
        assert name in row  # csv.reader handles quoting

    def test_quotes_in_values_are_escaped(self, capsys: Any) -> None:
        data = [{"name": 'Run "Fast"', "distance_km": 5.0}]
        columns = ("name", "distance_km")
        echo_csv(data, columns)
        out = capsys.readouterr().out
        reader = csv.reader(io.StringIO(out))
        next(reader)
        row = next(reader)
        assert 'Run "Fast"' in row

    def test_empty_data_outputs_header_only(self, capsys: Any) -> None:
        echo_csv([], ("name", "distance_km"))
        out = capsys.readouterr().out
        lines = [line for line in out.splitlines() if line.strip()]
        assert len(lines) == 1  # just the header

    def test_multiple_rows(self, capsys: Any) -> None:
        data = [{"a": 1, "b": 2}, {"a": 3, "b": 4}]
        echo_csv(data, ("a", "b"))
        out = capsys.readouterr().out
        reader = csv.reader(io.StringIO(out))
        rows = list(reader)
        # header + 2 data rows
        assert len(rows) == 3

    def test_none_values_output_as_empty(self, capsys: Any) -> None:
        data = [{"name": None, "val": 1}]
        echo_csv(data, ("name", "val"))
        out = capsys.readouterr().out
        assert out  # just shouldn't crash

    def test_unicode_in_values(self, capsys: Any) -> None:
        data = [{"name": "Laufen \u00dc", "val": 1}]
        echo_csv(data, ("name", "val"))
        out = capsys.readouterr().out
        assert "\u00dc" in out


class TestSanitizeCsvCell:
    """Regression tests for CSV formula-injection fix.

    Values starting with =, +, -, @, \\t, or \\r must be prefixed with \\t
    so spreadsheet software does not interpret them as formulas.
    """

    @pytest.mark.parametrize("dangerous_prefix", ["=", "+", "-", "@", "\t", "\r"])
    def test_dangerous_prefix_is_escaped(self, dangerous_prefix: str) -> None:
        value = f"{dangerous_prefix}SUM(A1:A10)"
        result = _sanitize_csv_cell(value)
        assert result.startswith("\t"), (
            f"Expected tab prefix for value starting with {dangerous_prefix!r}, got {result!r}"
        )

    def test_safe_value_not_prefixed(self) -> None:
        assert _sanitize_csv_cell("Morning Run") == "Morning Run"

    def test_none_returns_empty_string(self) -> None:
        assert _sanitize_csv_cell(None) == ""

    def test_numeric_value_not_prefixed(self) -> None:
        assert _sanitize_csv_cell(42) == "42"

    def test_negative_number_string_is_prefixed(self) -> None:
        assert _sanitize_csv_cell("-5") == "\t-5"

    @pytest.mark.parametrize("value", [-5, -1.5])
    def test_negative_numeric_value_not_prefixed(self, value: float) -> None:
        assert _sanitize_csv_cell(value) == str(value)

    def test_csv_output_formula_values_are_tab_prefixed(self, capsys: Any) -> None:
        """Integration: formula-like values survive the full echo_csv path tab-prefixed."""
        data = [{"formula": "=SUM(A1)", "name": "Run"}]
        echo_csv(data, ("formula", "name"))
        out = capsys.readouterr().out
        reader = csv.reader(io.StringIO(out))
        next(reader)  # skip header
        row = next(reader)
        assert row[0].startswith("\t"), f"Expected tab prefix in CSV cell, got {row[0]!r}"


class TestFormatCell:
    """Tests for table-output cell formatting (no CSV injection protection)."""

    def test_none_returns_empty_string(self) -> None:
        assert _format_cell(None) == ""

    def test_string_passthrough(self) -> None:
        assert _format_cell("Morning Run") == "Morning Run"

    def test_negative_number_not_prefixed(self) -> None:
        assert _format_cell("-5") == "-5"

    def test_numeric_value(self) -> None:
        assert _format_cell(42) == "42"

    def test_control_characters_are_escaped(self) -> None:
        # Terminal escapes in Garmin or plan text must not rewrite the screen.
        assert _format_cell("a\x1b[2Kb\rc\x9bd\x7f") == "a\\x1b[2Kb\\x0dc\\x9bd\\x7f"

    def test_tab_and_newline_kept(self) -> None:
        assert _format_cell("a\tb\nc") == "a\tb\nc"


class TestRenderCapabilityFootnote:

    def test_zero_counts_returns_none(self) -> None:
        assert render_capability_footnote(0, 0) is None

    @pytest.mark.parametrize(
        ("not_applicable", "absent", "included", "excluded"),
        [
            (12, 0, ["12 metrics not applicable"], ["unexpectedly absent"]),
            (2, 0, ["2 metrics not applicable"], ["unexpectedly absent"]),
            (1, 0, ["1 metric not applicable"], ["unexpectedly absent"]),
            (0, 3, ["3 metrics unexpectedly absent"], ["not applicable"]),
            (0, 1, ["1 metric unexpectedly absent"], ["not applicable"]),
            (12, 1, ["12 metrics not applicable", "1 metric unexpectedly absent"], []),
        ],
    )
    def test_names_each_non_zero_count(
        self, not_applicable: int, absent: int, included: list[str], excluded: list[str]
    ) -> None:
        text = render_capability_footnote(not_applicable, absent)
        assert text is not None
        assert text.startswith("Note:")
        for phrase in included:
            assert phrase in text
        for phrase in excluded:
            assert phrase not in text
