"""Ground truth for the eval cases, looked up in OpenF1 when the eval starts.

The lookups use the same OpenF1Client as the server but none of the MCP tools, so a bug in a
tool can't make its own answers look right.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from checks import fold
from openf1_mcp.http_client import OpenF1Client, championship_standings
from questions import (
    Case, FastestStop, FastestStopTime, Finisher, LatestRace, Leader, Points, Session, StopTime,
)


@dataclass
class Expected:
    """A case with its facts resolved to values; stored with every run record."""
    session_key: int | None = None
    driver_numbers: list[int] = field(default_factory=list)
    # One entry per fact: the values that count as mentioning it (several on a tie).
    answer_has: list[list[str | float]] = field(default_factory=list)


class Truth:
    def __init__(self, client: OpenF1Client) -> None:
        self.client = client

    async def expect(self, case: Case) -> Expected:
        expected = Expected()
        if case.session is not None:
            expected.session_key = await self.session_key(case.session)
        if case.drivers:
            numbers = {fold(surname): number for number, surname in (await self.surnames(expected.session_key)).items()}
            expected.driver_numbers = [numbers[fold(driver)] for driver in case.drivers]
        for fact in case.answer_has:
            values = await self.resolve(fact, expected.session_key)
            if not values:
                raise LookupError(f"{case.id}: OpenF1 has no value for {fact!r}")
            expected.answer_has.append(values)
        return expected

    async def session_key(self, ref: Session | LatestRace) -> int:
        now = dt.datetime.now(dt.UTC)
        if isinstance(ref, LatestRace):
            for year in (now.year, now.year - 1):
                races = [
                    s for s in await self.client.get("sessions", year=year, session_name="Race")
                    if not s.get("is_cancelled") and _end(s) <= now
                ]
                if races:
                    return max(races, key=lambda s: s["date_start"])["session_key"]
            raise LookupError("No Grand Prix has finished in the last two seasons")

        meetings = {m["meeting_key"]: m["meeting_name"] for m in await self.client.get("meetings", year=ref.year)}
        matches = [
            s for s in await self.client.get("sessions", year=ref.year, session_name=ref.name)
            if meetings.get(s["meeting_key"]) == ref.meeting
        ]
        if len(matches) != 1:
            raise LookupError(f"{ref} matches {len(matches)} OpenF1 sessions, expected exactly 1")
        if _end(matches[0]) > now:
            raise LookupError(f"{ref} hasn't finished yet, so it has no ground truth")
        return matches[0]["session_key"]

    async def surnames(self, session_key: int | None) -> dict[int, str]:
        if session_key is None:
            raise LookupError("A case with drivers or session facts needs a session")
        return {d["driver_number"]: d["last_name"] for d in await self.client.get("drivers", session_key=session_key)}

    async def resolve(self, fact: Any, session_key: int | None) -> list[str | float]:
        match fact:
            case str():
                return [fact]
            case Finisher(position):
                rows = await self.client.get("session_result", session_key=session_key)
                surnames = await self.surnames(session_key)
                return [surnames[r["driver_number"]] for r in rows if r.get("position") == position]
            case Points(driver):
                return [r["points"] for r in await self._rows_of("session_result", session_key, driver)]
            case StopTime(driver):
                rows = await self._rows_of("pit", session_key, driver)
                return [r["stop_duration"] for r in rows if r.get("stop_duration") is not None]
            case FastestStop() | FastestStopTime():
                stops = [r for r in await self.client.get("pit", session_key=session_key) if r.get("stop_duration")]
                fastest = min(r["stop_duration"] for r in stops)
                if isinstance(fact, FastestStopTime):
                    return [fastest]
                surnames = await self.surnames(session_key)
                return sorted({surnames[r["driver_number"]] for r in stops if r["stop_duration"] == fastest})
            case Leader(year, date):
                standings = await championship_standings(
                    self.client,
                    year or dt.date.today().year,
                    dt.date.fromisoformat(date) if date else None,
                )
                surnames = await self.surnames(standings.after_session_key)
                return [surnames[d.driver_number] for d in standings.drivers if d.position == 1]
        raise TypeError(f"Unknown fact {fact!r}")

    async def _rows_of(self, endpoint: str, session_key: int | None, driver: str) -> list[dict[str, Any]]:
        number = next(n for n, surname in (await self.surnames(session_key)).items() if fold(surname) == fold(driver))
        return [r for r in await self.client.get(endpoint, session_key=session_key) if r["driver_number"] == number]


def _end(session: dict[str, Any]) -> dt.datetime:
    return dt.datetime.fromisoformat(session.get("date_end") or session["date_start"])
