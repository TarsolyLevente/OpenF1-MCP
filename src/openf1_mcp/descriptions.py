"""What the model reads about each tool: the variable of the v1/v2 experiment.

v1 is a naive first pass: one line per tool, and parameter descriptions that repeat the name.
v2 says when to use the tool, which call must come first, what the returned fields mean (the
model never sees the return schema), units, F1 pitfalls and limits, with an example.

Only this text differs between the versions. The tools, their parameters and their code are
the same, and server.build_server refuses a version that leaves a parameter undescribed, so a
difference in the eval results comes from the descriptions alone.
"""

from dataclasses import dataclass
from inspect import cleandoc


@dataclass(frozen=True)
class ToolText:
    description: str
    params: dict[str, str]  # parameter name -> description; every parameter needs one


# --------------------------------------------------------------------------
# v1: naive
# --------------------------------------------------------------------------

V1 = {
    "find_sessions": ToolText(
        "Find F1 sessions.",
        {"year": "Year.", "location": "Location.", "session_name": "Session name."},
    ),
    "get_drivers": ToolText(
        "Get the drivers of a session.",
        {"session_key": "Session key."},
    ),
    "get_session_results": ToolText(
        "Get the results of a session.",
        {"session_key": "Session key."},
    ),
    "get_championship_standings": ToolText(
        "Get the championship standings.",
        {"year": "Year.", "date": "Date."},
    ),
    "get_lap_times": ToolText(
        "Get lap times.",
        {
            "session_key": "Session key.",
            "driver_numbers": "Driver numbers.",
            "exclude_pit_laps": "Exclude pit laps.",
            "include_sectors": "Include sectors.",
        },
    ),
    "get_tyre_strategy": ToolText(
        "Get tyre stints.",
        {"session_key": "Session key.", "driver_numbers": "Driver numbers."},
    ),
    "get_pit_stops": ToolText(
        "Get pit stops.",
        {"session_key": "Session key."},
    ),
    "get_weather": ToolText(
        "Get the weather.",
        {"session_key": "Session key."},
    ),
    "get_lap_telemetry": ToolText(
        "Get car telemetry for a lap.",
        {"session_key": "Session key.", "driver_number": "Driver number.", "lap_number": "Lap number."},
    ),
}


# --------------------------------------------------------------------------
# v2: improved
# --------------------------------------------------------------------------

_SESSION_KEY = "session_key from find_sessions."
_YEAR = 'Season, e.g. 2025. OpenF1 has data from 2023 on. "This season" = the year of today\'s date.'

