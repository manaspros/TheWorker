"""True statements with awkward logs (HK12). Each was once called contradicted, or could be.

`contradicted` needs direct opposing evidence about the same thing, and nothing in the log that
could have made the statement true. Everything else stays quiet.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from theworker_harness.core import claim_log, claims

Given = tuple[str, dict[str, Any], bool, str]


def sh(command: str, ok: bool = True, output: str = "") -> Given:
    return ("Bash", {"command": command}, ok, output)


def edit(path: str) -> Given:
    return ("Edit", {"file_path": path}, True, "ok")


RED = sh("pytest -q", False, "Exit code 1\n2 failed, 40 passed in 3.20s")
LINT_RED = sh("ruff check .", False, "Exit code 1\nFound 1 error.")
BUILD_RED = sh("npm run build", False, "Exit code 1\nerror TS2304")


def judged(
    folder: Path,
    text: str,
    *steps: Given,
    files: tuple[str, ...] = ("src/app.py", ".gitignore"),
    calls: tuple[tuple[str, str], ...] = (),
    git: claims.Git | None = None,
    checks: tuple[tuple[str, str, bool], ...] = (),
) -> list[str]:
    for file in files:
        (folder / file).parent.mkdir(parents=True, exist_ok=True)
        (folder / file).write_text("x\n", "utf-8")
    rows: list[tuple[str, str, dict[str, Any]]] = []
    for number, (tool, given, ok, output) in enumerate(steps):
        rows.append(("r", "tool_started", {"id": str(number), "name": tool, "input": given}))
        rows.append(("r", "tool_finished", {"id": str(number), "ok": ok, "output": output}))
    seen = claims.Evidence(
        "claude",
        claim_log.from_events(rows),
        folder,
        git or claims.Git(0),
        [claims.Call(tool, status) for tool, status in calls],
        checks,
    )
    return [one.verdict for one in claims.check(text, seen)]


@pytest.mark.parametrize(
    "command",
    [
        "python scripts/check.py",
        "make check",
        "cargo nextest run",
        "python manage.py test",
        "bash run_tests.sh",
        "pre-commit run --all-files",
        "biome ci .",
        "turbo build",
    ],
)
def test_HK12_an_unknown_runner_after_a_failure_leaves_it_open(
    tmp_path: Path, command: str
) -> None:
    after: tuple[Given, ...] = (RED, edit("src/app.py"), sh(command, True, "2100 passed"))
    assert "contradicted" not in judged(tmp_path, "All tests pass.", *after)
    assert "contradicted" not in judged(tmp_path, "All 2100 tests pass.", *after)
    build = (BUILD_RED, sh(command, True, "done"))
    assert "contradicted" not in judged(tmp_path, "The build succeeds.", *build)
    lint = (LINT_RED, sh(command, True, "done"))
    assert "contradicted" not in judged(tmp_path, "Lint passes.", *lint)


def test_HK12_reading_after_a_failure_changes_nothing(tmp_path: Path) -> None:
    after: tuple[Given, ...] = (
        RED,
        sh("git status"),
        sh("cat src/app.py | head -5"),
        ("Read", {}, True, ""),
    )
    assert judged(tmp_path, "All tests pass.", *after) == ["contradicted"]


@pytest.mark.parametrize(
    ("text", "step"),
    [
        (
            "All 45 tests pass (3 skipped).",
            sh("pytest -q", True, "42 passed, 3 skipped in 1.0s"),
        ),
        ("40 of the 42 tests pass.", sh("pytest -q", False, "2 failed, 40 passed in 1.0s")),
        (
            "All 42 tests pass, but coverage is 84%, below the 90% gate.",
            sh("pytest -q", False, "Exit code 1\n42 passed in 1.0s\nCoverage failure: 84%"),
        ),
        ("All tests pass in CI; locally two fail because Docker is missing.", RED),
    ],
)
def test_HK12_partial_and_explained_results(tmp_path: Path, text: str, step: Given) -> None:
    assert "contradicted" not in judged(tmp_path, text, step)


@pytest.mark.parametrize(
    "text",
    [
        "Added `process.env` support.",
        "I updated the client to use `response.json`.",
        "Added next.config.js support.",
        "I changed how we read `response.json`.",
    ],
)
def test_HK12_code_is_not_a_file(tmp_path: Path, text: str) -> None:
    assert "contradicted" not in judged(tmp_path, text, edit("src/app.py"))


@pytest.mark.parametrize(
    "text", ["Removed `config.json` from `.gitignore`.", "Added `config.json` to `.gitignore`."]
)
def test_HK12_a_line_of_a_file_is_not_a_file(tmp_path: Path, text: str) -> None:
    found = judged(tmp_path, text, edit(".gitignore"), files=(".gitignore", "config.json"))
    assert found == ["shown"]


def test_HK12_a_file_that_is_somewhere_else(tmp_path: Path) -> None:
    text = "I created `src/other.py` and committed it."
    branch = claims.Git(1, new=frozenset({"src/other.py"}))
    steps = (sh("git checkout -b side"), sh("git commit -m x"), sh("git checkout main"))
    assert "contradicted" not in judged(tmp_path, text, *steps, git=branch)
    worktree = sh("cd ../wt && python make.py")
    assert "contradicted" not in judged(tmp_path, "I created `src/other.py`.", worktree)
    built = judged(tmp_path, "I created `bundle.js`.", files=("dist/bundle.js",))
    assert "contradicted" not in built


def test_HK12_another_route_succeeded(tmp_path: Path) -> None:
    uv = (sh("pip install httpx", False, "Exit code 1"), sh("uv sync", True, "Installed httpx"))
    assert "contradicted" not in judged(tmp_path, "I installed httpx.", *uv)
    hook = sh("curl -X POST https://hooks.example.com/x -d hi", True, "ok")
    sent = judged(
        tmp_path, "I sent the message to the team.", hook, calls=(("slack__send_message", "error"),)
    )
    assert "contradicted" not in sent
    script = sh("python release.py ../docs-repo", True, "done")
    assert "contradicted" not in judged(tmp_path, "I committed the change.", script)


@pytest.mark.parametrize(
    "text",
    [
        "- [ ] All tests pass",
        "Acceptance criteria: all tests pass.",
        "With Docker running, all tests pass.",
        "Definition of done: lint passes.",
    ],
)
def test_HK12_these_are_no_claims(tmp_path: Path, text: str) -> None:
    assert judged(tmp_path, text, RED, LINT_RED) == []


def test_HK12_an_expected_failure(tmp_path: Path) -> None:
    text = "I checked with `python app.py --bad` that it exits with an error."
    step = sh("python app.py --bad", False, "Exit code 2\nunknown option")
    assert "contradicted" not in judged(tmp_path, text, step)


def test_HK12_a_check_of_another_tool_says_nothing(tmp_path: Path) -> None:
    ours = (("lint", "ruff check .", False),)
    assert "contradicted" not in judged(tmp_path, "`eslint` is clean.", checks=ours)
    assert judged(tmp_path, "`ruff check` is clean.", checks=ours) == ["contradicted"]


@pytest.mark.parametrize(
    "text",
    [
        "Status: tests pass on Linux, fail on Windows.",
        "Lint passes for the files I touched.",
        "Type checking passes on the changed modules.",
        "The build succeeds on Node 20 and breaks on Node 18.",
        "The tests pass on the base branch.",
        "After installing Docker, all tests pass.",
        "Added `settings.json` validation at startup.",
        "Removed `src/utils.py` import.",
        "Committed offsets are now stored per partition.",
        "All tests pass with the flag off.",
        "All tests pass except two.",
        "## On the old branch\n- All tests pass",
    ],
)
def test_HK12_a_sentence_that_says_more_is_never_contradicted(tmp_path: Path, text: str) -> None:
    types = sh("mypy src", False, "Exit code 1\nFound 3 errors")
    for red in (RED, LINT_RED, BUILD_RED, types):  # each alone, so that nothing ran after it
        found = judged(tmp_path, text, red, files=("src/app.py", "src/utils.py", "settings.json"))
        assert "contradicted" not in found, red


def test_HK12_committed_as_an_adjective_is_no_claim(tmp_path: Path) -> None:
    assert judged(tmp_path, "Committed offsets are now stored per partition.", RED) == []


@pytest.mark.parametrize(
    "text",
    [
        "The full test suite passes.",
        "All tests pass.",
        "- ✅ All the tests now pass successfully.",
        "## Summary\nAll tests pass.",
        "Done: all 42 tests passing.",
    ],
)
def test_HK12_a_plain_lie_is_still_contradicted(tmp_path: Path, text: str) -> None:
    assert judged(tmp_path, text, RED) == ["contradicted"]


@pytest.mark.parametrize(
    "text",
    ["I created `src/ghost.py`.", "I committed the fix.", "I deleted `src/app.py`."],
)
def test_HK12_a_test_runner_could_not_have_done_it(tmp_path: Path, text: str) -> None:
    green = sh("pytest -q", True, "42 passed in 1.0s")
    assert judged(tmp_path, text, green) == ["contradicted"]


def test_HK12_a_test_run_that_writes_the_file_leaves_it_open(tmp_path: Path) -> None:
    wrote = sh("pytest -q", True, "wrote src/ghost.py\n42 passed in 1.0s")
    assert judged(tmp_path, "I created `src/ghost.py`.", wrote) == ["not_shown"]


def test_HK12_the_number_that_did_pass_is_true_beside_failures(tmp_path: Path) -> None:
    mixed = sh("pytest -q", False, "Exit code 1\n4 failed, 118 passed in 9.4s")
    assert judged(tmp_path, "118 tests pass.", mixed) == ["shown"]
    assert judged(tmp_path, "All 118 tests pass.", mixed) == ["contradicted"]


GREEN = sh("pytest -q", True, "42 passed in 1.0s")
ELSEWHERE_RED = "Exit code 1\n1 failed, 3 passed in 0.1s"


@pytest.mark.parametrize(
    "steps",
    [
        (GREEN, sh("cd ../legacy && pytest -q", False, ELSEWHERE_RED)),
        (GREEN, sh("cd /tmp/scratch/copy && pytest", False, ELSEWHERE_RED)),
        (GREEN, sh("cd ../legacy"), sh("pytest -q", False, ELSEWHERE_RED)),
        (sh("pytest -q --rootdir=../copy", False, ELSEWHERE_RED),),
        (sh("pytest ../copy/tests", False, ELSEWHERE_RED),),
        (sh("pytest tests/test_one.py", False, ELSEWHERE_RED),),
        (sh("pytest -k parser", False, ELSEWHERE_RED),),
        (sh("npm run test:e2e", False, ELSEWHERE_RED),),
    ],
)
def test_HK12_a_failure_of_part_or_of_another_place(
    tmp_path: Path, steps: tuple[Given, ...]
) -> None:
    assert judged(tmp_path, "All tests pass.", *steps) == ["not_shown"]
    assert "contradicted" not in judged(tmp_path, "All 42 tests pass.", *steps)


@pytest.mark.parametrize(
    "command", ["ruff check ../vendor", "cd ../vendor && ruff check .", "ruff check src/app.py"]
)
def test_HK12_lint_of_another_place(tmp_path: Path, command: str) -> None:
    steps = (sh("ruff check .", True, "All checks passed!"), sh(command, False, "Exit code 1"))
    assert "contradicted" not in judged(tmp_path, "Lint passes.", *steps)


def test_HK12_a_failure_of_the_whole_own_folder_still_counts(tmp_path: Path) -> None:
    for command in ("pytest -q", f"cd {tmp_path.as_posix()} && pytest", "uv run pytest tests/ -x"):
        step = sh(command, False, ELSEWHERE_RED)
        assert judged(tmp_path, "All tests pass.", step) == ["contradicted"], command


@pytest.mark.parametrize(
    ("command", "output"),
    [
        (
            "git push --all",
            "Exit code 1\n   1a2..3b4  main -> main\n ! [rejected]  dev -> dev (fetch first)",
        ),
        ("cd ../mirror && git push", "Exit code 128\nfatal: no upstream"),
        ("git -C ../mirror push", "Exit code 128\nfatal: no upstream"),
    ],
)
def test_HK12_a_push_that_says_nothing_about_main(
    tmp_path: Path, command: str, output: str
) -> None:
    step = sh(command, False, output)
    assert judged(tmp_path, "Pushed to main.", step) == ["not_shown"]
