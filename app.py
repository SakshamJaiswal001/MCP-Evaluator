"""MCP Evaluator: Flask API + React dashboard.

    python app.py                # opens http://127.0.0.1:5000

The React UI lives in frontend/ (Vite). `npm run build` there writes frontend/dist, which this file serves.
For UI development run `npm run dev` in frontend/ (it proxies /api to this server).

SECURITY
  * This app EXECUTES the server command you type or the file you attach (that is how a local MCP server is
    started), so it binds to 127.0.0.1 only. Never expose it, and only attach code you trust.
  * Target servers get an allowlisted environment (see security.py), so they cannot read your GROQ_API_KEY.
  * Every response and every saved run is passed through security.redact().
"""
import os
import threading
import uuid
import webbrowser
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory
from werkzeug.utils import secure_filename

import agent
import history
import llm
import report
import security

HERE = Path(__file__).parent
DIST = HERE / "frontend" / "dist"
UPLOAD_DIR = HERE / "uploads"
ALLOWED_EXT = {".py", ".js", ".mjs", ".cjs"}

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB per upload
CONVS: dict[str, agent.Conversation] = {}
UPLOADS: dict[str, tuple[str, str]] = {}  # token -> (session id, absolute path). Clients never send paths.
LOCK = threading.Lock()


def _conv(sid: str) -> agent.Conversation | None:
    with LOCK:
        return CONVS.get(sid)


def _target_label(conv: agent.Conversation) -> str | None:
    if conv.config:
        return conv.config["target"].get("name")
    return agent._target_label(conv.target) if conv.target else None


def _snapshot(conv: agent.Conversation) -> dict:
    """Everything the dashboard needs to draw itself (redacted)."""
    return security.redact({
        "stage": conv.stage, "target": _target_label(conv), "running": conv.running,
        "tools": [{"name": t["name"], "description": t["description"], "blocked": t["blocked"],
                   "input_schema": t["input_schema"]} for t in conv.tools],
        "config": conv.config, "baseline": conv.baseline, "results": conv.results, "run_id": conv.run_id,
        "llm": llm.available(),
    })


def _finish(conv: agent.Conversation, out: dict, sid: str) -> dict:
    ui = out.get("ui")
    if ui and ui.get("type") == "report_link":
        ui = {"type": "report_link", "url": f"/report/{sid}"}
    elif ui and ui.get("type") in ("results", "config"):
        ui = {"type": ui["type"]}   # the dashboard reads the data from /api/session instead
    chips = out.get("chips") or {"done": ["what should I fix first?", "show the full report", "run again"],
                                 "review": ["run", "show tests"]}.get(conv.stage, [])
    return security.redact({"messages": out["messages"], "ui": ui, "chips": chips,
                            "stage": conv.stage, "state": _snapshot(conv)})


def _err(text: str, conv: agent.Conversation | None = None, code: int = 200):
    body = {"messages": [{"role": "assistant", "text": security.redact_text(text)}], "ui": None, "chips": [],
            "stage": conv.stage if conv else None}
    if conv:
        body["state"] = _snapshot(conv)
    return jsonify(body), code


# ---------------------------------------------------------------- UI
@app.get("/")
def index():
    if (DIST / "index.html").exists():
        return send_from_directory(DIST, "index.html")
    return Response("The dashboard has not been built yet. Run:  cd frontend && npm install && npm run build",
                    status=503, mimetype="text/plain")


@app.get("/assets/<path:name>")
def assets(name):
    return send_from_directory(DIST / "assets", name)


@app.get("/favicon.svg")
def favicon():
    return send_from_directory(DIST, "favicon.svg")


# ---------------------------------------------------------------- API
@app.get("/api/health")
def health():
    return jsonify({"ok": True, "llm": llm.available(), "model": llm._get("GROQ_MODEL", llm.DEFAULT_MODEL)})


@app.post("/api/start")
def start():
    sid = uuid.uuid4().hex
    with LOCK:
        CONVS[sid] = agent.Conversation()
    return jsonify({"sid": sid, "llm": llm.available(), "message": agent.start_message(),
                    "chips": ["python buggy_server.py", "python demo_server.py"]})


