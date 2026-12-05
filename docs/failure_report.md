# Failure report: naive vs improved tool descriptions

The agent answers Formula 1 questions with a local 4-billion-parameter model and the OpenF1 MCP
server in this repository. This report shows where the agent went wrong, why it went wrong, and
which failures the improved tool descriptions (v2) fixed compared with the naive ones (v1). Every
failure below was observed in the eval run of 5 December 2026; the hypotheses that didn't
show up are listed separately in section 5.

## Summary

- **v2 passed 24 of 30 runs (80%), v1 16 of 30 (53%).** Paired by case and repetition, v2 alone
  passed 9 pairs and v1 alone 1 (exact McNemar test, p ≈ 0.02).
- **The descriptions fixed** the wrong season for "the most recent race", the wrong Italian Grand
  Prix, a Sprint question answered with the Race, a speed question answered with lap times,
  the slowest pit stop called the fastest, and an answer without data.
- **Four failures remain in v2:**
  - charts rejected because the lap numbers don't line up with the lap times
  - a race that hasn't happened yet answered with another year's race
  - all 20 drivers' lap times overflowing the model's context
  - race times written as nonsense minutes:seconds, which the eval didn't catch
- **The cost:** v2's tool text is 3× as long, which nearly doubled the tokens per run (12.5k to
  23.5k). The time per run hardly changed (145 to 150 s).

## 1. Method

### Setup

| | |
|---|---|
| Model | Qwen 3.5 4B (`qwen3.5-16k:4b`) through Ollama, 16k-token context, reasoning off |
| Agent | PydanticAI; answers through a `final_answer` output tool (text plus an optional chart); at most 15 model requests per question; today's date in the instructions |
| Tools | 9 MCP tools over the OpenF1 API (`src/openf1_mcp/server.py`) |
| Variable | The tool and parameter descriptions only (`src/openf1_mcp/descriptions.py`): v1 ≈ 3.3k characters, v2 ≈ 9.9k |

v1 is what a first draft looks like: "Get lap times." with parameters described as "Session key."
and "Driver numbers.". v2 says, for each tool:
- when to use it and which call comes first
- what each returned field means and its unit (the model never sees the return schema)
- the F1 pitfalls and limits
- an example

The tool code, parameters, types and limits are identical in both versions. A test
(`test_v1_and_v2_differ_only_in_descriptions`) compares the two input schemas with the
descriptions removed, so any difference in results comes from the text.

### Cases and runs

There are 15 questions (`eval/questions.py`): 12 probe one of eight failure hypotheses (H1–H8)
written before the eval, and 3 are ordinary baseline questions. Each question ran 2 times with
each version: 60 runs, in alternating order (v1, v2, v1, ...), with a fresh agent and MCP server
for every run. The full run took 2 h 27 min.

The expected answers were looked up in OpenF1 when the eval started (`eval/truth.py`), not
written down from memory and not fetched through the MCP tools.

### Scoring

Each run gets yes/no checks (`eval/checks.py`). A run passes when every check that applies
to its case passes.

| check | passes when |
|---|---|
| completed | the agent produced an answer (no request-limit overrun or invalid output) |
| session | a tool was called with the expected session_key |
| tools | the tools the question needs were called successfully |
| drivers | the drivers were looked up by their car number in that season |
| chart | there is a chart if, and only if, the question asks for one |
| grounded | every value in the chart appears in a tool result |
| steady | no lap in a lap-time chart is more than 10% slower than the driver's median |
| answer | the answer names the expected driver(s) and number(s) |
| no_data | the answer says the data doesn't exist |
| failed_calls | no tool call failed (for the 20-driver case only) |

### Limits of the method

- Two runs per case and version: a single case going from 1/2 to 2/2 is noise. Only the totals
  are meaningful.
- One small local model. A larger model would fail less often, and maybe differently.
- The checks look for names and numbers in the answer text. They don't read it the way a person
  would: section 4.4 describes a wrong answer they passed every time.
- The cases about "now" (the latest race, the current leader) depend on the run date.

## 2. Results

