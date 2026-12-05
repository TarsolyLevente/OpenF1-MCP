"""Markdown tables comparing the description versions in one or more eval runs.

    .venv/bin/python eval/summarize.py                          # the newest file in eval/runs/
    .venv/bin/python eval/summarize.py eval/runs/A.jsonl eval/runs/B.jsonl
    .venv/bin/python eval/summarize.py --failures               # also list every failed run

Runs marked infra_error (model server unreachable, OpenF1 closed during a live session) are
left out of every rate and counted separately.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

RUNS_DIR = Path(__file__).parent / "runs"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("files", nargs="*", type=Path, help="JSONL files from run_eval.py (default: the newest)")
    parser.add_argument("--failures", action="store_true", help="list every failed run")
    args = parser.parse_args()

    files = args.files or sorted(RUNS_DIR.glob("*.jsonl"))[-1:]
    if not files:
        parser.exit(1, f"error: no runs in {RUNS_DIR}; run eval/run_eval.py first\n")
    records = [json.loads(line) for path in files for line in path.read_text().splitlines() if line.strip()]
    runs = [r for r in records if not r["infra_error"]]
    descs = sorted({r["desc"] for r in records})
    models = sorted({r["model"] for r in records})

    print(f"# Eval: {', '.join(p.name for p in files)}\n")
    print(f"Model: {', '.join(models)}. {len(runs)} scored runs", end="")
    infra = len(records) - len(runs)
    print(f"; {infra} left out for infrastructure errors." if infra else ".")

    print("\n## Overall\n")
    _table(
        ["", "passed", "failed tool calls / run", "model requests / run", "tokens / run", "seconds / run"],
        [[desc, *_overall([r for r in runs if r["desc"] == desc])] for desc in descs],
    )

    print("\n## Per case\n")
    cases = list(dict.fromkeys(r["case"] for r in records))
    probes = {r["case"]: r["probes"] for r in records}
    _table(
        ["case", "probes", *descs],
        [[case, probes[case], *(_rate([r["passed"] for r in runs if r["case"] == case and r["desc"] == d])
                                for d in descs)] for case in cases],
    )

    print("\n## Per hypothesis\n")
    _table(
        ["probes", *descs],
        [[p, *(_rate([r["passed"] for r in runs if r["probes"] == p and r["desc"] == d]) for d in descs)]
         for p in sorted(set(probes.values()), key=_hypothesis_order)],
    )

    print("\n## Per check (runs where it applies)\n")
    by_check: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for r in runs:
        for name, ok in r["checks"].items():
            by_check[name, r["desc"]].append(ok)
    names = list(dict.fromkeys(name for name, _ in by_check))
    _table(["check", *descs], [[name, *(_rate(by_check[name, d]) for d in descs)] for name in names])

    if args.failures:
        print("\n## Failed runs\n")
        _table(
            ["desc", "case", "rep", "failed checks", "error"],
            [[r["desc"], r["case"], r["rep"], ", ".join(n for n, ok in r["checks"].items() if not ok),
              (r["error"] or "")[:80]] for r in runs if not r["passed"]],
        )


def _overall(runs: list[dict[str, Any]]) -> list[str]:
    if not runs:
        return ["–"] * 5
    def mean(values: list[float]) -> str:
        return f"{statistics.mean(values):.1f}" if values else "–"
    used = [r["usage"] for r in runs if r["usage"]]
    return [
        _rate([r["passed"] for r in runs]),
        mean([sum(c["failed"] for c in r["tool_calls"]) for r in runs]),
        mean([u["requests"] for u in used]),
        f"{statistics.mean(u['input_tokens'] + u['output_tokens'] for u in used):.0f}" if used else "–",
        mean([r["seconds"] for r in runs]),
    ]


def _rate(outcomes: list[bool]) -> str:
    if not outcomes:
        return "–"
    passed = sum(outcomes)
    return f"{passed}/{len(outcomes)} ({passed / len(outcomes):.0%})"


def _hypothesis_order(probe: str) -> tuple[int, str]:
    return (probe == "baseline", probe)


def _table(header: list[str], rows: list[list[Any]]) -> None:
    print("| " + " | ".join(header) + " |")
    print("|" + "|".join("---" for _ in header) + "|")
    for row in rows:
        print("| " + " | ".join(str(cell) for cell in row) + " |")


if __name__ == "__main__":
    main()
