"""Run the eval cases with v1 and v2 tool descriptions and write one JSON line per run.

    .venv/bin/python eval/run_eval.py                       # every case, v1 and v2, 2 reps each
    .venv/bin/python eval/run_eval.py --desc v1 --reps 1 --cases china-winner,fastest-stop
    .venv/bin/python eval/summarize.py                      # pass-rate tables of the newest run

Runs are interleaved (rep 1: case 1 v1, case 1 v2, case 2 v1, ...), so a slow model server or
an OpenF1 outage hits both versions alike. Each run gets a fresh agent and MCP server, like a
question in the app. Output goes to eval/runs/<start time>.jsonl, one line per run, written as
it goes so an interrupted eval keeps what it did.

OpenF1 refuses anonymous requests while a live F1 session runs. The eval then won't start (the
ground truth lookup fails), and a run whose tools hit that wall is marked infra_error and left
out of the pass rates, like a run that couldn't reach the model.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")  # before pydantic_ai is imported

from dotenv import load_dotenv  # noqa: E402
from pydantic_ai import capture_run_messages  # noqa: E402
from pydantic_ai.exceptions import (  # noqa: E402
    ModelContextWindowExceededError, UnexpectedModelBehavior, UsageLimitExceeded, UserError,
)

from agent.agent import DEFAULT_MODEL, ask, build_agent, tool_calls  # noqa: E402
from checks import check  # noqa: E402
from openf1_mcp.descriptions import DESCRIPTIONS  # noqa: E402
from openf1_mcp.http_client import OpenF1Client, OpenF1Error  # noqa: E402
from questions import CASES, Case  # noqa: E402
from truth import Expected, Truth  # noqa: E402

RUNS_DIR = Path(__file__).parent / "runs"

# The model's own doing: they count as a failed run. Anything else (model server down,
# timeouts, ...) is an infrastructure error and is left out of the pass rates.
MODEL_FAILURES = (UsageLimitExceeded, UnexpectedModelBehavior, ModelContextWindowExceededError)
OPENF1_DOWN = "OpenF1 is unavailable right now"  # the server's ToolError for OpenF1Error
MAX_INFRA_ERRORS_IN_A_ROW = 3
RATE_WINDOW_S = 60  # OpenF1 allows 30 requests per sliding minute


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--desc", nargs="+", choices=sorted(DESCRIPTIONS), default=sorted(DESCRIPTIONS),
                        help="description versions to run (default: all)")
    parser.add_argument("--reps", type=int, default=2, help="runs per case and version (default 2)")
    parser.add_argument("--cases", help="comma-separated case ids (default: all)")
    parser.add_argument("--model", help="PydanticAI model string (default: env F1_MODEL)")
    parser.add_argument("--think", action="store_true", help="let the model reason first")
    parser.add_argument("--pause", type=float, default=0, help="seconds between runs, for rate-limited hosted models")
    args = parser.parse_args()

    load_dotenv()
    model = args.model or os.getenv("F1_MODEL") or DEFAULT_MODEL
    cases = _select(args.cases, parser)

    print(f"Looking up the ground truth of {len(cases)} cases in OpenF1 ...", flush=True)
    try:
        expected = asyncio.run(_resolve(cases))
    except (OpenF1Error, LookupError) as exc:
        parser.exit(1, f"error: couldn't look up the ground truth: {exc}\n"
                       "(OpenF1 refuses anonymous requests during live F1 sessions; try after the session.)\n")
    # The lookup spends OpenF1's per-minute budget, which the MCP subprocesses' own rate
    # limiters can't see: without this pause the first run waits out a 429 and looks slow.
    print(f"Waiting {RATE_WINDOW_S} s for OpenF1's per-minute limit to reset ...", flush=True)
    time.sleep(RATE_WINDOW_S)

    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"{dt.datetime.now():%Y%m%d-%H%M%S}.jsonl"
    plan = [(rep, case, desc) for rep in range(1, args.reps + 1) for case in cases for desc in args.desc]
    infra_in_a_row = 0
    print(f"{len(plan)} runs with {model}, writing {out}", flush=True)

    with out.open("w") as f:
        for i, (rep, case, desc) in enumerate(plan, 1):
            if i > 1 and args.pause:
                time.sleep(args.pause)
            try:
                record = run_one(case, expected[case.id], desc, rep, model, args.think)
            except UserError as exc:  # misconfigured, e.g. Gemini without GOOGLE_API_KEY
                parser.exit(2, f"error: {exc}\n")
            f.write(json.dumps(record, default=str) + "\n")
            f.flush()
            print(f"[{i}/{len(plan)}] {_outcome(record)} {desc} {case.id} (rep {rep}, "
                  f"{record['seconds']} s, {len(record['tool_calls'])} tool calls)", flush=True)

            infra_in_a_row = infra_in_a_row + 1 if record["infra_error"] else 0
            if infra_in_a_row >= MAX_INFRA_ERRORS_IN_A_ROW:
                print(f"Stopping: {infra_in_a_row} infrastructure errors in a row; last: {record['error']}",
                      file=sys.stderr)
                break

    print(f"\nDone. Summarize with: .venv/bin/python eval/summarize.py {out}")


def run_one(case: Case, expected: Expected, desc: str, rep: int, model: str, think: bool) -> dict[str, Any]:
    agent = build_agent(desc, model, thinking=think or None)
    started = dt.datetime.now(dt.UTC)
    clock = time.perf_counter()
    answer, usage, error, infra = None, None, None, False

    with capture_run_messages() as messages:
        try:
            result = ask(agent, case.question)
            answer, usage = result.output, result.usage
            messages = result.all_messages()
        except UserError:
            raise
        except MODEL_FAILURES as exc:
            error = f"{type(exc).__name__}: {exc}"
        except Exception as exc:  # noqa: BLE001: anything else is the infrastructure's fault
            error, infra = f"{type(exc).__name__}: {exc}", True

    calls = tool_calls(messages)
    infra = infra or any(c.failed and OPENF1_DOWN in str(c.result) for c in calls)
    checks = check(case, expected, answer, calls)
    return {
        "case": case.id,
        "probes": case.probes,
        "desc": desc,
        "rep": rep,
        "model": model,
        "started": started.isoformat(timespec="seconds"),
        "seconds": round(time.perf_counter() - clock, 1),
        "question": case.question,
        "expected": dataclasses.asdict(expected),
        "answer": answer.answer if answer else None,
        "chart": answer.chart.model_dump() if answer and answer.chart else None,
        "tool_calls": [dataclasses.asdict(c) for c in calls],
        "usage": {
            "requests": usage.requests, "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
        } if usage else None,
        "error": error,
        "infra_error": infra,
        "checks": checks,
        "passed": not infra and all(checks.values()),
    }


async def _resolve(cases: list[Case]) -> dict[str, Expected]:
    async with OpenF1Client() as client:
        truth = Truth(client)
        return {case.id: await truth.expect(case) for case in cases}


def _select(ids: str | None, parser: argparse.ArgumentParser) -> list[Case]:
    if not ids:
        return CASES
    by_id = {case.id: case for case in CASES}
    unknown = [i for i in ids.split(",") if i not in by_id]
    if unknown:
        parser.error(f"unknown case(s) {', '.join(unknown)}; known: {', '.join(by_id)}")
    return [by_id[i] for i in ids.split(",")]


def _outcome(record: dict[str, Any]) -> str:
    if record["infra_error"]:
        return "INFRA"
    if record["passed"]:
        return "pass "
    return "FAIL " + ",".join(name for name, ok in record["checks"].items() if not ok)


if __name__ == "__main__":
    main()
