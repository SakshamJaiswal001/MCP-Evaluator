# MCP Evaluator

**An agent that tests other MCP servers, writes its own test cases, and scores them against a baseline. Every score traces back to raw evidence.**

Built for lablab.ai **Agent Stack 48** (Track 2: Tools & Toolkits for AI Agents).

> 🎥 **Demo video:** _add link here_  
> 🖼️ **Screenshots:** see [`docs/`](docs/) _(add 2 to 3 images: workspace, report, inspector)_

---

## The problem

Developers ship MCP servers with no systematic way to verify them. Tools return wrong data, change output between identical calls, respond slowly, or fail with unhelpful errors. This is usually discovered only after an agent built on top of the server misbehaves.

## What it does

Drop in an MCP server (a URL, a local command, or a `.py` / `.js` file) and talk to the agent:

1. It **connects** and discovers the server's tools and schemas.
2. It **asks what matters**: which tools are essential, what the server is for, the minimum score it must reach, and any answers you know are correct.
3. It **writes its own test cases** from the tool descriptions and schemas.
4. It **runs them**, saving the raw outputs.
5. A **deterministic evaluator** compares actual against expected, scores five categories, and flags PASS / WARNING / FAIL against your baseline.
6. You get a **report** where every failure opens to expected vs actual, the exact input sent, and the raw server output.

## Key ideas

