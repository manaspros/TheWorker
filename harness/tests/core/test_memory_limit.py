"""A run that uses too much memory is ended, and the work goes on without an endless loop."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from core_support import DONE, Act, Clock, Fake, has, make, python

from theworker_harness.core import chat, contracts, tasks, tick
from theworker_harness.core.stream import for_reader, plain_error
from theworker_harness.engines import memory, process
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.home import Home
from theworker_harness.types import Finished, RunRequest, Usage

pytest_plugins = ("core_fixtures",)

SAID = "It used more memory than the limit of 200 MB and was stopped."
# The first `times` runs write a file, say so and start a child that takes too much. Then it does
# the work. The child writes its process id.
HOG = """
import pathlib, subprocess, sys, time
runs = pathlib.Path("runs"); n = len(runs.read_text()) if runs.exists() else 0
runs.write_text("x" * (n + 1))
print("I wrote part " + str(n), flush=True)
if n < {times}:
    take = "import time; held = bytearray(b'x') * (400 << 20); time.sleep(60)"
    child = subprocess.Popen([sys.executable, "-c", take])
    pathlib.Path("pid").write_text(str(child.pid))
    time.sleep(60)
pathlib.Path("done.txt").write_text("x")
"""


@pytest.fixture(autouse=True)
def limit(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(process, "_LOOK_S", 0.1)
    memory.set_limit(200)
    yield
    memory.set_limit(None)


def hog(times: int) -> dict[str, CommandEngine]:
    argv = (sys.executable, "-c", HOG.format(times=times))
    return {"hog": CommandEngine("hog", CommandSpec(argv=argv))}


def heavy(request: RunRequest) -> Finished:
    used = Usage(1000, 0, 50)
    return Finished("error", "half", used, 700, error=SAID, over_memory=True, peak_mb=321)


def runs(home: Home) -> list[tuple[str, int | None]]:
    rows = home.db.read().execute("SELECT status, peak_mb FROM runs ORDER BY rowid").fetchall()
    return [(r["status"], r["peak_mb"]) for r in rows]


async def test_HF11_the_tree_goes_the_work_stays_and_a_fresh_run_follows(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, engine="hog")
    async with asyncio.timeout(60):
        await tick.tick(home, hog(1))
        await tick.tick(home, hog(1))  # at the same time: it need not wait
    assert tasks.get(home, home.owner, task_id).status == "done"
    (first, peak), (second, _) = runs(home)
    assert (first, second) == ("error", "ok")
    assert peak is not None
    assert peak > 200
    assert (workspace / "runs").read_text() == "xx"
    texts = home.db.read().execute("SELECT data FROM events WHERE type = 'text' ORDER BY seq")
    assert "I wrote part 0" in texts.fetchone()["data"]
    pid = int((workspace / "pid").read_text())
    assert pid not in {p.pid for p in memory.processes()}


async def test_HF11_the_checks_decide_also_after_a_run_that_was_stopped(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """The work was there before the program went over the limit. Nothing is done once more."""

    def act(request: RunRequest) -> Finished:
        (request.cwd / "done.txt").write_text("x")
        return heavy(request)

    engine = Fake(act)
    task_id = make(home, workspace, engine="fake")
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, home.owner, task_id).status == "done"
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 1
    assert runs(home) == [("error", 321)], "the run itself is still not a good one"


async def test_HF11_twice_in_a_row_asks_the_person_and_not_again(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, engine="fake")
    engine = Fake(heavy)
    for _ in range(4):
        await tick.tick(home, {"fake": engine})
    task = tasks.get(home, home.owner, task_id)
    assert len(engine.requests) == 2
    assert task.waiting_kind == "person"
    assert "Two runs in a row used more memory than the limit" in (task.waiting_on or "")
    assert "memory_gb" in (task.waiting_on or "")
    assert runs(home) == [("error", 321), ("error", 321)]
    row = home.db.read().execute("SELECT usage, cost_microusd, summary FROM runs").fetchone()
    assert json.loads(row["usage"])["input_tokens"] == 1000
    assert row["cost_microusd"] == 700
    assert row["summary"] == f"{SAID}\nhalf"


async def test_a_good_run_between_two_starts_the_count_again(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, engine="fake", contract=has("never.txt"))
    turns: list[Act] = [heavy, lambda _: "not yet", heavy, lambda _: "not yet"]

    def act(request: RunRequest) -> str | Finished | None:
        (workspace / f"part{len(turns)}").touch()  # else it stops for having made no progress
        return turns.pop(0)(request)

    engine = Fake(act)
    for _ in range(2):  # each time the heavy run and the fresh one that follows it at once
        await tick.tick(home, {"fake": engine})
        clock.move(hours=20)
    assert len(engine.requests) == 4
    assert tasks.get(home, home.owner, task_id).waiting_kind is None


async def test_a_check_that_uses_too_much_is_no_pass(home: Home, workspace: Path) -> None:
    take = "import time; held = bytearray(b'x') * (400 << 20); time.sleep(30)"
    task_id = make(home, workspace, contract=DONE.model_copy(update={"checks": [python(take)]}))
    async with asyncio.timeout(20):
        proof = await contracts.prove(home, tasks.get(home, home.owner, task_id), None)
    assert not proof.passed
    assert SAID in proof.results[0].detail


async def test_a_chat_says_it_in_plain_words(home: Home, workspace: Path) -> None:
    chat_id = chat.create_chat(home, home.owner, workspace, engine="fake")
    async for _ in chat.send(home, {"fake": Fake(heavy)}, home.owner, chat_id, "hello"):
        pass
    said = [m["text"] for m in home.db.read().execute("SELECT text FROM messages")]
    assert f"fake did not finish: {SAID}" in said
    assert runs(home) == [("error", 321)]


def test_the_page_may_have_these_words() -> None:
    for words in (memory.over(200), memory.over(8192), memory.over(1536)):
        assert plain_error("error", None, words) == words
        data = {"status": "error", "stopped": None, "error": words}
        assert for_reader("finished", data)["error"] == words
    assert "1.5 GB" in memory.over(1536)
