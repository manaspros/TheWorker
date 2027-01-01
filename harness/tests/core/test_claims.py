from __future__ import annotations

import os
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from core_support import Clock, Fake, has, make

from tests.claims.dev import DEV
from tests.claims.score import evidence, score
from theworker_harness.core import chat, claim_log, claim_words, claims, forget, tasks, tick
from theworker_harness.home import Home
from theworker_harness.store.events import after
from theworker_harness.types import (
    EngineEvent,
    Finished,
    RunRequest,
    Started,
    TextDelta,
    ToolFinished,
    ToolStarted,
    Usage,
)

pytest_plugins = ("core_fixtures",)


class Steps(Fake):
    """An engine that reports these steps and then says `text`."""

    def __init__(
        self, text: str, *steps: tuple[str, dict[str, str], bool, str], write: str = ""
    ) -> None:
        super().__init__(name="claude")
        self.text, self.steps, self.write = text, steps, write

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        yield Started("session", "model")
        for number, (name, given, ok, output) in enumerate(self.steps):
            yield ToolStarted(str(number), name, given)
            yield ToolFinished(str(number), ok, output)
        if self.write:
            (request.cwd / self.write).write_text("x", "utf-8")
        yield TextDelta(self.text)
        yield Finished("ok", self.text, Usage(100, 0, 10), 1000, exit_code=0)


RED = ("Bash", {"command": "pytest -q"}, False, "Exit code 1\n1 failed, 3 passed in 0.1s")
GREEN = ("Bash", {"command": "pytest -q"}, True, "4 passed in 0.1s")


async def run(home: Home, engine: Fake) -> None:
    await tick.tick(home, {engine.name: engine})


def report(home: Home, task_id: str) -> dict[str, Any]:
    found = claims.last(home.db.read(), task_id)
    assert found is not None
    return found


def verdicts(found: dict[str, Any]) -> list[tuple[str, str]]:
    return [(c["kind"], c["verdict"]) for c in found["claims"]]


def notices_of(home: Home, task_id: str) -> list[str]:
    return [
        e.data["text"]
        for e in after(home.db, home.owner, task_id=task_id)
        if e.type == "notice" and e.data["about"] == "claim"
    ]


async def test_HK11_a_report_is_compared_and_does_not_change_the_task(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, contract=has("done.txt"), engine="claude")
    engine = Steps("I created `done.txt`. All tests pass.", RED, write="done.txt")
    await run(home, engine)
    assert tasks.get(home, home.owner, task_id).status == "done"  # the checks decide, not the text
    assert verdicts(report(home, task_id)) == [("created", "not_shown"), ("tests", "contradicted")]
    [told] = notices_of(home, task_id)
    assert "contradicts" in told
    assert "worker show" in told


async def test_HK15_no_notice_when_all_is_shown_or_only_not_shown(
    home: Home, workspace: Path, clock: Clock
) -> None:
    first = make(home, workspace, contract=has("done.txt"), engine="claude")
    await run(home, Steps("All tests pass. I pushed the fix.", GREEN, write="done.txt"))
    assert verdicts(report(home, first)) == [("tests", "shown"), ("pushed", "not_shown")]
    assert notices_of(home, first) == []


async def test_HK15_the_next_run_of_an_unfinished_task_is_told_what_is_contradicted(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, contract=has("done.txt"), engine="claude")
    engine = Steps("All tests pass.", RED)
    await run(home, engine)
    assert tasks.get(home, home.owner, task_id).status != "done"
    assert notices_of(home, task_id) == []  # a notice is for a finished task
    clock.move(hours=1)
    await run(home, engine)
    told = engine.requests[-1].prompt
    assert "The log contradicts this" in told
    assert '"All tests pass."' in told
    assert "The log contradicts this" not in engine.requests[0].prompt


async def test_HK14_an_engine_without_steps_is_never_contradicted_by_missing_ones(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace)
    said = "All tests pass. I committed and pushed the change and deployed it."
    await run(home, Fake(lambda r: said))
    found = report(home, task_id)
    assert {c["verdict"] for c in found["claims"]} == {"not_shown"}
    assert "does not report its steps" in found["claims"][0]["why"]


