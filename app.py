"""Chat UI for the F1 agent.

    streamlit run app.py

The model defaults to a local Ollama one (F1_MODEL in .env). Settings can also come from the
app's secrets on Streamlit Cloud: Streamlit exports top-level secrets as environment variables.
"""

import json
import os
import time
from dataclasses import dataclass, field

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")  # before pydantic_ai is imported

import streamlit as st  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from pydantic_ai.exceptions import (  # noqa: E402
    AgentRunError, ModelConnectionError, ModelNotFoundError, ModelQuotaExceededError, ModelRateLimitError,
    ModelUnavailableError, UsageLimitExceeded, UserError,
)

from agent import F1Answer, ToolCall, ask, build_agent, to_plotly, tool_calls  # noqa: E402
from agent.agent import DEFAULT_DESC_VERSION, DEFAULT_MODEL  # noqa: E402

EXAMPLES = [
    "Which races were held in Italy in 2025?",
    "When is the next race?",
    "Who won the 2025 Italian Grand Prix?",
]
DESCRIPTIONS = {"v2": "v2 · improved", "v1": "v1 · naive"}


@dataclass
class Turn:
    question: str
    answer: F1Answer | None = None
    calls: list[ToolCall] = field(default_factory=list)
    error: str | None = None
    meta: str = ""  # "v2 · google:gemini-3.8-flash · 3 model requests · 4.2 s"


load_dotenv()
st.set_page_config(page_title="F1 data chat", page_icon="🏎️")
# Every rerun re-executes this file and redefines Turn, so never isinstance-check a stored Turn:
# a divider is stored as a plain str instead.
st.session_state.setdefault("turns", [])    # what's on screen: Turn, or str for a divider
st.session_state.setdefault("history", [])  # what the model sees: pydantic-ai messages


def start_new_conversation(reason: str) -> None:
    st.session_state.history = []
    st.session_state.turns.append(reason)


def on_desc_change() -> None:
    # Earlier answers (and their tool results) would help the other version, so the
    # comparison is only fair from a clean context. The old turns stay on screen.
    start_new_conversation(f"Switched to {DESCRIPTIONS[st.session_state.desc]} tool descriptions · new conversation")


with st.sidebar:
    st.header("Settings")
    desc_version = st.segmented_control(
        "Tool descriptions", list(DESCRIPTIONS), format_func=DESCRIPTIONS.get, required=True,
        default=os.getenv("OPENF1_TOOL_DESC") or DEFAULT_DESC_VERSION, key="desc", on_change=on_desc_change,
        help="The MCP tools are identical; only the descriptions the model reads differ.",
    )
    model = st.text_input(
        "Model", value=os.getenv("F1_MODEL") or DEFAULT_MODEL,
        help="PydanticAI model string. `test` runs a fake model that needs no API key.",
    ).strip()
    if st.button("New chat", icon=":material/add_comment:", width="stretch"):
        st.session_state.turns = []
        st.session_state.history = []
        st.rerun()
    st.caption("Data: [OpenF1](https://openf1.org) (2023 onwards) through an MCP server.")


def render(turn: Turn, index: int) -> None:
    with st.chat_message("user"):
        st.markdown(turn.question)
    with st.chat_message("assistant"):
        if turn.error:
            st.error(turn.error)
        if turn.answer:
            st.markdown(turn.answer.answer)
            if turn.answer.chart:
                st.plotly_chart(to_plotly(turn.answer.chart), key=f"chart-{index}")
        if turn.calls:
            failed = sum(call.failed for call in turn.calls)
            label = f"{len(turn.calls)} tool call{'s' * (len(turn.calls) != 1)}" + (f" · {failed} failed" if failed else "")
            with st.expander(label, icon=":material/build:"):
                for i, call in enumerate(turn.calls, 1):
                    st.markdown(f"**{i}. `{call.tool}`**" + (" · failed" if call.failed else ""))
                    st.code(json.dumps(call.args, ensure_ascii=False), language="json")
                    if call.failed:
                        st.error(str(call.result))
                    else:
                        st.json(call.result, expanded=False)
        st.caption(turn.meta)


def run_turn(question: str) -> Turn:
    turn = Turn(question)
    started = time.perf_counter()
    with st.status("Looking it up…") as status:
        try:
            # A fresh agent (and MCP server subprocess) per question: sharing one between
            # browser sessions would share its subprocess across threads and event loops.
            agent = build_agent(desc_version, model)
            result = ask(agent, question, st.session_state.history)
        except UserError as exc:  # misconfigured, e.g. a cloud model without its API key
            turn.error = (f"The agent isn't configured: {exc}\n\nCheck `.env` (or the app's secrets on "
                          "Streamlit Cloud), or set the model to `test` to try the UI without a model.")
        except ModelConnectionError:
            turn.error = "Can't reach the model server. Check your internet connection."
            if model.startswith("ollama:"):
                turn.error = (f"Can't reach Ollama at `{os.environ.get('OLLAMA_BASE_URL')}`. "
                              "Is it running? Start it with `ollama serve`.")
        except ModelNotFoundError:
            name = model.removeprefix("ollama:")
            turn.error = f"The model `{name}` isn't available. For Ollama, download it with `ollama pull {name}`."
            if name == DEFAULT_MODEL.removeprefix("ollama:"):  # our 16k variant: built locally, not pulled
                turn.error = ("The local model isn't set up yet. Run `ollama pull qwen3.5:4b`, then "
                              f"`ollama create {name} -f ollama/Modelfile` in the project folder.")
        except (ModelRateLimitError, ModelQuotaExceededError) as exc:
            turn.error = f"The model's rate limit or quota was hit; wait a minute and try again. ({exc})"
        except ModelUnavailableError as exc:  # e.g. Gemini's 503 "high demand", usually brief
            turn.error = f"The model is overloaded right now; try again shortly or pick another one. ({exc})"
        except UsageLimitExceeded:
            turn.error = "The agent needed too many steps for this question and was stopped. Try asking more specifically."
        except AgentRunError as exc:
            turn.error = f"The agent failed: {type(exc).__name__}: {exc}"
        else:
            st.session_state.history = result.all_messages()
            turn.answer = result.output
            turn.calls = tool_calls(result.new_messages())
            requests = result.usage.requests
        status.update(state="error" if turn.error else "complete")

    parts = [desc_version, model]
    if turn.answer:
        parts.append(f"{requests} model request{'s' * (requests != 1)}")
    turn.meta = " · ".join(parts + [f"{time.perf_counter() - started:.1f} s"])
    return turn


st.title("🏎️ F1 data chat")
st.caption("Ask about Formula 1 races, results and lap data from 2023 on.")

for index, turn in enumerate(st.session_state.turns):
    if isinstance(turn, str):
        st.divider()
        st.caption(turn)
    else:
        render(turn, index)

question = st.chat_input("Ask about F1…")

examples = st.empty()
if not st.session_state.turns:
    with examples.container():
        st.caption("Try one of these:")
        for example in EXAMPLES:
            if st.button(example, key=f"example-{example}"):
                question = example

if question:
    examples.empty()
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        new_turn = run_turn(question)
    st.session_state.turns.append(new_turn)
    st.rerun()  # redraw from session state, so this turn looks like all the others
