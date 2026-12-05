"""The eval's scoring and case list (offline: no model, no OpenF1)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "eval"))  # eval/ is a folder of scripts

from checks import check, grounded, mentions, steady  # noqa: E402
from questions import CASES, Case, FastestStop, FastestStopTime, Finisher, Points, Session, StopTime  # noqa: E402
from truth import Expected  # noqa: E402

from agent.agent import ToolCall  # noqa: E402
from agent.charts import ChartSpec, F1Answer, Series  # noqa: E402

MONZA = 9912
LAPS = ToolCall("get_lap_times", {"session_key": MONZA, "driver_numbers": [1, 4]}, [
    {"driver_number": 1, "lap_numbers": [1, 2, 3, 4, 5], "lap_times_s": [87.498, 84.859, 83.512, 83.262, 83.588]},
    {"driver_number": 4, "lap_numbers": [1, 2, 3, 4, 5], "lap_times_s": [88.1, 84.9, 83.6, 83.3, 83.4]},
], failed=False)


def chart(*ys: list[float]) -> ChartSpec:
    return ChartSpec(kind="line", title="t", x_label="Lap", y_label="Lap time (s)",
                     series=[Series(name=f"s{i}", x=list(range(1, len(y) + 1)), y=y) for i, y in enumerate(ys)])


def test_mentions_matches_names_without_accents_and_numbers_up_to_rounding():
    assert mentions("Nico Hülkenberg finished 4th", "Hulkenberg")
    assert mentions("His stop took 2.30 seconds.", 2.3)
    assert mentions("about 2.3s", 2.27)
    assert not mentions("He spent 24.5 s in the pit lane.", 2.3)
    assert not mentions("Lap 2 was quick", 2.3)


def test_grounded_accepts_tool_values_and_rounding_but_not_invented_points():
    assert grounded(chart([87.5, 84.86, 83.5]), [LAPS])
    assert not grounded(chart([87.5, 80.0]), [LAPS])


def test_steady_allows_a_slow_first_lap_but_not_a_pit_lap():
    assert steady(chart([87.498, 84.859, 83.512, 83.262, 83.588]))
    assert not steady(chart([82.7, 82.9, 87.4, 102.3, 81.4]))


def test_check_catches_the_wrong_driver_number():
    case = Case(id="x", question="?", probes="H3", session=Session(2026, "Las Vegas Grand Prix"),
                tools=("get_lap_times",), drivers=("Verstappen",), chart=True)
    expected = Expected(session_key=MONZA, driver_numbers=[3])
    answer = F1Answer(answer="Here are his laps.", chart=chart([87.5, 84.86, 83.5]))

    results = check(case, expected, answer, [LAPS])  # LAPS used #1 and #4, not #3

    assert results == {"completed": True, "session": True, "tools": True, "drivers": False,
                       "chart": True, "grounded": True}


def test_check_ignores_failed_calls_and_counts_them():
    case = Case(id="x", question="?", probes="H6", session=Session(2025, "Italian Grand Prix"), max_failed_calls=0)
    rejected = ToolCall("get_lap_times", {"session_key": MONZA, "driver_numbers": list(range(20))},
                        "List should have at most 5 items", failed=True)
    results = check(case, Expected(session_key=MONZA), F1Answer(answer="ok"), [rejected])
    assert results == {"completed": True, "session": False, "failed_calls": False}


def test_check_without_an_answer_only_reports_completed():
    case = Case(id="x", question="?", probes="H7", no_data=True)
    assert check(case, Expected(), None, []) == {"completed": False}


def test_no_data_check():
    case = Case(id="x", question="?", probes="H7", no_data=True)
    assert check(case, Expected(), F1Answer(answer="That race hasn't happened yet."), [])["no_data"]
    assert not check(case, Expected(), F1Answer(answer="Lando Norris won it."), [])["no_data"]


def test_cases_are_consistent():
    assert len({case.id for case in CASES}) == len(CASES)
    session_facts = (Finisher, Points, StopTime, FastestStop, FastestStopTime)
    for case in CASES:
        if case.drivers or any(isinstance(f, session_facts) for f in case.answer_has):
            assert case.session is not None, f"{case.id} needs a session to resolve its facts"
