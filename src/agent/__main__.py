"""Ask the F1 agent one question from the terminal and see which tools it called.

    python -m agent "Who won the 2025 Italian GP?"
    python -m agent --desc v1 --show "Compare Norris and Piastri's lap times at Monza 2025"
"""

import argparse
import json
import os

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")  # before pydantic_ai is imported

from pydantic_ai.exceptions import AgentRunError, UserError  # noqa: E402

from agent.agent import ask, build_agent, tool_calls  # noqa: E402
from agent.charts import to_plotly  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m agent", description=__doc__.split("\n")[0])
    parser.add_argument("question")
    parser.add_argument("--desc", choices=["v1", "v2"], help="tool descriptions (default: env OPENF1_TOOL_DESC or v2)")
    parser.add_argument("--model", help="PydanticAI model string (default: env F1_MODEL)")
    parser.add_argument("--think", action="store_true", help="let the model reason first (slower; default: env F1_THINKING)")
    parser.add_argument("--show", action="store_true", help="open the chart in the browser")
    parser.add_argument("--json", action="store_true", help="print the full F1Answer as JSON")
    args = parser.parse_args()

    try:
        agent = build_agent(args.desc, args.model, thinking=True if args.think else None)
        result = ask(agent, args.question)
    except UserError as exc:  # misconfigured, e.g. Gemini without GOOGLE_API_KEY
        parser.exit(2, f"error: {exc}\n")
    except AgentRunError as exc:  # usage limit hit, model kept producing invalid output, ...
        parser.exit(1, f"agent failed: {type(exc).__name__}: {exc}\n")

    print("Tool calls:")
    for i, call in enumerate(tool_calls(result.all_messages()), 1):
        arguments = ", ".join(f"{k}={v!r}" for k, v in call.args.items())
        if call.failed:
            outcome = f"FAILED: {call.result}"
        elif isinstance(call.result, list):
            outcome = f"{len(call.result)} rows"
        else:
            outcome = str(call.result)[:120]
        print(f"  {i}. {call.tool}({arguments}) -> {outcome}")

    answer = result.output
    print(f"\n{answer.answer}\n")
    if answer.chart:
        chart = answer.chart
        names = ", ".join(s.name for s in chart.series)
        points = sum(len(s.y) for s in chart.series)
        print(f"Chart: {chart.kind} {chart.title!r}: {names} ({points} points)")
        if args.show:
            to_plotly(chart).show()
    if args.json:
        print(json.dumps(answer.model_dump(), indent=2))

    usage = result.usage
    model_name = getattr(agent.model, "model_name", agent.model)
    print(f"\n[{agent.name} · {model_name} · {usage.requests} requests · "
          f"{usage.input_tokens} in / {usage.output_tokens} out tokens]")


if __name__ == "__main__":
    main()
