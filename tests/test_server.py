"""The MCP tools, called in memory through an MCP client (no LLM). They query the live OpenF1 API."""

import json
from typing import Any

import pytest
from mcp import Client

from openf1_mcp.descriptions import DESCRIPTIONS
from openf1_mcp.server import build_server, mcp

# The server's OpenF1Client (and its httpx pool) is module-level: keep every test on one event loop.
pytestmark = pytest.mark.asyncio(loop_scope="module")

MONZA_2025_RACE = 9912
MONZA_2025_QUALIFYING = 9908


def _without_descriptions(schema: Any) -> Any:
    if isinstance(schema, dict):
        return {k: _without_descriptions(v) for k, v in schema.items() if k != "description"}
    if isinstance(schema, list):
        return [_without_descriptions(v) for v in schema]
    return schema


async def _listed_tools(version: str) -> dict:
    async with Client(build_server(version)) as client:
        return {tool.name: tool for tool in (await client.list_tools()).tools}


async def test_v1_and_v2_differ_only_in_descriptions():
    v1, v2 = await _listed_tools("v1"), await _listed_tools("v2")
    assert list(v1) == list(v2)
    for name in v1:
        assert _without_descriptions(v1[name].input_schema) == _without_descriptions(v2[name].input_schema)
        assert v1[name].output_schema == v2[name].output_schema
        assert v1[name].description != v2[name].description


@pytest.mark.parametrize("version", sorted(DESCRIPTIONS))
async def test_every_tool_and_parameter_gets_its_version_text(version: str):
    for name, tool in (await _listed_tools(version)).items():
        texts = DESCRIPTIONS[version][name]
        assert tool.description == texts.description
        assert {p: s["description"] for p, s in tool.input_schema["properties"].items()} == texts.params


async def test_unknown_version_is_refused():
    with pytest.raises(ValueError, match="v3"):
        build_server("v3")


async def call(tool: str, **arguments: Any) -> Any:
    """The tool's structured result; list results come unwrapped."""
    async with Client(mcp) as client:
        result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content[0].text
    data = result.structured_content
    return data["result"] if set(data) == {"result"} else data


async def call_error(tool: str, **arguments: Any) -> str:
    """The error message the model would see."""
    async with Client(mcp) as client:
        result = await client.call_tool(tool, arguments)
    assert result.is_error, f"{tool} unexpectedly succeeded"
    return result.content[0].text


async def test_find_sessions_resolves_monza():
    [race] = await call("find_sessions", year=2025, location="Monza", session_name="Race")
    assert race["session_key"] == MONZA_2025_RACE
    assert race["meeting_name"] == "Italian Grand Prix"


async def test_get_drivers_names_numbers_and_colours():
    drivers = await call("get_drivers", session_key=MONZA_2025_RACE)
    assert len(drivers) == 20
    verstappen = next(d for d in drivers if d["driver_number"] == 1)  # #1 is Norris from 2026 on
    assert (verstappen["name"], verstappen["acronym"], verstappen["team"]) == ("Max Verstappen", "VER", "Red Bull Racing")
    assert verstappen["team_colour"].startswith("#")


async def test_unknown_session_tells_the_model_where_keys_come_from():
    message = await call_error("get_drivers", session_key=123)
    assert "find_sessions" in message


async def test_race_results_classify_finishers_lapped_and_retired():
    results = await call("get_session_results", session_key=MONZA_2025_RACE)
    winner = results[0]
    assert (winner["position"], winner["driver"], winner["points"], winner["status"]) == (1, "Max Verstappen", 25, "Finished")
    status = {r["driver_number"]: r["status"] for r in results}
    assert (status[18], status[14], status[27]) == ("+1 LAP", "DNF", "DNS")
    # Unclassified drivers come last, and only they have no position.
    assert [r["position"] is None for r in results] == [False] * 18 + [True] * 2


