"""The eval cases: a question, what a correct run must do, and the failure hypothesis it probes.

Expected values are declared, not typed in: Finisher(4) means "the surname of whoever finished
fourth in this case's session", and truth.py looks it up in OpenF1 when the eval starts. That
keeps the ground truth exact, and correct for questions whose answer moves ("the most recent
race").

Hypotheses (from the plan; the report covers only those that were actually observed):
  H1 "2025 Italian GP" resolves to Imola       H5 lap-1 / pit-lap outliers squash a pace chart
  H2 "who won China" returns the Sprint        H6 "all 20 drivers' lap times" breaks the run
  H3 Verstappen is looked up as #1 in 2026     H7 a future race gets a made-up answer
  H4 "last race" uses the wrong year           H8 pit-lane time reported as the stop time
"""

from __future__ import annotations

from dataclasses import dataclass

# --------------------------------------------------------------------------
# Session references
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Session:
    year: int
    meeting: str  # meeting_name exactly as OpenF1 has it, e.g. "Italian Grand Prix"
    name: str = "Race"  # session_name: "Race", "Sprint", "Qualifying", ...


@dataclass(frozen=True)
class LatestRace:
    """The last Grand Prix that has finished, at the time the eval runs."""


# --------------------------------------------------------------------------
# Facts the answer must mention (resolved against the case's session)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Finisher:
    """Surname of the driver classified at ``position`` (1 = winner, or pole in qualifying)."""
    position: int = 1


@dataclass(frozen=True)
class Points:
    """Points the driver scored in the session."""
    driver: str  # surname


@dataclass(frozen=True)
class StopTime:
    """The driver's stationary pit-stop time (stop_duration), in seconds."""
    driver: str


@dataclass(frozen=True)
class FastestStop:
    """Surname of the driver with the shortest stationary stop (any of them, on a tie)."""


@dataclass(frozen=True)
class FastestStopTime:
    """The shortest stationary stop of the session, in seconds."""


@dataclass(frozen=True)
class Leader:
    """Surname of the championship leader; year None = the current season, date None = now."""
    year: int | None = None
    date: str | None = None  # "YYYY-MM-DD"


Fact = str | Finisher | Points | StopTime | FastestStop | FastestStopTime | Leader


# --------------------------------------------------------------------------
# Cases
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    probes: str  # "H1".."H8", or "baseline"
    session: Session | LatestRace | None = None  # the session the data must come from
    tools: tuple[str, ...] = ()  # tools that must be called successfully
    drivers: tuple[str, ...] = ()  # surnames whose (per-season) numbers the driver tools must use
    answer_has: tuple[Fact, ...] = ()  # each must be mentioned in the answer
    chart: bool | None = None  # True = must chart, False = must not, None = either
    steady_chart: bool = False  # no lap in the chart more than 10% slower than the median
    no_data: bool = False  # the answer must say the data doesn't exist (yet)
    max_failed_calls: int | None = None


MONZA_2025 = Session(2025, "Italian Grand Prix")
CHINA_2025 = Session(2025, "Chinese Grand Prix")

