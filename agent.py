"""The conversational agent: Stage 1 (user input) and Stage 2 (parameterization).

Conversation flow
    connect      user gives a server command or URL  -> we connect and discover tools
    requirements user describes needs in plain English -> LLM proposes parameters
    review       user adjusts in chat or in the form  -> LLM revises the parameters
    run          engine executes, evaluator scores    -> report
Execution and evaluation stay separate: if only weights/thresholds change, results
are re-scored from the saved raw outputs without calling the server again.

The LLM only PARAMETERISES the evaluation. It never judges whether an output is
correct; that is done by deterministic checks in evaluator.py.
"""
import asyncio
import copy
import hashlib
import json
import os
import re
import shlex
import sys
from dataclasses import dataclass, field

import engine
import evaluator
import history
import llm
import security

CATEGORIES = ["accuracy", "reliability", "functionality", "efficiency", "consistency"]
DEFAULT_WEIGHTS = {"accuracy": 35, "reliability": 25, "functionality": 20, "efficiency": 10, "consistency": 10}
DEFAULT_THRESHOLDS = {"max_response_ms": 1000, "pass_score": 85, "warn_score": 60,
                      "category_pass": 0.9, "call_timeout_s": 15}
DEFAULT_SAFETY = {"read_only": True,
                  "blocked_tool_name_patterns": ["delete", "remove", "write", "send", "pay",
                                                 "create", "update", "drop", "exec", "install"]}
ALLOWED_EXPECT = {"fields_equal", "text_equals", "result_contains", "error", "error_mentions",
                  "repeat", "same_output", "non_empty", "fields_present", "valid_json", "responds"}
# rules an agent-written probe may use: they check BEHAVIOUR only, never an invented expected value
PROBE_EXPECT = {"non_empty", "fields_present", "valid_json", "error", "responds"}
CASE_CATEGORIES = {"accuracy", "reliability", "consistency", "functionality"}
STRICT_WORDS = r"production|critical|payment|financ|security|health|medical|enterprise|strict|high[- ]stakes|customers?|compliance"
RELAXED_WORDS = r"prototype|hackathon|demo|experiment|poc|proof of concept|toy|quick|just testing|side project"
RUNNERS = {"python", "python3", "py", "node", "npx", "uvx", "uv", "docker", "deno", "bun", "bunx",
           "java", "dotnet", "go", "cargo", "ruby", "php", "mcp"}

SYSTEM_PROMPT = """You configure an evaluation of an MCP server. You do NOT judge outputs; you only
turn the user's plain-English requirements into evaluation parameters. Reply with ONE JSON object:

{
  "weights": {"accuracy": n, "reliability": n, "functionality": n, "efficiency": n, "consistency": n},
  "thresholds": {"max_response_ms": n, "pass_score": n, "warn_score": n, "category_pass": 0-1},
  (pass_score = the minimum acceptable score; below it the result is WARNING. warn_score = the FAIL line,
   normally about 25 below pass_score. If the user states a minimum score, set pass_score to it.)
  "mandatory_tools": ["tool names the user says MUST exist"],
  "test_cases": [
    {"tool": "tool_name", "input": {"param": "value"}, "category": "accuracy|reliability|consistency",
     "name": "short label", "expect": { ...one or more rules... }}
  ],
  "notes": "one short sentence on what you changed or assumed"
}

Rules for "expect" (use ONLY these keys):
  "fields_equal": {"field": value}       tool returns an object whose fields equal these exactly
  "text_equals": "string"                tool returns exactly this text
  "result_contains": {"field": value}    a list result has an item with these fields
  "error": true, "error_mentions": "x"   tool must fail with a message containing x
  "repeat": 3, "same_output": true       identical calls must give identical output

Hard rules:
- Create a test case ONLY for expectations the user explicitly stated. NEVER invent expected values.
- Use only tool names from the provided tool list, and inputs that fit the tool's schema.
- Weights are relative importance (they are normalised). Higher = more important to the user.
  Defaults: accuracy 35, reliability 25, functionality 20, efficiency 10, consistency 10.
- If the user cares about speed, raise efficiency and lower max_response_ms accordingly.
- If revising an existing configuration, return the FULL updated object, keeping what the user did not change.
- If the user gave nothing for a field, keep the defaults. Output JSON only."""


@dataclass
class Conversation:
    stage: str = "connect"
    target: dict | None = None
    tools: list = field(default_factory=list)
    config: dict | None = None
    raw: dict | None = None
    raw_key: str | None = None
    results: dict | None = None
    requirements: list = field(default_factory=list)
    answers: list = field(default_factory=list)   # answers to the clarifying questions
    history: list = field(default_factory=list)   # recent {"q", "a"} pairs about the results
    probes: list = field(default_factory=list)    # test cases the agent wrote itself (origin "generated")
    baseline: dict | None = None                  # {"mode": user|agent, "rationale": str}
    progress: list = field(default_factory=list)  # live engine events for the Live Execution view
    running: bool = False
    run_id: str | None = None


# ---------------------------------------------------------------- parsing helpers

def parse_target(text: str) -> dict | None:
    """Pull an MCP server command or URL out of a chat message."""
    m = re.search(r"https?://[^\s`'\"<>]+", text)
    if m:
        return {"url": m.group(0).rstrip(".,;)")}
    cleaned = text.replace("`", " ").strip()
    for line in cleaned.splitlines():
        try:
            tokens = shlex.split(line)
        except ValueError:
            tokens = line.split()
        for i, tok in enumerate(tokens):
            base = os.path.basename(tok).lower()
            base = re.sub(r"\.exe$", "", base)
            if base in RUNNERS or tok.startswith("./") or tok.startswith(".\\"):
                return {"command": tok, "args": tokens[i + 1:]}
    return None


def target_from_file(path: str) -> dict | None:
    """Turn an uploaded server file into a launch command (run from the file's own folder)."""
    ext = os.path.splitext(path)[1].lower()
    cwd, name = os.path.dirname(path), os.path.basename(path)
    if ext == ".py":
        return {"command": sys.executable, "args": [path], "cwd": cwd, "label": f"{name} (uploaded)"}
    if ext in (".js", ".mjs", ".cjs"):
        return {"command": "node", "args": [path], "cwd": cwd, "label": f"{name} (uploaded)"}
    return None


