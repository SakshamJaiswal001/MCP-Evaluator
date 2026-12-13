"""Tiny Groq client (stdlib only). Reads GROQ_API_KEY (and optional GROQ_MODEL) from the environment.

Groq exposes an OpenAI-compatible chat endpoint. We ask for a JSON object and
parse defensively, because models sometimes wrap JSON in prose or code fences.
"""
import json
import os
import re
import urllib.error
import urllib.request

import security

def _load_dotenv() -> dict:
    """Read KEY=value lines from a local .env / env.txt into a PRIVATE dict.

    They are deliberately NOT copied into os.environ: anything in os.environ is inherited by
    child processes, and the MCP servers we test are child processes (that was the key leak).
    """
    out = {}
    here = os.path.dirname(os.path.abspath(__file__))
    for name in (".env", "env.txt"):  # env.txt is easier to create on Windows
        try:
            for line in open(os.path.join(here, name), encoding="utf-8-sig"):
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out.setdefault(k.strip(), v.strip().strip('"').strip("'"))
        except OSError:
            pass
    return out


_DOTENV = _load_dotenv()


def _get(name: str, default: str = "") -> str:
    """Real environment wins over the dotfile, like before."""
    return (os.environ.get(name) or _DOTENV.get(name) or default).strip()


def _api_key() -> str:
    key = _get("GROQ_API_KEY")
    security.register_secret(key)  # so redact() can scrub this exact value anywhere it shows up
    return key

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "llama-3.3-70b-versatile"


class LLMError(Exception):
    pass


def available() -> bool:
    return bool(_api_key())


def extract_json(text: str) -> dict:
    text = text.strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        try:
            return json.loads(fence.group(1))
        except Exception:
            pass
    a, b = text.find("{"), text.rfind("}")
    if a != -1 and b > a:
        try:
            return json.loads(text[a:b + 1])
        except Exception:
            pass
    raise LLMError("The model did not return valid JSON.")


def _post(payload: dict, key: str, timeout: float) -> dict:
    req = urllib.request.Request(
        GROQ_URL,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            # Groq sits behind Cloudflare, which can reject the default Python-urllib agent.
            "User-Agent": "mcp-evaluator/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def chat_json(system: str, user: str, timeout: float = 45) -> dict:
    """Return the model's reply parsed as a JSON object. Raises LLMError on any failure."""
    key = _api_key()
    if not key:
        raise LLMError("GROQ_API_KEY is not set.")
    payload = {
        "model": _get("GROQ_MODEL", DEFAULT_MODEL),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
    }
    try:
        try:
            resp = _post(payload, key, timeout)
        except urllib.error.HTTPError as e:
            if e.code == 400:  # model may not support json mode: retry without it
                payload.pop("response_format")
                resp = _post(payload, key, timeout)
            else:
                raise
        return extract_json(resp["choices"][0]["message"]["content"])
    except LLMError:
        raise
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode()[:200]
        except Exception:
            pass
        raise LLMError(security.redact_text(f"Groq API error {e.code}. {detail}"))
    except Exception as e:
        raise LLMError(security.redact_text(f"Could not reach the Groq API: {type(e).__name__}: {e}"))
