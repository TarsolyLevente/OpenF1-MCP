"""The OpenF1 MCP server.

The tool functions below carry no descriptions: what the model reads about a tool and its
parameters comes from descriptions.py, in the version that OPENF1_TOOL_DESC picks ("v1" or
"v2"). That keeps the code identical in both arms of the experiment.
"""

import datetime as dt
import logging
import math
import os
import re
import unicodedata
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from openf1_mcp.descriptions import DESCRIPTIONS
from openf1_mcp.http_client import OpenF1Client, OpenF1Error, Standings, championship_standings

DEFAULT_DESC_VERSION = "v2"

logging.getLogger("httpx").setLevel(logging.WARNING)

client = OpenF1Client()


async def _get(endpoint: str, **filters: Any) -> list[dict[str, Any]]:
    """client.get for tools: MCP hides the text of any exception but a ToolError, and an
    OpenF1 failure (e.g. the API closing to anonymous users during a live session) is
    something the model should be able to explain."""
    try:
        return await client.get(endpoint, **filters)
    except OpenF1Error as exc:
        raise ToolError(f"{exc} Tell the user OpenF1 is unavailable right now; don't retry.") from exc

SessionName = Literal[
    "Race", "Sprint", "Qualifying", "Sprint Qualifying",
    "Practice 1", "Practice 2", "Practice 3",
]


class SessionInfo(BaseModel):
    session_key: int = Field(description="ID of this session; pass it to the other tools")
    session_name: str = Field(description='"Race", "Sprint", "Qualifying", "Practice 1", ...')
    meeting_name: str = Field(description='Grand Prix name, e.g. "Italian Grand Prix"')
    circuit: str
    location: str
    country: str
    date_start: str = Field(description="Start time, UTC, ISO 8601")
    finished: bool = Field(description="False = still in the future, so there is no data yet")
    cancelled: bool


async def find_sessions(
    year: Annotated[int, Field(ge=2023)],
    location: str | None = None,
    session_name: SessionName | None = None,
) -> list[SessionInfo]:
    sessions = await _get("sessions", year=year, session_name=session_name)
    if not sessions:
        raise ToolError(
            f"OpenF1 has no {session_name or ''} sessions for {year}. "
            "Data covers 2023 to the current season; future seasons appear once scheduled."
        )
    meetings = {m["meeting_key"]: m for m in await _get("meetings", year=year)}
    candidates = [(session, meetings.get(session["meeting_key"], {})) for session in sessions]

    if location is not None and _words(location):
        scored = [(_match_quality(location, s, m), s, m) for s, m in candidates]
        best = max(quality for quality, _, _ in scored)
        candidates = [(s, m) for quality, s, m in scored if quality == best and quality > 0]

    now = dt.datetime.now(dt.UTC)
    found = [_session_info(session, meeting, now) for session, meeting in candidates]
    if not found:
        grand_prix = sorted({m["meeting_name"] for m in meetings.values()})
        raise ToolError(
            f"No {year} session matches location {location!r}. "
            f"Use a Grand Prix name, country, city or circuit. The {year} events are: {', '.join(grand_prix)}."
        )
    return sorted(found, key=lambda s: s.date_start)


def _session_info(session: dict[str, Any], meeting: dict[str, Any], now: dt.datetime) -> SessionInfo:
    end = dt.datetime.fromisoformat(session.get("date_end") or session["date_start"])
    return SessionInfo(
        session_key=session["session_key"],
        session_name=session["session_name"],
        meeting_name=meeting.get("meeting_name", ""),
        circuit=session["circuit_short_name"],
        location=session["location"],
        country=session["country_name"],
        date_start=session["date_start"],
        finished=end <= now,
        cancelled=bool(session.get("is_cancelled")),
    )


def _match_quality(query: str, session: dict[str, Any], meeting: dict[str, Any]) -> int:
    """How well ``query`` matches the session's GP name, location, country or circuit.

    2 = every query word is a whole word there, 1 = only word prefixes ("Ital" -> "Italy"),
    0 = no match. The caller keeps only the best level, so "Spa" means Spa-Francorchamps,
    not also the Spanish GP. Prefixes rather than substrings, so "USA" doesn't hit "Lusail".
    """
    words = set(_words(" ".join((
        meeting.get("meeting_name", ""),
        session["location"],
        session["country_name"],
        session["country_code"],
        session["circuit_short_name"],
    ))))
    parts = _words(query)
    if all(part in words for part in parts):
        return 2
    if all(any(word.startswith(part) for word in words) for part in parts):
        return 1
    return 0


