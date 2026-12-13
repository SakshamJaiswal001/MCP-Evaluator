# MCP Evaluator

## What's new in v0.2

- **API key leak fixed.** Servers under test used to inherit your whole environment, including `GROQ_API_KEY`.
  They now get an allowlisted environment (`security.py`), the key is never copied into `os.environ`, and every
  response and saved run is scrubbed of key-shaped strings. Proven with a spy server (see `security.py`).
  **If a key ever sat in a shared chat, repo or zip, rotate it in the Groq console.**
- **React + Vite dashboard** (`frontend/`): Overview with the agent chat, MCP servers, Test suites, live Evaluations
  and report, and History with run comparison. Served by Flask from `frontend/dist` (prebuilt). Dev: `cd frontend && npm install && npm run dev`.
- **The agent writes its own tests.** With a Groq key it reads tool descriptions and schemas and writes probes
  (valid call returns something, bad input is rejected). Probes check behaviour only; they can never carry an invented
  expected value, and are labelled "Agent" everywhere. Without a key it writes schema-derived and liveness probes.
- **Baseline score.** You give a minimum score, or say "you decide" and the agent sets one from how you describe the
  stakes (strict 90/70, standard 85/60, relaxed 75/50) and explains why. Below the minimum is WARNING, far below is FAIL.
  Reports show the score against the FAIL / WARNING / PASS bands.
- **Honest partial scores.** If a category was not measured (usually accuracy, because no expected answer was given)
  the report says what share of your weighting the score covers and calls it an upper bound.
- **Live execution** while tests run, **run history** (`runs/`, git-ignored) and JSON / HTML export.

Accuracy still requires an expected answer from you: the tool cannot know what is correct for an unfamiliar server.


A proof-of-concept testing agent that evaluates an MCP server against a user-defined
specification and produces a scored report. Built for lablab.ai **Agent Stack 48**
(Track 2: Tools & Toolkits for AI Agents).

> **Scope, stated honestly:** a proof of concept. It connects to any MCP server (local command
> or URL), discovers its tools, and tests them against expectations **the user supplies in chat**.
> It cannot know what a correct answer is for an unfamiliar server, so accuracy is only measured
> where the user states an expected output. Categories with no tests are shown as "not measured"
> and never inflate the score. The demo target is `demo_server.py`. The URL (HTTP/SSE) path is
> implemented but was not exercised against a real remote server during development.

## The problem
Developers ship MCP servers with no systematic way to verify them. Tools return wrong data,
change output between identical calls, respond slowly, or fail with unhelpful errors, and this
is usually discovered only after an agent misbehaves.

## How it works

```
Stage 1  User input        server command + expectations           (config.json)
Stage 2  Parameterization  weights, thresholds, test cases          (config.json)
Stage 3  Agent to MCP      engine.py   executes tests, saves raw outputs
                           evaluator.py compares actual vs expected, scores, flags
Stage 4  Agent to user     report.html  score, pass/fail, discrepancies
```

**Execution is separate from evaluation.** `engine.py` only runs calls and writes
`raw_results.json`. `evaluator.py` judges it afterwards, so you can re-score without
re-running tests and every verdict can be traced to raw evidence.

### Scoring (out of 100, configurable in `config.json`)

| Category | Weight | What is measured |
|---|---|---|
| Accuracy | 35 | Exact field / content / result matching against expected values |
| Reliability | 25 | Invalid inputs return clear errors instead of crashing |
| Functionality | 20 | Mandatory tools present, tools well described, tools working |
| Efficiency | 10 | Response time vs `max_response_ms` |
| Consistency | 10 | Repeated identical requests return identical output |

`S = sum(W_i * P_i)`, where `P_i` is the category performance between 0 and 1.
All checks are deterministic; no LLM judges correctness.

### Flags
- **PASS**: all tests pass and every threshold is met.
- **WARNING**: partial failures, inconsistent output, slow responses, or a category below target.
- **FAIL**: mandatory tool missing, server unreachable, a safety rule violated, or score below the fail threshold.
  A critical failure overrides a high numeric score.

### Safety
Read-only mode is on by default. Tools whose names match `blocked_tool_name_patterns`
(delete, send, pay, ...) are never called; a test that targets one is flagged as a safety violation.

## Run it

### Chat app (recommended)
**Easiest:** double-click `start.bat` (Windows) or run `./start.sh` (Mac/Linux). It installs the packages and
opens the chat in your browser at http://127.0.0.1:5000. Everything after that happens in the browser.

