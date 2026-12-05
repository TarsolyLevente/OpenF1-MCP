"""Agent wiring with a scripted model instead of Gemini: no API key, but the MCP server is real
(it runs as a subprocess and queries the live OpenF1 API)."""

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent.agent import OUTPUT_TOOL, ask, build_agent, tool_calls
from openf1_mcp.descriptions import DESCRIPTIONS


def test_desc_version_reaches_the_server_subprocess():
    """OPENF1_TOOL_DESC has to cross into the MCP child process; this needs no OpenF1 call."""
    seen: dict[str, str | None] = {}

    def answer_at_once(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.update({t.name: t.description for t in info.function_tools})
        return ModelResponse(parts=[ToolCallPart(OUTPUT_TOOL, {"answer": "ok"})])

    for version in ("v1", "v2"):
        ask(build_agent(version, FunctionModel(answer_at_once)), "anything")
        assert seen["find_sessions"] == DESCRIPTIONS[version]["find_sessions"].description
        assert seen["get_pit_stops"] == DESCRIPTIONS[version]["get_pit_stops"].description


def scripted(*find_sessions_calls: dict) -> FunctionModel:
    """A model that makes the given find_sessions calls in turn, then answers with the last result."""
    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        assert "find_sessions" in [t.name for t in info.function_tools]
        returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        if len(returns) < len(find_sessions_calls):
            return ModelResponse(parts=[ToolCallPart("find_sessions", find_sessions_calls[len(returns)])])
        last = returns[-1]
        text = f"session {last.content[0]['session_key']}" if last.outcome == "success" else "no such GP"
        return ModelResponse(parts=[ToolCallPart(OUTPUT_TOOL, {"answer": text})])
    return FunctionModel(respond)


def test_agent_calls_the_mcp_server_and_answers():
    agent = build_agent("v2", scripted({"year": 2025, "location": "Monza", "session_name": "Race"}))

    result = ask(agent, "When was the 2025 Italian GP?")

    assert result.output.answer == "session 9912"
    assert result.output.chart is None
    [call] = tool_calls(result.all_messages())  # the output tool isn't part of the trace
    assert (call.tool, call.failed) == ("find_sessions", False)
    assert call.result[0]["meeting_name"] == "Italian Grand Prix"


def test_tool_error_reaches_the_model_instead_of_crashing_the_run():
    agent = build_agent("v2", scripted(
        {"year": 2025, "location": "Atlantis"},
        {"year": 2025, "location": "Monza", "session_name": "Race"},
    ))

    result = ask(agent, "Who won in Atlantis?")

    failed, retried = tool_calls(result.all_messages())
    assert failed.failed and "Atlantis" in failed.result and "Italian Grand Prix" in failed.result
    assert not retried.failed
    assert result.output.answer == "session 9912"