def _words(text: str) -> list[str]:
    """'São Paulo Grand Prix' -> ['sao', 'paulo', 'gp'], so 'Sao Paulo GP' matches too."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.findall(r"[a-z0-9]+", text.replace("grand prix", "gp"))


# --------------------------------------------------------------------------
# Shared by the per-session tools
# --------------------------------------------------------------------------

async def _entrants(session_key: int) -> dict[int, dict[str, Any]]:
    """The session's drivers by car number. A session without drivers has no data at all."""
    rows = await _get("drivers", session_key=session_key)
    if not rows:
        raise ToolError(
            f"OpenF1 has no data for session_key {session_key}. Use a session_key returned by "
            "find_sessions; a session with finished=false hasn't been run yet, so it has no data."
        )
    return {row["driver_number"]: row for row in rows}


def _entrant(entrants: dict[int, dict[str, Any]], number: int) -> dict[str, Any]:
    return entrants.get(number, {"driver_number": number})


def _require(entrants: dict[int, dict[str, Any]], numbers: list[int], session_key: int) -> None:
    unknown = [n for n in numbers if n not in entrants]
    if unknown:
        roster = ", ".join(f"{n} {e.get('name_acronym', '?')}" for n, e in sorted(entrants.items()))
        raise ToolError(
            f"No driver number {', '.join(map(str, unknown))} in session {session_key}. "
            f"Its drivers are: {roster}. Car numbers change between seasons, so take them from this list."
        )


def _name(entrant: dict[str, Any]) -> str:
    """'Max Verstappen' (OpenF1's full_name shouts the surname: 'Max VERSTAPPEN')."""
    if entrant.get("first_name") and entrant.get("last_name"):
        return f"{entrant['first_name']} {entrant['last_name']}"
    return entrant.get("full_name") or f"#{entrant['driver_number']}"


def _colour(entrant: dict[str, Any]) -> str | None:
    colour = entrant.get("team_colour")
    return f"#{colour}" if colour else None


# --------------------------------------------------------------------------
# Drivers
# --------------------------------------------------------------------------

class Driver(BaseModel):
    driver_number: int = Field(description="Car number this season; other tools identify drivers by it")
    name: str
    acronym: str = Field(description='Three-letter code, e.g. "VER"; short enough for chart labels')
    team: str
    team_colour: str | None = Field(description='Team colour for charts, e.g. "#4781D7"')


async def get_drivers(session_key: int) -> list[Driver]:
    entrants = await _entrants(session_key)
    return [
        Driver(
            driver_number=number,
            name=_name(entrant),
            acronym=entrant.get("name_acronym") or str(number),
            team=entrant.get("team_name") or "unknown",
            team_colour=_colour(entrant),
        )
        for number, entrant in sorted(entrants.items())
    ]


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------

class SessionResult(BaseModel):
    position: int | None = Field(description="Final position; null = not classified (see status)")
    driver_number: int
    driver: str
    team: str
    team_colour: str | None
    status: str = Field(
        description='"Finished", "+1 LAP" (lapped), "DNF" (retired), "DNS" (did not start) '
                    'or "DSQ" (disqualified)'
    )
    laps: int = Field(description="Laps completed")
    points: float | None = Field(description="Championship points scored here; null in sessions that award none")
    gap_to_leader_s: float | None = Field(
        description="Race/Sprint: seconds behind the winner at the finish. Practice: seconds off "
                    "the fastest lap. Null for lapped or retired drivers and in qualifying."
    )
    time_s: float | None = Field(description="Race/Sprint: total race time. Practice: best lap. Null otherwise.")
    qualifying_s: list[float | None] | None = Field(
        description="Qualifying only: best lap in [Q1, Q2, Q3]; null = knocked out before that part"
    )


async def get_session_results(session_key: int) -> list[SessionResult]:
    entrants = await _entrants(session_key)
    rows = await _get("session_result", session_key=session_key)
    if not rows:
        raise ToolError(
            f"OpenF1 has no results for session {session_key}. "
            "If the session ended only recently, they may not be published yet."
        )
    results = [_result(row, _entrant(entrants, row["driver_number"])) for row in rows]
    return sorted(results, key=lambda r: (r.position is None, r.position or 0, -r.laps))


