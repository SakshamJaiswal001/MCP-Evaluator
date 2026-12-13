"""Stage 3a: test engine (EXECUTION only).

Connects to ANY MCP server (local command over stdio, or a URL), discovers its
tools, runs every test case from the config and saves RAW outputs.
It does NOT judge anything; that is evaluator.py's job. Keeping execution and
evaluation separate means you can re-score without re-running the tests.

Target formats (config["target"]):
    {"command": "python", "args": ["server.py"], "cwd": "optional", "env": {}}
    {"url": "https://host/mcp"}          # streamable HTTP; a URL ending in /sse uses SSE
"""
import asyncio
import contextlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import security

HERE = Path(__file__).parent


def is_blocked(tool_name: str, patterns: list) -> bool:
    n = tool_name.lower()
    return any(p.lower() in n for p in patterns)


def _root_cause(e: BaseException) -> BaseException:
    while isinstance(e, BaseExceptionGroup) and e.exceptions:  # unwrap anyio TaskGroup noise
        e = e.exceptions[0]
    return e


@contextlib.asynccontextmanager
async def open_session(target: dict, timeout: float = 15):
    """Yield an initialised ClientSession for a stdio or URL target."""
    async with contextlib.AsyncExitStack() as stack:
        if target.get("url"):
            url = target["url"]
            if url.rstrip("/").endswith("/sse"):
                from mcp.client.sse import sse_client
                read, write = await stack.enter_async_context(sse_client(url))
            else:
                from mcp.client.streamable_http import streamablehttp_client
                read, write, _ = await stack.enter_async_context(streamablehttp_client(url))
        else:
            # NOT os.environ: the server under test is untrusted and must not inherit our API keys.
            env = security.safe_env(target.get("env"))
            # Resolve the executable ourselves: on Windows "npx" is really npx.cmd and a bare
            # name is not found without this.
            command = shutil.which(target["command"]) or target["command"]
            params = StdioServerParameters(
                command=command, args=target.get("args", []),
                cwd=target.get("cwd") or str(HERE), env=env,
            )
            read, write = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await asyncio.wait_for(session.initialize(), timeout=timeout)
        yield session


def extract(result) -> dict:
    """Turn an MCP CallToolResult into plain JSON-able data."""
    texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
    return {
        "is_error": bool(result.isError),
        "text": "\n".join(texts),
        "texts": texts,
        "structured": getattr(result, "structuredContent", None),
    }


async def call_once(session: ClientSession, tool: str, args: dict, timeout: float) -> dict:
    start = time.perf_counter()
    try:
        result = await asyncio.wait_for(session.call_tool(tool, args), timeout=timeout)
        out = extract(result)
        out["exception"] = None
    except asyncio.TimeoutError:
        out = {"is_error": True, "text": "", "texts": [], "structured": None,
               "exception": f"timeout after {timeout}s"}
    except Exception as e:  # protocol level failure / server crash
        out = {"is_error": True, "text": "", "texts": [], "structured": None,
               "exception": f"{type(e).__name__}: {e}"}
    out["ms"] = round((time.perf_counter() - start) * 1000, 1)
    return out


def tool_dicts(listing, read_only: bool, patterns: list) -> list:
    return [
        {
            "name": t.name,
            "description": t.description or "",
            "input_schema": t.inputSchema,
            "blocked": bool(read_only and is_blocked(t.name, patterns)),
        }
        for t in listing.tools
    ]


async def discover(target: dict, safety: dict | None = None, timeout: float = 15) -> dict:
    """Connect and list tools only. Used by the chat agent before any test is run."""
    safety = safety or {}
    out = {"connected": False, "error": None, "tools": []}
    try:
        async with open_session(target, timeout) as session:
            out["connected"] = True
            listing = await asyncio.wait_for(session.list_tools(), timeout=timeout)
            out["tools"] = tool_dicts(listing, safety.get("read_only", True),
                                      safety.get("blocked_tool_name_patterns", []))
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        e = _root_cause(e)
        out["error"] = f"{type(e).__name__}: {e}"
    return out


async def run(config: dict, on_event=None) -> dict:
    """Execute every test case and save raw outputs. `on_event(dict)` (optional) receives live progress
    (connected / case_start / case_done) so a UI can show execution as it happens. It never judges."""
    def emit(**ev):
        if on_event:
            try:
                on_event(ev)
            except Exception:
                pass

    target = config["target"]
    safety = config.get("safety", {})
    patterns = safety.get("blocked_tool_name_patterns", [])
    read_only = safety.get("read_only", True)
    timeout = config.get("thresholds", {}).get("call_timeout_s", 15)

    raw = {
        "target": target.get("name", "unknown"),
        "connected": False,
        "connect_error": None,
        "tools": [],
        "cases": [],
    }
    try:
        async with open_session(target, timeout) as session:
            raw["connected"] = True
            listing = await session.list_tools()
            raw["tools"] = tool_dicts(listing, read_only, patterns)
            blocked = {t["name"] for t in raw["tools"] if t["blocked"]}
            known = {t["name"] for t in raw["tools"]}
            emit(type="connected", tools=len(raw["tools"]), total=len(config["test_cases"]))

            for case in config["test_cases"]:
                entry = {"id": case["id"], "tool": case["tool"], "calls": [], "skipped": None}
                emit(type="case_start", id=case["id"], name=case.get("name", case["id"]), tool=case["tool"])
                if case["tool"] in blocked:
                    entry["skipped"] = "safety: tool blocked by read-only policy"
                elif case["tool"] not in known:
                    entry["skipped"] = "tool not exposed by server"
                else:
                    n = max(1, int(case.get("expect", {}).get("repeat", 1)))
                    for _ in range(n):
                        entry["calls"].append(
                            await call_once(session, case["tool"], case["input"], timeout)
                        )
                raw["cases"].append(entry)
                last = entry["calls"][-1] if entry["calls"] else {}
                emit(type="case_done", id=case["id"], skipped=entry["skipped"],
                     ms=round(sum(c["ms"] for c in entry["calls"]) / len(entry["calls"]), 1) if entry["calls"] else None,
                     is_error=bool(last.get("is_error")), exception=last.get("exception"))
    except BaseException as e:
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        e = _root_cause(e)
        raw["connect_error"] = f"{type(e).__name__}: {e} (check the server command or URL)"
    return raw


def main():
    cfg_path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "config.json"
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "raw_results.json"
    config = json.loads(cfg_path.read_text(encoding="utf-8"))
    raw = asyncio.run(run(config))
    out_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    n_calls = sum(len(c["calls"]) for c in raw["cases"])
    print(f"[engine] connected={raw['connected']} tools={len(raw['tools'])} "
          f"cases={len(raw['cases'])} calls={n_calls} -> {out_path.name}")
    if not raw["connected"]:
        print(f"[engine] connection failed: {raw['connect_error']}")


if __name__ == "__main__":
    main()
