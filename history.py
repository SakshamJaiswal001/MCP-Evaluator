"""Saved evaluation runs (for the History page and run-to-run comparison). Stored as redacted JSON in runs/."""
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

import security

RUNS_DIR = Path(__file__).parent / "runs"
_LOCK = threading.Lock()
_ID = re.compile(r"^EV-\d{3,}$")


def _next_id() -> str:
    nums = [int(p.stem[3:]) for p in RUNS_DIR.glob("EV-*.json") if p.stem[3:].isdigit()]
    return f"EV-{(max(nums) + 1) if nums else 1:03d}"


def save(target_label: str, config: dict, results: dict) -> str:
    """Persist one run and return its id (EV-001, EV-002, ...)."""
    with _LOCK:
        RUNS_DIR.mkdir(exist_ok=True)
        rid = _next_id()
        doc = security.redact({
            "id": rid, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "target": target_label, "flag": results["flag"], "score": results["overall_score"],
            "summary": results["summary"], "baseline": results.get("baseline"),
            "config": {k: v for k, v in config.items() if k != "target"}, "results": results,
        })
        (RUNS_DIR / f"{rid}.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        return rid


def list_runs() -> list:
    out = []
    for p in sorted(RUNS_DIR.glob("EV-*.json"), reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({k: d.get(k) for k in ("id", "created_at", "target", "flag", "score", "summary", "baseline")})
    return out


def get(run_id: str) -> dict | None:
    if not _ID.match(run_id or ""):  # never build a path from unvalidated input
        return None
    p = RUNS_DIR / f"{run_id}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