def _result(row: dict[str, Any], entrant: dict[str, Any]) -> SessionResult:
    # OpenF1 overloads these fields: a number in races and practice, a [Q1, Q2, Q3] list in
    # qualifying, and gap_to_leader is a string such as "+1 LAP" for lapped cars.
    duration, gap = row.get("duration"), row.get("gap_to_leader")
    return SessionResult(
        position=row.get("position"),
        driver_number=row["driver_number"],
        driver=_name(entrant),
        team=entrant.get("team_name") or "unknown",
        team_colour=_colour(entrant),
        status=_status(row),
        laps=row.get("number_of_laps") or 0,
        points=row.get("points"),
        gap_to_leader_s=gap if isinstance(gap, (int, float)) else None,
        time_s=duration if isinstance(duration, (int, float)) else None,
        qualifying_s=duration if isinstance(duration, list) else None,
    )


def _status(row: dict[str, Any]) -> str:
    for flag in ("dsq", "dns", "dnf"):
        if row.get(flag):
            return flag.upper()
    gap = row.get("gap_to_leader")
    return gap if isinstance(gap, str) else "Finished"


# --------------------------------------------------------------------------
# Championship
# --------------------------------------------------------------------------

async def get_championship_standings(
    year: Annotated[int, Field(ge=2023)],
    date: dt.date | None = None,
) -> Standings:
    try:
        return await championship_standings(client, year, date)
    except (ValueError, LookupError, OpenF1Error) as exc:
        raise ToolError(str(exc)) from exc


# --------------------------------------------------------------------------
# Lap times
# --------------------------------------------------------------------------

class DriverLaps(BaseModel):
    driver_number: int
    driver: str
    team_colour: str | None
    lap_numbers: list[int]
    lap_times_s: list[float] = Field(description="Time of each lap in lap_numbers, same order")
    sector_1_s: list[float | None] | None = Field(default=None, description="Only with include_sectors")
    sector_2_s: list[float | None] | None = Field(default=None, description="Only with include_sectors")
    sector_3_s: list[float | None] | None = Field(default=None, description="Only with include_sectors")
    fastest_lap_s: float | None = Field(description="Fastest lap of the session for this driver")
    fastest_lap_number: int | None
    excluded_laps: list[int] = Field(
        description="Laps left out of lap_numbers: pit in/out laps (with exclude_pit_laps) and laps without a time"
    )


async def get_lap_times(
    session_key: int,
    driver_numbers: Annotated[list[int], Field(min_length=1, max_length=5)],
    exclude_pit_laps: bool = True,
    include_sectors: bool = False,
) -> list[DriverLaps]:
    entrants = await _entrants(session_key)
    _require(entrants, driver_numbers, session_key)
    laps = await _get("laps", session_key=session_key)
    if not laps:
        raise ToolError(f"OpenF1 has no lap times for session {session_key}.")
    # A pit row's lap_number is the lap the car came in on; the lap after is flagged is_pit_out_lap.
    in_laps = (
        {(p["driver_number"], p["lap_number"]) for p in await _get("pit", session_key=session_key)}
        if exclude_pit_laps else set()
    )
    return [
        _driver_laps(
            _entrant(entrants, number),
            sorted((lap for lap in laps if lap["driver_number"] == number), key=lambda lap: lap["lap_number"]),
            in_laps,
            exclude_pit_laps,
            include_sectors,
        )
        for number in dict.fromkeys(driver_numbers)  # drop repeats, keep order
    ]


def _driver_laps(
    entrant: dict[str, Any],
    laps: list[dict[str, Any]],
    in_laps: set[tuple[int, int]],
    exclude_pit_laps: bool,
    include_sectors: bool,
) -> DriverLaps:
    number = entrant["driver_number"]
    timed = [lap for lap in laps if lap.get("lap_duration")]
    kept = [
        lap for lap in timed
        if not (exclude_pit_laps and (lap.get("is_pit_out_lap") or (number, lap["lap_number"]) in in_laps))
    ]
    kept_numbers = {lap["lap_number"] for lap in kept}
    fastest = min(timed, key=lambda lap: lap["lap_duration"], default=None)

    def sector(n: int) -> list[float | None] | None:
        return [lap.get(f"duration_sector_{n}") for lap in kept] if include_sectors else None

    return DriverLaps(
        driver_number=number,
        driver=_name(entrant),
        team_colour=_colour(entrant),
        lap_numbers=[lap["lap_number"] for lap in kept],
        lap_times_s=[lap["lap_duration"] for lap in kept],
        sector_1_s=sector(1),
        sector_2_s=sector(2),
        sector_3_s=sector(3),
        fastest_lap_s=fastest["lap_duration"] if fastest else None,
        fastest_lap_number=fastest["lap_number"] if fastest else None,
        excluded_laps=[lap["lap_number"] for lap in laps if lap["lap_number"] not in kept_numbers],
    )