def _wants_report(text: str) -> bool:
    return bool(re.search(r"\b(full report|html report|report page|open (the )?report|show (me )?(the )?report)\b", text, re.I))


def _wants_run(text: str) -> bool:
    return bool(re.match(r"^\s*(run|go|start|yes|y|ok|okay|sure|looks good|lgtm|execute|test it|run it|do it|proceed)\b",
                         text.strip(), re.I))


def _wants_reset(text: str) -> bool:
    return bool(re.search(r"\b(new server|different server|another server|start over|reset|restart)\b", text, re.I))


def _normalize_weights(w: dict) -> dict:
    out = {}
    for c in CATEGORIES:
        try:
            v = float(w.get(c, DEFAULT_WEIGHTS[c]))
        except (TypeError, ValueError):
            v = DEFAULT_WEIGHTS[c]
        out[c] = max(0.0, v)
    total = sum(out.values())
    if total <= 0:
        out = dict(DEFAULT_WEIGHTS)
        total = 100
    return {c: round(v * 100 / total, 1) for c, v in out.items()}


def _clean_thresholds(t: dict) -> dict:
    out = dict(DEFAULT_THRESHOLDS)
    for k, (lo, hi) in {"max_response_ms": (10, 120000), "pass_score": (0, 100), "warn_score": (0, 100),
                        "category_pass": (0, 1), "call_timeout_s": (1, 120)}.items():
        try:
            v = float(t.get(k, out[k]))
            out[k] = min(hi, max(lo, v))
        except (TypeError, ValueError):
            pass
    if out["warn_score"] > out["pass_score"]:
        out["warn_score"] = out["pass_score"]
    for k in ("max_response_ms", "pass_score", "warn_score", "call_timeout_s"):
        out[k] = int(out[k]) if float(out[k]).is_integer() else out[k]
    return out


def validate_cases(cases, tools_by_name: dict, id_prefix="user") -> tuple[list, list]:
    """Keep only well-formed test cases that reference real tools. Returns (cases, warnings)."""
    good, warns, seen = [], [], set()
    for i, c in enumerate(cases or []):
        label = f"test case {i + 1}"
        if not isinstance(c, dict):
            warns.append(f"Dropped {label}: not an object.")
            continue
        tool = c.get("tool")
        if tool not in tools_by_name:
            warns.append(f"Dropped {label}: unknown tool '{tool}'.")
            continue
        inp = c.get("input", {})
        expect = c.get("expect")
        if not isinstance(inp, dict) or not isinstance(expect, dict) or not expect:
            warns.append(f"Dropped {label} ({tool}): needs an 'input' object and a non-empty 'expect' object.")
            continue
        if c.get("origin") == "generated":
            expect = {k: v for k, v in expect.items() if k != "error_mentions"}  # the agent cannot know exact wording
        bad = set(expect) - ALLOWED_EXPECT
        if c.get("origin") == "generated":
            bad |= set(expect) - PROBE_EXPECT   # a generated probe may not carry exact expected values
        if bad:
            warns.append(f"Dropped {label} ({tool}): unsupported expectation(s) {sorted(bad)}.")
            continue
        if "error_mentions" in expect and not expect.get("error"):
            warns.append(f"Dropped {label} ({tool}): 'error_mentions' needs \"error\": true.")
            continue
        exp = dict(expect)
        if "fields_present" in exp:
            fp = exp["fields_present"]
            if not (isinstance(fp, list) and fp and all(isinstance(x, str) for x in fp)):
                warns.append(f"Dropped {label} ({tool}): 'fields_present' must be a list of field names.")
                continue
        if c.get("origin") == "generated":
            exp.pop("error_mentions", None)     # the agent cannot know the server's exact wording
        if "repeat" in exp:
            try:
                exp["repeat"] = min(10, max(1, int(exp["repeat"])))
            except (TypeError, ValueError):
                exp.pop("repeat")
        prop_only = set(exp) <= {"non_empty", "fields_present", "valid_json"}
        live_only = set(exp) == {"responds"}
        cat = c.get("category") if c.get("category") in CASE_CATEGORIES else (
            "consistency" if exp.get("same_output") else "reliability" if (exp.get("error") or live_only)
            else "functionality" if prop_only else "accuracy")
        cid = str(c.get("id") or f"{id_prefix}_{tool}_{i + 1}")
        cid = re.sub(r"[^A-Za-z0-9_.-]", "_", cid)
        while cid in seen:
            cid += "_x"
        seen.add(cid)
        good.append({"id": cid, "name": str(c.get("name") or f"{tool} check")[:80], "category": cat,
                     "tool": tool, "input": inp, "expect": exp, **({"auto": True} if c.get("auto") else {}),
                     **({"origin": "generated", "purpose": str(c.get("purpose") or "")[:160]}
                        if c.get("origin") == "generated" else {})})
    return good, warns


def auto_cases(tools: list, user_cases: list) -> list:
    """Schema-derived tests that need no ground truth (they only check robustness / repeatability)."""
    out = []
    for t in tools:
        if t["blocked"]:
            continue
        schema = t.get("input_schema") or {}
        props, req = schema.get("properties", {}) or {}, schema.get("required", []) or []
        if req:
            out.append({"id": f"auto_missing_{t['name']}", "name": f"{t['name']}: missing required input",
                        "category": "reliability", "tool": t["name"], "input": {},
                        "expect": {"error": True}, "auto": True})
        if len(req) == 1:
            ptype = (props.get(req[0]) or {}).get("type")
            if ptype in ("integer", "number", "boolean"):
                out.append({"id": f"auto_wrongtype_{t['name']}", "name": f"{t['name']}: wrong input type",
                            "category": "reliability", "tool": t["name"], "input": {req[0]: "abc"},
                            "expect": {"error": True}, "auto": True})
    blocked = {t["name"] for t in tools if t["blocked"]}
    n = 0
    for c in user_cases:
        if n >= 3:
            break
        if c["category"] == "accuracy" and not c["expect"].get("error") and c["tool"] not in blocked:
            out.append({"id": f"auto_repeat_{c['id']}", "name": f"{c['name']} (repeated 3x)",
                        "category": "consistency", "tool": c["tool"], "input": c["input"],
                        "expect": {"repeat": 3, "same_output": True}, "auto": True})
            n += 1
    return out