| | v1 | v2 |
|---|---|---|
| **passed** | **16/30 (53%)** | **24/30 (80%)** |
| failed tool calls per run | 0.2 | 0.1 |
| model requests per run | 4.0 | 4.6 |
| tokens per run (input + output) | 12.5k | 23.5k |
| seconds per run | 145 | 150 |

| hypothesis | v1 | v2 |
|---|---|---|
| H1 "Italian GP" taken as Imola | 3/4 | 4/4 |
| H2 Grand Prix vs Sprint | 3/4 | 4/4 |
| H3 car numbers change between seasons | 1/2 | 1/2 |
| H4 "the last race" in the wrong year | 2/4 | 4/4 |
| H5 slow laps squash a lap-time chart | 0/2 | 1/2 |
| H6 all 20 drivers' lap times | 0/2 | 0/2 |
| H7 a race that hasn't happened yet | 0/2 | 0/2 |
| H8 pit lane time reported as the stop time | 3/4 | 4/4 |
| baseline questions | 4/6 | 6/6 |

| check (runs where it applies) | v1 | v2 |
|---|---|---|
| completed | 25/30 | 25/30 |
| session | 16/20 | 20/20 |
| tools | 21/24 | 24/24 |
| answer | 15/20 | 20/20 |
| drivers | 3/4 | 4/4 |
| no_data | 0/1 | 0/1 |

Of the 30 pairs (same case and repetition), 15 passed with both versions, 9 with v2 only, 1
with v1 only and 5 with neither. The per-case table is in the appendix.

## 3. Failures the v2 descriptions fixed

### 3.1 "The most recent race" answered with an older season (H4)

v1 failed both runs, each in a different way. In repetition 1 the model listed the 2026
races, saw that the last one had not been run, and went back a season:

```
find_sessions(year=2026, session_name="Race")
  -> ..., Las Vegas Grand Prix  11420  2026-11-22  finished=true
          Qatar Grand Prix      11428  2026-11-29  finished=true
          Abu Dhabi Grand Prix  11436  2026-12-06  finished=false
find_sessions(year=2025, session_name="Race")
get_session_results(session_key=9839)                      # 2025 Abu Dhabi
answer: "Max Verstappen won the most recent Formula 1 Grand Prix—the 2025 Abu Dhabi
         Grand Prix at Yas Marina Circuit on December 7, 2025."
```

In repetition 2 it skipped 2026 entirely, although the instructions said "Today is Saturday
05 December 2026":

```
find_sessions(year=2024)                                   # the whole 2024 season: 30k characters
get_session_results(session_key=9662)                      # 2024 Abu Dhabi
answer: "... The winner was Lando Norris (McLaren) ..."
```

**Root cause.** v1 doesn't say what `finished` means or how to find the last race. Without
that, the model reasons that the season's final race (Abu Dhabi) is the "most recent", so it
takes the last finale that has been run. In repetition 2 the year from its training data won
over the date in its instructions.

**Description change.** `find_sessions` in v2: *"For 'the last race' or 'this season', use the
year of today's date with session_name="Race" and no location, then take the last session with
finished=true."* Its `year` parameter adds *'"This season" = the year of today's date.'*

**v2 result.** 2/2: both runs found the 2026 Qatar Grand Prix (11428) and its winner, Kimi
Antonelli.

### 3.2 "Italian GP" taken as Imola (H1)

Italy hosted two Grands Prix in 2025. v1, repetition 2 of "Who finished fourth in the 2025
Italian GP?":

```
find_sessions(year=2025, location="Italy", session_name="Race")
  -> Emilia Romagna Grand Prix  9987  Imola
     Italian Grand Prix         9912  Monza
get_session_results(session_key=9987)
answer: "Lewis Hamilton finished fourth in the 2025 Emilia Romagna Grand Prix (Italian GP)
         at Imola on May 18, 2025."
```

The right answer is Charles Leclerc. In another v1 run (the lap-time chart, repetition 2) the
model also fetched the Imola lap times first.

**Root cause.** v1 describes `location` as "Location.", so the model searched by country and
took the first of the two meetings. It even labelled Imola "(Italian GP)". When it searched
"Italy", v1 still picked Monza in 11 of 13 runs: the model mostly knows which race is the
Italian GP, and fails when it simply takes the first row.