# --------------------------------------------------------------------------
# Tyres and pit stops
# --------------------------------------------------------------------------

class Stint(BaseModel):
    compound: str | None = Field(description='"SOFT", "MEDIUM", "HARD", "INTERMEDIATE" or "WET"')
    lap_start: int | None
    lap_end: int | None
    tyre_age_at_start: int | None = Field(description="Laps the set had already done when fitted; 0 = new")


class DriverStints(BaseModel):
    driver_number: int
    driver: str
    team_colour: str | None
    stints: list[Stint] = Field(description="In order; a new stint usually means a pit stop")


async def get_tyre_strategy(session_key: int, driver_numbers: list[int] | None = None) -> list[DriverStints]:
    entrants = await _entrants(session_key)
    if driver_numbers:
        _require(entrants, driver_numbers, session_key)
    rows = await _get("stints", session_key=session_key)
    if not rows:
        raise ToolError(f"OpenF1 has no tyre data for session {session_key}.")
    numbers = list(dict.fromkeys(driver_numbers)) if driver_numbers else sorted({r["driver_number"] for r in rows})
    return [
        DriverStints(
            driver_number=number,
            driver=_name(_entrant(entrants, number)),
            team_colour=_colour(_entrant(entrants, number)),
            stints=[
                Stint(
                    compound=row.get("compound"),
                    lap_start=row.get("lap_start"),
                    lap_end=row.get("lap_end"),
                    tyre_age_at_start=row.get("tyre_age_at_start"),
                )
                for row in sorted(
                    (r for r in rows if r["driver_number"] == number), key=lambda r: r["stint_number"]
                )
            ],
        )
        for number in numbers
    ]


class PitStop(BaseModel):
    lap: int = Field(description="The lap the driver came in on")
    driver_number: int
    driver: str
    team: str
    stop_s: float | None = Field(
        description="Time stationary in the pit box: the 'pit stop time' teams quote, ~2-3 s. Null if not recorded."
    )
    pit_lane_s: float | None = Field(
        description="Whole drive from pit entry to exit, ~20-30 s; includes stop_s. Null if not recorded."
    )


async def get_pit_stops(session_key: int) -> list[PitStop]:
    entrants = await _entrants(session_key)
    rows = await _get("pit", session_key=session_key)
    return [
        PitStop(
            lap=row["lap_number"],
            driver_number=row["driver_number"],
            driver=_name(_entrant(entrants, row["driver_number"])),
            team=_entrant(entrants, row["driver_number"]).get("team_name") or "unknown",
            stop_s=row.get("stop_duration"),
            pit_lane_s=row.get("lane_duration") or row.get("pit_duration"),
        )
        for row in sorted(rows, key=lambda r: r["date"])
    ]


# --------------------------------------------------------------------------
# Weather
# --------------------------------------------------------------------------

WEATHER_INTERVAL_MIN = 5


class WeatherReading(BaseModel):
    time_utc: str = Field(description=f'"HH:MM" UTC, start of a {WEATHER_INTERVAL_MIN}-minute interval')
    air_temp_c: float | None
    track_temp_c: float | None
    humidity_pct: float | None
    wind_speed_ms: float | None
    rain: bool = Field(description="True if rain was reported at any point in the interval")


async def get_weather(session_key: int) -> list[WeatherReading]:
    await _entrants(session_key)
    rows = await _get("weather", session_key=session_key)
    if not rows:
        raise ToolError(f"OpenF1 has no weather data for session {session_key}.")

    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda r: r["date"]):
        when = dt.datetime.fromisoformat(row["date"])
        start = when.replace(minute=when.minute - when.minute % WEATHER_INTERVAL_MIN)
        buckets.setdefault(start.strftime("%H:%M"), []).append(row)

    def mean(group: list[dict[str, Any]], field: str) -> float | None:
        values = [r[field] for r in group if r.get(field) is not None]
        return round(sum(values) / len(values), 1) if values else None

    return [
        WeatherReading(
            time_utc=time_utc,
            air_temp_c=mean(group, "air_temperature"),
            track_temp_c=mean(group, "track_temperature"),
            humidity_pct=mean(group, "humidity"),
            wind_speed_ms=mean(group, "wind_speed"),
            rain=any(r.get("rainfall") for r in group),
        )
        for time_utc, group in buckets.items()
    ]