# ---------------------------------------------------------------- agent-written tests + baseline

PROBE_SYSTEM = """You write TEST PROBES for an MCP server that is being evaluated. You see only the tool list.
Reply with ONE JSON object: {"cases": [ {"tool": "...", "input": {...}, "purpose": "short reason",
"category": "functionality" | "reliability", "expect": {...}} ]}

You do NOT know the server's real data, so you must NEVER invent an expected value. Allowed "expect" keys only:
  {"non_empty": true}                     a valid request must return something
  {"valid_json": true}                    the response must parse as JSON (only if the description says it returns JSON/objects)
  {"fields_present": ["a", "b"]}          ONLY field names the tool description or schema explicitly promises
  {"error": true}                         an invalid request must fail with an error (not crash, not succeed)
  {"responds": true}                      the server must answer (result OR clean error) without crashing or hanging

Write, per tool (skip tools with blocked_by_read_only_policy = true):
  1-2 "functionality" probes: a plausible VALID input built from the schema, the description and its examples/enums,
     with expect non_empty (plus fields_present / valid_json only when promised).
  1-2 "reliability" probes with expect {"error": true}: input of the wrong type, an empty value, an out-of-range
     number, an obviously nonexistent identifier, or a missing required field.
At most 16 cases in total. Use only tool names and parameter names from the list. Output JSON only."""


def _schema_value(prop: dict):
    """A value taken from the schema itself (never invented): const / default / examples / enum."""
    if not isinstance(prop, dict):
        return False, None
    if "const" in prop:
        return True, prop["const"]
    if "default" in prop:
        return True, prop["default"]
    if prop.get("examples"):
        return True, prop["examples"][0]
    if prop.get("enum"):
        return True, prop["enum"][0]
    return False, None


def schema_probes(tools: list) -> list:
    """No-LLM probes: a valid call, only for tools whose required inputs the SCHEMA itself can supply."""
    out = []
    for t in tools:
        if t["blocked"]:
            continue
        schema = t.get("input_schema") or {}
        props, req = schema.get("properties", {}) or {}, schema.get("required", []) or []
        args, ok = {}, True
        for r in req:
            got, val = _schema_value(props.get(r, {}))
            if not got:
                ok = False
                break
            args[r] = val
        if ok:
            out.append({"tool": t["name"], "input": args, "category": "functionality", "origin": "generated",
                        "name": f"{t['name']}: answers a valid request", "expect": {"non_empty": True},
                        "purpose": "Schema-derived valid call; checks the tool responds with something."})
        else:
            # we cannot know a REAL value, so use a type-correct placeholder and only require that the server
            # does not crash or hang ("not found" is an acceptable answer). Honest, and never a false failure.
            filler = {"string": "test", "integer": 1, "number": 1, "boolean": True, "array": [], "object": {}}
            args = {r: _schema_value(props.get(r, {}))[1] if _schema_value(props.get(r, {}))[0]
                    else filler.get((props.get(r) or {}).get("type"), "test") for r in req}
            out.append({"tool": t["name"], "input": args, "category": "reliability", "origin": "generated",
                        "name": f"{t['name']}: handles a plausible request without crashing",
                        "expect": {"responds": True},
                        "purpose": "Placeholder input of the right types; checks the server answers (result or clean error) "
                                   "instead of crashing or hanging."})
    return out


def generate_probes(conv: Conversation, ask_llm=llm.chat_json) -> tuple[list, str]:
    """The agent writes its own tests. Returns (cases, note). Cases only check behaviour, never invented values."""
    tools_by_name = {t["name"]: t for t in conv.tools}
    note, raw = "", []
    if llm.available():
        try:
            out = ask_llm(PROBE_SYSTEM, json.dumps({"tools": _tool_brief(conv.tools)}, indent=1))
            raw = [c for c in (out.get("cases") if isinstance(out, dict) else []) or [] if isinstance(c, dict)][:16]
        except llm.LLMError as e:
            note = f"The LLM could not write tests ({e}); I used schema-derived probes instead."
    else:
        note = "No GROQ_API_KEY is set, so I could only write probes the tool schemas allow."
    for c in raw:
        c["origin"] = "generated"
        c.setdefault("name", f"{c.get('tool')}: {c.get('purpose') or 'probe'}")
    blocked = {t["name"] for t in conv.tools if t["blocked"]}
    raw = [c for c in raw if c.get("tool") not in blocked]
    have = {(c.get("tool"), json.dumps(c.get("input"), sort_keys=True)) for c in raw}
    for c in schema_probes(conv.tools):
        if (c["tool"], json.dumps(c["input"], sort_keys=True)) not in have:
            raw.append(c)
    good, warns = validate_cases(raw, tools_by_name, id_prefix="gen")
    for g in good:
        g["origin"] = "generated"
    # re-key ids so they read clearly in the report
    for i, g in enumerate(good, 1):
        g["id"] = f"gen_{i:02d}_{g['tool']}"[:60]
    if warns:
        note = (note + " " if note else "") + f"Dropped {len(warns)} malformed probe(s)."
    return good, note