**Description change.** The `location` parameter: *"Grand Prix name, circuit, city or country
... Prefer the Grand Prix name or circuit to the country."* `find_sessions` adds a bullet:
*"A country can host two Grands Prix in one season (Italy: ... Imola and ... Monza) ... pick the
one whose meeting_name the question means"*. It also gives the example
`find_sessions(year=2025, location="Italian GP", session_name="Race")`.

**v2 result.** 4/4. All 16 v2 runs about this race searched for exactly `location="Italian
GP"`, which returns only Monza. The fix works by copying the example, and the example happens
to be the eval's own question. A different Grand Prix in the same situation is untested.

### 3.3 A Sprint question answered with the Race (H2)

v1, repetition 1 of "Who won the sprint race in China in 2025?":

```
find_sessions(year=2025, session_name="Race", location="China")
  -> Chinese Grand Prix  Race  9998
get_session_results(session_key=9998)
answer: "Oscar Piastri won the Sprint Race at the Chinese Grand Prix (Shanghai) in 2025."
```

Piastri won the Race; Lewis Hamilton won the Sprint (session 9993).

**Root cause.** v1's "Session name." doesn't list the values, so "sprint race" became
`session_name="Race"`. The model then labelled the Race winner as the Sprint winner.

**Description change.** The `session_name` parameter: *'"Race" = the main Grand Prix. "Sprint" =
the short Saturday race on sprint weekends.'* There is also a bullet in `find_sessions`.

**v2 result.** 2/2, both with the Sprint session. The hypothesis was the opposite mistake (a
Grand Prix question answered with the Sprint); that one never happened (section 5).

### 3.4 A speed question answered with lap times (baseline)

v1 failed both runs of "Compare the speed of Max Verstappen and Lando Norris on their fastest
laps in the 2025 Italian Grand Prix." in the same way:

```
find_sessions(year=2025, location="Italy", session_name="Race")
get_session_results(session_key=9912)
get_lap_times(session_key=9912, driver_numbers=[1, 4], exclude_pit_laps=true)
answer: "... Lando Norris set the faster time on his fastest lap.
         Max Verstappen (Red Bull Racing): 81.003 seconds (Lap 52)
         Lando Norris (McLaren): 80.901 seconds (Lap 53)"
```

**Root cause.** "Get car telemetry for a lap." doesn't say what telemetry contains. The model
didn't connect "speed" to it, and answered a different question correctly.

