# Demo script (about 3 minutes)

Double-click `start.bat`. The chat opens in your browser. The badge should read "Groq LLM connected".

**1. The problem (15 s)**
"MCP servers get shipped with wrong data, vague descriptions and bad errors, and nobody checks. This agent tests them."

**2. Connect (20 s)**
Press **Attach** and choose `buggy_server.py` (or type `python buggy_server.py`), then Send.
Point out: it discovered 4 tools and asks three short questions instead of making you write a config.

**3. Answer the questions (40 s)**
- Q1: `get_repo, get_issue and get_file`
- Q2: `accuracy first, under 500 ms`
- Q3: `get_repo with name demo should return owner acme and 42 stars. get_file with repo demo and path main.py should return exactly print('hello world') followed by a newline. get_issue with id 999 should fail with an error that mentions not found.`

Point out: the form shows the weights, thresholds and tests it built. Everything is editable.

**4. Adjust by talking (20 s)**
Send: `make speed more important`
Point out: the chat lists exactly what changed (efficiency weight up, others down) and kept your tests.

**5. Run (30 s)**
Send: `run`
Point out: the results arrive as a chat message, not a page. WARNING with about 74 to 77 points. Wrong stars (42 vs 41), altered file content, vague description on
`get_issue`, generic error message. Each with a suggested fix. "Scores come from deterministic checks, not an LLM opinion."

**6. Ask about the result (40 s)**
- `why did the repo check fail?`
- `what should I fix first?`
Point out: answers quote the real expected and actual values.

**7. Prove it is not rigged (30 s)**
Send: `new server`, then `npx -y @modelcontextprotocol/server-everything`, then `defaults`, then `run`.
Point out: a healthy real public server passes (PASS, 100). The tool tells good from bad.

Optional: say `show the full report` to open the detailed page.

Closing line: "The LLM only turns your words into parameters and explains results. Correctness is decided by deterministic checks."
