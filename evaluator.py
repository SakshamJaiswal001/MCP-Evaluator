"""Stage 3b: evaluator (EVALUATION only).

Reads config.json + raw_results.json (written by engine.py), compares actual
vs expected using DETERMINISTIC checks only (no LLM), scores five categories,
computes the weighted total  S = sum(W_i * P_i)  and sets PASS/WARNING/FAIL.
Writes results.json, which the report is built from.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
CATEGORIES = ["accuracy", "reliability", "functionality", "efficiency", "consistency"]
MIN_DESCRIPTION_CHARS = 20


# ---------- helpers -------------------------------------------------------

def parse_output(call: dict):
    """Best-effort conversion of a raw call into a Python value."""
    texts = call.get("texts") or []
    if len(texts) > 1:  # list results arrive as one text item per element
        out = []
        for t in texts:
            try:
                out.append(json.loads(t))
            except Exception:
                out.append(t)
        return out
    text = call.get("text", "")
    try:
        return json.loads(text)
    except Exception:
        return text


def as_list(value):
    return value if isinstance(value, list) else [value]


def short(value, n=90):
    s = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    s = s.replace("\n", "\\n")
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------- per-case checks ----------------------------------------------

def check_case(case: dict, entry: dict) -> dict:
    """Return a verdict dict for a single test case."""
    expect = case.get("expect", {})
    res = {
        "id": case["id"], "name": case.get("name", case["id"]),
        "category": case["category"], "tool": case["tool"],
        "passed": False, "skipped": entry.get("skipped"),
        "avg_ms": None, "detail": "", "expected": None, "actual": None,
        "safety_violation": bool(entry.get("skipped") and entry["skipped"].startswith("safety")),
        # who wrote the expectation: "user" = stated by you (exact, trusted); "generated" = the agent's own
        # probe (only checks behaviour, never invents an expected value); "auto" = schema-derived robustness check
        "origin": case.get("origin") or ("auto" if case.get("auto") else "user"),
        "input": case.get("input"),
        "rule": expect,
        "calls": [{"ms": c.get("ms"), "is_error": c.get("is_error"), "text": (c.get("text") or "")[:1500],
                   "exception": c.get("exception")} for c in entry.get("calls", [])],
    }
    if entry.get("skipped"):
        res["detail"] = f"Not run: {entry['skipped']}"
        return res

    calls = entry["calls"]
    res["avg_ms"] = round(sum(c["ms"] for c in calls) / len(calls), 1)
    first = calls[0]

    # crash / timeout / protocol failure is never a pass
    if first.get("exception"):
        res["detail"] = f"Call failed at protocol level: {first['exception']}"
        res["actual"] = first["exception"]
        return res

    # liveness probe: a result OR a clean error both count; only a crash / hang / protocol failure fails (checked above)
    if expect.get("responds"):
        res["expected"] = "a response (result or clean error) without crashing or hanging"
        res["actual"] = ("error: " if first["is_error"] else "result: ") + short(first["text"])
        res["passed"], res["detail"] = True, "Server answered without crashing or hanging."
        return res

    # --- error-handling expectations ---
    if "error" in expect:
        want_err = bool(expect["error"])
        res["expected"] = "error" if want_err else "no error"
        res["actual"] = "error: " + short(first["text"]) if first["is_error"] else "no error"
        if first["is_error"] != want_err:
            res["detail"] = "Expected an error response but the call succeeded." if want_err \
                else "Call returned an error unexpectedly."
            return res
        needle = expect.get("error_mentions")
        if needle and needle.lower() not in first["text"].lower():
            res["detail"] = f"Error message does not mention '{needle}'."
            return res
        res["passed"] = True
        res["detail"] = "Error handled with a clear message." if want_err else "OK"
        return res

    # all remaining checks need a successful call
    if first["is_error"]:
        res["actual"] = "error: " + short(first["text"])
        res["detail"] = "Call returned an error."
        return res

    value = parse_output(first)

    if "fields_equal" in expect:
        want = expect["fields_equal"]
        res["expected"] = want
        res["actual"] = value
        if not isinstance(value, dict):
            res["detail"] = "Output is not a JSON object."
            return res
        bad = {k: (v, value.get(k, "<missing>")) for k, v in want.items() if value.get(k, object()) != v}
        if bad:
            res["detail"] = "Field mismatch: " + "; ".join(
                f"{k} expected {short(e, 30)} got {short(a, 30)}" for k, (e, a) in bad.items())
            return res
        res["passed"], res["detail"] = True, "All expected fields match exactly."
        return res

    if "text_equals" in expect:
        res["expected"], res["actual"] = expect["text_equals"], first["text"]
        if first["text"] != expect["text_equals"]:
            res["detail"] = "Content differs from expected text."
            return res
        res["passed"], res["detail"] = True, "Content matches exactly."
        return res

    if "result_contains" in expect:
        want = expect["result_contains"]
        res["expected"], res["actual"] = f"item containing {want}", value
        hit = any(isinstance(i, dict) and all(i.get(k) == v for k, v in want.items())
                  for i in as_list(value))
        if not hit:
            res["detail"] = "No result item matched the expected fields."
            return res
        res["passed"], res["detail"] = True, "Expected result found."
        return res

    if expect.get("same_output"):
        outs = [parse_output(c) for c in calls]
        res["expected"] = f"identical output across {len(calls)} calls"
        if any(c["is_error"] for c in calls):
            res["detail"] = "At least one repeated call errored."
            res["actual"] = "error on repeat"
            return res
        if all(o == outs[0] for o in outs):
            res["actual"] = "identical"
            res["passed"], res["detail"] = True, f"Identical across {len(calls)} calls."
            return res
        diffs = sorted({k for o in outs if isinstance(o, dict) and isinstance(outs[0], dict)
                        for k in set(o) | set(outs[0]) if o.get(k) != outs[0].get(k)})
        res["actual"] = f"outputs differ in: {', '.join(diffs) or 'content'}"
        res["detail"] = f"Output changed between identical requests (field: {', '.join(diffs) or 'content'})."
        return res

    # --- property rules (used by the agent's own probes: they check behaviour, not exact values) ---
    props = {"non_empty", "fields_present", "valid_json"} & set(expect)
    if props:
        problems = []
        text = (first.get("text") or "").strip()
        if expect.get("non_empty") and not (text or first.get("structured")):
            problems.append("response is empty")
        if expect.get("valid_json"):
            try:
                json.loads(text)
            except Exception:
                problems.append("response is not valid JSON")
        if expect.get("fields_present"):
            fields = expect["fields_present"]
            items = as_list(value)
            obj = next((i for i in items if isinstance(i, dict)), None)
            if obj is None:
                problems.append("response has no JSON object to check fields on")
            else:
                missing = [f for f in fields if f not in obj]
                if missing:
                    problems.append("missing field(s): " + ", ".join(missing))
        res["expected"] = "; ".join(filter(None, [
            "non-empty response" if expect.get("non_empty") else "",
            "valid JSON" if expect.get("valid_json") else "",
            ("fields " + ", ".join(expect["fields_present"])) if expect.get("fields_present") else ""]))
        res["actual"] = value if not problems else "; ".join(problems)
        if problems:
            res["detail"] = "Response check failed: " + "; ".join(problems) + "."
            return res
        res["passed"], res["detail"] = True, "Response is well-formed."
        return res

    res["passed"], res["detail"] = True, "Call succeeded (no explicit expectation)."
    return res


def suggest(d: dict) -> str:
    """Deterministic fix hint for a discrepancy (we cannot see the server's code, so these are generic)."""
    m = d["message"]
    if m.startswith("Field mismatch"):
        return ("The tool returned a different value than expected. Check how that field is computed or "
                "stored, and compare it with your expected value.")
    if m.startswith("Content differs"):
        return ("The returned content does not match the source. Check that the tool reads the right data "
                "and does not alter it before returning.")
    if m.startswith("No result item"):
        return "The expected item is missing from the results. Check the search/filter logic and the data it runs on."
    if "does not mention" in m:
        return ("Make the error message specific: say what went wrong and include the offending input "
                "(for example 'Issue 999 not found').")
    if m.startswith("Expected an error"):
        return "The tool accepted invalid input without an error. Validate inputs and return a clear error."
    if m.startswith("Call returned an error"):
        return "The tool failed on a valid request. Check the server logs for the exception and fix the cause."
    if m.startswith("Output changed"):
        return ("Identical requests gave different output. Remove timestamps, counters or random values from "
                "the response, or make them deterministic.")
    if "exceeds the" in m:
        return "Profile this tool. Look for sleeps, repeated network calls or heavy work you can cache or remove."
    if m.startswith("Description shorter"):
        return "Rewrite the description to say what the tool does, what inputs it needs and what it returns."
    if "not exposed" in m:
        return "Expose this tool under the exact expected name, or remove it from the mandatory list."
    if m.startswith("Response check failed"):
        return "The tool answered, but not in the shape its description implies. Return a consistent, documented structure."
    if m.startswith("Call failed at protocol"):
        return "The server crashed or timed out. Check its logs and make the tool handle this input without hanging."
    if m.startswith("Not run"):
        return "Skipped by the read-only safety policy."
    return "Review this check against the tool's behaviour."


# ---------- scoring --------------------------------------------------------

def evaluate(config: dict, raw: dict) -> dict:
    weights = config["weights"]
    th = config["thresholds"]
    wsum = sum(weights.values()) or 1
    weights = {k: v * 100 / wsum for k, v in weights.items()}  # normalise to 100

    if not raw["connected"]:
        return {
            "target": raw["target"], "flag": "FAIL", "overall_score": 0,
            "flag_reasons": [f"Could not connect to the server: {raw['connect_error']}"],
            "categories": {}, "tests": [], "tools": [], "discrepancies": [],
            "summary": {"tests_total": 0, "tests_passed": 0, "avg_ms": None, "success_rate": 0},
            "weights": weights, "thresholds": th,
        }

    cases = {c["id"]: c for c in config["test_cases"]}
    verdicts = [check_case(cases[e["id"]], e) for e in raw["cases"]]

    # ----- category performance P_i (0..1) -----
    perf, detail = {}, {}
    for cat in ("accuracy", "reliability", "consistency"):
        vs = [v for v in verdicts if v["category"] == cat and not v["skipped"]]
        perf[cat] = (sum(v["passed"] for v in vs) / len(vs)) if vs else None
        detail[cat] = (f"{sum(v['passed'] for v in vs)}/{len(vs)} tests passed" if vs
                       else "Not measured: no tests in this category")

    max_ms = th["max_response_ms"]
    timed = [v for v in verdicts if v["avg_ms"] is not None]
    eff = [min(1.0, max_ms / v["avg_ms"]) if v["avg_ms"] > 0 else 1.0 for v in timed]
    perf["efficiency"] = sum(eff) / len(eff) if eff else None
    slow = [v for v in timed if v["avg_ms"] > max_ms]
    detail["efficiency"] = (f"{len(timed) - len(slow)}/{len(timed)} responses within {max_ms} ms"
                            if timed else "Not measured: no tests were executed")

    tools = raw["tools"]
    names = {t["name"] for t in tools}
    mandatory = config.get("mandatory_tools", [])
    missing = [m for m in mandatory if m not in names]
    f_present = (1 - len(missing) / len(mandatory)) if mandatory else 1.0
    f_desc = (sum(len(t["description"].strip()) >= MIN_DESCRIPTION_CHARS for t in tools) / len(tools)) if tools else 0.0
    func_cases = [v for v in verdicts if v["category"] == "functionality" and v["avg_ms"] is not None]
    pool = func_cases or [v for v in verdicts if v["avg_ms"] is not None]  # old behaviour when no probes exist
    ok_tools = {v["tool"] for v in pool if v["passed"]}
    tools_run = {v["tool"] for v in pool}
    f_work = (len(ok_tools) / len(tools_run)) if tools_run else 0.0
    perf["functionality"] = (f_present + f_desc + f_work) / 3
    detail["functionality"] = (f"{len(mandatory) - len(missing)}/{len(mandatory)} mandatory tools present; "
                               f"{round(f_desc * len(tools))}/{len(tools)} well described; "
                               f"{len(ok_tools)}/{len(tools_run)} tools passing a test")

    # Categories with nothing to measure are excluded and the remaining weights
    # are renormalised to 100, so an unmeasured category can never inflate the score.
    measured = [c for c in CATEGORIES if perf[c] is not None and weights.get(c, 0) > 0]
    msum = sum(weights[c] for c in measured) or 1
    eff_w = {c: (weights[c] * 100 / msum if c in measured else 0.0) for c in CATEGORIES}
    categories = {}
    for c in CATEGORIES:
        categories[c] = {
            "weight": round(eff_w[c], 2),
            "configured_weight": round(weights.get(c, 0), 2),
            "performance": None if perf[c] is None else round(perf[c], 4),
            "points": 0 if perf[c] is None else round(eff_w[c] * perf[c], 2),
            "detail": detail[c],
        }
    score = round(sum(eff_w[c] * perf[c] for c in measured), 1)
    unmeasured = [c for c in CATEGORIES if perf[c] is None]

    # ----- discrepancies -----
    disc = []
    for v in verdicts:
        if not v["passed"]:
            disc.append({"severity": "critical" if v["category"] in ("accuracy",) or v["safety_violation"] else "warning",
                         "test": v["name"], "category": v["category"], "message": v["detail"],
                         "expected": v["expected"], "actual": v["actual"], "origin": v["origin"], "test_id": v["id"]})
    for v in slow:
        if v["passed"]:  # passed but too slow
            disc.append({"severity": "warning", "test": v["name"], "category": "efficiency",
                         "message": f"Average response {v['avg_ms']:.0f} ms exceeds the {max_ms} ms target.",
                         "expected": f"<= {max_ms} ms", "actual": f"{v['avg_ms']:.0f} ms"})
    for m in missing:
        disc.append({"severity": "critical", "test": f"Mandatory tool '{m}'", "category": "functionality",
                     "message": "Mandatory tool is not exposed by the server.", "expected": "present", "actual": "missing"})
    for t in tools:
        if len(t["description"].strip()) < MIN_DESCRIPTION_CHARS:
            disc.append({"severity": "warning", "test": f"Tool '{t['name']}'", "category": "functionality",
                         "message": f"Description shorter than {MIN_DESCRIPTION_CHARS} characters; hard for an agent to use.",
                         "expected": f">= {MIN_DESCRIPTION_CHARS} chars", "actual": f"{len(t['description'].strip())} chars"})

    for d in disc:
        d["suggestion"] = suggest(d)

    # ----- flag -----
    reasons, flag = [], "PASS"
    critical = []
    if missing:
        critical.append(f"mandatory tools missing: {', '.join(missing)}")
    if any(v["safety_violation"] for v in verdicts):
        critical.append("a test targeted a tool blocked by the read-only safety policy")
    if score < th["warn_score"]:
        critical.append(f"score {score} below the fail threshold ({th['warn_score']})")
    if critical:
        flag, reasons = "FAIL", critical
    else:
        warn = []
        failed = [v for v in verdicts if not v["passed"]]
        if failed:
            warn.append(f"{len(failed)} test(s) failed")
        weak = [c for c in measured if perf[c] < th["category_pass"]]
        if weak:
            warn.append("categories below target: " + ", ".join(weak))
        if unmeasured:
            warn.append("not measured (no tests): " + ", ".join(unmeasured))
        if score < th["pass_score"]:
            warn.append(f"score {score} below pass threshold ({th['pass_score']})")
        if slow:
            warn.append(f"{len(slow)} response(s) slower than target")
        if warn:
            flag, reasons = "WARNING", warn
        else:
            reasons = ["All tests passed and every threshold was met."]

    base = config.get("baseline") or {}
    minimum, fail_below = th["pass_score"], th["warn_score"]
    baseline = {
        "minimum": minimum, "fail_below": fail_below,
        "mode": base.get("mode", "default"), "rationale": base.get("rationale", ""),
        "delta": round(score - minimum, 1),
        # the score only covers categories that were measured; this says how much of YOUR weighting that is
        "coverage": round(100 * sum(weights[c] for c in measured) / (sum(weights.values()) or 1)),
        "unmeasured": unmeasured,
        "bands": [{"label": "FAIL", "from": 0, "to": fail_below},
                  {"label": "WARNING", "from": fail_below, "to": minimum},
                  {"label": "PASS", "from": minimum, "to": 100}],
    }

    ran = [v for v in verdicts if not v["skipped"]]
    all_calls = [c for e in raw["cases"] for c in e["calls"]]
    ok_calls = [c for c in all_calls if not c.get("exception")]
    return {
        "target": raw["target"],
        "flag": flag,
        "flag_reasons": reasons,
        "overall_score": score,
        "categories": categories,
        "tests": verdicts,
        "tools": [{"name": t["name"], "description": t["description"], "blocked": t["blocked"]} for t in tools],
        "discrepancies": disc,
        "summary": {
            "tests_total": len(verdicts),
            "tests_passed": sum(v["passed"] for v in verdicts),
            "avg_ms": round(sum(c["ms"] for c in all_calls) / len(all_calls), 1) if all_calls else None,
            "success_rate": round(len(ok_calls) / len(all_calls), 4) if all_calls else 0,
            "tests_run": len(ran),
        },
        "weights": weights,
        "thresholds": th,
        "baseline": baseline,
    }


def main():
    cfg = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "config.json"
    raw_p = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "raw_results.json"
    out = Path(sys.argv[3]) if len(sys.argv) > 3 else HERE / "results.json"
    results = evaluate(json.loads(cfg.read_text(encoding="utf-8")), json.loads(raw_p.read_text(encoding="utf-8")))
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    s = results["summary"]
    print(f"[evaluator] {results['flag']}  score={results['overall_score']}/100  "
          f"tests={s['tests_passed']}/{s['tests_total']}  -> {out.name}")
    for c, d in results["categories"].items():
        print(f"            {c:<14}{d['performance']*100:5.1f}%  ({d['points']}/{d['weight']})  {d['detail']}")


if __name__ == "__main__":
    main()
