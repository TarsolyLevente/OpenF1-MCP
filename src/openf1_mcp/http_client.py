from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

import httpx

BASE_URL = "https://api.openf1.org/v1"

KNOWN_ENDPOINTS = frozenset({
    "car_data", "championship_drivers", "championship_teams", "drivers",
    "intervals", "laps", "location", "meetings", "overtakes", "pit",
    "position", "race_control", "sessions", "session_result",
    "starting_grid", "stints", "team_radio", "weather",
})

ParamValue = str | int | float | bool | None

class OpenF1Client:
    """Throttled, retrying, caching async client. Use as an async context manager."""

    def __init__(
        self,
        base_url: str = BASE_URL,
        *,
        min_interval: float = 0.35,
        max_per_minute: int = 30,
        max_retries: int = 3,
        timeout: float = 30.0,
        cache: bool = True,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            headers={"Accept": "application/json"},
        )
        self._min_interval = min_interval
        self._max_per_minute = max_per_minute
        self._max_retries = max_retries
        self._lock = asyncio.Lock()
        self._recent: deque[float] = deque()  # monotonic send times within the last 60 s
        self._cache: dict[tuple, list[dict[str, Any]]] | None = {} if cache else None

    async def __aenter__(self) -> OpenF1Client:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def get(self, endpoint: str, **params: ParamValue) -> list[dict[str, Any]]:
        """GET /{endpoint} with equality/comparison filters. Returns [] when nothing matches."""
        endpoint = endpoint.strip("/")
        if endpoint not in KNOWN_ENDPOINTS:
            raise ValueError(f"Unknown OpenF1 endpoint {endpoint!r}; expected one of {sorted(KNOWN_ENDPOINTS)}")

        filters = {key: value for key, value in params.items() if value is not None}
        cache_key = (endpoint, tuple(sorted(filters.items())))
        cacheable = self._cache is not None and "latest" not in filters.values()

        if cacheable and cache_key in self._cache:
            return self._cache[cache_key]

        data = await self._fetch(endpoint, filters)
        if cacheable:
            self._cache[cache_key] = data
        return data

    async def _fetch(self, endpoint: str, filters: dict[str, ParamValue]) -> list[dict[str, Any]]:
        last_problem = ""
        delay = 0.0
        for attempt in range(self._max_retries + 1):
            if delay:
                await asyncio.sleep(delay)
            await self._wait_for_slot()

            try:
                response = await self._http.get(f"/{endpoint}", params=filters)
            except httpx.TransportError as exc:
                last_problem = f"network error: {exc!r}"
                delay = 2.0 ** attempt  # 1 s, 2 s, 4 s
                continue

            if response.status_code == 404:
                return []
            if response.status_code == 429:
                # Usually the per-minute quota, shared with other processes on this IP.
                last_problem = f"HTTP 429: {response.text[:200]}"
                delay = _retry_after(response) or 5.0 * 2 ** attempt  # 5 s, 10 s, 20 s
                continue
            if response.status_code >= 500:
                last_problem = f"HTTP {response.status_code}: {response.text[:200]}"
                delay = 2.0 ** attempt
                continue
            if response.is_error:
                raise OpenF1Error(f"OpenF1 /{endpoint} returned HTTP {response.status_code}: {response.text[:200]}")

            data = response.json()
            if not isinstance(data, list):
                raise OpenF1Error(f"OpenF1 /{endpoint} returned unexpected payload: {str(data)[:200]}")
            return data

        raise OpenF1Error(f"OpenF1 /{endpoint} failed after {self._max_retries} retries ({last_problem})")

    async def _wait_for_slot(self) -> None:
        """Block until one more request stays within both limits (``min_interval`` and ``max_per_minute``)."""
        async with self._lock:
            now = time.monotonic()
            while self._recent and now - self._recent[0] >= 60:
                self._recent.popleft()

            wait = 0.0
            if self._recent:
                wait = self._recent[-1] + self._min_interval - now
            if len(self._recent) >= self._max_per_minute:
                wait = max(wait, self._recent[0] + 60 - now)
            if wait > 0:
                await asyncio.sleep(wait)
            self._recent.append(time.monotonic())


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds from a numeric ``Retry-After`` header, if the server sent one."""
    try:
        return float(response.headers["Retry-After"])
    except (KeyError, ValueError):
        return None


# --------------------------------------------------------------------------
# Example query: championship standings on a given date
# --------------------------------------------------------------------------

@dataclass
class DriverStanding:
    position: int
    driver_number: int
    name: str
    team: str
    points: float
    points_gained: float  # scored in the session the standings were taken after


@dataclass
class TeamStanding:
    position: int
    team: str
    points: float


@dataclass
class Standings:
    year: int
    as_of: dt.date
    after_session_key: int
    after_session: str  # e.g. "Monza Race (2025-09-07)"
    drivers: list[DriverStanding]
    teams: list[TeamStanding]


async def championship_standings(
    client: OpenF1Client, year: int, date: dt.date | None = None
) -> Standings:
    """Drivers' and constructors' championship standings in ``year`` as of the end of ``date`` (UTC).

    ``date=None`` means "today" for the running season, or the final standings
    for a finished one. OpenF1 has standings from 2023 onwards.

    OpenF1 doesn't index standings by date: ``championship_drivers`` and
    ``championship_teams`` hold one snapshot per points-scoring session (every
    Grand Prix *and* every Sprint). So the function finds the last such session
    that had finished by ``date`` and reads the standings after it.
    """
    if date is not None and date.year != year:
        raise ValueError(f"date {date} is not in the {year} season")

    now = dt.datetime.now(dt.UTC)
    as_of = date or min(now.date(), dt.date(year, 12, 31))
    cutoff = min(now, dt.datetime.combine(as_of + dt.timedelta(days=1), dt.time.min, tzinfo=dt.UTC))

    # session_type="Race" returns both Grands Prix and Sprints, both of which award points.
    # The list also contains races later in the season that haven't happened yet.
    sessions = await client.get("sessions", year=year, session_type="Race")
    if not sessions:
        raise LookupError(f"OpenF1 has no data for the {year} season (coverage starts in 2023)")
    finished = sorted(
        (
            s for s in sessions
            if not s.get("is_cancelled")
            and dt.datetime.fromisoformat(s.get("date_end") or s["date_start"]) <= cutoff
        ),
        key=lambda s: s["date_start"],
        reverse=True,
    )
    if not finished:
        raise LookupError(f"No Grand Prix or Sprint of {year} had finished by {as_of}")

    # Newest first; right after a race the standings may not be published yet, so step back a little.
    for session in finished[:3]:
        driver_rows = await client.get("championship_drivers", session_key=session["session_key"])
        if driver_rows:
            break
    else:
        raise LookupError(f"OpenF1 has no {year} standings as of {as_of}")

    session_key = session["session_key"]
    team_rows = await client.get("championship_teams", session_key=session_key)
    # Driver numbers change between seasons (#1 is Verstappen in 2025, Norris in 2026),
    # so names must come from this season's sessions, never from memory.
    entrants = {d["driver_number"]: d for d in await client.get("drivers", session_key=session_key)}

    # Drivers who scored earlier but didn't start this session (e.g. replaced mid-season)
    # aren't in its entry list: find their most recent race of this season instead.
    recency = {s["session_key"]: i for i, s in enumerate(finished)}  # 0 = newest
    for number in {row["driver_number"] for row in driver_rows} - entrants.keys():
        appearances = [r for r in await client.get("drivers", driver_number=number) if r["session_key"] in recency]
        if appearances:
            entrants[number] = min(appearances, key=lambda r: recency[r["session_key"]])

    drivers = [
        DriverStanding(
            position=row["position_current"],
            driver_number=row["driver_number"],
            name=entrants.get(row["driver_number"], {}).get("full_name", f"#{row['driver_number']}"),
            team=entrants.get(row["driver_number"], {}).get("team_name", "?"),
            points=row["points_current"],
            points_gained=row["points_current"] - (row.get("points_start") or 0),
        )
        for row in driver_rows
    ]
    teams = [
        TeamStanding(position=row["position_current"], team=row["team_name"], points=row["points_current"])
        for row in team_rows
    ]
    return Standings(
        year=year,
        as_of=as_of,
        after_session_key=session_key,
        after_session=f"{session['circuit_short_name']} {session['session_name']} ({session['date_start'][:10]})",
        drivers=sorted(drivers, key=lambda d: d.position),
        teams=sorted(teams, key=lambda t: t.position),
    )

class OpenF1Error(Exception):
    """OpenF1 failed in a way retrying didn't fix (or the request was invalid)."""

async def _main() -> None:
    parser = argparse.ArgumentParser(description="Print F1 championship standings from OpenF1.")
    parser.add_argument("year", type=int, help="season, e.g. 2025 (data from 2023 on)")
    parser.add_argument(
        "date", nargs="?", type=dt.date.fromisoformat,
        help="YYYY-MM-DD, standings at the end of that day (UTC); default: today / end of season",
    )
    parser.add_argument("--top", type=int, default=10, help="how many drivers/teams to show")
    args = parser.parse_args()

    async with OpenF1Client() as client:
        try:
            standings = await championship_standings(client, args.year, args.date)
        except (ValueError, LookupError) as exc:
            parser.exit(1, f"error: {exc}\n")

    print(f"{standings.year} standings as of {standings.as_of}, after {standings.after_session}\n")
    print("Drivers")
    for d in standings.drivers[: args.top]:
        print(f"  {d.position:>2}. {d.name:<24} {d.team:<16} {d.points:>5g} pts  (+{d.points_gained:g})")
    print("\nConstructors")
    for t in standings.teams[: args.top]:
        print(f"  {t.position:>2}. {t.team:<24} {t.points:>5g} pts")



if __name__ == "__main__":
    asyncio.run(_main())