# --------------------------------------------------------------------------
# Telemetry
# --------------------------------------------------------------------------

MAX_TELEMETRY_POINTS = 150


class LapTelemetry(BaseModel):
    driver_number: int
    driver: str
    team_colour: str | None
    lap_number: int
    lap_time_s: float
    time_s: list[float] = Field(description="Seconds since the start of the lap: the x axis for the lists below")
    speed_kmh: list[int]
    throttle_pct: list[int]
    brake: list[int] = Field(description="0 = off, 100 = braking")
    gear: list[int]


async def get_lap_telemetry(session_key: int, driver_number: int, lap_number: int | None = None) -> LapTelemetry:
    entrants = await _entrants(session_key)
    _require(entrants, [driver_number], session_key)
    timed = [
        lap for lap in await _get("laps", session_key=session_key)
        if lap["driver_number"] == driver_number and lap.get("lap_duration") and lap.get("date_start")
    ]
    if not timed:
        raise ToolError(f"Driver {driver_number} set no timed lap in session {session_key}.")
    if lap_number is None:
        lap = min(timed, key=lambda lap: lap["lap_duration"])
    else:
        lap = next((lap for lap in timed if lap["lap_number"] == lap_number), None)
        if lap is None:
            raise ToolError(
                f"Driver {driver_number} has no timed lap {lap_number} in session {session_key}. "
                "Pick one from get_lap_times, or omit lap_number for their fastest lap."
            )

    start = dt.datetime.fromisoformat(lap["date_start"])
    end = start + dt.timedelta(seconds=lap["lap_duration"])
    rows = await _get(
        "car_data", session_key=session_key, driver_number=driver_number,
        **{"date>": start.isoformat(), "date<": end.isoformat()},  # encodes to date>=...&date<=...
    )
    samples = sorted(
        ((dt.datetime.fromisoformat(r["date"]), r) for r in rows if r.get("speed") is not None),
        key=lambda pair: pair[0],
    )
    if not samples:
        raise ToolError(f"OpenF1 has no car data for lap {lap['lap_number']} of driver {driver_number}.")
    samples = samples[:: math.ceil(len(samples) / MAX_TELEMETRY_POINTS)]

    entrant = _entrant(entrants, driver_number)
    return LapTelemetry(
        driver_number=driver_number,
        driver=_name(entrant),
        team_colour=_colour(entrant),
        lap_number=lap["lap_number"],
        lap_time_s=lap["lap_duration"],
        time_s=[round((when - start).total_seconds(), 2) for when, _ in samples],
        speed_kmh=[r["speed"] for _, r in samples],
        throttle_pct=[r.get("throttle") or 0 for _, r in samples],
        brake=[r.get("brake") or 0 for _, r in samples],
        gear=[r.get("n_gear") or 0 for _, r in samples],
    )


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------

TOOLS = [
    find_sessions, get_drivers, get_session_results, get_championship_standings,
    get_lap_times, get_tyre_strategy, get_pit_stops, get_weather, get_lap_telemetry,
]


def build_server(version: str) -> MCPServer:
    """An MCP server with every tool, described by the ``version`` texts from descriptions.py."""
    if version not in DESCRIPTIONS:
        raise ValueError(f"Unknown tool description version {version!r}; expected one of {sorted(DESCRIPTIONS)}")
    server = MCPServer("openf1")
    for fn in TOOLS:
        text = DESCRIPTIONS[version][fn.__name__]
        server.add_tool(fn, description=text.description)
        # mcp builds the input schema from the signature, which holds only types and limits;
        # the parameter descriptions go into that schema here. (mcp has no public accessor
        # for a registered tool; tests/test_server.py checks the descriptions arrive.)
        properties = server._tool_manager.get_tool(fn.__name__).parameters["properties"]
        if set(text.params) != set(properties):
            raise ValueError(
                f"{version} {fn.__name__}: described parameters {sorted(text.params)} "
                f"don't match the tool's {sorted(properties)}"
            )
        for param, description in text.params.items():
            properties[param]["description"] = description
    return server


mcp = build_server(os.getenv("OPENF1_TOOL_DESC") or DEFAULT_DESC_VERSION)


if __name__ == "__main__":
    mcp.run()