@app.get("/api/session/<sid>")
def session(sid):
    conv = _conv(sid)
    if not conv:
        return jsonify({"error": "Session expired."}), 404
    return jsonify(_snapshot(conv))


@app.get("/api/progress/<sid>")
def progress(sid):
    conv = _conv(sid)
    if not conv:
        return jsonify({"error": "Session expired."}), 404
    events = list(conv.progress)
    since = request.args.get("since", type=int, default=0)
    reset = since > len(events)          # a new run started and the log was cleared
    if reset:
        since = 0
    return jsonify({"running": conv.running, "reset": reset, "events": security.redact(events[since:]),
                    "next": len(events)})


@app.post("/api/upload")
def upload():
    sid = request.form.get("sid", "")
    f = request.files.get("file")
    if not _conv(sid):
        return jsonify({"error": "Session expired. Reload the page."}), 404
    if not f or not f.filename:
        return jsonify({"error": "No file received."}), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ALLOWED_EXT:
        return jsonify({"error": f"Unsupported file type '{ext or 'none'}'. Attach a .py or .js MCP server file."}), 400
    name = secure_filename(f.filename) or f"server{ext}"
    token = uuid.uuid4().hex
    folder = UPLOAD_DIR / token
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    f.save(path)
    with LOCK:
        UPLOADS[token] = (sid, str(path))
    return jsonify({"token": token, "name": name})


@app.errorhandler(413)
def too_big(_e):
    return jsonify({"error": "That file is too large (limit 2 MB)."}), 413


@app.post("/api/message")
def message():
    body = request.get_json(force=True, silent=True) or {}
    sid = body.get("sid", "")
    conv = _conv(sid)
    if not conv:
        return jsonify({"error": "Session expired. Reload the page."}), 404
    if conv.running:
        return _err("An evaluation is still running. I will be free in a moment.", conv)
    attachment = None
    token = body.get("attachment")
    if token:
        with LOCK:
            owner, path = UPLOADS.get(token, (None, None))
        if owner != sid:
            return jsonify({"error": "That attachment is no longer available. Attach it again."}), 400
        attachment = path
    try:
        return jsonify(_finish(conv, agent.handle(conv, body.get("text", ""), attachment=attachment), sid))
    except Exception as e:  # never leave the chat hanging
        return _err(f"Something went wrong: {type(e).__name__}: {e}", conv)


@app.post("/api/run")
def run():
    body = request.get_json(force=True, silent=True) or {}
    sid = body.get("sid", "")
    conv = _conv(sid)
    if not conv or not conv.config:
        return jsonify({"error": "Nothing to run yet."}), 400
    if conv.running:
        return jsonify({"error": "An evaluation is already running."}), 409
    try:
        return jsonify(_finish(conv, agent.run_current(conv, body.get("config") or None), sid))
    except Exception as e:
        conv.running = False
        return _err(f"Run failed: {type(e).__name__}: {e}", conv)


@app.get("/api/runs")
def runs():
    return jsonify({"runs": history.list_runs()})


@app.get("/api/runs/<rid>")
def run_detail(rid):
    d = history.get(rid)
    return (jsonify(d), 200) if d else (jsonify({"error": "Run not found."}), 404)


@app.get("/api/runs/<rid>/export")
def run_export(rid):
    d = history.get(rid)
    if not d:
        return jsonify({"error": "Run not found."}), 404
    if request.args.get("format") == "html":
        return Response(report.render_html(d["results"]), mimetype="text/html",
                        headers={"Content-Disposition": f"attachment; filename={rid}.html"})
    return Response(jsonify(d).get_data(), mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename={rid}.json"})


@app.get("/report/<sid>")
def full_report(sid):
    conv = _conv(sid)
    if not conv or not conv.results:
        return "No report yet. Run an evaluation first.", 404
    return report.render_html(conv.results)


if __name__ == "__main__":
    url = "http://127.0.0.1:5000"
    print(f"MCP Evaluator: {url}   (Groq key set: {llm.available()}; UI built: {(DIST / 'index.html').exists()})")
    if not os.environ.get("MCP_EVAL_NO_BROWSER"):
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