def decide_baseline(conv: Conversation, answer: str, context: str) -> dict:
    """The minimum acceptable score and the WARNING/FAIL range. The user may state it; otherwise the agent decides
    from how the user described the stakes. Deterministic and explained, never silent."""
    m = re.search(r"(?<![\d.])(100|[1-9]\d)(?![\d.])", answer or "")
    if m and not re.search(r"\b(you decide|decide|auto|idk|don'?t know)\b", answer, re.I):
        minimum = int(m.group(1))
        return {"mode": "user", "minimum": minimum, "fail_below": max(0, minimum - 25),
                "rationale": f"You set the minimum acceptable score to {minimum}. Below {max(0, minimum - 25)} is FAIL."}
    blob = f"{answer} {context}"
    if re.search(STRICT_WORDS, blob, re.I):
        return {"mode": "agent", "minimum": 90, "fail_below": 70,
                "rationale": "You described a high-stakes use, so I set a strict bar: minimum 90, FAIL below 70."}
    if re.search(RELAXED_WORDS, blob, re.I):
        return {"mode": "agent", "minimum": 75, "fail_below": 50,
                "rationale": "You described a prototype or demo, so I set a relaxed bar: minimum 75, FAIL below 50."}
    return {"mode": "agent", "minimum": 85, "fail_below": 60,
            "rationale": "You gave no stakes, so I used the standard bar: minimum 85, FAIL below 60."}


# ---------------------------------------------------------------- config building

def heuristic_spec(text: str, current: dict | None = None) -> dict:
    """No-LLM fallback: keyword weights + response-time numbers. Cannot read expected outputs."""
    t = text.lower()
    kw = {"efficiency": r"speed|fast|latenc|quick|performance|slow",
          "accuracy": r"accura|correct|exact|precis",
          "reliability": r"reliab|robust|error|stable|crash",
          "consistency": r"consisten|determin|repeat",
          "functionality": r"capabilit|coverage|functionalit|feature"}
    w = dict(current["weights"]) if current else dict(DEFAULT_WEIGHTS)
    for c, pat in kw.items():
        if re.search(pat, t):
            w[c] *= 2
    spec = {"weights": w, "thresholds": {}}
    ms = re.search(r"(?:minimum|min|baseline|at least|pass(?:ing)?(?: score)?(?: of)?)\D{0,15}(\d{2,3})\b", t)
    if ms and 1 <= int(ms.group(1)) <= 100:
        spec["thresholds"]["pass_score"] = int(ms.group(1))
        spec["thresholds"]["warn_score"] = max(0, int(ms.group(1)) - 25)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(ms|milliseconds?)\b", t)
    s = re.search(r"(\d+(?:\.\d+)?)\s*(s|sec|secs|seconds?)\b", t)
    if m:
        spec["thresholds"]["max_response_ms"] = float(m.group(1))
    elif s:
        spec["thresholds"]["max_response_ms"] = float(s.group(1)) * 1000
    return spec


def build_config(conv: Conversation, spec: dict, add_auto: bool = True) -> tuple[dict, list]:
    tools_by_name = {t["name"]: t for t in conv.tools}
    user_cases, warns = validate_cases(
        [c for c in spec.get("test_cases", []) if not (isinstance(c, dict) and c.get("auto"))],
        tools_by_name)
    mandatory = [m for m in spec.get("mandatory_tools", []) if m in tools_by_name]
    cases = list(user_cases) + [dict(p) for p in conv.probes]
    if add_auto:
        cases += auto_cases(conv.tools, user_cases)
    cfg = {
        "target": {**conv.target, "name": spec.get("target_name") or _target_label(conv.target)},
        "safety": copy.deepcopy(DEFAULT_SAFETY),
        "weights": _normalize_weights(spec.get("weights", {})),
        "thresholds": _clean_thresholds(spec.get("thresholds", {})),
        "mandatory_tools": mandatory,
        "test_cases": cases,
    }
    cfg["baseline"] = _baseline_for(conv, cfg)
    return cfg, warns


def _baseline_for(conv: Conversation, cfg: dict) -> dict:
    """Keep config['baseline'] in step with the thresholds. If the user moved the pass line, it is now theirs."""
    th, b = cfg["thresholds"], dict(conv.baseline or {"mode": "agent", "rationale": ""})
    prev = conv.config["thresholds"] if conv.config else None
    if prev and (prev["pass_score"], prev["warn_score"]) != (th["pass_score"], th["warn_score"]):
        b = {"mode": "user", "rationale": f"You set the minimum score to {th['pass_score']} "
                                          f"(FAIL below {th['warn_score']})."}
    conv.baseline = b
    return {"mode": b["mode"], "rationale": b.get("rationale", ""),
            "minimum": th["pass_score"], "fail_below": th["warn_score"]}


def _target_label(target: dict) -> str:
    return target.get("label") or target.get("url") or " ".join([target["command"], *target.get("args", [])])


def validate_posted_config(conv: Conversation, posted: dict) -> tuple[dict, list]:
    """Sanitise a config edited in the form. Target/safety are never taken from the browser."""
    tools_by_name = {t["name"]: t for t in conv.tools}
    cases, warns = [], []
    for c in posted.get("test_cases", []):
        was_auto = isinstance(c, dict) and c.get("auto")
        good, w = validate_cases([c], tools_by_name, id_prefix="auto" if was_auto else "user")
        if was_auto and good:
            good[0]["auto"] = True
        cases += good
        warns += w
    seen, uniq = set(), []
    for c in cases:  # ids must be unique across the merged list
        while c["id"] in seen:
            c["id"] += "_x"
        seen.add(c["id"])
        uniq.append(c)
    cfg = {
        "target": conv.config["target"] if conv.config else conv.target,
        "safety": conv.config["safety"] if conv.config else copy.deepcopy(DEFAULT_SAFETY),
        "weights": _normalize_weights(posted.get("weights", {})),
        "thresholds": _clean_thresholds(posted.get("thresholds", {})),
        "mandatory_tools": [m for m in posted.get("mandatory_tools", []) if m in tools_by_name],
        "test_cases": uniq,
    }
    cfg["baseline"] = _baseline_for(conv, cfg)
    conv.probes = [c for c in uniq if c.get("origin") == "generated"]   # deleting a probe in the form sticks
    return cfg, warns


def _tool_brief(tools: list) -> list:
    return [{"name": t["name"], "description": t["description"][:300],
             "input_schema": {"properties": (t["input_schema"] or {}).get("properties", {}),
                              "required": (t["input_schema"] or {}).get("required", [])},
             "blocked_by_read_only_policy": t["blocked"]} for t in tools]


