"""Secret hygiene for the evaluator.

THE BUG THIS FIXES: the engine used to start every target MCP server with
`env={**os.environ, ...}`, so a server under test (including an uploaded .py/.js file)
inherited GROQ_API_KEY and could print or send it. Three layers now protect the key:

  1. llm.py keeps the key in a private variable and never writes it to os.environ.
  2. safe_env() gives target servers an ALLOWLISTED environment, and drops anything that
     looks like a secret even if it was in the allowlist's neighbourhood.
  3. redact() scrubs key-shaped strings from everything that is saved or sent to the browser
     (a server could still echo a key it was given on purpose, or one you pasted in chat).
"""
import os
import re

# Variables a child process legitimately needs to start and find its runtime.
_ALLOW = {
    "PATH", "PATHEXT", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "TEMP", "TMP", "TMPDIR", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS",
    "LANG", "LC_ALL", "LC_CTYPE", "TERM", "SHELL", "USER", "USERNAME", "LOGNAME",
    "PYTHONIOENCODING", "PYTHONUTF8", "PYTHONPATH", "VIRTUAL_ENV", "NODE_PATH", "NODE_OPTIONS",
    "NPM_CONFIG_CACHE", "NPM_CONFIG_PREFIX", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
}
# Even if explicitly passed through, names like these are never forwarded from OUR environment.
_SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|COOKIE|SESSION|PRIVATE)", re.I)

# Key shapes to scrub from text. Order matters little; each is replaced by [REDACTED].
_PATTERNS = [
    re.compile(r"gsk_[A-Za-z0-9]{16,}"),                        # Groq
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"),                  # Anthropic
    re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),                      # OpenAI-style
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),                  # GitHub
    re.compile(r"github_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),                            # AWS access key id
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),                     # Google API key
    re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"),               # Slack
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{20,}", re.I),
    re.compile(r"(?i)\b([A-Z0-9_]*(?:API_?KEY|SECRET|TOKEN|PASSWORD)[A-Z0-9_]*)\s*[=:]\s*['\"]?[^\s'\"]{8,}"),
]
_extra_secrets: set[str] = set()


def register_secret(value: str | None) -> None:
    """Remember an exact secret value so redact() can scrub it wherever it appears."""
    if value and len(value) >= 8:
        _extra_secrets.add(value)


def safe_env(explicit: dict | None = None) -> dict:
    """Minimal environment for a target server. `explicit` (target.env) is passed through as given,
    because the user chose to provide it for that server."""
    env = {k: v for k, v in os.environ.items() if k.upper() in _ALLOW and not _SECRET_NAME.search(k)}
    env.update({str(k): str(v) for k, v in (explicit or {}).items()})
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    return env


def redact_text(s: str) -> str:
    for v in _extra_secrets:
        s = s.replace(v, "[REDACTED]")
    for p in _PATTERNS:
        if p.groups:
            s = p.sub(lambda m: m.group(1) + "=[REDACTED]", s)
        else:
            s = p.sub("[REDACTED]", s)
    return s


def redact(obj):
    """Recursively scrub strings inside dicts / lists. Returns a new object."""
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        return {k: redact(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    return obj
