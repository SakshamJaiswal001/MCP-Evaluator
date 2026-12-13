"""Demo Repo MCP server (the target under test).

Mimics a tiny GitHub-style MCP server with KNOWN data, so every expected
value is certain. It has two deliberately planted flaws so the evaluator
has real, reproducible problems to catch:

  * get_issue   -> returns a different "updated_at" on repeat calls
                   (inconsistent output)
  * search_code -> artificially slow (~1.5 s)

Everything else is well behaved. Run directly (stdio transport):
    python demo_server.py
"""
import itertools
import time

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("demo-repo")

REPOS = {
    "demo": {"name": "demo", "owner": "acme", "stars": 42, "language": "Python"},
    "tools": {"name": "tools", "owner": "acme", "stars": 7, "language": "Go"},
}

ISSUES = {
    1: {"id": 1, "repo": "demo", "title": "Fix login bug", "state": "open"},
    2: {"id": 2, "repo": "demo", "title": "Add dark mode", "state": "closed"},
}

FILES = {
    ("demo", "README.md"): "# Demo\nA demo repository.\n",
    ("demo", "main.py"): "print('hello world')\n",
}

_issue_calls = itertools.count(1)


@mcp.tool()
def get_repo(name: str) -> dict:
    """Get details (name, owner, stars, language) for a repository by its exact name."""
    if name not in REPOS:
        raise ValueError(f"Repository '{name}' not found. Known repositories: {sorted(REPOS)}")
    return REPOS[name]


@mcp.tool()
def get_issue(id: int) -> dict:
    """Get one issue (id, repo, title, state, updated_at) by its numeric issue id."""
    if id not in ISSUES:
        raise ValueError(f"Issue {id} not found")
    issue = dict(ISSUES[id])
    # PLANTED FLAW: value changes on every call -> inconsistent output.
    issue["updated_at"] = f"2026-12-12T10:00:{next(_issue_calls):02d}Z"
    return issue


@mcp.tool()
def get_file(repo: str, path: str) -> str:
    """Return the text content of a file at the given path inside a repository."""
    key = (repo, path)
    if key not in FILES:
        raise ValueError(f"File '{path}' not found in repository '{repo}'")
    return FILES[key]


@mcp.tool()
def search_code(query: str) -> list:
    """Search all files for a text query and return matching file paths with the matching line."""
    time.sleep(1.5)  # PLANTED FLAW: slow
    results = []
    for (repo, path), content in FILES.items():
        for line in content.splitlines():
            if query.lower() in line.lower():
                results.append({"repo": repo, "path": path, "line": line})
    return results


if __name__ == "__main__":
    mcp.run(transport="stdio")