- **No LLM judges correctness.** The LLM only turns your words into parameters and writes test probes. Whether an output is right is decided by plain, repeatable checks. Execution (`engine.py`) and evaluation (`evaluator.py`) are separate, so you can re-score saved outputs without calling the server again.
- **Agent-written tests never invent answers.** The agent can write tests like "a valid call returns something" or "bad input is rejected". It cannot attach an expected value it made up. Those tests are labelled **Agent** everywhere. Exact accuracy checks come only from answers *you* provide.
- **Honest scoring.** If a category was not measured (usually accuracy, when no expected answer was given), the report says what share of your weighting the score covers and calls it an upper bound. Unmeasured categories never inflate the score.
- **Baseline you control, or the agent decides.** Give a minimum score, or say "you decide" and the agent picks one from how you describe the stakes and explains why. Below the minimum is WARNING, far below is FAIL.
- **Read-only by default.** Tools whose names look like write actions (delete, send, pay, and so on) are never called.
- **Safe with your secrets.** Servers under test run with an isolated environment, so they cannot read your API key. See [Security](#security).

## Architecture

```mermaid
flowchart LR
    U[User: link / command / file] --> A[Agent chat]
    A -->|asks questions, sets baseline,<br/>writes test cases| C[Evaluation config]
    C --> E[engine.py<br/>connect, discover, execute]
    E -->|raw outputs| R[(raw results)]
    R --> V[evaluator.py<br/>deterministic checks + scoring]
    V --> P[Report + History]
    E <-->|MCP over stdio / HTTP / SSE| S[(Target MCP server)]
```

| Stage | What happens | Where |
|---|---|---|
| 1. User → Agent | You provide the server and requirements | `Chat`, `agent.py` |
| 2. Parameterisation | Weights, thresholds, baseline, test cases | `agent.py`, `llm.py` |
| 3. Agent → MCP | Connect, discover tools, execute, then compare and score | `engine.py`, `evaluator.py` |
| 4. Agent → User | Score, pass/fail, discrepancies, suggested fixes | React dashboard, `report.py` |

## Scoring

Score out of 100, weights configurable:

| Category | Default weight | What is measured |
|---|---|---|
| Accuracy | 35 | Exact matches against expected values **you** supply |
| Reliability | 25 | Invalid inputs return clear errors instead of crashing |
| Functionality | 20 | Mandatory tools present, well described, and working |
| Efficiency | 10 | Response time against your target |
| Consistency | 10 | Repeated identical requests return identical output |

`score = Σ weight × performance` over the categories that were actually measured.

**Flags**
- **PASS**: all tests pass and every threshold is met.
- **WARNING**: partial failures, slow responses, a category below target, an unmeasured category, or a score below your minimum.
- **FAIL**: a mandatory tool is missing, the server is unreachable, a safety rule was violated, or the score is below the fail line.

## Dashboard

React + Vite frontend served by Flask.

- **Overview**: chat with the agent, target server card, baseline bands
- **MCP servers**: discovered tools, schemas, safety policy
- **Test suites**: edit weights, thresholds, baseline, mandatory tools and test cases, then run
- **Evaluations**: live execution while tests run, then the full report with a discrepancy inspector
- **History**: every run saved, with side-by-side comparison and JSON / HTML export

## Quick start

Requires **Python 3.10+**. Node.js is **not** required, because the built dashboard is included in `frontend/dist`.

```powershell
git clone https://github.com/SakshamJaiswal001/MCP-Evaluator.git
cd MCP-Evaluator
pip install -r requirements.txt
```

Add your Groq key (free at [console.groq.com](https://console.groq.com)). Create a file named `env.txt` next to `app.py`:

```
GROQ_API_KEY=your_key_here
```

Then run:

```powershell
python app.py
```

Open <http://127.0.0.1:5000>. The top-right pill should read **Groq connected**. Without a key the app still works in a limited keyword mode, and tells you so.

Windows shortcut: double-click `start.bat`. Mac/Linux: `./start.sh`.

## Try it in 2 minutes

The repo includes a server with planted flaws so you can see the evaluator catch them.

1. In the chat, send: `python buggy_server.py`
2. Answer the four questions. For the last one, say:
   > `get_repo with name demo should return owner acme and 42 stars; get_file repo demo path main.py should return print('hello world') followed by a newline; get_issue with id 999 should fail with a message containing not found`
3. Say `run`.
4. Open the report. You should see the wrong star count (41 vs 42), altered file content, a vague `get_issue` description, and a generic error message, each with the raw evidence.
5. For a before/after, test `python demo_server.py` (two flaws) and `python demo_server_fixed.py` (clean), then compare the runs in **History**.

Command-line alternative (no UI): `python run.py --buggy`, `python run.py`, `python run.py --fixed`.

## Testing a real server

- **Local server:** send its launch command, for example `python my_server.py` or `npx -y @modelcontextprotocol/server-everything` (needs Node.js).
- **Remote server:** send its URL. Streamable HTTP (`https://host/mcp`) and SSE (`.../sse`) are supported for servers that need **no authentication**.
- **A file:** attach a `.py` or `.js` server file with the paperclip button, or drag it onto the chat.

Give the agent a few known-correct answers whenever you can. Without them, accuracy is reported as *not measured*.

## Security

This tool executes the server command or file you give it, which is how a local MCP server is started. Treat it accordingly.

- **Binds to `127.0.0.1` only.** Never expose it to a network, and only run servers you trust.
- **Isolated environment for servers under test.** Targets receive an allowlisted set of environment variables, never your API key. The key is also kept out of `os.environ` entirely (`security.py`, `llm.py`).
- **Redaction.** Key-shaped strings are scrubbed from every API response and every saved run, and a key pasted into the chat is not forwarded to the LLM.
- **`env.txt` and `.env` are git-ignored.** Only `env.example` with an empty placeholder is committed.

## Limitations

Stated plainly, because an evaluator should be honest about itself.

- **Accuracy needs ground truth.** The tool cannot know what a correct answer is for an unfamiliar server. It measures accuracy only where you state an expected output. Everything else (crashes, error handling, consistency, speed, tool descriptions) works without it.
- **Remote servers:** the URL path is implemented but has had limited testing against real remote servers. There is no support yet for authentication headers or OAuth.
- **Read-only protection is name-based.** A tool called `get_report` that secretly writes would not be blocked.
- **Live-data servers** (prices, news) can legitimately fail consistency checks, since their output changes between calls.
- **Agent-written tests check behaviour, not correctness.** A failure there is a lead to inspect, not proof of a bug.
- No automated test suite for the evaluator itself yet.

## Project structure

```
app.py            Flask API + serves the dashboard
agent.py          Conversation, questions, test writing, baseline
engine.py         Connects to the target, runs tests, saves raw outputs
evaluator.py      Deterministic checks, scoring, flags
security.py       Isolated environment for targets, secret redaction
llm.py            Minimal Groq client
history.py        Saved runs
report.py         Standalone HTML report export
run.py            Command-line pipeline
buggy_server.py   Demo target with planted flaws
demo_server*.py   Demo targets (flawed / fixed)
frontend/         React + Vite source; built output in frontend/dist
CONTRACT.md       Config and results formats
```

## Tech stack

Python · Flask · MCP Python SDK · Groq API (`llama-3.3-70b-versatile` by default, override with `GROQ_MODEL`) · React · Vite · lucide-react

## Developing the UI

```powershell
cd frontend
npm install
npm run dev      # http://localhost:5173, proxies /api to the Flask app
npm run build    # writes frontend/dist, which Flask serves
```

## Roadmap

- Authentication headers and OAuth for hosted MCP servers
- Consistency checks on the agent's own probes
- Auto-inferred expectations from server documentation
- Comparing runs across different servers
- An automated test suite for the evaluator

## License

_Add a license (for example MIT) before sharing publicly._
