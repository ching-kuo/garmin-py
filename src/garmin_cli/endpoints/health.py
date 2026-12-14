"""Health endpoint helpers backed by Garmin Connect APIs."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

from garmin_cli import backend as garth
from garmin_cli.endpoints._base import (
    _collect_daily_range,
    _dates,
    _make_request,
)
from garmin_cli.exceptions import GarminCliError


def _request(url: str, *, params: dict[str, Any] | None = None) -> Any:
    return _make_request(garth.connectapi, url, params=params)


# Sleep summaries and body battery answer 400 above 31 inclusive dates (body
# battery verified live 2026-12-13; 31 is the documented sleep-summary cap).
WELLNESS_RANGE_MAX_DATES = 31


def _windowed(
    fetch: Callable[[date, date], Any], start: date, end: date, max_dates: int
) -> list[Any]:
    """Call *fetch* over date-ordered inclusive windows of at most *max_dates* dates.

    List results are concatenated and other payloads kept as one item; empty
    windows (None, {}) are skipped so they never become all-null rows.
    """
    window = timedelta(days=max_dates - 1)
    rows: list[Any] = []
    chunk_start = start
    while chunk_start <= end:
        # Compare before adding so dates near date.max never overflow.
        chunk_end = chunk_start + window if end - chunk_start > window else end
        result = fetch(chunk_start, chunk_end)
        if isinstance(result, list):
            rows.extend(result)
        elif result:
            rows.append(result)
        if chunk_end == end:
            break
        chunk_start = chunk_end + timedelta(days=1)
    return rows


def _wellness_range(path: str, start: date, end: date) -> list[Any]:
    return _windowed(
        lambda s, e: _request(path, params={"startDate": s.isoformat(), "endDate": e.isoformat()}),
        start,
        end,
        WELLNESS_RANGE_MAX_DATES,
    )


def get_sleep(start: date, end: date) -> list[Any]:
    """Daily sleep summaries for ``[start, end]``, one flat item per night.

    The former ``wellness/dailySleeps`` path ignores the requested range and
    returns about a year of nights (observed live 2026-12-13). A night not yet
    recorded comes back as a placeholder with no ``calendarDate`` and only
    ``sleepNeed`` filled (live 2026-12-14); it is dropped.
    """
    return [
        item
        for item in _wellness_range("/sleep-service/sleep/dailySleepSummariesByDate", start, end)
        if isinstance(item, dict) and item.get("calendarDate")
    ]


def get_hrv(start: date, end: date) -> Any:
    if start == end:
        return _request(f"/hrv-service/hrv/{start.isoformat()}")
    return _request(
        f"/hrv-service/hrv/daily/{start.isoformat()}/{end.isoformat()}"
    )


def get_weight(start: date, end: date) -> dict[str, list[Any]]:
    """Each day's latest weigh-in, newest first, as ``{"dateWeightList": [...]}``.

    ``weight/range`` (which the Personal API key also serves) returned exactly
    the former ``weight/dateRange`` rows live on 2026-12-13.
    """
    result = _request(
        f"/weight-service/weight/range/{start.isoformat()}/{end.isoformat()}",
        params={"includeAll": "true"},
    )
    days = result.get("dailyWeightSummaries") if isinstance(result, dict) else None
    return {
        "dateWeightList": [
            day["latestWeight"]
            for day in (days if isinstance(days, list) else [])
            if isinstance(day, dict) and isinstance(day.get("latestWeight"), dict)
        ]
    }


def get_daily_summary_range(start: date, end: date) -> list[Any]:
    """Fetch daily summaries for a range in one call (v2 ``dailysummaries``).

    Replaces a per-day fan-out over ``usersummary/daily``; verified live on
    2026-11-09 to return all 90 days of a 90-day span in a single response.
    Items use the nested v2 shape (``movement``/``calories``/...).
    """
    if start > end:
        return []
    result = _request(
        "/usersummary-service/v2/dailysummaries",
        params={"startDate": start.isoformat(), "endDate": end.isoformat()},
    )
    data = result.get("data") if isinstance(result, dict) else None
    return data if isinstance(data, list) else []


# Inclusive dates per request (verified live 2026-11): steps, stress and
# heartRate stats 400 above 28 dates; intensity minutes ("im") above 31.
_STATS_MAX_DATES: dict[str, int] = {"im": 31}
_DEFAULT_STATS_MAX_DATES = 28


def _get_stats_range(stat: str, start: date, end: date) -> list[Any]:
    """Fetch a usersummary stats range in date-ordered windows within Garmin's span limit."""
    return _windowed(
        lambda s, e: _request(f"/usersummary-service/stats/{stat}/daily/{s.isoformat()}/{e.isoformat()}"),
        start,
        end,
        _STATS_MAX_DATES.get(stat, _DEFAULT_STATS_MAX_DATES),
    )


def get_steps_range(start: date, end: date) -> list[Any]:
    return _get_stats_range("steps", start, end)


def get_intensity_minutes_range(start: date, end: date) -> list[Any]:
    return _get_stats_range("im", start, end)


