"""The loop that round 1 of the benchmark found: after a cut the model searched again, and again.

`data/absent_loop.json` holds the calls the live model really made. They are replayed here against
the same generated repository, so the sizes and the cuts are those of the live run.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from bench.corpus import build
from theworker_harness.context.ledger import Session, session_path
from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Scripted
from theworker_harness.types import EngineEvent, Finished, Note, RunRequest, Started, ToolFinished

RECORDED = json.loads((Path(__file__).parent / "data" / "absent_loop.json").read_text("utf-8"))
QUESTION: str = RECORDED["question"]


def recorded_steps() -> list[list[ToolCall]]:
    return [
        [ToolCall(f"s{at}c{n}", c["name"], c["input"]) for n, c in enumerate(step)]
        for at, step in enumerate(RECORDED["steps"])
    ]


FIRST_REPORT = next(i for i, step in enumerate(recorded_steps()) if step[0].name == "report")


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    folder = tmp_path / "shop"
    folder.mkdir()
    build(folder, RECORDED["seed"])
    return folder


async def play(
    home: Home, folder: Path, model: Scripted, prompt: str = QUESTION, session: str | None = None
) -> list[EngineEvent]:
    engine = NativeEngine(home, model, search="cut")
    asked = RunRequest("r1", prompt, folder, "read_only", session_id=session)
    return [event async for event in engine.run(asked)]


def results(messages: Sequence[Message]) -> str:
    return "\n".join(r.text for r in messages[-1].results)


def cuts(events: Sequence[EngineEvent]) -> int:
    return sum(isinstance(e, Note) and e.kind == "cut" for e in events)


def limit(home: Home, value: object) -> None:
    home.config_file.write_text(f"[context]\ncut_over_tokens = {value}\n", "utf-8")


async def test_HX01_after_a_cut_the_model_sees_which_steps_it_took(home: Home, shop: Path) -> None:
    steps = recorded_steps()[: FIRST_REPORT + 1]
    model = Scripted([*steps, "ANSWER: NOT PRESENT"])
    events = await play(home, shop, model)
    assert cuts(events) == 1
    left = results(model.requests[-1])
    assert "status: absent" in left
    assert "list_files: 53 files" in left
    assert "read_file services/atlas/config.py: 21 lines" in left
    assert "read_file services/atlas/store.py: 291 lines" in left
    assert "you already took" in left.lower()
    assert "removed" in left
    assert "def " not in left  # the steps, not what they returned


async def test_a_repeated_look_after_a_cut_is_answered_briefly(home: Home, shop: Path) -> None:
    """The recorded second round, look by look: it no longer refills the conversation."""
    steps = recorded_steps()
    second = steps[FIRST_REPORT + 1 : FIRST_REPORT + 3]
    model = Scripted([*steps[: FIRST_REPORT + 1], *second, "ANSWER: NOT PRESENT"])
    await play(home, shop, model)
    assert second[0][0].name == "list_files"
    listed, read = model.requests[-2], model.requests[-1]
    assert "same call" in results(listed)
    assert "services/birch/config.py" not in results(listed)
    assert "same call" in results(read)
    assert "def load_" not in results(read)
    assert len(results(listed)) + len(results(read)) < 3_000  # it was 27,000 characters


async def test_the_recorded_loop_ends_in_a_request_to_answer(home: Home, shop: Path) -> None:
    steps = recorded_steps()
    second_report = next(
        i for i, s in enumerate(steps) if i > FIRST_REPORT and s[0].name == "report"
    )
    model = Scripted([*steps[: second_report + 1], "ANSWER: NOT PRESENT"])
    events = await play(home, shop, model)
    assert cuts(events) == 1  # it was one more for every round
    last = results(model.requests[-1])
    assert "already reported this" in last
    assert "answer the person now" in last.lower()
    count = home.db.read().execute("SELECT count(*) FROM findings").fetchone()[0]
    assert count == 1
    finished = events[-1]
    assert isinstance(finished, Finished)
    assert finished.status == "ok"


async def test_a_look_that_would_return_something_new_is_given_whole(
    home: Home, shop: Path
) -> None:
    steps = recorded_steps()[: FIRST_REPORT + 1]
    config = shop / "services" / "atlas" / "config.py"

    def change(*_: Any) -> ToolCall:
        config.write_text(config.read_text("utf-8") + "\nSTORAGE_QUOTA_GB = 77\n", "utf-8")
        return ToolCall("x", "read_file", {"path": "services/atlas/config.py"})

    model = Scripted([*steps, change, "ANSWER: 77"])
    await play(home, shop, model)
    shown = str(model.requests[-1])
    assert "STORAGE_QUOTA_GB = 77" in shown
    assert "same call" not in shown


async def test_the_whole_text_is_one_more_call_away(home: Home, shop: Path) -> None:
    steps = recorded_steps()[: FIRST_REPORT + 1]
    again = ToolCall("x", "read_file", {"path": "services/atlas/store.py"})
    model = Scripted([*steps, again, replace(again, id="y"), "done"])
    await play(home, shop, model)
    assert "def " not in results(model.requests[-2])
    assert "def " in results(model.requests[-1])


async def test_a_new_message_may_need_the_same_file(home: Home, shop: Path) -> None:
    """Another question about a file whose text was cut gets the text, not a reminder."""
    events = await play(
        home, shop, Scripted([*recorded_steps()[: FIRST_REPORT + 1], "ANSWER: NOT PRESENT"])
    )
    started = events[0]
    assert isinstance(started, Started)
    read = ToolCall("x", "read_file", {"path": "services/atlas/store.py"})
    model = Scripted([read, "done"])
    await play(home, shop, model, "What is in store.py?", started.session_id)
    assert "def " in results(model.requests[-1])


async def test_what_was_cut_is_known_after_a_restart(home: Home, shop: Path) -> None:
    events = await play(
        home, shop, Scripted([*recorded_steps()[: FIRST_REPORT + 1], "ANSWER: NOT PRESENT"])
    )
    started = events[0]
    assert isinstance(started, Started)
    assert started.session_id is not None
    path = session_path(home.path / "sessions", started.session_id)
    again = Session(path)
    assert again.removed_look(ToolCall("z", "list_files", {})) is not None
    assert again.removed_look(ToolCall("z", "list_files", {"glob": "*.md"})) is None
    again.add(Message("person", "Next question"))
    assert again.removed_look(ToolCall("z", "list_files", {})) is None
    again.close()


async def test_a_search_under_the_limit_is_not_cut(home: Home, shop: Path) -> None:
    config = "services/atlas/config.py"
    read = ToolCall("a", "read_file", {"path": config})
    quotes = [{"path": config, "line": 1, "quote": '"""Settings of the atlas service."""'}]
    claim = {"question": "Which?", "status": "found", "answer": "atlas", "evidence": quotes}
    steps: list[Any] = [read, ToolCall("b", "report", claim), "atlas"]
    small = Scripted(steps)
    events = await play(home, shop, small)
    assert cuts(events) == 0
    assert [e.ok for e in events if isinstance(e, ToolFinished)] == [True, True]
    assert "LOG_LEVEL" in str(small.requests[-1])
    assert "large" not in str(small.requests[1])  # nor is the model asked to report

    limit(home, 100)
    assert cuts(await play(home, shop, Scripted(steps))) == 1


@pytest.mark.parametrize("value", ['"many"', "-1", "true", "2.5"])
async def test_a_wrong_limit_is_explained(home: Home, shop: Path, value: str) -> None:
    limit(home, value)
    finished = (await play(home, shop, Scripted(["x"])))[-1]
    assert isinstance(finished, Finished)
    assert "cut_over_tokens" in str(finished.error)
