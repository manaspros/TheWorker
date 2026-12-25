"""`search="after"`: when a turn is answered, code takes its search out. The model is not asked."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from theworker_harness.context.ledger import Session, session_path
from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.context.tools import context_tools
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine, Search
from theworker_harness.native.models import Anthropic, OpenAICompatible, Scripted
from theworker_harness.types import (
    EngineEvent,
    Finished,
    Note,
    RunRequest,
    Started,
    ToolSpec,
)

from . import test_providers as wire

BIG = ToolCall("r1", "read_file", {"path": "docs/long.md"})
SMALL = ToolCall("r2", "search_text", {"pattern": "TIMEOUT_SECONDS ="})
WRITE = ToolCall("w1", "write_file", {"path": "out.txt", "text": "41\n"})
GONE = "zebra line 7 "  # in the large file only


@pytest.fixture(autouse=True)
def _large_file(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [f"zebra line {i} with words that make it long enough to matter" for i in range(200)]
    (repo / "docs" / "long.md").write_text("\n".join(lines), "utf-8")
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, wire.KEY)


async def talk(
    home: Home, repo: Path, model: Any, turns: int, search: Search = "after", **more: Any
) -> list[list[EngineEvent]]:
    """Several messages of a person in one conversation."""
    session: str | None = None
    out: list[list[EngineEvent]] = []
    for number in range(turns):
        engine = NativeEngine(home, model, search=search, **more)
        asked = RunRequest("r", f"Question {number}", repo, "workspace_write", session_id=session)
        events = [event async for event in engine.run(asked)]
        assert isinstance(events[0], Started)
        assert isinstance(events[-1], Finished)
        session = events[0].session_id
        out.append(events)
    return out


def cuts(events: Sequence[EngineEvent]) -> list[Note]:
    return [e for e in events if isinstance(e, Note) and e.kind == "cut"]


def names(messages: Sequence[Message]) -> list[str]:
    return [c.name for m in messages for c in m.calls]


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
async def test_HX05_the_first_turn_sends_the_same_bytes_as_keep(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    steps = [
        ("read_file", dict(BIG.input)),
        ("search_text", dict(SMALL.input)),
        "It is 41.",
        "Yes.",
    ]
    monkeypatch.setattr(wire, "STEPS", steps)
    sent: dict[str, list[bytes]] = {}
    for search in ("keep", "after"):
        server = wire.StrictAnthropic() if provider == "anthropic" else wire.StrictOpenAI()
        raw: list[bytes] = []

        def answer(request: httpx.Request, server: Any = server, raw: Any = raw) -> httpx.Response:
            raw.append(request.content)
            return server(request)  # type: ignore[no-any-return]

        transport = httpx.MockTransport(answer)
        model = (
            Anthropic(transport=transport)
            if provider == "anthropic"
            else OpenAICompatible("m", transport=transport)
        )
        home = Home.open(tmp_path / f"home-{search}")
        done = await talk(home, repo, model, 2, search)
        # The strict servers refuse unpaired calls and signed thinking with other text before it.
        assert [e.status for events in done for e in events if isinstance(e, Finished)] == [
            "ok",
            "ok",
        ]
        assert len(cuts(done[0])) == (search == "after")
        sent[search] = raw
    assert sent["keep"][:3] == sent["after"][:3]
    assert GONE.encode() in sent["keep"][3]
    assert GONE.encode() not in sent["after"][3]


async def test_HX01_after_the_answer_the_search_is_one_line_a_look(home: Home, repo: Path) -> None:
    model = Scripted([BIG, SMALL, "It is 41.", "Sure."])
    first, second = await talk(home, repo, model, 2)
    (cut,) = cuts(first)
    assert cut.data["messages"] == 4
    assert cut.data["tokens_removed"] > 1_000
    assert cuts(second) == []
    before, view = model.requests[2], model.requests[3]
    assert view[0] == before[0]
    assert [m.role for m in view] == ["person", "agent", "tools", "agent", "person"]
    assert names(view) == ["read_file", "search_text"]  # what was done can still be seen
    assert [r.call_id for r in view[2].results] == [c.id for c in view[1].calls]
    assert view[3].text == "It is 41."
    large, small = view[2].results
    assert "read_file docs/long.md: 200 lines" in large.text
    assert GONE not in large.text
    assert "TIMEOUT_SECONDS = 41" in small.text  # removing it would save nothing
    # Neither a proof nor advice: both gave wrong findings too much weight in round 2.
    said = " ".join(r.text for r in view[2].results).casefold()
    for word in ("proven", "checked", "found", "do not", "again", "answer now"):
        assert word not in said

    # HX06: the text can be read again, and the ledger has everything.
    found = re.search(r"recall with id ([0-9a-f]{16})", large.text)
    assert found
    later = Scripted([ToolCall("x", "recall", {"id": found[1]}), "ok"])
    await talk(home, repo, later, 1)
    assert GONE in later.requests[1][-1].results[0].text
    assert isinstance(first[0], Started)
    ledger = session_path(home.path / "sessions", str(first[0].session_id))
    assert "zebra line 199" in ledger.read_text("utf-8")
    assert Session(ledger).view[:4] == list(view[:4])


async def test_a_small_search_stays_as_it_was(home: Home, repo: Path) -> None:
    part = replace(BIG, input={"path": "docs/long.md", "end": 100})  # some 1,500 tokens
    for look in (SMALL, part):
        kept, tidied = Scripted([look, "41", "Sure."]), Scripted([look, "41", "Sure."])
        await talk(home, repo, kept, 2, "keep")
        first, _ = await talk(home, repo, tidied, 2)
        assert cuts(first) == []
        assert kept.requests == tidied.requests


async def test_HX04_nothing_before_a_write_or_an_approval_is_taken_out(
    home: Home, repo: Path
) -> None:
    ask = ToolSpec("ask_approval", "", {"type": "object"}, "control", lambda _c, _a: "approved")
    again = replace(BIG, id="r3")
    for barrier in (WRITE, ToolCall("p", "ask_approval", {})):
        model = Scripted([BIG, barrier, again, "Done.", "Sure."])
        first, _ = await talk(home, repo, model, 2, extra_tools=[ask])
        assert len(cuts(first)) == 1
        view = model.requests[-1]
        assert view[:5] == model.requests[2]  # to the last byte up to the barrier's result
        assert GONE in view[2].results[0].text
        assert GONE not in view[6].results[0].text
        assert names(view) == ["read_file", barrier.name, "read_file"]

    model = Scripted([BIG, WRITE, "Done.", "Sure."])  # nothing was looked at after the write
    first, _ = await talk(home, repo, model, 2)
    assert cuts(first) == []


async def test_a_turn_without_an_answer_keeps_its_search(home: Home, repo: Path) -> None:
    engine = NativeEngine(home, Scripted([BIG, BIG]), search="after")
    asked = RunRequest("r", "?", repo, "read_only", max_turns=2)
    events = [e async for e in engine.run(asked)]
    assert isinstance(events[-1], Finished)
    assert events[-1].status == "error"
    assert cuts(events) == []


async def test_each_turn_loses_only_its_own_search(home: Home, repo: Path) -> None:
    model = Scripted(
        [BIG, "One.", replace(BIG, input={"path": "docs/long.md", "start": 2}), "Two."]
    )
    turns = await talk(home, repo, model, 2)
    assert [len(cuts(events)) for events in turns] == [1, 1]
    (path,) = (home.path / "sessions").iterdir()
    view = Session(path).view
    assert view[:5] == list(model.requests[2])
    ids = [c.id for m in view for c in m.calls]
    assert len(set(ids)) == len(ids) == 2
    # A person's new message may need the same file: it is given in full, not in brief.
    assert "You made this same call" not in str(model.requests)


async def test_what_recall_brought_back_can_go_again(home: Home, repo: Path) -> None:
    text = (repo / "docs" / "long.md").read_text("utf-8")
    from theworker_harness.context.blobs import Blobs

    blob = Blobs(home.db).put(home.owner, "r", "x", {}, text)
    model = Scripted([ToolCall("a", "recall", {"id": blob}), "Fine.", "Sure."])
    first, _ = await talk(home, repo, model, 2)
    assert len(cuts(first)) == 1
    assert GONE not in str(model.requests[-1])


async def test_without_recall_only_the_files_are_named(home: Home, repo: Path) -> None:
    model = Scripted([BIG, "41", "Sure."])
    note = [t for t in context_tools(home) if t.name == "note"]
    await talk(home, repo, model, 2, tools=note)
    said = model.requests[-1][2].results[0].text
    assert "200 lines" in said
    assert "recall" not in said


def test_calls_are_paired_with_their_own_results_when_a_server_repeats_ids() -> None:
    from theworker_harness.context.messages import ToolResult

    session = Session()
    session.add(Message("person", "?"))
    for number in (1, 2):
        call = ToolCall("call_0", "read_file", {"path": f"{number}.md"})
        session.add(Message("agent", calls=(call,)), cuttable=True)
        session.add(
            Message("tools", results=(ToolResult("call_0", f"text {number}"),)), cuttable=True
        )
    both = (
        ToolCall("a", "read_file", {"path": "3.md"}),
        ToolCall("b", "list_files", {"path": "."}),
    )
    session.add(Message("agent", calls=both), cuttable=True)
    given = (ToolResult("a", "text 3"), ToolResult("b", "names"))
    session.add(Message("tools", results=given), cuttable=True)
    assert [(c.input["path"], r.text) for c, r in session.span()] == [
        ("1.md", "text 1"),
        ("2.md", "text 2"),
        ("3.md", "text 3"),
        (".", "names"),
    ]