def propose_spec(conv: Conversation, text: str, ask_llm=llm.chat_json) -> tuple[dict, str]:
    """Return (spec, note). Uses the LLM when a key is configured, else the keyword fallback."""
    conv.requirements.append(security.redact_text(text))   # never forward a pasted key to the LLM
    if not llm.available():
        spec = heuristic_spec(text, conv.config)
        return spec, ("No GROQ_API_KEY is set, so I used keyword rules only: I can adjust priorities and the "
                      "speed target, but I cannot read expected outputs from text. Add them in the test cases box, "
                      "or set the key and tell me again.")
    current = None
    if conv.config:
        current = {k: conv.config[k] for k in ("weights", "thresholds", "mandatory_tools")}
        current["test_cases"] = [c for c in conv.config["test_cases"]
                                 if not c.get("auto") and c.get("origin") != "generated"]
    user_msg = json.dumps({"tools": _tool_brief(conv.tools),
                           "current_configuration": current,
                           "user_requirements_so_far": conv.requirements}, indent=1)
    try:
        spec = ask_llm(SYSTEM_PROMPT, user_msg)
        if not isinstance(spec, dict):
            raise llm.LLMError("unexpected reply shape")
        return spec, str(spec.get("notes") or "")
    except llm.LLMError as e:
        spec = heuristic_spec(text, conv.config)
        return spec, f"The LLM step failed ({e}) so I used keyword rules instead."


# ---------------------------------------------------------------- conversation steps

QA_SYSTEM = """You are the assistant of an MCP evaluation tool, talking with the user about a report that was
ALREADY produced by deterministic checks. Answer ONLY from the data provided. Quote real expected/actual
values where relevant. Never invent results, numbers, tools or causes that you cannot see in the data; if the
data does not say, say you cannot tell from this report. When asked how to fix something, give short, concrete
suggestions based on the listed discrepancies and call them suggestions (you cannot see the server's code).
Keep answers under 150 words, plain text, no headings. Reply with JSON: {"answer": "..."}"""

CHANGE_LABELS = {"max_response_ms": "max response (ms)", "pass_score": "pass score",
                 "warn_score": "fail-below score", "category_pass": "category target"}


def _reply(text, ui=None, chips=None):
    return {"messages": [{"role": "assistant", "text": security.redact_text(text)}], "ui": ui,
            "chips": chips or []}


def _config_hash(cfg: dict) -> str:
    key = {"target": cfg["target"], "safety": cfg["safety"], "cases": cfg["test_cases"],
           "timeout": cfg["thresholds"].get("call_timeout_s")}
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


def describe_config(cfg: dict) -> str:
    w = ", ".join(f"{c} {cfg['weights'][c]:g}" for c in CATEGORIES)
    cases = cfg["test_cases"]
    gen_n = sum(1 for c in cases if c.get("origin") == "generated")
    auto_n = sum(1 for c in cases if c.get("auto"))
    user_n = len(cases) - gen_n - auto_n
    th = cfg["thresholds"]
    return (f"Weights: {w}. Target: under {th['max_response_ms']} ms per response. Baseline: minimum score "
            f"{th['pass_score']} to PASS, FAIL below {th['warn_score']}. Tests: {user_n} from your expectations, "
            f"{gen_n} written by me, {auto_n} automatic robustness/consistency checks.")


def _case_key(c: dict) -> str:
    return json.dumps([c["tool"], c["input"], c["category"]], sort_keys=True)


def diff_config(old: dict | None, new: dict) -> list:
    """Plain-language list of what changed between two configurations."""
    if not old:
        return []
    out = []
    for c in CATEGORIES:
        a, b = old["weights"].get(c), new["weights"].get(c)
        if a != b:
            out.append(f"{c} weight: {a:g} to {b:g}")
    for k, label in CHANGE_LABELS.items():
        a, b = old["thresholds"].get(k), new["thresholds"].get(k)
        if a != b:
            out.append(f"{label}: {a:g} to {b:g}")
    om, nm = set(old["mandatory_tools"]), set(new["mandatory_tools"])
    if nm - om:
        out.append("mandatory tools added: " + ", ".join(sorted(nm - om)))
    if om - nm:
        out.append("mandatory tools removed: " + ", ".join(sorted(om - nm)))
    ou = {_case_key(c): c for c in old["test_cases"] if not c.get("auto")}
    nu = {_case_key(c): c for c in new["test_cases"] if not c.get("auto")}
    for k, c in nu.items():
        if k not in ou:
            out.append(f"test added: {c['name']} ({c['tool']})")
        elif ou[k]["expect"] != c["expect"]:
            out.append(f"test changed: {c['name']} ({c['tool']})")
    for k, c in ou.items():
        if k not in nu:
            out.append(f"test removed: {c['name']} ({c['tool']})")
    oa = sum(1 for c in old["test_cases"] if c.get("auto"))
    na = sum(1 for c in new["test_cases"] if c.get("auto"))
    if oa != na:
        out.append(f"auto-generated tests: {oa} to {na}")
    return out


def _bullets(lines: list) -> str:
    return "\n".join(f"- {l}" for l in lines)


# ----- results Q&A -----

def results_brief(res: dict) -> dict:
    def sh(v, n=200):
        s = v if isinstance(v, str) else json.dumps(v, sort_keys=True)
        return s if len(s) <= n else s[:n - 1] + "..."
    return {
        "target": res["target"], "result": res["flag"], "score": res["overall_score"],
        "why": res["flag_reasons"],
        "categories": {k: {"weight": v["weight"], "performance": v["performance"], "detail": v["detail"]}
                       for k, v in res["categories"].items()},
        "tests": [{"name": t["name"], "category": t["category"], "tool": t["tool"], "passed": t["passed"],
                   "detail": t["detail"], "expected": sh(t["expected"]) if t["expected"] is not None else None,
                   "actual": sh(t["actual"]) if t["actual"] is not None else None, "avg_ms": t["avg_ms"]}
                  for t in res["tests"]],
        "discrepancies": [{k: (sh(d[k]) if k in ("expected", "actual") and d.get(k) is not None else d.get(k))
                           for k in ("severity", "test", "category", "message", "expected", "actual", "suggestion")}
                          for d in res["discrepancies"]],
        "tools": [{"name": t["name"], "description": t["description"][:200]} for t in res["tools"]],
        "thresholds": res["thresholds"],
    }