def get_body_battery_range(start: date, end: date) -> list[Any]:
    """Fetch body battery for a date range, one item per day, in 31-date windows.

    Garmin removed the per-day ``/wellness/bodyBattery/{date}`` endpoint
    (404 as of 2026-07); ``reports/daily`` is the path garminconnect 0.3.5
    itself uses.
    """
    return _wellness_range("/wellness-service/wellness/bodyBattery/reports/daily", start, end)


def get_stress_range(start: date, end: date) -> list[dict[str, Any]]:
    """Daily average and max stress for ``[start, end]`` from one daily-summaries request.

    Rows keep the keys of the former per-day ``dailyStress`` payload, whose
    values they matched live over 30 days on 2026-12-13.
    """
    rows: list[dict[str, Any]] = []
    for item in get_daily_summary_range(start, end):
        stress = item.get("stress") if isinstance(item, dict) else None
        if isinstance(stress, dict):
            rows.append({
                "calendarDate": item.get("calendarDate"),
                "avgStressLevel": stress.get("avgLevel"),
                "maxStressLevel": stress.get("maxLevel"),
            })
    return rows


def get_spo2(day: date) -> Any:
    # The former daily/spo2/{date} path has the same values but no dateTime,
    # so its rows had no date; this one is also served by the Personal API key.
    return _request(f"/wellness-service/wellness/daily/spo2acclimation/{day.isoformat()}")


def get_spo2_range(start: date, end: date) -> list[Any]:
    return _collect_daily_range(get_spo2, start, end)


def get_resting_hr_range(start: date, end: date) -> list[dict[str, Any]]:
    """Resting HR for ``[start, end]``, one row per date ascending.

    One daily-summaries request (``heartRate.restingValue``; it matched the
    former resting-HR series live over 30 days on 2026-12-13), plus one
    dailyHeartRate request when it has no value for ``end``: it was not
    confirmed live that the summary carries today's value during the day.
    Missing days are filled and whole values made ints so rows match the
    former per-day dailyHeartRate rows.
    """
    if start > end:
        return []
    by_date: dict[Any, Any] = {}
    for item in get_daily_summary_range(start, end):
        heart_rate = item.get("heartRate") if isinstance(item, dict) else None
        if isinstance(heart_rate, dict):
            by_date[item.get("calendarDate")] = heart_rate.get("restingValue")
    if by_date.get(end.isoformat()) is None:
        try:
            # The ?date= form answers on both transports; /dailyHeartRate/{date} 403s.
            day_row = _request("/wellness-service/wellness/dailyHeartRate", params={"date": end.isoformat()})
        except GarminCliError as exc:
            if exc.error_code != "NOT_FOUND":
                raise
            day_row = None
        if isinstance(day_row, dict):
            by_date[end.isoformat()] = day_row.get("restingHeartRate")
    result: list[dict[str, Any]] = []
    for day in _dates(start, end):
        value = by_date.get(day.isoformat())
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        result.append({"calendarDate": day.isoformat(), "restingHeartRate": value})
    return result


def get_training_readiness_range(start: date, end: date) -> list[dict[str, Any]]:
    """One training-readiness entry per day in one request, date ascending.

    The range takes 366 dates live and returns every recalculation of a day
    (newest first, tagged by ``inputContext``). The day's row is its latest
    morning ``AFTER_WAKEUP_RESET`` entry, Garmin's daily score, or without one
    its latest entry; ``latest_score`` / ``latest_level`` carry the day's
    latest entry. "Latest" is by UTC ``timestamp`` when every entry of the day
    has one (local time repeats an hour at DST fall-back), else Garmin's order.
    """
    if start > end:
        return []
    result = _request(
        f"/metrics-service/metrics/trainingreadiness/{start.isoformat()}/{end.isoformat()}"
    )
    entries = [result] if isinstance(result, dict) else result if isinstance(result, list) else []
    by_day: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        calendar_date, local = entry.get("calendarDate"), entry.get("timestampLocal")
        if not isinstance(calendar_date, str | None) or not isinstance(local, str | None):
            continue
        day = calendar_date or (local[:10] if local else None)
        if day and start.isoformat() <= day <= end.isoformat():
            by_day.setdefault(day, []).append(entry)
    rows: list[dict[str, Any]] = []
    for day in sorted(by_day):
        oldest_first = by_day[day][::-1]
        if all(isinstance(entry.get("timestamp"), str) for entry in oldest_first):
            oldest_first.sort(key=lambda entry: entry["timestamp"])  # stable: Garmin's order breaks ties
        latest = oldest_first[-1]
        mornings = [entry for entry in oldest_first if entry.get("inputContext") == "AFTER_WAKEUP_RESET"]
        rows.append({
            **(mornings[-1] if mornings else latest),
            "calendarDate": day,
            "latest_score": latest.get("score"),
            "latest_level": latest.get("level"),
        })
    return rows


def get_training_status(day: date) -> Any:
    # The old /training-info-service/.../training-status/{date} path 404s
    # (verified live 2026-07-07); the aggregated metrics-service path is what
    # garminconnect 0.3.5 itself uses and carries status + acute/chronic load
    # + load balance + ACWR in one payload.
    return _request(
        f"/metrics-service/metrics/trainingstatus/aggregated/{day.isoformat()}"
    )