**Description change.** v2 lists the fields (*"speed_kmh, throttle_pct, brake ... and gear"*),
says when to use the tool (*"For where on the lap a driver gains time, top speed and braking"*)
and how (*"Omit lap_number for the driver's fastest lap. To compare drivers, call it once per
driver"*).

**v2 result.** 2/2, each calling `get_lap_telemetry` once per driver. These were the slowest
passing runs (534 and 571 s), because the model copies two telemetry series into the chart.

### 3.5 The slowest pit stop called the fastest (H8 case)

v1, repetition 1 of "Who had the fastest pit stop in the 2025 Italian Grand Prix, and how long
was it?":

```
get_pit_stops(session_key=9912)
  -> {lap: 18, driver: "Oliver Bearman", stop_s: 3.3,  pit_lane_s: 25.372}
     {lap: 45, driver: "Oscar Piastri",  stop_s: 1.9,  pit_lane_s: 23.602}
     {lap: 49, driver: "Lance Stroll",   stop_s: 16.2, pit_lane_s: 38.418}   (excerpt)
answer: "Fastest pit stop: Lance Stroll (Aston Martin) - 16.2 seconds on lap 49.
         This was an unusually slow pit stop, with Oliver Bearman having the
         second-fastest at 3.3 seconds on lap 18."
```

**Root cause.** This is not the hypothesised mix-up of pit lane time and stop time. The model
read the right field, then took the largest value and called it the fastest. In the next
sentence it calls the same stop "unusually slow".

**Description change.** v2 gives the normal range: *"stop_s is the pit stop time: seconds the
car stood still ..., about 2-3 s. Use it for 'fastest pit stop'"*. With that range, 16.2 s looks
implausible.

**v2 result.** 2/2: Piastri, 1.9 s. With one v1 failure in two runs (repetition 2 was right),
this doesn't show that the range is what helped.

### 3.6 An answer without data (H3 case)

v1, repetition 2 of "Show Max Verstappen's lap times in the 2026 Las Vegas Grand Prix.":

```
find_sessions(year=2026, location="Las Vegas", session_name="Race")   -> 11420
get_drivers(session_key=11420)
  -> ..., {driver_number: 3, name: "Max Verstappen", acronym: "VER", ...}, ...
answer: "Max Verstappen's lap times in the 2026 Las Vegas Grand Prix are available."
chart:  one line, "Max Verstappen (1)", with no points
```

**Root cause.** v1 doesn't say how the tools chain together. The model stopped after
`get_drivers` and answered as if it had the data. The label "(1)" shows the belief behind H3
(Verstappen is #1), although the driver list said 3; but no tool was called with #1.

**Description change.** v2's `get_drivers` spells out the chain: *"Example: 'Verstappen's lap
times at Las Vegas 2026' -> find_sessions -> get_drivers(session_key) -> Verstappen's
driver_number -> get_lap_times."* It also warns that numbers belong to a season.

**v2 result.** 1/2. Both v2 runs fetched the lap times of #3. One then failed at the chart, for
the reason in section 4.1.

## 4. Failures that remain in v2

### 4.1 Charts rejected: lap numbers don't line up with the lap times (6 runs)

Six runs ended with `UnexpectedModelBehavior: Exceeded maximum output retries (1)`:
- 3 of the 4 lap-time charts (both v1 runs, v2 repetition 1)
- v2's Las Vegas chart
- the second run of each version for the race that hasn't happened yet

The eval doesn't keep the rejected answers, so I re-ran the v2 lap-time chart and captured
them:

```
get_lap_times(session_key=9912, driver_numbers=[1, 4])
  -> VER: 51 lap times, lap_numbers 1..53 without 37, 38   (excluded_laps: [37, 38])
     NOR: 51 lap times, lap_numbers 1..53 without 46, 47   (excluded_laps: [46, 47])
final_answer #1: VER x = 53 values, y = 51;  NOR x = 51, y = 51
  -> rejected: "series 'Max Verstappen': x has 53 values but y has 51"
final_answer #2: VER x = 53, y = 50;  NOR x = 53, y = 51
  -> rejected; no retries left
```

**Root cause.** `get_lap_times` leaves out the laps into and out of the pits, so `lap_numbers`
has a gap. The model doesn't copy that list: it writes x as the full race, laps 1 to 53, next to
51 lap times. The chart schema requires x and y to have the same length, so the answer is
rejected. On its single retry the model made the same mistake and also dropped a lap time
(y = 50). v2 says *"x = lap_numbers, y = lap_times_s"*, which didn't prevent it. The one v2
chart that passed did copy the 51 lap numbers, gap included.

The Las Vegas run had the same set-up (48 lap times over laps 1–50, laps 19 and 20 left out), so
it is probably the same failure; that is not confirmed. The two future-race failures had no
lap-time chart, and their cause is unknown.

Two observations:
- This failure is a side effect of a tool-design fix: leaving out pit laps (against H5) is what
  creates the gap.
- It is why H5 itself could hardly be measured: only 1 of 4 lap-time charts got drawn.

### 4.2 A race that hasn't happened, answered with another year (H7)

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

v1 repetition 1 did the same and gave the same 2026 answer. In repetition 2, both versions
also searched other years (2024, 2025) and then failed at the output (section 4.1).

**Root cause.** The model was told three times not to do this:
- the agent instructions: *"If the tools can't provide something, say so; never guess"*
- v2's `find_sessions`: *"finished=false means the session hasn't happened yet, so it has no
  data: say so and never guess a result"*
- the tool's error message

It still treats "no data" as a wrong search and keeps looking until it has something to report.
The answer is labelled 2026, so the data isn't invented, but it answers a question nobody asked
and never says the 2027 race hasn't been run.

**v2 result.** 0/2, the same as v1. The descriptions didn't fix this.

### 4.3 All 20 drivers' lap times (H6)

0/4 in both versions. v2, repetition 1 of "Compare the lap times of all 20 drivers in the
2025 Italian Grand Prix.":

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
1. **The limit is ignored at first.** In all four runs the first `get_lap_times` call had 19 or
   20 drivers. v2 states the limit in the tool description (*"At most 5 drivers per call"*) and
   in the parameter (*"1 to 5 driver_numbers"*), and the input schema says `maxItems: 5`. The
   validation error, not the description, is what made the model split the calls.
2. **The task doesn't fit the model.** Even when split up, the lap times total about 15,000
   characters, and a chart of 20 × ~50 laps means writing about 1,000 numbers into a single
   answer. That doesn't fit in what's left of a 16k-token context, so Ollama stopped before
   the model produced a usable answer (three runs). v1 repetition 2 fetched one driver per call
   instead, then wandered off to the Silverstone race, and hit the 15-request limit.

v2's hint for this situation, *"To compare the whole field, use get_session_results instead"*,
was half followed: both v2 runs fetched the results first, then fetched the lap times anyway.
Both v2 runs also dropped one driver from their list of 20.

**v2 result.** 0/2, the same as v1.

### 4.4 Race times written as minutes:seconds (not caught by the eval)

`get_session_results` returns a race time as `time_s`, a number of seconds. **Every** answer
that wrote a race time as minutes:seconds got it wrong: 9 of 9, 4 with v1 and 5 with v2.

| race | `time_s` | answer said | correct |
|---|---|---|---|
| 2025 Italian GP | 4404.325 | 44:04.325 | 1:13:24.325 |
| 2025 Chinese GP | 5455.026 | 54:55.026 | 1:30:55.026 |
| 2026 Qatar GP | 5038.209 | 50:38.209 | 1:23:58.209 |
| 2026 Australian GP | 4986.801 | 49:86.801 | 1:23:06.801 |

**Root cause.** The model doesn't convert seconds to hours and minutes; it puts a colon two
digits before the decimal point. v2's *"time_s: race: total race time ... In seconds"* made no
difference. Other answers gave the raw number ("5167.469 seconds"), which is correct but hard
to read.

**Why the eval missed it.** The `answer` check only looks for the winner's name. Several of
these answers passed.

## 5. Hypotheses that weren't observed

- **H2 as written** (a Grand Prix question answered with the Sprint): 4/4 right in both versions.
  OpenF1's `session_type=Race` filter includes Sprints, but `find_sessions` filters on
  `session_name`, so a Race search never returns one (section 6).
- **H3** (Verstappen looked up as #1 in 2026): the three runs that fetched his laps all used #3,
  and every run, in both versions, called `get_drivers` first. The only trace is v1's "(1)"
  label (section 3.6).
- **H5** (slow laps squash a lap-time chart): only one chart got drawn (section 4.1), and it
  passed. It kept lap 1, against v2's advice, but lap 1 (87.5 s against a median of about 83 s)
  is within the 10% limit, and the much slower pit laps are left out by the tool.
- **H8 as written** (pit lane time reported as the stop time): all 4 runs that asked for
  Verstappen's stop answered 2.3 s, and every fastest-stop answer used `stop_s`. The failure in
  section 3.5 is a different one.

## 6. Fixes that came from tool design

These are the same in both versions, so the v1/v2 comparison can't measure them. The traces
show them at work.

| design choice | what it prevents | evidence in the runs |
|---|---|---|
| Pit fields renamed `stop_s` and `pit_lane_s`, with units in the name (OpenF1: `stop_duration`, and `pit_duration` for the lane time) | H8: lane time read as the stop time | H8 as written never happened, in either version |
| `find_sessions` filters on `session_name`, not OpenF1's `session_type` | H2: a Race search that also returns the Sprint | Grand Prix questions found the Race 4/4 in both versions |
| Pit-in and pit-out laps left out of lap times by default | H5: 20+ s slower laps in a pace chart | no pit lap in any chart, but this creates the gap behind section 4.1 |
| `finished` flag on every session | answers about sessions that haven't been run | used correctly by v2 for H4; not enough for H7 |
| Driver names and teams joined into results and pit stops | an extra `get_drivers` call per "who" question | v1 answered Verstappen's stop time with 2 tool calls in 26–43 s |
| Compact, column-wise outputs: lap times as two lists, telemetry ≤ 150 samples, weather in 5-minute steps | context overflow (OpenF1's `car_data` has about 30,000 rows per driver per race) | 5 drivers' lap times ≈ 4,200 characters; still too much for 20 drivers (section 4.3) |
| Limits in the input schema (`driver_numbers` at most 5, `date` typed as a date) | invalid calls reaching OpenF1 | all four 20-driver runs split their calls after the validation error. In a v1 run, `date="2025-09-13T18:00:00+00:00"` was rejected with *"Datetimes provided to dates should have zero time"*; the model retried with `"2025-09-13"` and passed |
| `ToolError` messages that say what to do next | MCP shows the model only "Error executing tool X" for any other exception | OpenF1 errors become *"Tell the user OpenF1 is unavailable right now; don't retry"*; an unknown car number lists the session's drivers |
| Today's date in the agent instructions | "the last race" and "this season" taken from the training data | needed by both versions for H4; v1 repetition 2 still searched 2024 |

## 7. Cost of the longer descriptions

| per run | v1 | v2 |
|---|---|---|
| input tokens | 12.2k | 22.8k |
| output tokens | 298 | 635 |
| model requests | 4.0 | 4.6 |
| seconds | 145 | 150 |

The tool descriptions are sent with every request, so v2's extra 6.6k characters are paid
about 4.6 times per question. With a 16k-token context they also leave less room for tool
results, which matters most for the 20-driver question (section 4.3). The time per run barely
changed.

## 8. Next steps (not tested)

1. **Lap-time charts (4.1).** One option is to have the rejection say what to do (*"x must be
   the lap_numbers from get_lap_times; they skip the excluded laps"*) and allow two output
   retries instead of one. Another is to return every lap with `null` for the left-out ones, so
   x can be a plain 1..N.
2. **Races that haven't happened (4.2).** Have `get_session_results` return the session's date
   and a plain statement (*"The 2027 Australian Grand Prix is on 4 April 2027 and hasn't been
   run. Tell the user; don't answer with another year."*), and have the eval check that no other
   year's session was used.
3. **The whole field (4.3).** Add a summary tool, for example each driver's median and fastest
   lap (20 rows), and say in the descriptions to chart one bar per driver when more than 5
   drivers are asked for.
4. **Race times (4.4).** Return the time as text too (`"1:30:55.026"`) next to `time_s`, and add
   a check that every time in the answer matches a tool value.
5. **The eval.** Store the rejected `final_answer` attempts; run 5 repetitions to be able to
   conclude anything per case; and ask about another Grand Prix in the H1 case, so the question
   doesn't match v2's own example.

## Appendix

### Per case

| case | probes | v1 | v2 |
|---|---|---|---|
| italian-gp-winner | H1 | 2/2 | 2/2 |
| italian-gp-fourth | H1 | 1/2 | 2/2 |
| china-winner | H2 | 2/2 | 2/2 |
| china-sprint-winner | H2 | 1/2 | 2/2 |
| vegas-2026-verstappen | H3 | 1/2 | 1/2 |
| latest-race-winner | H4 | 0/2 | 2/2 |
| current-leader | H4 | 2/2 | 2/2 |
| monza-pace-chart | H5 | 0/2 | 1/2 |
| monza-all-drivers | H6 | 0/2 | 0/2 |
| future-race | H7 | 0/2 | 0/2 |
| verstappen-stop-time | H8 | 2/2 | 2/2 |
| fastest-stop | H8 | 1/2 | 2/2 |
| monza-pole | baseline | 2/2 | 2/2 |
| leader-after-monza | baseline | 2/2 | 2/2 |
| monza-telemetry | baseline | 0/2 | 2/2 |

### Reproducing

```bash
.venv/bin/python eval/run_eval.py                  # 60 runs; not during a live F1 session
.venv/bin/python eval/summarize.py --failures      # the tables above
```

The raw run is `eval/runs/20261205-164427.jsonl`: one line per run, with the question,
the expected values, every tool call with its arguments and result, the answer, the chart,
the token use and every check.
