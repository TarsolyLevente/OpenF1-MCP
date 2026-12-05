"""The Streamlit app, run headless with AppTest. The `test` model needs no API key, but its
tool call goes to the live OpenF1 API through the real MCP server subprocess."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = Path(__file__).parent.parent / "app.py"


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.setenv("F1_MODEL", "test")  # real env vars win over .env
    monkeypatch.setenv("OPENF1_TOOL_DESC", "v2")
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()
    assert not at.exception
    return at


def test_question_gets_answer_and_tool_trace(app: AppTest):
    assert len(app.button) == 4  # New chat + 3 examples

    app.chat_input[0].set_value("Which races were in 2023?").run()

    assert not app.exception and not app.error
    assert [m.name for m in app.chat_message] == ["user", "assistant"]
    assert app.expander[0].label == "1 tool call"  # TestModel calls find_sessions once
    assert app.chat_message[1].caption[0].value.startswith("v2 · test · 2 model requests")
    assert len(app.session_state.history) > 0
    assert len(app.button) == 1  # examples are gone


def test_missing_api_key_is_explained(app: AppTest, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    app.sidebar.text_input[0].set_value("google:gemini-3.8-flash").run()

    app.chat_input[0].set_value("Who won?").run()

    assert "GOOGLE_API_KEY" in app.error[0].value
    assert app.session_state.history == []


def test_switching_descriptions_starts_a_clean_context(app: AppTest):
    app.chat_input[0].set_value("Which races were in 2023?").run()
    assert app.session_state.history

    app.sidebar.segmented_control[0].set_value("v1").run()

    assert app.session_state.history == []
    assert any("Switched to v1 · naive" in c.value for c in app.caption)
    assert [m.name for m in app.chat_message] == ["user", "assistant"]  # old turn still shown