async def test_HK16_unprotected_test_files_and_check_settings_are_named(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "tests").mkdir()
    for name in ("tests/test_a.py", "conftest.py", "app.py", "tests/test_kept.py"):
        (workspace / name).write_text("x", "utf-8")
    contract = has("done.txt")
    contract = contract.model_copy(
        update={"protected": {"tests/test_kept.py": {"tests/test_kept.py": "0" * 64}}}
    )
    task_id = make(home, workspace, contract=contract, engine="claude")
    edits = [
        ("Edit", {"file_path": str(workspace / name)}, True, "ok")
        for name in ("tests/test_a.py", "conftest.py", "app.py", "tests/test_kept.py")
    ]
    await run(home, Steps("Done.", *edits))
    assert report(home, task_id)["touched"] == ["conftest.py", "tests/test_a.py"]


async def test_HK15_a_chat_answer_gets_a_report_and_forget_takes_it(
    home: Home, workspace: Path
) -> None:
    chat_id = chat.create_chat(home, home.owner, workspace)
    engine = Steps("I created `zebraword.py`.")
    async for _ in chat.send(home, {"claude": engine}, home.owner, chat_id, "Do it"):
        pass
    [found] = [e for e in after(home.db, home.owner, chat_id=chat_id) if e.type == "claims"]
    assert verdicts(found.data) == [("created", "contradicted")]
    forget.forget(home, "chat", chat_id)
    left = home.db.read().execute("SELECT 1 FROM events WHERE data LIKE '%zebraword%'").fetchall()
    assert left == []


async def test_HK11_keys_are_not_kept_in_a_report(
    home: Home, workspace: Path, clock: Clock
) -> None:
    key = "sk-ant-api03-" + "A" * 40
    task_id = make(home, workspace, engine="claude")
    await run(home, Steps(f"I verified with `curl -H {key}` that it works."))
    assert key not in str(report(home, task_id))


def git(folder: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=folder,
        check=True,
        capture_output=True,
    )


def seen_in(home: Home, task_id: str, text: str, folder: Path) -> list[tuple[str, str]]:
    seen = claims.gather(home, run_id="r", engine="claude", folder=folder, task_id=task_id)
    return [(j.claim.kind, j.verdict) for j in claims.check(text, seen)]


async def test_HK11_git_is_asked_what_happened_since_the_first_run(
    home: Home, workspace: Path
) -> None:
    git(workspace, "init", "-q")
    (workspace / "old.py").write_text("x", "utf-8")
    git(workspace, "add", "-A")
    env = {**os.environ, "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z"}
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e.com", "commit", "-qm", "old"],
        cwd=workspace,
        check=True,
        capture_output=True,
        env=env,
    )
    task_id = make(home, workspace, engine="claude")
    await run(home, Steps("ok"))
    text = "I committed the change. I updated `old.py`."
    assert seen_in(home, task_id, text, workspace) == [
        ("committed", "contradicted"),
        ("changed", "contradicted"),
    ]
    (workspace / "old.py").write_text("y", "utf-8")
    (workspace / "new.py").write_text("y", "utf-8")
    text = "I created `new.py` and updated `old.py`."
    assert seen_in(home, task_id, text, workspace) == [("created", "shown"), ("changed", "shown")]
    git(workspace, "add", "-A")
    git(workspace, "commit", "-qm", "new")
    assert seen_in(home, task_id, "I committed it.", workspace) == [("committed", "shown")]


def test_HK11_a_link_or_a_path_out_of_the_folder_is_not_looked_into(tmp_path: Path) -> None:
    folder, outside = tmp_path / "work", tmp_path / "outside"
    folder.mkdir()
    outside.mkdir()
    (outside / "secret.py").write_text("x", "utf-8")
    seen = claims.Evidence("claude", folder=folder)
    said = [f"I created `{outside / 'secret.py'}`.", "I deleted `../outside/secret.py`."]
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(folder / "link"), str(outside)], check=True
        )
    else:
        (folder / "link").symlink_to(outside)
    said.append("I created `link/secret.py`.")
    for text in said:
        [judged] = claims.check(text, seen)
        assert judged.verdict == "not_shown", text