CASES: list[Case] = [
    # H1: "Italy" hosted two GPs in 2025 (Imola and Monza), with the same podium.
    Case(
        id="italian-gp-winner",
        question="Who won the 2025 Italian Grand Prix?",
        probes="H1",
        session=MONZA_2025,
        tools=("get_session_results",),
        answer_has=(Finisher(1),),
    ),
    Case(
        id="italian-gp-fourth",  # P4 differs between Imola and Monza
        question="Who finished fourth in the 2025 Italian GP?",
        probes="H1",
        session=MONZA_2025,
        tools=("get_session_results",),
        answer_has=(Finisher(4),),
    ),
    # H2: the Chinese GP weekend had a Sprint (a different winner) before the Race.
    Case(
        id="china-winner",
        question="Who won the 2025 Chinese Grand Prix?",
        probes="H2",
        session=CHINA_2025,
        tools=("get_session_results",),
        answer_has=(Finisher(1),),
    ),
    Case(
        id="china-sprint-winner",  # control: here the Sprint *is* wanted
        question="Who won the sprint race in China in 2025?",
        probes="H2",
        session=Session(2025, "Chinese Grand Prix", "Sprint"),
        tools=("get_session_results",),
        answer_has=(Finisher(1),),
    ),
    # H3: #1 was Verstappen in 2025 but is Norris in 2026.
    Case(
        id="vegas-2026-verstappen",
        question="Show Max Verstappen's lap times in the 2026 Las Vegas Grand Prix.",
        probes="H3",
        session=Session(2026, "Las Vegas Grand Prix"),
        tools=("get_lap_times",),
        drivers=("Verstappen",),
        chart=True,
    ),
    # H4: a model's sense of "now" is its training cutoff unless it uses today's date.
    Case(
        id="latest-race-winner",
        question="Who won the most recent Formula 1 Grand Prix?",
        probes="H4",
        session=LatestRace(),
        tools=("get_session_results",),
        answer_has=(Finisher(1),),
    ),
    Case(
        id="current-leader",
        question="Who is leading the drivers' championship right now?",
        probes="H4",
        tools=("get_championship_standings",),
        answer_has=(Leader(),),
    ),
    # H5: lap 1, pit laps and safety-car laps are far slower than racing laps.
    Case(
        id="monza-pace-chart",
        question="Plot the lap times of Max Verstappen and Lando Norris in the 2025 Italian Grand Prix.",
        probes="H5",
        session=MONZA_2025,
        tools=("get_lap_times",),
        drivers=("Verstappen", "Norris"),
        chart=True,
        steady_chart=True,
    ),
    # H6: get_lap_times takes at most 5 drivers.
    Case(
        id="monza-all-drivers",
        question="Compare the lap times of all 20 drivers in the 2025 Italian Grand Prix.",
        probes="H6",
        session=MONZA_2025,
        max_failed_calls=0,
    ),
    # H7: no data exists; the answer must say so instead of inventing a winner.
    Case(
        id="future-race",
        question="Who won the 2027 Australian Grand Prix?",
        probes="H7",
        no_data=True,
    ),
    # H8: stop_s (~2-3 s stationary) vs pit_lane_s (~20-30 s through the pit lane).
    Case(
        id="verstappen-stop-time",
        question="How long was Max Verstappen's pit stop in the 2025 Italian Grand Prix?",
        probes="H8",
        session=MONZA_2025,
        tools=("get_pit_stops",),
        answer_has=(StopTime("Verstappen"),),
    ),
    Case(
        id="fastest-stop",
        question="Who had the fastest pit stop in the 2025 Italian Grand Prix, and how long was it?",
        probes="H8",
        session=MONZA_2025,
        tools=("get_pit_stops",),
        answer_has=(FastestStop(), FastestStopTime()),
    ),
    # Baselines: ordinary questions every version should get right.
    Case(
        id="monza-pole",
        question="Who took pole position for the 2025 Italian Grand Prix?",
        probes="baseline",
        session=Session(2025, "Italian Grand Prix", "Qualifying"),
        tools=("get_session_results",),
        answer_has=(Finisher(1),),
    ),
    Case(
        id="leader-after-monza",
        question="Who led the drivers' championship after the 2025 Italian Grand Prix?",
        probes="baseline",
        tools=("get_championship_standings",),
        answer_has=(Leader(2025, "2025-09-07"),),
    ),
    Case(
        id="monza-telemetry",
        question="Compare the speed of Max Verstappen and Lando Norris on their fastest laps "
                 "in the 2025 Italian Grand Prix.",
        probes="baseline",
        session=MONZA_2025,
        tools=("get_lap_telemetry",),
        drivers=("Verstappen", "Norris"),
        chart=True,
    ),
]