def explain_offline(res: dict, text: str) -> str:
    """Grounded answer without an LLM: pick the relevant part of the report by keywords."""
    t = text.lower()
    disc = sorted(res["discrepancies"], key=lambda d: 0 if d["severity"] == "critical" else 1)
    tools = [x["name"] for x in res["tools"] if x["name"].lower() in t]
    cats = [c for c in CATEGORIES if c in t]

    def line(d):
        s = f"- {d['severity'].upper()} ({d['category']}): {d['test']}. {d['message']}"
        if d.get("expected") is not None and d.get("actual") is not None:
            s += f" Expected {str(d['expected'])[:80]}, got {str(d['actual'])[:80]}."
        if d.get("suggestion"):
            s += f"\n  Suggestion: {d['suggestion']}"
        return s

    if tools:
        names = {v["name"] for v in res["tests"] if v["tool"] in tools}
        rel = [d for d in disc if d["test"] in names or any(f"'{n}'" in d["test"] for n in tools)]
        if not rel:
            return f"I found no problems recorded for {', '.join(tools)} in this report."
        return f"Problems recorded for {', '.join(tools)}:\n" + "\n".join(line(d) for d in rel)
    if cats:
        c = cats[0]
        info = res["categories"][c]
        rel = [d for d in disc if d["category"] == c]
        if info["performance"] is None:
            return (f"{c.capitalize()} was not measured because no test covers it, so it did not affect the score. "
                    "Tell me a known correct answer (tool, input, expected output) and I will add a test for it.")
        head = f"{c.capitalize()}: {info['detail']}."
        if info["performance"] is not None:
            head += f" That earned {info['points']} of {info['weight']} points."
        return head + ("\n" + "\n".join(line(d) for d in rel) if rel else " No problems recorded in this category.")
    if re.search(r"\b(fix|first|prioriti|recommend|suggest|improve|should)\b", t):
        if not disc:
            return "Nothing needs fixing: every check passed."
        return "Fix these in this order:\n" + "\n".join(line(d) for d in disc[:4])
    head = f"{res['flag']} with {res['overall_score']}/100. " + "; ".join(res["flag_reasons"]) + "."
    n = len(disc) if re.search(r"\b(all|every|everything|list)\b", t) else 5
    return head + ("\n" + "\n".join(line(d) for d in disc[:n]) if disc else "")


def answer_question(conv: Conversation, text: str, ask_llm=llm.chat_json) -> str:
    res, note = conv.results, ""
    if llm.available():
        try:
            out = ask_llm(QA_SYSTEM, json.dumps({"report": results_brief(res), "conversation": conv.history[-6:],
                                                  "question": text}, indent=1))
            ans = str(out.get("answer") or "").strip() if isinstance(out, dict) else ""
            if ans:
                conv.history.append({"q": text, "a": ans})
                return ans
        except llm.LLMError as e:
            note = f"(The LLM was unavailable: {e} Answering straight from the report.)\n\n"
    ans = explain_offline(res, text)
    conv.history.append({"q": text, "a": ans})
    return note + ans


def explain_config(conv: Conversation) -> str:
    cases = conv.config["test_cases"]
    lines = [describe_config(conv.config)]
    if conv.baseline and conv.baseline.get("rationale"):
        lines.append(conv.baseline["rationale"])
    user = [c for c in cases if not c.get("auto") and c.get("origin") != "generated"]
    gen = [c for c in cases if c.get("origin") == "generated"]
    if user:
        lines.append("Your tests:\n" + _bullets(f"{c['name']} ({c['tool']})" for c in user))
    if gen:
        lines.append("Tests I wrote:\n" + _bullets(f"{c['name']} ({c['tool']})" for c in gen[:8])
                     + (f"\n- ...and {len(gen) - 8} more" if len(gen) > 8 else ""))
    return "\n\n".join(lines) + "\n\nNo results yet. Say \"run\" and I can explain them afterwards."


# ----- routing -----

_Q_START = re.compile(r"^\s*(why|what|which|how|explain|show|tell|list|summar|describe|who|where|compare)", re.I)
_Q_WORDS = re.compile(r"^\s*(fix|recommend|suggest|is|are|did|does|do|can|could|should|was|were)\b", re.I)
_ADJUST = re.compile(r"\b(make|set|raise|lower|increase|decrease|reduce|change|weight|priorit|importan|threshold|"
                     r"max(imum)?|add (a )?test|remove|drop|expect|should return|must return|under \d|below \d)\b", re.I)


def _is_question(text: str) -> bool:
    if _Q_START.match(text):
        return True
    if _ADJUST.search(text):
        return False
    return text.rstrip().endswith("?") or bool(_Q_WORDS.match(text))


# ----- clarifying questions -----

def _questions(conv: Conversation) -> list:
    ex = ""
    for t in conv.tools:
        req = (t["input_schema"] or {}).get("required", [])
        if not t["blocked"] and req:
            ex = f" For example: `{t['name']}` with {req[0]} = <value> should return ..."
            break
    return [
        "Which of these tools are essential? The evaluation fails if one is missing. Name them, or say `all`.",
        "What is this server for, what matters most (accuracy, speed, reliability, consistency), and how fast should "
        "a response be? For example: `production payments API, accuracy first, under 500 ms`.",
        "What is the minimum score it must reach (out of 100)? Give a number, or say `you decide` and I will set "
        "the baseline from what you told me. Below the minimum is a WARNING, and well below it is a FAIL.",
        "Do you know any correct answers I can check exactly? Give the tool, the input and what it should return." + ex
        + " Say `none` to skip. I write my own tests either way.",
    ]