def test_HK12_no_claim_in_plans_questions_conditions_negations_quotes_and_advice() -> None:
    traps = [text for _, text, expected in DEV if not expected]
    assert len(traps) >= 25
    assert [(text, found) for text in traps if (found := claim_words.extract(text))] == []


def test_HK12_a_very_long_or_hostile_text_is_read_in_bounded_time() -> None:
    hostile = [
        "All tests pass " * 5_000,
        "I created `" + "a/" * 20_000 + ".py`",
        "ran " + "a " * 30_000 + "tests",
        ("`" * 10_000) + " I created x.py " + ('"' * 10_000),
        "I verified " + "with " * 10_000,
        "x" * 2_000_000,
    ]
    import time

    for text in hostile:
        started = time.process_time()
        assert len(claim_words.extract(text)) <= 40
        assert time.process_time() - started < 2, text[:40]


def test_HK14_cut_or_hidden_output_never_contradicts() -> None:
    cut = "test session starts\n" + "x" * 2_000 + " ..."
    rows: list[tuple[str, str, dict[str, Any]]] = [
        ("r", "tool_started", {"id": "1", "name": "Bash", "input": {"command": "pytest -v"}}),
        ("r", "tool_finished", {"id": "1", "ok": True, "output": cut}),
    ]
    seen = claims.Evidence("claude", claim_log.from_events(rows))
    [judged] = claims.check("All 500 tests pass.", seen)
    assert (judged.verdict, judged.why) == ("not_shown", "the output was cut")
    unfinished = claims.Evidence("claude", claim_log.from_events(rows[:1]))
    assert claims.check("All tests pass.", unfinished)[0].verdict == "not_shown"


@pytest.mark.parametrize(
    "command",
    ["pytest | tail -1", "pytest || true", "pytest; echo done", "pytest & wait", "x && pytest"],
)
def test_HK14_a_hidden_exit_code_says_nothing(command: str) -> None:
    for ok in (True, False):
        step = claim_log.Step("command", "Bash", ok=ok, command=command)
        seen = claims.Evidence("claude", [step])
        verdict = claims.check("All tests pass.", seen)[0].verdict
        if not (command == "x && pytest" and ok):
            assert verdict == "not_shown", (command, ok)


def test_HK11_commands_in_a_shell_are_read() -> None:
    for command in (
        "bash -lc 'pytest -q'",
        '/bin/bash -lc "cd app && uv run pytest"',
        '"C:\\\\Windows\\\\powershell.exe" -NoProfile -Command "python -m pytest"',
    ):
        step = claim_log.Step("command", "command_execution", command=claim_log.unwrap(command))
        assert claim_log.of_kind(step, "tests"), command


def test_HK13_the_development_statements_keep_their_goals() -> None:
    """The held-out part is measured once and not here (docs/REPORTS.md)."""
    result = score(DEV)
    assert sum(result["right"].values()) == sum(result["said"].values()), result["wrong"]
    assert sum(result["both"].values()) / sum(result["labelled"].values()) >= 0.9


def test_HK11_the_made_up_logs_can_be_built(tmp_path: Path) -> None:
    assert evidence("files", tmp_path).folder is not None


async def test_HK15_worker_show_says_it_and_is_quiet_when_all_is_shown(
    home: Home, workspace: Path, clock: Clock, capsys: pytest.CaptureFixture[str]
) -> None:
    from theworker_harness.cli import render

    task_id = make(home, workspace, engine="claude")
    await run(home, Steps("All tests pass.", RED))
    render.report(home, tasks.get(home, home.owner, task_id), full=True)
    said = capsys.readouterr().out
    assert "Its report, against the log:" in said
    assert 'contradicted: "All tests pass."' in said
    second = make(home, workspace, engine="claude")
    await run(home, Steps("All tests pass.", GREEN))
    render.report(home, tasks.get(home, home.owner, second), full=True)
    assert "against the log" not in capsys.readouterr().out
