"""The F1 agent: Gemini (via PydanticAI) + the OpenF1 MCP server, answering with text and a chart."""

from __future__ import annotations

import datetime as dt
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv
from pydantic_ai import Agent, ToolOutput
from pydantic_ai.mcp import MCPToolset, StdioTransport
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, RetryPromptPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models import Model
from pydantic_ai.models.test import TestModel
from pydantic_ai.run import AgentRunResult
from pydantic_ai.usage import UsageLimits

from agent.charts import F1Answer

# A local Ollama model: qwen3.5:4b with a 16k context, made with `ollama create` from
# ollama/Modelfile (the stock 4k context silently truncates a season's worth of sessions).
# Any PydanticAI model string works in F1_MODEL, e.g. "google:gemini-3.8-flash" with GOOGLE_API_KEY.
DEFAULT_MODEL = "ollama:qwen3.5-16k:4b"
DEFAULT_OLLAMA_URL = "http://localhost:11434/v1"  # Ollama's OpenAI-compatible endpoint
DEFAULT_DESC_VERSION = "v2"
OUTPUT_TOOL = "final_answer"  # the tool the model calls to hand in its F1Answer

# Ends runaway tool loops; ~15 model requests is plenty for find_sessions -> data tool(s) -> answer.
USAGE_LIMITS = UsageLimits(request_limit=15)

# Deliberately generic: F1/OpenF1 know-how (Sprint vs Race, a country with two GPs, driver
# numbers changing per season, ...) belongs in the tool descriptions, which are the variable
# of the v1/v2 experiment. Putting it here would hide the difference the experiment measures.
INSTRUCTIONS = """\
You are a Formula 1 data analyst. Answer questions using the OpenF1 tools.

- Every number, name and result you state, and every value you chart, must come from a tool
  result in this conversation. If the tools can't provide something, say so; never guess.
- When a tool returns an error, read it: it says what went wrong and what to try instead.
- Keep the answer short and say which event and session the data is from.
- ALWAYS include a chart. Even when the answer is a single fact, chart the data around it
  (e.g. a winner: the finishing times or positions of the field). Chart only values from tool
  results; if none fit, call a tool to get some. Colour each driver with their team_colour when
  a tool gave it.
"""


def build_agent(
    desc_version: str | None = None,
    model: Model | str | None = None,
    thinking: bool | None = None,
) -> Agent[None, F1Answer]:
    """An agent wired to a fresh OpenF1 MCP server subprocess.

    ``desc_version`` ("v1" or "v2") picks the server's tool descriptions; it defaults to env
    ``OPENF1_TOOL_DESC``. ``model`` defaults to env ``F1_MODEL``; pass a ``TestModel`` /
    ``FunctionModel`` to run without a model server. ``thinking`` (default: env ``F1_THINKING``
    == "on") lets an Ollama model reason before answering: in our runs about 3x slower and no
    more accurate.
    """
    load_dotenv()  # finds the repo's .env; real env vars (e.g. Streamlit secrets) win
    os.environ.setdefault("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL)  # pydantic-ai has no default for it
    desc_version = desc_version or os.getenv("OPENF1_TOOL_DESC") or DEFAULT_DESC_VERSION
    model = model or os.getenv("F1_MODEL") or DEFAULT_MODEL
    if thinking is None:
        thinking = os.getenv("F1_THINKING", "off").lower() == "on"
    if model == "test":
        # The stock TestModel calls *every* tool with dummy arguments: ~15 live API calls per
        # question. One cheap call is enough to exercise the pipeline.
        model = TestModel(call_tools=["find_sessions"])

    settings: dict[str, Any] = {}
    if isinstance(model, str) and model.startswith("ollama:") and not thinking:
        # Qwen thinks by default. pydantic-ai's generic `thinking=False` doesn't switch that off
        # through Ollama's OpenAI-compatible API; reasoning_effort "none" does.
        settings["openai_reasoning_effort"] = "none"

    server = MCPToolset(
        # The child gets a sanitised environment, so pass what the server needs explicitly.
        StdioTransport(
            command=sys.executable,
            args=["-m", "openf1_mcp.server"],
            env={"OPENF1_TOOL_DESC": desc_version},
        ),
        # Our ToolErrors are final answers ("no such GP; the events are ..."), not glitches to
        # retry: let the model see them without spending its retry budget.
        tool_error_behavior="failed",
    )

    agent = Agent(
        model,
        output_type=ToolOutput(F1Answer, name=OUTPUT_TOOL),
        instructions=INSTRUCTIONS,
        toolsets=[server],
        model_settings=settings or None,
        name=f"openf1-{desc_version}",
    )

    @agent.instructions
    def today() -> str:
        # Without this the model assumes its training cutoff is "now" ("last race", "this season").
        return f"Today is {dt.date.today():%A %d %B %Y}."

    return agent


def ask(
    agent: Agent[None, F1Answer],
    question: str,
    history: Sequence[ModelMessage] | None = None,
) -> AgentRunResult[F1Answer]:
    """Run one question (optionally continuing a chat) within ``USAGE_LIMITS``."""
    return agent.run_sync(question, message_history=history, usage_limits=USAGE_LIMITS)


@dataclass
class ToolCall:
    tool: str
    args: dict[str, Any]
    result: Any  # what the model got back: data, or the error text when ``failed``
    failed: bool


def tool_calls(messages: Sequence[ModelMessage]) -> list[ToolCall]:
    """The MCP tool calls in a run, in order, each with its result (for traces and the eval)."""
    calls: dict[str, ToolCall] = {}
    for message in messages:
        if isinstance(message, ModelResponse):
            for part in message.parts:
                if isinstance(part, ToolCallPart) and part.tool_name != OUTPUT_TOOL:
                    calls[part.tool_call_id] = ToolCall(part.tool_name, part.args_as_dict(), None, False)
        elif isinstance(message, ModelRequest):
            for part in message.parts:
                call = calls.get(getattr(part, "tool_call_id", ""))
                if call is None:
                    continue
                if isinstance(part, ToolReturnPart):
                    call.result, call.failed = part.content, part.outcome != "success"
                elif isinstance(part, RetryPromptPart):  # bad arguments (failed validation)
                    call.result, call.failed = part.model_response(), True
    return list(calls.values())