async def test_qualifying_results_have_q1_q2_q3_times():
    results = await call("get_session_results", session_key=MONZA_2025_QUALIFYING)
    pole = results[0]
    assert pole["driver"] == "Max Verstappen"
    assert len(pole["qualifying_s"]) == 3 and pole["time_s"] is None and pole["points"] is None


async def test_championship_standings_after_monza():
    standings = await call("get_championship_standings", year=2025, date="2025-09-07")
    assert standings["after_session_key"] == MONZA_2025_RACE
    assert [d["position"] for d in standings["drivers"][:3]] == [1, 2, 3]
    assert standings["teams"][0]["team"] == "McLaren"


async def test_lap_times_leave_out_pit_laps_and_stay_small():
    five = [1, 4, 81, 16, 63]
    laps = await call("get_lap_times", session_key=MONZA_2025_RACE, driver_numbers=five)
    assert [d["driver_number"] for d in laps] == five
    verstappen = laps[0]
    # He pitted at the end of lap 37; lap 38 was his out-lap.
    assert {37, 38} <= set(verstappen["excluded_laps"])
    assert 37 not in verstappen["lap_numbers"]
    assert len(verstappen["lap_numbers"]) == len(verstappen["lap_times_s"]) == 51
    assert verstappen["fastest_lap_s"] == min(verstappen["lap_times_s"])
    assert verstappen["sector_1_s"] is None
    assert len(json.dumps(laps)) < 8_000  # five drivers must fit easily in a small model's context


async def test_lap_times_with_pit_laps_and_sectors():
    [verstappen] = await call(
        "get_lap_times", session_key=MONZA_2025_RACE, driver_numbers=[1],
        exclude_pit_laps=False, include_sectors=True,
    )
    assert len(verstappen["lap_numbers"]) == 53
    assert len(verstappen["sector_1_s"]) == 53


async def test_lap_times_reject_a_driver_not_in_the_session():
    message = await call_error("get_lap_times", session_key=MONZA_2025_RACE, driver_numbers=[33])
    assert "1 VER" in message  # lists the session's real numbers


async def test_lap_times_cap_the_number_of_drivers():
    await call_error("get_lap_times", session_key=MONZA_2025_RACE, driver_numbers=[1, 4, 81, 16, 63, 44])


async def test_tyre_strategy_for_one_driver():
    [verstappen] = await call("get_tyre_strategy", session_key=MONZA_2025_RACE, driver_numbers=[1])
    assert [(s["compound"], s["lap_start"], s["lap_end"]) for s in verstappen["stints"]] == [
        ("MEDIUM", 1, 37), ("HARD", 38, 53),
    ]


async def test_pit_stops_separate_stationary_and_pit_lane_time():
    stops = await call("get_pit_stops", session_key=MONZA_2025_RACE)
    assert stops == sorted(stops, key=lambda s: s["lap"])
    [verstappen] = [s for s in stops if s["driver_number"] == 1]
    assert (verstappen["lap"], verstappen["stop_s"]) == (37, 2.3)
    assert verstappen["pit_lane_s"] > 20


async def test_weather_is_bucketed_to_five_minutes():
    readings = await call("get_weather", session_key=MONZA_2025_RACE)
    assert 20 <= len(readings) <= 40  # ~144 one-minute readings
    assert all(r["time_utc"][-1] in "05" for r in readings)
    assert not any(r["rain"] for r in readings)


async def test_lap_telemetry_defaults_to_the_fastest_lap():
    [verstappen] = await call("get_lap_times", session_key=MONZA_2025_RACE, driver_numbers=[1])
    telemetry = await call("get_lap_telemetry", session_key=MONZA_2025_RACE, driver_number=1)
    assert telemetry["lap_number"] == verstappen["fastest_lap_number"]
    assert len(telemetry["time_s"]) <= 150
    assert telemetry["time_s"] == sorted(telemetry["time_s"])
    assert telemetry["time_s"][-1] <= telemetry["lap_time_s"]
    assert max(telemetry["speed_kmh"]) > 300  # Monza
