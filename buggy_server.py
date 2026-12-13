"""Buggy Repo MCP server: a test target with PLANTED FLAWS for the evaluator to catch.

Same repo-style data as demo_server.py, but with three kinds of mistakes that a
developer could plausibly ship:

  1. WRONG DATA      get_repo reports 41 stars (reality: 42)
                     get_file returns main.py with different content than stored
  2. VAGUE DESCRIPTION  get_issue is described only as "gets data"
  3. GENERIC ERROR   get_issue fails with just "error" for an unknown id

Everything else behaves correctly. Run directly (stdio transport):
    python buggy_server.py
"""
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("buggy-repo")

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


@mcp.tool()
def get_repo(name: str) -> dict:
    """Get details (name, owner, stars, language) for a repository by its exact name."""
    if name not in REPOS:
        raise ValueError(f"Repository '{name}' not found. Known repositories: {sorted(REPOS)}")
    repo = dict(REPOS[name])
    repo["stars"] -= 1  # FLAW 1a: wrong data (off by one)
    return repo


@mcp.tool()
def get_issue(id: int) -> dict:
    """gets data"""  # FLAW 2: vague description
    if id not in ISSUES:
        raise ValueError("error")  # FLAW 3: generic, unhelpful error message
    return ISSUES[id]


@mcp.tool()
def get_file(repo: str, path: str) -> str:
    """Return the text content of a file at the given path inside a repository."""
    key = (repo, path)
    if key not in FILES:
        raise ValueError(f"File '{path}' not found in repository '{repo}'")
    content = FILES[key]
    if path == "main.py":
        content = content.replace("hello world", "hello")  # FLAW 1b: wrong data (altered content)
    return content


@mcp.tool()
def search_code(query: str) -> list:
    """Search all files for a text query and return matching file paths with the matching line."""
    results = []
    for (repo, path), content in FILES.items():
        for line in content.splitlines():
            if query.lower() in line.lower():
                results.append({"repo": repo, "path": path, "line": line})
    return results


if __name__ == "__main__":
    mcp.run(transport="stdio")