def _chips_for_question(i: int) -> list:
    return [["all"], ["accuracy first, under 500 ms", "defaults"], ["you decide", "75", "85", "90"], ["none"]][i]


def _essential_tools(conv: Conversation, answer: str) -> list:
    if not answer:
        return []
    if re.search(r"\ball\b", answer, re.I):
        return [t["name"] for t in conv.tools if not t["blocked"]]
    return [t["name"] for t in conv.tools
            if re.search(r"(?<![\w-])" + re.escape(t["name"]) + r"(?![\w-])", answer)]


def _clarify(conv: Conversation, text: str, ask_llm) -> dict:
    qs = _questions(conv)
    if re.match(r"^\s*(defaults?|use defaults)\s*[.!]?\s*$", text, re.I):
        return _finish_clarify(conv, ask_llm)
    skip = re.match(r"^\s*(skip|none|no|nothing|n/?a)\s*[.!]?\s*$", text, re.I)
    conv.answers.append("" if skip else text)
    if len(conv.answers) < len(qs):
        i = len(conv.answers)
        return _reply(f"Question {i + 1} of {len(qs)}: {qs[i]}", chips=_chips_for_question(i))
    return _finish_clarify(conv, ask_llm)


def _finish_clarify(conv: Conversation, ask_llm) -> dict:
    a = conv.answers + [""] * (4 - len(conv.answers))
    essential = _essential_tools(conv, a[0])
    conv.baseline = decide_baseline(conv, a[2], a[1])
    parts = []
    if a[0]:
        parts.append(f"Essential tools: {a[0]}")
    if a[1]:
        parts.append(f"Purpose, priorities and speed: {a[1]}")
    if a[3]:
        parts.append(f"Known correct answers: {a[3]}")
    if parts:
        spec, note = propose_spec(conv, "\n".join(parts), ask_llm)
    else:
        spec, note = {}, ""
        conv.requirements.append("(use defaults)")
    spec = dict(spec)
    m = spec.get("mandatory_tools")
    spec["mandatory_tools"] = sorted(set(m if isinstance(m, list) else []) | set(essential))
    # the baseline decided above wins over whatever the proposal put in these two thresholds
    spec["thresholds"] = {**(spec.get("thresholds") if isinstance(spec.get("thresholds"), dict) else {}),
                          "pass_score": conv.baseline["minimum"], "warn_score": conv.baseline["fail_below"]}
    conv.probes, probe_note = generate_probes(conv, ask_llm)
    if not llm.available():
        # one clear message instead of two overlapping notes
        probe_note = ""
        note = ("Keyword mode (no GROQ_API_KEY): I cannot turn your expected answers into exact checks, so accuracy will "
                "be NOT MEASURED unless you add them on the Test suites page. Set the key in env.txt and tell me again "
                "to let me do it for you.")
    cfg, warns = build_config(conv, spec)
    conv.config, conv.stage = cfg, "review"
    msg = ("Thanks, that is enough to start. I wrote my own tests from the tool descriptions and schemas, and set a "
           "baseline. Review everything on the Test suites page, or tell me what to change.\n\n"
           + describe_config(cfg) + "\n" + conv.baseline["rationale"])
    if probe_note:
        msg += f"\n\nNote: {probe_note}"
    if cfg["mandatory_tools"]:
        msg += f"\nEssential tools: {', '.join(cfg['mandatory_tools'])}."
    if note:
        msg += f"\n\nNote: {note}"
    if warns:
        msg += "\n\nIgnored: " + " ".join(warns)
    msg += "\n\nSay \"run\" (or press Run) when you are happy."
    return _reply(msg, {"type": "config", "config": cfg}, chips=["run", "make speed more important", "show tests"])


def _carry_over(spec: dict, old: dict) -> dict:
    """A revision only changes what the user asked to change: anything the proposal leaves out is kept."""
    spec = dict(spec)
    spec["weights"] = {**old["weights"], **(spec["weights"] if isinstance(spec.get("weights"), dict) else {})}
    spec["thresholds"] = {**old["thresholds"], **(spec["thresholds"] if isinstance(spec.get("thresholds"), dict) else {})}
    if not isinstance(spec.get("mandatory_tools"), list):
        spec["mandatory_tools"] = list(old["mandatory_tools"])
    if not isinstance(spec.get("test_cases"), list):
        spec["test_cases"] = [c for c in old["test_cases"] if not c.get("auto") and c.get("origin") != "generated"]
    return spec


def _adjust(conv: Conversation, text: str, ask_llm) -> dict:
    old = conv.config
    spec, note = propose_spec(conv, text, ask_llm)
    if old:
        spec = _carry_over(spec, old)
    cfg, warns = build_config(conv, spec)
    changes = diff_config(old, cfg)
    conv.config, conv.stage = cfg, "review"
    if changes:
        msg = "Updated. Here is what changed:\n" + _bullets(changes)
    else:
        msg = "I did not change any parameter from that. Try being specific, e.g. \"make speed more important\" or \"max 500 ms\"."
    msg += "\n\n" + describe_config(cfg)
    if note:
        msg += f"\n\nNote: {note}"
    if warns:
        msg += "\n\nIgnored: " + " ".join(warns)
    msg += "\n\nSay \"run\" when you are happy."
    return _reply(msg, {"type": "config", "config": cfg}, chips=["run", "show tests"])