Optional LLM: copy `env.example` to `env.txt` and paste your free Groq key after `GROQ_API_KEY=`.
Manual start: `pip install -r requirements.txt` then `python app.py`.

In the chat box you can paste a server command (`python buggy_server.py`), paste a link
(`https://host/mcp`), or press **Attach** (or drag and drop) to upload an MCP server file (.py or .js).

1. Send a server: `python buggy_server.py` (or a URL, or `npx -y @modelcontextprotocol/server-everything`).
2. The agent connects, lists the discovered tools and asks three short questions: which tools are essential,
   what matters most and how fast a response must be, and any answers you know are correct
   (e.g. *"get_repo with name demo should return owner acme and 42 stars"*). Say `defaults` to skip them.
3. It proposes weights, thresholds and tests. Edit them in the form or ask for changes in chat
   (*"make speed more important"*). After every change it lists exactly what changed, and anything you did not
   mention is kept.
4. Say `run`. The results arrive as chat messages: score, where the points went, what was found and how to fix it. Say "show the full report" for the detailed page. Change weights or thresholds and run again: results are
   re-scored from the saved outputs without calling the server again.
5. Keep talking about the result: *"why did get_repo fail?"*, *"what should I fix first?"*, *"tell me about
   get_issue"*. Answers come from the real report data (the LLM is told to answer only from it); every
   discrepancy also carries a deterministic suggested fix. Without a key these answers are built directly
   from the report.

The LLM (Groq, default `llama-3.3-70b-versatile`, override with `GROQ_MODEL`) only turns your words
into parameters. It never decides whether an output is correct. Without a key the app falls back to
keyword rules (priorities and a speed target) and you enter expected outputs in the form.
Auto-generated tests (missing input, wrong type, repeated calls) need no expected answers.

**Security:** the app executes the command you type and the file you attach, so it binds to 127.0.0.1 only. Only attach code you trust, and never expose the app. Uploads are saved in `uploads/` (git-ignored).

### Command line (fixed config)
```bash
python run.py            # flawed demo server  -> WARNING (96.4)
python run.py --fixed    # fixed demo server   -> PASS (100)
# then open report.html
```

### Three test targets
| Target | Command | Expected result |
|---|---|---|
| Demo server with planted flaws | `python run.py` | WARNING 96.4: inconsistent `get_issue`, slow `search_code` |
| Fixed demo server | `python run.py --fixed` | PASS 100 |
| **Buggy server** | `python run.py --buggy` | WARNING 74.6: wrong stars (41 vs 42), altered file content, vague description on `get_issue`, generic error message |
| Real public server (needs Node.js) | `python run.py --everything` | PASS 100 (official reference server `@modelcontextprotocol/server-everything`) |

In the chat app, send one of these as the server: `python buggy_server.py` or
`npx -y @modelcontextprotocol/server-everything`. For the buggy server, tell it the correct answers, e.g.
*"get_repo with name demo should return owner acme and 42 stars; get_file repo demo path main.py should return
print('hello world') followed by a newline; get_issue with id 999 should fail with a message containing not found."*

The first `npx` run downloads the package, so connecting can take a while. Requires Node.js on PATH.

Requires Python 3.10+. The demo server (`demo_server.py`) has two planted flaws:
`get_issue` returns a different `updated_at` on repeat calls, and `search_code` is slow (1.5 s).
`demo_server_fixed.py` removes both, which gives the before/after demo.

## Files

| File | Role |
|---|---|
| `demo_server.py` / `demo_server_fixed.py` | Target MCP server (with / without planted flaws) |
| `buggy_server.py` + `config.buggy.json` | Second test target: wrong data, vague description, generic error |
| `config.everything.json` | Config for a real public server run through `npx` |
| `config.json` | Target, safety, weights, thresholds, test cases and expectations |
| `engine.py` | Connects, discovers tools, executes tests, writes `raw_results.json` |
| `evaluator.py` | Deterministic checks, scoring, flags; writes `results.json` |
| `report.py` | Builds the self-contained `report.html` |
| `app.py` | Chat web app: Stages 1 and 2, file attach, results as chat messages |
| `start.bat` / `start.sh` | One-click launchers |
| `agent.py` | Conversation logic: connect, parameterise, adjust, run |
| `llm.py` | Minimal Groq client |
| `run.py` | One command for the whole pipeline using `config.json` |
| `CONTRACT.md` | Formats of `config.json` and `results.json` |

## Possible next steps
An LLM judge (clearly marked "unverified") for fuzzy outputs; auto-inferred expectations;
testing real servers such as GitHub MCP with a known test repository; saving and comparing runs.