V2 = {
    "find_sessions": ToolText(
        cleandoc("""
            Find Formula 1 sessions and their session_key. Call this first: every other tool
            except get_championship_standings needs a session_key.

            Returns the matching sessions sorted by date, each with session_key, session_name,
            meeting_name (the Grand Prix), circuit, location, country, date_start (UTC),
            finished and cancelled.
            - A country can host two Grands Prix in one season (Italy: the Emilia Romagna GP at
              Imola and the Italian GP at Monza; USA: Miami, Austin and Las Vegas). Search for
              the Grand Prix name or the circuit, and if several meetings come back, pick the
              one whose meeting_name the question means.
            - "Who won the X Grand Prix" means session_name="Race". Sprint weekends also have a
              shorter "Sprint" race on Saturday with its own session_key: use it only when the
              question says sprint.
            - finished=false means the session hasn't happened yet, so it has no data: say so
              and never guess a result.
            - For "the last race" or "this season", use the year of today's date with
              session_name="Race" and no location, then take the last session with finished=true.

            Example: "Who won the 2025 Italian GP?" ->
            find_sessions(year=2025, location="Italian GP", session_name="Race").
        """),
        {
            "year": _YEAR,
            "location": (
                'Grand Prix name, circuit, city or country, e.g. "Italian GP", "Monza", "Las Vegas". '
                "Prefer the Grand Prix name or circuit to the country. Omit to list the whole season "
                "(then set session_name, or the list is long)."
            ),
            "session_name": (
                '"Race" = the main Grand Prix. "Sprint" = the short Saturday race on sprint weekends. '
                '"Qualifying" decides the starting grid. Omit for every session of the weekend.'
            ),
        },
    ),
    "get_drivers": ToolText(
        cleandoc("""
            List the drivers who took part in one session: driver_number, name, acronym
            (e.g. "VER"), team and team_colour (hex; use it for that driver in charts).

            The other tools identify drivers by driver_number, and numbers belong to a season,
            not to a driver: #1 was Max Verstappen in 2025 but is Lando Norris in 2026. Never use
            a number from memory; find the driver by name here.

            Example: "Verstappen's lap times at Las Vegas 2026" -> find_sessions ->
            get_drivers(session_key) -> Verstappen's driver_number -> get_lap_times.
        """),
        {"session_key": _SESSION_KEY},
    ),
    "get_session_results": ToolText(
        cleandoc("""
            Final classification of one session: who won, the podium, points, gaps and
            retirements. Use it for "who won", "where did X finish" and "who retired".

            Check that session_key is the right session: on a sprint weekend the Sprint and the
            Race have different session_keys, and "who won the Grand Prix" means the Race.

            Returns one row per driver, sorted by position, with driver_number, driver, team,
            team_colour, laps (completed) and:
            - position: null = not classified; status says why: "Finished", "+1 LAP" (finished
              but lapped), "DNF" (retired), "DNS" (did not start) or "DSQ" (disqualified).
            - points: championship points scored in this session; null in qualifying and practice.
            - gap_to_leader_s: race: seconds behind the winner; practice: seconds off the fastest lap.
            - time_s: race: total race time; practice: best lap. In seconds.
            - qualifying_s: qualifying only: best lap in [Q1, Q2, Q3]; null = knocked out before
              that part.
        """),
        {"session_key": _SESSION_KEY},
    ),
    "get_championship_standings": ToolText(
        cleandoc("""
            Drivers' and constructors' championship standings: positions and points. Needs no
            session_key.

            Omit date for the current standings, or the final ones of a finished season. For the
            standings at some point in a season pass that date, e.g. the date_start of a race
            from find_sessions for "who led after the Italian GP".

            Standings change after every Grand Prix and every Sprint. Returns year, as_of,
            after_session (the last session counted, e.g. "Monza Race (2025-09-07)"), drivers
            (position, driver_number, name, team, points, and points_gained in that last session)
            and teams (position, team, points).
        """),
        {
            "year": _YEAR,
            "date": '"YYYY-MM-DD" within that season: the standings at the end of that day. Omit for the latest.',
        },
    ),
    "get_lap_times": ToolText(
        cleandoc("""
            Lap-by-lap times of 1 to 5 drivers in one session: for race pace, consistency, tyre
            wear and fastest-lap questions.

            Returns per driver: lap_numbers and lap_times_s (seconds, same order), fastest_lap_s
            and fastest_lap_number, excluded_laps, and team_colour; with include_sectors also
            sector_1_s, sector_2_s and sector_3_s.
            - At most 5 drivers per call, by driver_number from get_drivers for this session.
              To compare the whole field, use get_session_results instead.
            - The laps into and out of the pits are 20+ s slower and left out by default;
              excluded_laps lists every lap left out.
            - Lap 1 (standing start) and laps behind a safety car are slow too. For a pace chart,
              leave out lap 1 (the first value of both lists) and say so.
            - Chart: one line per driver, x = lap_numbers, y = lap_times_s, in the driver's
              team_colour.
        """),
        {
            "session_key": _SESSION_KEY,
            "driver_numbers": "1 to 5 driver_numbers from get_drivers for this session.",
            "exclude_pit_laps": "Leave out the laps into and out of the pits (default). "
                                "Set false only for questions about those laps.",
            "include_sectors": "Also return the three sector times of each lap. Only for sector "
                               "questions: it makes the result much longer.",
        },
    ),
    "get_tyre_strategy": ToolText(
        cleandoc("""
            Tyre strategy of one session: for each driver, their stints in order, each with
            compound ("SOFT", "MEDIUM", "HARD", "INTERMEDIATE" or "WET"), lap_start, lap_end and
            tyre_age_at_start (laps the set had done before; 0 = new).

            A new stint means new tyres, normally at a pit stop, so a driver's number of stops is
            usually their number of stints minus 1. For how long each stop took, use get_pit_stops.
        """),
        {
            "session_key": _SESSION_KEY,
            "driver_numbers": "driver_numbers from get_drivers for this session; omit for every driver.",
        },
    ),
    "get_pit_stops": ToolText(
        cleandoc("""
            Every pit stop of one session in order, each with lap (the lap the driver came in
            on), driver_number, driver, team, stop_s and pit_lane_s.
            - stop_s is the pit stop time: seconds the car stood still while the tyres were
              changed, about 2-3 s. Use it for "fastest pit stop" or "how long was X's stop".
            - pit_lane_s is the whole drive through the pit lane, about 20-30 s, stop included.
              It is not the pit stop time.
            - Either can be null when OpenF1 didn't record it: then say it is unknown.
        """),
        {"session_key": _SESSION_KEY},
    ),
    "get_weather": ToolText(
        cleandoc("""
            Weather during one session in 5-minute steps: time_utc ("HH:MM"), air_temp_c and
            track_temp_c (°C), humidity_pct, wind_speed_ms (m/s) and rain (true if rain fell in
            that interval).

            Readings start about an hour before the session: compare time_utc with the session's
            date_start from find_sessions to tell before from during. "Was it a wet race?" ->
            did any reading after the start have rain=true.
        """),
        {"session_key": _SESSION_KEY},
    ),
    "get_lap_telemetry": ToolText(
        cleandoc("""
            Car telemetry through one lap of one driver: speed_kmh, throttle_pct, brake (0 = off,
            100 = braking) and gear, about 100 samples each, against time_s (seconds since the
            start of the lap). For where on the lap a driver gains time, top speed and braking.

            Omit lap_number for the driver's fastest lap. To compare drivers, call it once per
            driver and chart speed_kmh against time_s, one line per driver in their team_colour.
        """),
        {
            "session_key": _SESSION_KEY,
            "driver_number": "driver_number from get_drivers for this session.",
            "lap_number": "Lap to show; omit for the driver's fastest lap.",
        },
    ),
}

DESCRIPTIONS: dict[str, dict[str, ToolText]] = {"v1": V1, "v2": V2}