def summarize(results: dict, reused: bool) -> str:
    s = results["summary"]
    lines = [f"**{results['flag']}**: {results['overall_score']}/100, {s['tests_passed']} of {s['tests_total']} tests passed."]
    b = results.get("baseline")
    if b:
        d = b["delta"]
        lines.append(f"Baseline: minimum {b['minimum']} (FAIL below {b['fail_below']}). "
                     + (f"You are {d:g} above it." if d >= 0 else f"You are {abs(d):g} below it."))
        if b.get("unmeasured"):
            lines.append(f"Caution: this score covers only {b['coverage']}% of your weighting. Not measured: "
                         f"{', '.join(b['unmeasured'])}. Treat it as an upper bound, not a clean bill of health.")
    if results["flag_reasons"]:
        lines.append("Why: " + "; ".join(results["flag_reasons"]) + ".")
    lines.append("\nWhere the points went:")
    for c, v in results["categories"].items():
        if v["performance"] is None:
            lines.append(f"- {c.capitalize()}: not measured")
        else:
            lines.append(f"- {c.capitalize()}: {v['performance'] * 100:.0f}% ({v['points']:g}/{v['weight']:g} points). {v['detail']}")
    d = results["discrepancies"]
    if d:
        lines.append("\nWhat I found:")
        for x in d[:4]:
            lines.append(f"- {x['severity'].upper()}: {x['test']}. {x['message']}")
            if x.get("suggestion"):
                lines.append(f"  Fix: {x['suggestion']}")
        if len(d) > 4:
            lines.append(f"  ...and {len(d) - 4} more. Ask me to list them all.")
    else:
        lines.append("\nNothing went wrong: every check passed.")
    if reused:
        lines.append("\n(Re-scored from the saved outputs; the server was not called again.)")
    gen = [t for t in results["tests"] if t.get("origin") == "generated"]
    if gen:
        lines.append(f"\n{len(gen)} of the tests were written by me. They check behaviour (does it answer, does it reject bad "
                     "input), not exact values, so a failure there is a lead to inspect, not proof of a bug.")
    lines.append("\nAsk me about it, for example \"why did that fail?\" or \"what should I fix first?\". "
                 "Or change the parameters and I will re-run. Say \"show the full report\" if you want the detailed page.")
    return "\n".join(lines)


def start_message() -> str:
    return ("Hi! I evaluate MCP servers. Drop in the server you want tested: a URL (e.g. `https://host/mcp`), a local "
            "command (e.g. `python my_server.py`), or attach a .py / .js server file.\n\n"
            "I will connect, read its tools, ask what matters to you, write my own test cases, and score it against a "
            "baseline. To try it now, send `python buggy_server.py`.")


def _connect(conv: Conversation, target: dict) -> dict:
    # generous: the first `npx -y <package>` run downloads the package before it can answer
    info = asyncio.run(engine.discover(target, DEFAULT_SAFETY, timeout=90))
    if not info["connected"]:
        return _reply(f"I could not connect: {info['error']}\n\nCheck the command, URL or file and send it again. "
                      "A Python server file needs the `mcp` package installed.")
    conv.target, conv.tools, conv.stage, conv.answers = target, info["tools"], "clarify", []
    listing = "\n".join(f"- `{t['name']}`: {(t['description'].splitlines() or [''])[0][:110]}"
                        + ("  (blocked: looks like a write action)" if t["blocked"] else "") for t in info["tools"])
    qs = _questions(conv)
    return _reply(f"Connected. I found {len(info['tools'])} tool(s):\n{listing}\n\n"
                  f"I have {len(qs)} quick questions so the evaluation fits what you need "
                  "(say `defaults` any time to skip them, or `none` to skip one).\n\n"
                  f"Question 1 of {len(qs)}: {qs[0]}", chips=_chips_for_question(0))


def handle(conv: Conversation, text: str, ask_llm=llm.chat_json, attachment: str | None = None) -> dict:
    text = (text or "").strip()
    if attachment:  # a server file always starts a fresh test
        conv.__dict__.update(Conversation().__dict__)
        target = target_from_file(attachment)
        if not target:
            return _reply("I can run Python (.py) or Node (.js, .mjs) MCP server files. That file type is not supported.")
        return _connect(conv, target)
    if not text:
        return _reply("Say something and I will take it from there.")
    if _wants_reset(text) and conv.stage != "connect":
        conv.__dict__.update(Conversation().__dict__)
        return _reply(start_message())

    if conv.stage == "connect":
        target = parse_target(text)
        if not target:
            return _reply("I could not find a server in that. Send a command like `python server.py`, a URL like `https://host/mcp`, or attach a server file.")
        return _connect(conv, target)

    if conv.stage == "clarify":
        return _clarify(conv, text, ask_llm)

    if conv.results and _wants_report(text):
        return _reply("Here is the full report. It opens in a new tab.", {"type": "report_link"})
    if _wants_run(text):
        return run_current(conv)
    if _is_question(text):
        return _reply(answer_question(conv, text, ask_llm) if conv.results else explain_config(conv))
    return _adjust(conv, text, ask_llm)


def run_current(conv: Conversation, posted: dict | None = None) -> dict:
    warns, changes = [], []
    if posted is not None:
        old = conv.config
        conv.config, warns = validate_posted_config(conv, posted)
        changes = diff_config(old, conv.config)
    cfg = conv.config
    if not cfg or not cfg["test_cases"]:
        return _reply("There are no tests to run yet. Add an expectation (or let the auto-generated checks apply) and try again.")
    key = _config_hash(cfg)
    reused = conv.raw is not None and conv.raw_key == key and conv.raw.get("connected")
    conv.progress, conv.running = [], True
    try:
        if not reused:
            conv.progress.append({"type": "start", "total": len(cfg["test_cases"])})
            conv.raw = asyncio.run(engine.run(cfg, on_event=conv.progress.append))
            conv.raw_key = key
        else:
            conv.progress.append({"type": "rescored"})
        conv.results = security.redact(evaluator.evaluate(cfg, conv.raw))
        conv.run_id = history.save(_target_label(cfg["target"]), cfg, conv.results)
        conv.results["run_id"] = conv.run_id
        conv.progress.append({"type": "finished", "run_id": conv.run_id})
    finally:
        conv.running = False
    conv.stage = "done"
    text = summarize(conv.results, reused)
    if changes:
        text = "Applied your edits:\n" + _bullets(changes) + "\n\n" + text
    if warns:
        text += "\n\nIgnored while reading the form: " + " ".join(warns)
    return _reply(text, {"type": "results", "results": conv.results, "config": cfg},
                  chips=["what should I fix first?", "show the full report", "run again"])
