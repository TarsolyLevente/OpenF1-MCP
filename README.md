# OpenF1-MCP

**20. MCP server and agent for a public data API**

Wrap one public API from Section A, such as BKK, Open-Meteo or Eurostat, as an MCP server with well-designed tools. Then build an agent that answers natural-language questions with charts. Report failure cases and how better tool descriptions fixed them.

- **Source code:** [github.com/tarsolylevente/openf1-mcp](https://github.com/tarsolylevente/openf1-mcp)
- **Live demo:** [openf1-mcp.streamlit.app](https://openf1-mcp.streamlit.app/)

An MCP server for the public [OpenF1 API](https://openf1.org), plus a PydanticAI agent that answers Formula 1 questions in plain language and draws charts related to the question. The project also measures how much the agent's accuracy depends on how its tools are described, and reports the cases where it still fails.

---

# Usage

## Hosted version

You can use it online at [https://openf1-mcp.streamlit.app/](https://openf1-mcp.streamlit.app/), with no local setup needed.
The hosted version runs on the free tier of the Gemini API through Google AI Studio. Because of this, it may hit the daily or per-minute request limits, or Gemini may reply that the model is overloaded.

## Requirements

- Python 3.12 or newer
- Internet access. OpenF1 is free and needs no account.
- One of these to run the model:
  - An [Ollama](https://ollama.com/download) model which is capable of tool calling.
  - A Gemini key from [Google AI Studio](https://aistudio.google.com/apikey).

## Configuration

Set these in `.env`, or as real environment variables, which take precedence:

| Variable | Default | Meaning |
|---|---|---|
| `F1_MODEL` | `ollama:qwen3.5-16k:4b` | The model, as a PydanticAI model string, e.g. `google:gemini-3.8-flash` |
| `F1_THINKING` | `off` | `on` lets the Ollama model reason before answering. It was about 3× slower and no more accurate in our tests. |
| `OPENF1_TOOL_DESC` | `v2` | Tool descriptions the agent sees: `v1` (naive) or `v2` (improved) |
| `GOOGLE_API_KEY` | none | Only for Gemini models |


## Setup

```bash
git clone https://github.com/TarsolyLevente/OpenF1-MCP.git
cd OpenF1-MCP

python3 -m venv .venv             
source .venv/bin/activate         
pip install -e ".[dev]"           

ollama pull qwen3.5:4b         
```
**Gemini instead.** In `.env`, set `F1_MODEL=google:gemini-3.8-flash` (or another Gemini model) and paste your key into `GOOGLE_API_KEY`. You don't need Ollama then.

## The chat app

```bash
streamlit run app.py
```

This opens http://localhost:8501. Type a question or click one of the examples.

- Answers come with a chart, drawn only from data the tools returned.
- Under each answer, **"N tool calls"** opens the trace: which MCP tools the agent called, with which arguments, and what came back. Failed calls are shown in red.
- The sidebar has three controls:
  - **Tool descriptions:** switches between v1 (naive) and v2 (improved). Switching clears the model's memory of the chat but keeps the earlier answers on screen, so you can ask the same question under both versions and compare them.
  - **Model:** any PydanticAI model string. Type `test` to try the app without any LLM. It then uses a fake model that makes one tool call with made-up arguments and answers "a".
  - **New chat:** clears the conversation.

Some questions to try:

- "Who won the 2025 Italian Grand Prix?"
- "Compare Leclerc's and Hamilton's lap times in the 2025 Monaco Grand Prix."
- "Show Verstappen's speed on his fastest lap at Monza 2025."
- Follow-ups work too: "How did his lap times compare to second place?"
- "Who had the fastest pit stop in the 2025 Dutch Grand Prix?"
- "Show the drivers' championship standings after the 2025 Abu Dhabi Grand Prix."


## Running the eval

```bash
python eval/run_eval.py                                 # 15 cases × v1/v2 × 2 runs = 60 runs
```

- **Time:** a full run took 2 h 27 min on the local 4B model on a Laptop 1650 with 4GB VRAM.
- **Output:** each run is one JSON line in `eval/runs/`, holding the question, every tool call and its result, the answer, the chart and the checks.
- **Expected answers** are looked up in OpenF1 when the eval starts, so cases about "the latest race" stay correct over time.
- 
# The prompts: old and new

The model reads two kinds of prompt:
- the agent's system prompt, which is the same for v1 and v2
- the tool descriptions, which are the variable of the experiment

## The agent's system prompt

The system prompt is deliberately generic. All the F1 knowledge lives in the tool descriptions: if the prompt fixed the F1 mistakes too, the v1/v2 comparison would measure nothing. After the eval, the chart rule was changed so that every answer has a chart. The eval ran with the old version.

**Old (used in the eval):**

```text
You are a Formula 1 data analyst. Answer questions using the OpenF1 tools.

- Every number, name and result you state, and every value you chart, must come from a tool
  result in this conversation. If the tools can't provide something, say so; never guess.
- Keep the answer short and say which event and session the data is from.
- Add a chart after the answer, for example which compares numbers across laps, drivers or sessions. Colour each driver with their team_colour when a tool gave it.
```

**New (current):**

```text
You are a Formula 1 data analyst. Answer questions using the OpenF1 tools.

- Every number, name and result you state, and every value you chart, must come from a tool
  result in this conversation. If the tools can't provide something, say so; never guess.
- Keep the answer short and say which event and session the data is from.
- ALWAYS include a chart. Even when the answer is a single fact, chart the data around it, for
  example a winner: the finishing times or positions of the field. Chart only values from tool
  results, if none fit, call a tool to get some. Colour each driver with their team_colour when
  a tool gave it.
```

The model also reads the description of the `chart` field in the answer schema, which was changed to match:

| | `chart` field description |
|---|---|
| old | "A chart when the answer compares numbers across laps, drivers or sessions; null otherwise" |
| new | "Always give a chart of the tool data behind the answer. Null only if no tool returned any numbers" |

## The tool descriptions: v1 (old) and v2 (new)

v1 is what a first draft looks like: one short line per tool, and parameter descriptions that repeat the parameter's name. v2 says, for each tool:
- when to use it and which call comes first
- what each returned field means and its unit (the model never sees the return schema)
- the F1 pitfalls and limits
- an example

Only this text differs. The tools, their parameters, types and limits (such as at most 5 drivers) are identical, and `test_v1_and_v2_differ_only_in_descriptions` checks that the input schemas match once the descriptions are removed.

| | v1 | v2 |
|---|---|---|
| description text | 0.4k characters | 7.1k characters |
| full tool definitions sent to the model (with input schemas) | 3.5k characters | 10.4k characters |

### v1 (old): all nine tools

| Tool | Description | Parameters |
|---|---|---|
| `find_sessions` | Find F1 sessions. | `year`: Year.<br>`location`: Location.<br>`session_name`: Session name. |
| `get_drivers` | Get the drivers of a session. | `session_key`: Session key. |
| `get_session_results` | Get the results of a session. | `session_key`: Session key. |
| `get_championship_standings` | Get the championship standings. | `year`: Year.<br>`date`: Date. |
| `get_lap_times` | Get lap times. | `session_key`: Session key.<br>`driver_numbers`: Driver numbers.<br>`exclude_pit_laps`: Exclude pit laps.<br>`include_sectors`: Include sectors. |
| `get_tyre_strategy` | Get tyre stints. | `session_key`: Session key.<br>`driver_numbers`: Driver numbers. |
| `get_pit_stops` | Get pit stops. | `session_key`: Session key. |
| `get_weather` | Get the weather. | `session_key`: Session key. |
| `get_lap_telemetry` | Get car telemetry for a lap. | `session_key`: Session key.<br>`driver_number`: Driver number.<br>`lap_number`: Lap number. |

### v2 (new): all nine tools

#### `find_sessions`

```text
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

Parameters:
- year: Season, e.g. 2025. OpenF1 has data from 2023 on. "This season" = the year of today's date.
- location: Grand Prix name, circuit, city or country, e.g. "Italian GP", "Monza", "Las Vegas". Prefer the Grand Prix name or circuit to the country. Omit to list the whole season (then set session_name, or the list is long).
- session_name: "Race" = the main Grand Prix. "Sprint" = the short Saturday race on sprint weekends. "Qualifying" decides the starting grid. Omit for every session of the weekend.
```

#### `get_drivers`

```text
List the drivers who took part in one session: driver_number, name, acronym
(e.g. "VER"), team and team_colour (hex; use it for that driver in charts).

The other tools identify drivers by driver_number, and numbers belong to a season,
not to a driver: #1 was Max Verstappen in 2025 but is Lando Norris in 2026. Never use
a number from memory; find the driver by name here.

Example: "Verstappen's lap times at Las Vegas 2026" -> find_sessions ->
get_drivers(session_key) -> Verstappen's driver_number -> get_lap_times.

Parameters:
- session_key: session_key from find_sessions.
```

#### `get_session_results`

```text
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

Parameters:
- session_key: session_key from find_sessions.
```

#### `get_championship_standings`

```text
Drivers' and constructors' championship standings: positions and points. Needs no
session_key.

Omit date for the current standings, or the final ones of a finished season. For the
standings at some point in a season pass that date, e.g. the date_start of a race
from find_sessions for "who led after the Italian GP".

Standings change after every Grand Prix and every Sprint. Returns year, as_of,
after_session (the last session counted, e.g. "Monza Race (2025-09-07)"), drivers
(position, driver_number, name, team, points, and points_gained in that last session)
and teams (position, team, points).

Parameters:
- year: Season, e.g. 2025. OpenF1 has data from 2023 on. "This season" = the year of today's date.
- date: "YYYY-MM-DD" within that season: the standings at the end of that day. Omit for the latest.
```

#### `get_lap_times`

```text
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

Parameters:
- session_key: session_key from find_sessions.
- driver_numbers: 1 to 5 driver_numbers from get_drivers for this session.
- exclude_pit_laps: Leave out the laps into and out of the pits (default). Set false only for questions about those laps.
- include_sectors: Also return the three sector times of each lap. Only for sector questions: it makes the result much longer.
```

#### `get_tyre_strategy`

```text
Tyre strategy of one session: for each driver, their stints in order, each with
compound ("SOFT", "MEDIUM", "HARD", "INTERMEDIATE" or "WET"), lap_start, lap_end and
tyre_age_at_start (laps the set had done before; 0 = new).

A new stint means new tyres, normally at a pit stop, so a driver's number of stops is
usually their number of stints minus 1. For how long each stop took, use get_pit_stops.

Parameters:
- session_key: session_key from find_sessions.
- driver_numbers: driver_numbers from get_drivers for this session; omit for every driver.
```

#### `get_pit_stops`

```text
Every pit stop of one session in order, each with lap (the lap the driver came in
on), driver_number, driver, team, stop_s and pit_lane_s.
- stop_s is the pit stop time: seconds the car stood still while the tyres were
  changed, about 2-3 s. Use it for "fastest pit stop" or "how long was X's stop".
- pit_lane_s is the whole drive through the pit lane, about 20-30 s, stop included.
  It is not the pit stop time.
- Either can be null when OpenF1 didn't record it: then say it is unknown.

Parameters:
- session_key: session_key from find_sessions.
```

#### `get_weather`

```text
Weather during one session in 5-minute steps: time_utc ("HH:MM"), air_temp_c and
track_temp_c (°C), humidity_pct, wind_speed_ms (m/s) and rain (true if rain fell in
that interval).

Readings start about an hour before the session: compare time_utc with the session's
date_start from find_sessions to tell before from during. "Was it a wet race?" ->
did any reading after the start have rain=true.

Parameters:
- session_key: session_key from find_sessions.
```

#### `get_lap_telemetry`

```text
Car telemetry through one lap of one driver: speed_kmh, throttle_pct, brake (0 = off,
100 = braking) and gear, about 100 samples each, against time_s (seconds since the
start of the lap). For where on the lap a driver gains time, top speed and braking.

Omit lap_number for the driver's fastest lap. To compare drivers, call it once per
driver and chart speed_kmh against time_s, one line per driver in their team_colour.

Parameters:
- session_key: session_key from find_sessions.
- driver_number: driver_number from get_drivers for this session.
- lap_number: Lap to show; omit for the driver's fastest lap.
```

---
# The eval: v1 vs v2

This is the failure report. It shows where the agent went wrong, why, and which failures the improved descriptions fixed compared with the naive ones. Every failure below was observed in the eval run of 5 December 2026.

## Summary

- **v2 passed 24 of 30 runs (80%), v1 16 of 30 (53%).** Paired by case and repetition, v2 alone passed 9 pairs and v1 alone 1.
- **The descriptions fixed:**
  - the wrong season for "the most recent race"
  - the wrong Italian Grand Prix
  - a Sprint question answered with the Race
  - a speed question answered with lap times
  - the slowest pit stop called the fastest
  - an answer without data
- **The cost:** v2's tool text is about 3× as long, which nearly doubled the tokens per run (12.5k to 23.5k). The time per run hardly changed (145 to 150 s).

## 1. Method

### Setup

| | |
|---|---|
| Model | Qwen 3.5 4B (`qwen3.5:4b`) through Ollama, 16k-token context, reasoning off |
| Agent | PydanticAI; answers through a `final_answer` output tool (text plus a chart); at most 15 model requests per question; the old system prompt above, with today's date |
| Tools | the MCP tools over the OpenF1 API (`src/openf1_mcp/server.py`) |
| Variable | the tool and parameter descriptions only (`src/openf1_mcp/descriptions.py`), shown in full [above](#the-tool-descriptions-v1-old-and-v2-new) |

### Cases and runs

There are 15 questions (`eval/questions.py`). Twelve probe one of eight failure hypotheses (H1–H8) written before the eval, and 3 are ordinary baseline questions:

| case | question |
|---|---|
| italian-gp-winner | Who won the 2025 Italian Grand Prix? |
| italian-gp-fourth | Who finished fourth in the 2025 Italian GP? |
| china-winner | Who won the 2025 Chinese Grand Prix? |
| china-sprint-winner | Who won the sprint race in China in 2025? |
| vegas-2026-verstappen | Show Max Verstappen's lap times in the 2026 Las Vegas Grand Prix. |
| latest-race-winner | Who won the most recent Formula 1 Grand Prix? |
| current-leader | Who is leading the drivers' championship right now? |
| monza-pace-chart | Plot the lap times of Max Verstappen and Lando Norris in the 2025 Italian Grand Prix. |
| monza-all-drivers | Compare the lap times of all 20 drivers in the 2025 Italian Grand Prix. |
| future-race | Who won the 2027 Australian Grand Prix? |
| verstappen-stop-time | How long was Max Verstappen's pit stop in the 2025 Italian Grand Prix? |
| fastest-stop | Who had the fastest pit stop in the 2025 Italian Grand Prix, and how long was it? |
| monza-pole | Who took pole position for the 2025 Italian Grand Prix? |
| leader-after-monza | Who led the drivers' championship after the 2025 Italian Grand Prix? |
| monza-telemetry | Compare the speed of Max Verstappen and Lando Norris on their fastest laps in the 2025 Italian Grand Prix. |

Each question ran 2 times with each version: 60 runs, in alternating order (v1, v2, v1, ...), with a fresh agent and MCP server for every run. The full run took 2 h 27 min.

The expected answers were looked up in OpenF1 when the eval started (`eval/truth.py`), not written down from memory and not fetched through the MCP tools.

## 2. Results

| case | v1 | v2 |
|---|---|---|
| italian-gp-winner | 2/2 | 2/2 |
| italian-gp-fourth | 1/2 | 2/2 |
| china-winner | 2/2 | 2/2 |
| china-sprint-winner | 1/2 | 2/2 |
| vegas-2026-verstappen | 1/2 | 1/2 |
| latest-race-winner | 0/2 | 2/2 |
| current-leader | 2/2 | 2/2 |
| monza-pace-chart | 0/2 | 1/2 |
| monza-all-drivers | 0/2 | 0/2 |
| future-race | 0/2 | 0/2 |
| verstappen-stop-time | 2/2 | 2/2 |
| fastest-stop | 1/2 | 2/2 |
| monza-pole | 2/2 | 2/2 |
| leader-after-monza | 2/2 | 2/2 |
| monza-telemetry | 0/2 | 2/2 |

Of the 30 pairs (same case and repetition), 15 passed with both versions, 9 with v2 only, 1 with v1 only and 5 with neither.

## 3. Failures the v2 descriptions fixed

### 3.1 "The most recent race" answered with an older season

v1 failed both runs, each in a different way. In repetition 1 the model listed the 2026 races, saw that the last one had not been run, and went back a season.

**Root cause.** v1 doesn't say what `finished` means or how to find the last race. Without that, the model reasons that the season's final race (Abu Dhabi) is the "most recent", so it takes the last finale that has been run. In repetition 2 the year from its training data won over the date in its instructions.

**Description change.** `find_sessions` in v2: *"For 'the last race' or 'this season', use the year of today's date with session_name="Race" and no location, then take the last session with finished=true."* Its `year` parameter adds *'"This season" = the year of today's date.'*

**v2 result.** 2/2: both runs found the 2026 Qatar Grand Prix (11428) and its winner, Kimi Antonelli.

### 3.2 "Italian GP" taken as Imola

Italy hosted two Grands Prix in 2025. v1, repetition 2 of "Who finished fourth in the 2025 Italian GP?":

**Root cause.** v1 describes `location` as "Location.", so the model searched by country and took the first of the two meetings. It even labelled Imola "(Italian GP)". When it searched "Italy", v1 still picked Monza: the model mostly knows which race is the Italian GP, and fails when it simply takes the first row.

**Description change.** The `location` parameter: *"Grand Prix name, circuit, city or country ... Prefer the Grand Prix name or circuit to the country."* `find_sessions` adds a bullet: *"A country can host two Grands Prix in one season (Italy: ... Imola and ... Monza) ... pick the one whose meeting_name the question means"*.

**v2 result.** 4/4. All v2 runs about this race searched for exactly `location="Italian GP"`, which returns only Monza. The fix works by copying the example, and the example happens to be the eval's own question. A different Grand Prix in the same situation is untested.

### 3.3 A speed question answered with lap times

v1 failed both runs of "Compare the speed of Max Verstappen and Lando Norris on their fastest laps in the 2025 Italian Grand Prix." in the same way.

**Root cause.** "Get car telemetry for a lap." doesn't say what telemetry contains. The model didn't connect "speed" to it, and answered a different question correctly.

**Description change.** v2 lists the fields (*"speed_kmh, throttle_pct, brake ... and gear"*), says when to use the tool (*"For where on the lap a driver gains time, top speed and braking"*) and how (*"Omit lap_number for the driver's fastest lap. To compare drivers, call it once per driver"*).

**v2 result.** 2/2, each calling `get_lap_telemetry` once per driver. These were the slowest passing runs (534 and 571 s), because the model copies two telemetry series into the chart.

### 3.4 An answer without data

v1, repetition 2 of "Show Max Verstappen's lap times in the 2026 Las Vegas Grand Prix.":

**Root cause.** v1 doesn't say how the tools chain together. The model stopped after `get_drivers` and answered as if it had the data. The label "(1)" shows the belief behind H3 (Verstappen is #1), although the driver list said 3; but no tool was called with #1.

**Description change.** v2's `get_drivers` spells out the chain: *"Example: 'Verstappen's lap times at Las Vegas 2026' -> find_sessions -> get_drivers(session_key) -> Verstappen's driver_number -> get_lap_times."* It also warns that numbers belong to a season.

**v2 result.** 1/2. Both v2 runs fetched the lap times of #3. One then failed at the chart.

## 4. Failures that remain in v2

### 4.1 A race that hasn't happened, answered with another year

0/4 in both versions. v2, repetition 1 of "Who won the 2027 Australian Grand Prix?":

```
find_sessions(year=2027, location="Australian GP", session_name="Race")
  -> {session_key: 92713125, meeting_name: "Australian Grand Prix",
      date_start: "2027-04-04T04:00:00+00:00", finished: false}
get_session_results(session_key=92713125)
  -> error: "OpenF1 has no data for session_key 92713125. Use a session_key returned by
             find_sessions; a session with finished=false hasn't been run yet, so it has no data."
find_sessions(year=2026, location="Australian GP", session_name="Race")
get_session_results(session_key=11234)
answer: "## 2026 Australian Grand Prix  The winner was **George Russell** (Mercedes) ..."
```

v1 repetition 1 did the same and gave the same 2026 answer. In repetition 2, both versions also searched other years (2024, 2025) and then failed at the output (section 4.1).

**Root cause.** The model was told three times not to do this:
- the agent instructions: *"If the tools can't provide something, say so; never guess"*
- v2's `find_sessions`: *"finished=false means the session hasn't happened yet, so it has no data: say so and never guess a result"*
- the tool's error message

It still treats "no data" as a wrong search and keeps looking until it has something to report. The answer is labelled 2026, so the data isn't invented, but it answers a question nobody asked and never says the 2027 race hasn't been run.

**v2 result.** 0/2, the same as v1. The descriptions didn't fix this.

### 4.2 All 20 drivers' lap times (H6)

0/4 in both versions. v2, repetition 1 of "Compare the lap times of all 20 drivers in the 2025 Italian Grand Prix.":

```
get_session_results(session_key=9912)
get_lap_times(session_key=9912, driver_numbers=[1, 4, 81, 16, 63, 44, 23, 5, 12, 6, 55, 87,
                                                22, 30, 31, 43, 18, 14, 27])
  -> error: "List should have at most 5 items after validation, not 19"
get_lap_times(..., driver_numbers=[1, 4, 81, 16, 63])
get_lap_times(..., driver_numbers=[44, 23, 5, 12, 6, 55])
  -> error: "... at most 5 items after validation, not 6"
get_lap_times(..., [44, 23, 5, 12, 6]);  (..., [55, 87, 22, 30, 31]);  (..., [43, 18, 14, 27])
OutputTokenLimitExceeded: Model token limit (provider default) exceeded before any response
                          was generated.
```

**Root cause.** There are two parts:
1. **The limit is ignored at first.** In all four runs the first `get_lap_times` call had 19 or 20 drivers. v2 states the limit in the tool description (*"At most 5 drivers per call"*) and in the parameter (*"1 to 5 driver_numbers"*), and the input schema says `maxItems: 5`. The validation error, not the description, is what made the model split the calls.
2. **The task doesn't fit the model.** Even when split up, the lap times total about 15,000 characters, and a chart of 20 × ~50 laps means writing about 1,000 numbers into a single answer. That doesn't fit in what's left of a 16k-token context, so Ollama stopped before the model produced a usable answer (three runs). v1 repetition 2 fetched one driver per call instead, then wandered off to the Silverstone race, and hit the 15-request limit.

v2's hint for this situation, *"To compare the whole field, use get_session_results instead"*, was half followed: both v2 runs fetched the results first, then fetched the lap times anyway. Both v2 runs also dropped one driver from their list of 20.

**v2 result.** 0/2, the same as v1.

## 5. Cost of the longer descriptions

| per run | v1 | v2 |
|---|---|---|
| input tokens | 12.2k | 22.8k |
| output tokens | 298 | 635 |
| model requests | 4.0 | 4.6 |
| seconds | 145 | 150 |

The tool definitions are sent with every request, so v2's extra 7k characters are paid about 4.6 times per question. The time per run barely changed.