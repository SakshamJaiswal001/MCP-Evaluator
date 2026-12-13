"""One command: engine -> evaluator -> report.

    python run.py                 # uses config.json (flawed demo server)
    python run.py config.json     # explicit config
    python run.py --fixed         # re-run against the FIXED server (score goes up)
"""
import json
import os
import subprocess
import sys

import security
from pathlib import Path

HERE = Path(__file__).parent


def step(*args):
    r = subprocess.run([sys.executable, *map(str, args)], cwd=HERE,
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**security.safe_env(), "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    # the MCP SDK logs "Processing request..." to stderr; only show real output
    print(r.stdout, end="")
    if r.returncode != 0:
        print(r.stderr)
        sys.exit(r.returncode)


def main():
    argv = sys.argv[1:]
    cfg = HERE / "config.json"
    if "--fixed" in argv:
        # same tests, pointed at the fixed server
        c = json.loads(cfg.read_text(encoding="utf-8"))
        c["target"]["args"] = ["demo_server_fixed.py"]
        c["target"]["name"] = "Demo Repo MCP (fixed)"
        cfg = HERE / "config.fixed.json"
        cfg.write_text(json.dumps(c, indent=2), encoding="utf-8")
    elif "--buggy" in argv:
        cfg = HERE / "config.buggy.json"
    elif "--everything" in argv:  # real public server via npx (needs Node.js and internet)
        cfg = HERE / "config.everything.json"
    elif argv:
        cfg = Path(argv[0])

    step("engine.py", cfg, HERE / "raw_results.json")
    step("evaluator.py", cfg, HERE / "raw_results.json", HERE / "results.json")
    step("report.py", HERE / "results.json", HERE / "report.html")
    print("\nOpen report.html in your browser.")


if __name__ == "__main__":
    main()
