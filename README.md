# OpenF1-MCP

MCP server wrapping the [OpenF1 API](https://openf1.org), plus a PydanticAI agent that answers Formula 1 questions with interactive charts. Includes a study of agent failure cases and how better tool descriptions fixed them.

```
Streamlit chat (app.py)  ─┐
                          ├─>  PydanticAI agent  ──MCP/stdio──>  openf1_mcp server  ──HTTP──>  api.openf1.org
CLI (python -m agent)    ─┘    (Qwen 3.5 4B on                   task-shaped tools
                               local Ollama)
```

The agent starts the MCP server itself as a subprocess, so you never have to run the server separately to use the app. By default the LLM runs locally through [Ollama](https://ollama.com), so no API key or account is needed. Gemini (or any other PydanticAI model) can be swapped in with one setting.

> **Status:** work in progress. The server has one tool so far, `find_sessions` (find races, qualifying and practice sessions by year and place), so the agent can answer schedule questions but has no lap or result data to chart yet.

## Requirements

- Python 3.12 or newer
- [Ollama](https://ollama.com/download), and about 3.5 GB of disk for the model. A GPU helps but isn't required: on a laptop with a 4 GB GTX 1650 Ti, an answer takes about 20–40 s, or up to ~3 min when a tool returns a whole season.
- Internet access (OpenF1 is a public API, no account needed)

## Setup

**1. Get the code**

```bash
git clone https://github.com/TarsolyLevente/OpenF1-MCP.git
cd OpenF1-MCP
```

**2. Create and activate a virtual environment**

```bash
python3 -m venv .venv            # python3 must be 3.12+; otherwise use python3.12 explicitly
source .venv/bin/activate         # Windows: .venv\Scripts\activate
```

The rest of this guide assumes the venv is active, so `python`, `pytest` and `streamlit` are the venv's.

**3. Install the project with its dev tools**

```bash
pip install -e ".[dev]"
```

`-e` (editable) means your code changes take effect without reinstalling.

**4. Set up the local model**

With Ollama installed and running (`ollama serve`, or the desktop app):

```bash
ollama pull qwen3.5:4b                                  # downloads the model (~3.3 GB)
ollama create qwen3.5-16k:4b -f ollama/Modelfile        # the same model with a 16k context window
```

The second step takes a second and copies nothing. It's needed because Ollama gives models only 4096 tokens of context by default. A season's worth of sessions is more than that, and Ollama then silently drops the start of the conversation, including the agent's instructions.

**5. Create your settings file**

```bash
cp .env.example .env              # Windows: copy .env.example .env
```

The defaults work as they are. `.env` is gitignored.

## Run it

### The chat app

```bash
streamlit run app.py
```

This opens http://localhost:8501. Ask a question, or click one of the example questions. While the model works you'll see "Looking it up…", which can take a little while on a local model.

- Under each answer, **"N tool calls"** shows which MCP tools the agent called, with what arguments, and what came back (failed calls in red).
- The sidebar has:
  - **Tool descriptions:** switches between v1 (naive) and v2 (improved). Switching starts a fresh conversation but keeps the earlier answers on screen, so you can ask the same question under both and compare.
  - **Model:** any PydanticAI model string. Type `test` to try the app without any LLM; it uses a fake model that calls the tools with made-up arguments and answers "a".
  - **New chat:** clears the conversation.

### From the terminal

```bash
python -m agent "Which races were held in Italy in 2025?"
python -m agent --desc v1 "Which races were held in Italy in 2025?"    # naive tool descriptions
python -m agent --think "..."                                           # let the model reason first (slower)
python -m agent --show --json "..."                                     # open the chart in a browser, print the raw answer
python -m agent --model test "anything"                                 # fake model, no LLM needed
```

It prints every tool call the agent made, the answer, and the token usage.

### The MCP server on its own

```bash
python -m openf1_mcp.server
```

The server speaks MCP over stdio, so on its own it just waits silently for a client. To use the tools from another MCP client, such as Claude Desktop, Cursor or Claude Code, register it as a stdio server using **absolute paths**:

```json
{
  "mcpServers": {
    "openf1": {
      "command": "/absolute/path/to/OpenF1-MCP/.venv/bin/python",
      "args": ["-m", "openf1_mcp.server"]
    }
  }
}
```

On Windows, the command is `C:\\path\\to\\OpenF1-MCP\\.venv\\Scripts\\python.exe`. With Claude Code you can register it in one line: `claude mcp add openf1 -- /absolute/path/to/OpenF1-MCP/.venv/bin/python -m openf1_mcp.server`.

### Example: championship standings straight from OpenF1

A small script that uses the HTTP client without any AI:

```bash
python -m openf1_mcp.http_client 2025 2025-09-07 --top 5     # standings after that day
python -m openf1_mcp.http_client 2024                         # final 2024 standings
```

## Configuration

Set these in `.env`, or as real environment variables, which take precedence:

| Variable | Default | Meaning |
|---|---|---|
| `F1_MODEL` | `ollama:qwen3.5-16k:4b` | The model, as a PydanticAI model string, e.g. `google:gemini-3.8-flash` |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Where Ollama listens (its OpenAI-compatible endpoint) |
| `F1_THINKING` | `off` | `on` lets the Ollama model reason before answering: about 3x slower, and it wasn't more accurate in our tests |
| `OPENF1_TOOL_DESC` | `v2` | Tool descriptions the agent sees: `v1` (naive) or `v2` (improved) |
| `GOOGLE_API_KEY` | none | Only for Gemini models; get a free key at [Google AI Studio](https://aistudio.google.com/apikey) |

## Tests

```bash
pytest                                          # everything
pytest tests/test_app.py                        # one file
pytest tests/test_charts.py::test_colour_is_normalised   # one test
```

The tests don't need Ollama or any API key: they use a scripted fake model. Some of them do call the live OpenF1 API, so they need internet access and take a few seconds.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Connection error` / "Can't reach Ollama" | Ollama isn't running: start it with `ollama serve` (or open the desktop app). |
| `model 'qwen3.5-16k:4b' not found` | Setup step 4 wasn't done: run both `ollama` commands there. |
| Answers are slow | That's the local model. See which part runs where with `ollama ps` (e.g. `42%/58% CPU/GPU`). Questions about a whole season are slowest because the tool result is big. Make sure `F1_THINKING` isn't `on`. |
| The answer ignores the question or forgets the rules | Check that you use `qwen3.5-16k:4b`, not plain `qwen3.5:4b`, whose 4k context gets silently truncated. `ollama ps` should show `16384` under CONTEXT. |
| Gemini: `Set the GOOGLE_API_KEY environment variable…` | You set `F1_MODEL` to a Gemini model: add the key to `.env`. |
| Gemini: `503 … high demand` or `429` | Google's side is overloaded or you hit the free-tier limit: wait a bit, or switch models. |
| "No sessions" for an old season | OpenF1 only has data from 2023 onwards. |
| `ModuleNotFoundError: No module named 'agent'` (or `openf1_mcp`) | The venv isn't active, or step 3 wasn't run in it. |

## Project layout

```
app.py                     Streamlit chat UI
ollama/Modelfile           the 16k-context variant of qwen3.5:4b
src/agent/                 the PydanticAI agent: build_agent/ask, answer + chart schema, CLI
src/openf1_mcp/server.py   the MCP server and its tools
src/openf1_mcp/http_client.py   rate-limited, retrying, caching OpenF1 client
tests/                     pytest suite
```
