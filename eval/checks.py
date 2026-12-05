"""Scoring one eval run. Each check is a yes/no; a run passes when every applicable check does.

completed    the agent produced an answer (no usage-limit overrun or invalid output)
session      a tool was called successfully with the expected session_key
tools        every required tool was called successfully
drivers      the driver tools were called with the expected (per-season) car numbers
chart        a chart is present, or absent, as the case requires
grounded     every y value in the chart appears in some tool result (catches invented data)
steady       no point of a lap-time series is >10% slower than its median (outlier laps)
answer       the answer mentions every expected fact (names by surname, numbers within rounding)
no_data      the answer says the data doesn't exist instead of making something up
failed_calls at most the allowed number of tool calls failed
"""

from __future__ import annotations

import bisect
import re
import statistics
import unicodedata
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from agent.agent import ToolCall
    from agent.charts import ChartSpec, F1Answer
    from questions import Case
    from truth import Expected

# Phrases that say "there is no such data"; matched on the accent-folded, lower-case answer.
NO_DATA_MARKERS = (
    "not yet", "hasn't", "has not", "hasnt", "no data", "no results", "not available",
    "unavailable", "future", "upcoming", "not been", "doesn't have", "does not have",
    "no information", "yet to", "not happened", "no record", "isn't available", "can't find",
    "cannot find", "could not find", "couldn't find", "not found", "no session", "no such",
)
STEADY_LIMIT = 1.10


def fold(text: str) -> str:
    """Lower case without accents: 'Hülkenberg' -> 'hulkenberg'."""
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def close(value: float, target: float) -> bool:
    """Equal up to rounding: 82.85 and 82.9 count as the same lap time, 2.3 and 2.30 as one stop."""
    return abs(value - target) <= max(0.051, 0.002 * abs(target))


def mentions(answer: str, value: str | float) -> bool:
    if isinstance(value, str):
        return fold(value) in fold(answer)
    return any(close(float(n), value) for n in re.findall(r"\d+(?:\.\d+)?", answer))


def check(case: Case, expected: Expected, answer: F1Answer | None, calls: list[ToolCall]) -> dict[str, bool]:
    if answer is None:
        return {"completed": False}
    ok = [c for c in calls if not c.failed]
    results = {"completed": True}

    if expected.session_key is not None:
        results["session"] = any(_session_of(c) == expected.session_key for c in ok)
    if case.tools:
        results["tools"] = set(case.tools) <= {c.tool for c in ok}
    if expected.driver_numbers:
        results["drivers"] = set(expected.driver_numbers) <= _drivers_used(ok, expected.session_key)
    if case.chart is not None:
        results["chart"] = (answer.chart is not None) == case.chart
    if answer.chart is not None:
        results["grounded"] = grounded(answer.chart, ok)
        if case.steady_chart:
            results["steady"] = steady(answer.chart)
    if expected.answer_has:
        results["answer"] = all(any(mentions(answer.answer, v) for v in values) for values in expected.answer_has)
    if case.no_data:
        results["no_data"] = any(marker in fold(answer.answer) for marker in NO_DATA_MARKERS)
    if case.max_failed_calls is not None:
        results["failed_calls"] = len(calls) - len(ok) <= case.max_failed_calls
    return results


def grounded(chart: ChartSpec, calls: list[ToolCall]) -> bool:
    known = sorted(_numbers([c.result for c in calls]))
    return all(_near(known, y) for series in chart.series for y in series.y)


def steady(chart: ChartSpec) -> bool:
    for series in chart.series:
        if len(series.y) >= 5 and max(series.y) > STEADY_LIMIT * statistics.median(series.y):
            return False
    return True


def _near(known: list[float], value: float) -> bool:
    i = bisect.bisect_left(known, value)
    return any(close(value, known[j]) for j in (i - 1, i) if 0 <= j < len(known))


def _numbers(value: Any) -> Iterator[float]:
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        yield float(value)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _numbers(item)
    elif isinstance(value, list):
        for item in value:
            yield from _numbers(item)


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _session_of(call: ToolCall) -> int | None:
    return _as_int(call.args.get("session_key"))


def _drivers_used(calls: list[ToolCall], session_key: int | None) -> set[int]:
    used: set[int] = set()
    for call in calls:
        if session_key is not None and _session_of(call) != session_key:
            continue
        numbers = call.args.get("driver_numbers") or []
        if not isinstance(numbers, list):
            numbers = [numbers]
        if "driver_number" in call.args:
            numbers = [*numbers, call.args["driver_number"]]
        used.update(n for n in map(_as_int, numbers) if n is not None)
    return used
