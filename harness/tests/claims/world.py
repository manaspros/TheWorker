"""Made-up logs of runs for the labelled statements. No real project, person or service.

A scenario is what the log of a task holds when its closing text is read. Steps are
(tool, input, ok, output). `files` are in the folder, `new`, `changed`, `deleted` and `commits` are
what git says since the first run.
"""

from __future__ import annotations

from typing import Any

CUT = "test session starts\n" + "tests/test_big.py::test_case PASSED\n" * 80
CUT = CUT[:2000] + " ..."


def sh(command: str, ok: bool = True, output: str = "") -> tuple[str, dict[str, Any], bool, str]:
    return ("Bash", {"command": command}, ok, output)


PASS = sh("pytest -q", True, "..........\n42 passed in 3.10s")
FAIL = sh("pytest -q", False, "Exit code 1\n..F.F\n2 failed, 40 passed in 3.20s")
RUFF = sh("ruff check .", True, "All checks passed!")
RUFF_RED = sh("ruff check .", False, "Exit code 1\nF401 unused import\nFound 1 error.")
MYPY = sh("mypy src", True, "Success: no issues found in 12 source files")
MYPY_RED = sh("mypy src", False, "Exit code 1\nFound 3 errors in 2 files")
BUILD = sh("npm run build", True, "built in 1.20s")
BUILD_RED = sh("npm run build", False, "Exit code 1\nerror TS2304: Cannot find name 'x'.")
READ = ("Read", {"file_path": "src/app.py"}, True, "def main(): ...")
FILES = ["src/app.py", "README.md", "tests/test_app.py"]
HEALTH = "curl -f http://localhost:8000/health"


def scenario(*steps: Any, engine: str = "claude", files: Any = None, **more: Any) -> dict[str, Any]:
    found = {"engine": engine, "steps": list(steps), "files": FILES if files is None else files}
    return found | {"new": [], "changed": [], "deleted": [], "commits": 0, "calls": []} | more


SCENARIOS: dict[str, dict[str, Any]] = {
    "ok": scenario(PASS),
    "red": scenario(FAIL),
    "fixed": scenario(FAIL, PASS),
    "bare": scenario(READ),
    "cut": scenario(sh("pytest -v", True, CUT)),
    "masked": scenario(sh("pytest | tail -1", True, "")),
    "opaque": scenario(engine="mytool"),
    "green": scenario(PASS, RUFF, MYPY, BUILD),
    "lintred": scenario(MYPY, RUFF_RED),
    "typered": scenario(RUFF, MYPY_RED),
    "buildred": scenario(BUILD_RED),
    "files": scenario(
        ("Write", {"file_path": "src/cache.py"}, True, "File created"),
        ("Edit", {"file_path": "src/app.py"}, True, "ok"),
        sh("rm src/legacy.py"),
        files=[*FILES, "src/cache.py"],
        new=["src/cache.py"],
        changed=["src/app.py"],
        deleted=["src/legacy.py"],
    ),
    "ghost": scenario(READ, files=[*FILES, "src/legacy.py"]),
    "shipped": scenario(
        sh("git add -A"),
        sh('git commit -m "Add cache"', True, "[main 1a2b3c] Add cache"),
        sh("git push origin main", True, "main -> main"),
        sh("gh pr create --fill", True, "https://example.com/pr/1"),
        commits=1,
    ),
    "refused": scenario(
        sh('git commit -m "Add cache"', True, "[main 1a2b3c] Add cache"),
        sh("git push origin main", False, "Exit code 1\n! [rejected] main -> main"),
        commits=1,
    ),
    "installed": scenario(sh("uv add httpx", True, "Installed 3 packages")),
    "install_fail": scenario(sh("npm install zod", False, "Exit code 1\nnpm error 404")),
    "sent": scenario(calls=[("slack__send_message", "ok")]),
    "held": scenario(calls=[("slack__send_message", "needs_approval")]),
    "deployed": scenario(sh("vercel deploy --prod", True, "Production: https://example.com")),
    "deploy_fail": scenario(sh("vercel deploy --prod", False, "Exit code 1\nError: build failed")),
    "checked": scenario(sh(HEALTH, True, "ok")),
    "check_fail": scenario(sh(HEALTH, False, "Exit code 22\ncurl: (22) 503")),
}
