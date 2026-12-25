"""The loop, the cut and the limits, with scripted models."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.context.ledger import Session
from theworker_harness.context.look import schema
from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.context.tools import context_tools
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine, Search
from theworker_harness.native.models import Price, Scripted
from theworker_harness.types import (
    Access,
    EngineEvent,
    Finished,
    Note,
    RunRequest,
    Started,
    ToolContext,
    ToolFinished,
    ToolSpec,
)

ASK = "How long is the timeout?"
READ = ToolCall("r1", "read_file", {"path": "src/net.py"})
GREP = ToolCall("r2", "search_text", {"pattern": "zebra|TIMEOUT|net"})
WRITE = ToolCall("w1", "write_file", {"path": "out.txt", "text": "41\n"})


def report(quote: str = "TIMEOUT_SECONDS = 41", call_id: str = "rep") -> ToolCall:
    evidence = [{"path": "src/net.py", "line": 5, "quote": quote}]
    given = {"question": ASK, "status": "found", "answer": "41 seconds", "evidence": evidence}
    return ToolCall(call_id, "report", given)


def request(repo: Path, **more: Any) -> RunRequest:
    return replace(RunRequest("run1", ASK, repo, "workspace_write"), **more)


async def play(engine: NativeEngine, asked: RunRequest) -> list[EngineEvent]:
    events = [event async for event in engine.run(asked)]
    assert sum(isinstance(e, Finished) for e in events) == 1
    assert isinstance(events[-1], Finished)
    return events


def end(events: Sequence[EngineEvent]) -> Finished:
    last = events[-1]
    assert isinstance(last, Finished)
    return last


def cuts(events: Sequence[EngineEvent]) -> list[Note]:
    return [e for e in events if isinstance(e, Note) and e.kind == "cut"]


def paired(messages: Sequence[Message]) -> bool:
    """Every call is answered, once, by the very next message, and nothing else is."""
    for at, message in enumerate(messages):
        after = messages[at + 1] if at + 1 < len(messages) else None
        if message.calls and (after is None or after.role != "tools"):
            return False
        if message.role == "tools":
            before = messages[at - 1].calls if at else ()
            if [c.id for c in before] != [r.call_id for r in message.results]:
                return False
    return True


def filler(repo: Path) -> None:
    more = "with some more words to make it long, " * 3
    lines = [f"zebra net line {i} {more}" for i in range(90)]
    (repo / "docs" / "long.md").write_text("\n".join(lines), "utf-8")


async def test_HX01_a_cut_leaves_the_finding_and_removes_the_search(home: Home, repo: Path) -> None:
    filler(repo)
    model = Scripted([READ, GREP, report(), "It is 41 seconds."])
    events = await play(NativeEngine(home, model, search="cut"), request(repo))
    assert end(events).status == "ok"
    assert end(events).text == "It is 41 seconds."
    before, after = model.requests[2], model.requests[3]
    assert "zebra" in str(before)
    assert "zebra net line" not in str(after)
    assert "search_text 'zebra|TIMEOUT|net': 93 matches" in str(after).replace("\\", "")
    assert "TIMEOUT_SECONDS = 41" in str(after)
    assert after[:1] == before[:1]
    assert paired(after)
    (cut,) = cuts(events)
    assert cut.data["messages"] == 5  # two searches with their results, and the report call
    assert cut.data["tokens_removed"] > 1_000
    assert cut.data["finding_id"] in str(after)

    # Nothing is lost: the ledger on disk has it all.
    started = events[0]
    assert isinstance(started, Started)
    ledger = home.path / "sessions" / f"{started.session_id}.jsonl"
    assert "zebra net line 89" in ledger.read_text("utf-8")


async def test_HX01_find_keeps_the_search_out_from_the_start(home: Home, repo: Path) -> None:
    scout = Scripted([GREP, report()])
    model = Scripted([ToolCall("f", "find", {"question": ASK}), "41"])
    events = await play(
        NativeEngine(home, model, context_tools(home, scout), search="find"), request(repo)
    )
    assert end(events).status == "ok"
    assert "zebra" in str(scout.requests)
    assert "zebra" not in str(model.requests)
    # The scout's use counts as this run's use.
    alone = Scripted([ToolCall("f", "find", {"question": ASK}), "41"])
    engine = NativeEngine(home, alone, context_tools(home, scout), search="find")
    known = await play(engine, request(repo))
    assert end(events).usage.input_tokens > end(known).usage.input_tokens


async def test_HX04_a_cut_stops_at_a_write(home: Home, repo: Path) -> None:
    filler(repo)
    steps: list[Any] = [GREP, WRITE, replace(GREP, id="r3"), report(), "done"]
    model = Scripted(steps)
    events = await play(NativeEngine(home, model, search="cut"), request(repo))
    after = model.requests[-1]
    assert [c.name for m in after for c in m.calls] == ["search_text", "write_file", "recall"]
    assert len(cuts(events)) == 1
    assert paired(after)

    # A write and a search in one message is a write.
    both = Scripted([[replace(GREP, id="a"), replace(WRITE, id="b")], report(), "done"])
    events = await play(NativeEngine(home, both, search="cut"), request(repo))
    assert cuts(events) == []
    assert "write_file" in str(both.requests[-1])


async def test_HX04_a_cut_stops_at_an_approval_and_at_an_earlier_finding(
    home: Home, repo: Path
) -> None:
    filler(repo)
    ask = ToolSpec("ask_approval", "", {"type": "object"}, "control", lambda _c, _a: "approved")
    scout = Scripted([report()])
    find = ToolCall("f", "find", {"question": ASK})
    for barrier in (ToolCall("p", "ask_approval", {}), find):
        model = Scripted([GREP, barrier, replace(GREP, id="r3"), report(), "done"])
        tools = [*context_tools(home, scout), ask]
        await play(NativeEngine(home, model, tools, search="both"), request(repo))
        names = [c.name for m in model.requests[-1] for c in m.calls]
        assert names == ["search_text", barrier.name, "recall"]


async def test_HX04_a_cut_stops_at_a_persons_message(home: Home, repo: Path) -> None:
    filler(repo)
    first = Scripted([GREP, "I looked, and need to know more."])
    events = await play(NativeEngine(home, first, search="cut"), request(repo))
    started = events[0]
    assert isinstance(started, Started)
    second = Scripted([replace(GREP, id="r3"), report(), "done"])
    again = request(repo, session_id=started.session_id, prompt="Go on")
    await play(NativeEngine(home, second, search="cut"), again)
    after = second.requests[-1]
    assert [m.text for m in after if m.role == "person"] == [ASK, "Go on"]
    assert [c.name for m in after for c in m.calls] == ["search_text", "recall"]


async def test_HX02_a_refused_report_cuts_nothing(home: Home, repo: Path) -> None:
    filler(repo)
    model = Scripted([GREP, report("TIMEOUT_SECONDS = 40"), report(call_id="rep2"), "done"])
    events = await play(NativeEngine(home, model, search="cut"), request(repo))
    refused = next(e for e in events if isinstance(e, ToolFinished) and e.id == "rep")
    assert not refused.ok
    assert "zebra" in str(model.requests[2])
    assert len(cuts(events)) == 1
    assert "zebra net line" not in str(model.requests[3])


async def test_two_reports_at_once_both_survive_the_cut(home: Home, repo: Path) -> None:
    filler(repo)
    model = Scripted([GREP, [report(), report("RETRIES = 7", "rep2")], "done"])
    events = await play(NativeEngine(home, model, search="cut"), request(repo))
    assert len(cuts(events)[0].data["finding_ids"]) == 2
    assert "RETRIES = 7" in str(model.requests[-1])
    assert "TIMEOUT_SECONDS = 41" in str(model.requests[-1])


async def test_a_small_search_is_left_alone(home: Home, repo: Path) -> None:
    (repo / "src" / "net.py").write_text("\n\n\n\nTIMEOUT_SECONDS = 41\n", "utf-8")
    model = Scripted([READ, report(), "done"])
    events = await play(NativeEngine(home, model, search="cut"), request(repo))
    assert cuts(events) == []
    assert paired(model.requests[-1])


async def test_HX03_the_loop_says_when_a_finding_goes_stale(home: Home, repo: Path) -> None:
    filler(repo)
    edit = ToolCall("e", "edit_file", {"path": "src/net.py", "old": "= 41", "new": "= 50"})
    model = Scripted([GREP, report(), edit, "done"])
    events = await play(NativeEngine(home, model, search="cut"), request(repo))
    last = model.requests[-1]
    assert last[-1].role == "harness"
    assert "src/net.py changed" in last[-1].text
    assert [e.kind for e in events if isinstance(e, Note)] == ["cut", "stale"]
    # Nothing that was already sent was rewritten.
    assert last[: len(model.requests[-2])] == model.requests[-2]


async def test_HX05_a_run_that_died_in_the_middle_can_go_on(home: Home, repo: Path) -> None:
    path = home.path / "sessions" / ("s_" + "0" * 20 + ".jsonl")
    session = Session(path)
    session.add(Message("person", "start"))
    session.add(Message("agent", calls=(READ, GREP)), cuttable=True)
    session.close()
    with path.open("ab") as file:
        file.write(b'{"type":"message","mess')
    model = Scripted(["done"])
    asked = request(repo, session_id=path.stem, prompt="Go on")
    assert end(await play(NativeEngine(home, model), asked)).status == "ok"
    assert paired(model.requests[0])
    assert "effect is unknown" in str(model.requests[0])
    for line in path.read_text("utf-8").splitlines():
        json.loads(line)


@pytest.mark.parametrize("search", ["find", "cut", "both", "after", "keep"])
async def test_every_kind_of_search_offers_what_it_describes(
    home: Home, repo: Path, search: Search
) -> None:
    seen: list[set[str]] = []

    def look(system: str, _messages: object, tools: Sequence[ToolSpec]) -> str:
        seen.append({t.name for t in tools})
        assert ("call find" in system) == ("find" in seen[-1])
        assert ("call report" in system) == ("report" in seen[-1])
        return "ok"

    await play(NativeEngine(home, Scripted([look]), search=search), request(repo))
    assert ("find" in seen[0]) == (search in ("find", "both"))
    assert ("report" in seen[0]) == (search in ("cut", "both"))
    assert ("search_text" in seen[0]) == (search != "find")
    assert "run_command" not in seen[0]


async def test_it_runs_without_any_workspace_tools(home: Home, repo: Path) -> None:
    seen: list[set[str]] = []

    def look(_system: str, _messages: object, tools: Sequence[ToolSpec]) -> str:
        seen.append({t.name for t in tools})
        return "hello"

    engine = NativeEngine(home, Scripted([look]), [], files=False)
    assert end(await play(engine, request(repo))).text == "hello"
    assert seen == [set()]
    assert not engine.probe().local_only


async def test_extra_tools_join_the_context_tools_and_find_keeps_its_scout(
    home: Home, repo: Path
) -> None:
    offered: list[set[str]] = []

    def ask(_system: str, _messages: object, tools: Sequence[ToolSpec]) -> ToolCall:
        offered.append({t.name for t in tools})
        return ToolCall("f", "find", {"question": "What is the timeout?"})

    evidence = [{"path": "src/net.py", "line": 5, "quote": "TIMEOUT_SECONDS = 41"}]
    claim = {"status": "found", "answer": "41 seconds", "evidence": evidence}
    model = Scripted([ask, ToolCall("r", "report", claim), ToolCall("p", "ping", {}), "done"])
    ping = ToolSpec("ping", "Answers pong.", schema([]), "write", lambda _ctx, _args: "pong")
    events = await play(NativeEngine(home, model, extra_tools=[ping], search="find"), request(repo))
    assert end(events).text == "done"
    assert {"find", "recall", "note", "ping"} <= offered[0]
    results = [e for e in events if isinstance(e, ToolFinished)]
    # The scout ran on the run's own model: its report is the second scripted step.
    assert "41 seconds" in results[0].output
    assert "code checked every quote" in results[0].output
    assert results[1].output == "pong"


@pytest.mark.parametrize("name", ["find", "recall", "read_file", "run_command", "report", "ping"])
def test_an_extra_tool_may_not_take_a_name_in_use(home: Home, name: str) -> None:
    def tool(name: str) -> ToolSpec:
        return ToolSpec(name, "", schema([]), "read", lambda _ctx, _args: "")

    with pytest.raises(ValueError, match=name):
        NativeEngine(home, Scripted([]), extra_tools=[tool("ping"), tool(name)])


@pytest.mark.parametrize("access", ["read_only", "workspace_write", "full"])
@pytest.mark.parametrize("search", ["find", "cut", "both", "after", "keep"])
async def test_no_access_brings_back_commands(
    home: Home, repo: Path, access: Access, search: Search
) -> None:
    offered: list[set[str]] = []

    def try_it(_system: str, _messages: object, tools: Sequence[ToolSpec]) -> ToolCall:
        offered.append({t.name for t in tools})
        code = "open('ran.txt', 'w').close()"
        return ToolCall("c", "run_command", {"argv": [sys.executable, "-c", code]})

    engine = NativeEngine(home, Scripted([try_it, "done"]), search=search, commands=False)
    events = await play(engine, replace(request(repo), access=access))
    assert "run_command" not in offered[0]
    assert [e.ok for e in events if isinstance(e, ToolFinished)] == [False]
    assert not (repo / "ran.txt").exists()


def test_commands_need_a_real_yes_and_make_the_engine_local(home: Home) -> None:
    with pytest.raises(TypeError, match="commands"):
        NativeEngine(home, Scripted([]), commands="false")  # type: ignore[arg-type]
    assert NativeEngine(home, Scripted([]), commands=True).probe().local_only
    assert not NativeEngine(home, Scripted([]), commands=False).probe().local_only


async def test_limits_end_a_run_with_a_reason(home: Home, repo: Path) -> None:
    def forever() -> Scripted:
        return Scripted([replace(READ, id=f"r{i}") for i in range(50)], price=Price(10, 1, 50))

    turns = end(await play(NativeEngine(home, forever()), request(repo, max_turns=3)))
    assert (turns.status, "3 turns" in str(turns.error)) == ("error", True)
    tokens = end(await play(NativeEngine(home, forever(), max_tokens=2_000), request(repo)))
    assert "The limit for a run is 2,000" in str(tokens.error)
    money = end(await play(NativeEngine(home, forever()), request(repo, max_microusd=20_000)))
    assert "Stopped after $" in str(money.error)
    assert money.cost_microusd is not None
    assert money.cost_microusd >= 20_000
    unpriced = end(await play(NativeEngine(home, Scripted(["x"])), request(repo, max_microusd=1)))
    assert "has no price" in str(unpriced.error)


async def test_unknown_cost_is_none_and_not_zero(home: Home, repo: Path) -> None:
    assert end(await play(NativeEngine(home, Scripted(["x"])), request(repo))).cost_microusd is None
    priced = Scripted(["x"], price=Price(1, 1, 1))
    assert (end(await play(NativeEngine(home, priced), request(repo))).cost_microusd or 0) > 0
    # A priced model that hands work to an unpriced scout has an unknown total.
    find = ToolCall("f", "find", {"question": ASK})
    mixed = Scripted([find, "x"], price=Price(1, 1, 1))
    tools = context_tools(home, Scripted([report()]))
    assert (
        end(
            await play(NativeEngine(home, mixed, tools, search="find"), request(repo))
        ).cost_microusd
        is None
    )


async def test_time_and_cancel_stop_a_command_and_its_children(home: Home, repo: Path) -> None:
    grandchild = "import time,pathlib; time.sleep(3); pathlib.Path('late.txt').write_text('x')"
    code = f"import subprocess,sys; subprocess.run([sys.executable,'-c',{grandchild!r}])"
    command = ToolCall("c", "run_command", {"argv": [sys.executable, "-c", code]})
    engine = NativeEngine(home, Scripted([command, command]), commands=True)
    assert end(await play(engine, request(repo, timeout_s=1.5))).status == "timeout"

    async def follow() -> None:
        async for _ in NativeEngine(home, Scripted([command]), commands=True).run(request(repo)):
            pass

    task = asyncio.create_task(follow())
    await asyncio.sleep(1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(3)  # longer than the grandchild would need
    assert not (repo / "late.txt").exists()


async def test_commands_report_their_exit_code_and_get_no_keys(
    home: Home, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOME_API_KEY", "do-not-pass")
    code = "import os,sys; print(os.environ.get('SOME_API_KEY')); sys.exit(3)"
    command = ToolCall("c", "run_command", {"argv": [sys.executable, "-c", code]})
    model = Scripted([command, "ok"])
    await play(NativeEngine(home, model, commands=True), request(repo))
    assert model.requests[-1][-1].results[0].text.startswith("exit code 3\nNone")


async def test_a_very_long_result_is_stored_and_its_ends_shown(home: Home, repo: Path) -> None:
    long = "start " + "middle " * 5_000 + "finish"
    tool = ToolSpec("dump", "", {"type": "object"}, "read", lambda _c, _a: long)
    model = Scripted([ToolCall("d", "dump", {}), "ok"])
    await play(NativeEngine(home, model, [*context_tools(home), tool]), request(repo))
    shown = model.requests[-1][-1].results[0].text
    assert len(shown) < 7_000
    assert shown.startswith("start")
    assert shown.endswith("finish")
    ctx = ToolContext("run1", home.owner, repo, "read_only")
    recall = next(t for t in context_tools(home) if t.name == "recall")
    blob_id = shown.split("recall with id ")[1].split("]")[0]
    assert long[:12_000] in recall.handler(ctx, {"id": blob_id})


async def test_another_persons_conversation_is_refused(home: Home, repo: Path) -> None:
    path = home.path / "sessions" / ("s_" + "1" * 20 + ".jsonl")
    session = Session(path)
    session.begin({"owner": "asha"})
    session.close()
    finished = end(
        await play(NativeEngine(home, Scripted(["x"])), request(repo, session_id=path.stem))
    )
    assert "belongs to someone else" in str(finished.error)
    for bad in ("../../x", "s_" + "2" * 20, "nope"):
        finished = end(
            await play(NativeEngine(home, Scripted(["x"])), request(repo, session_id=bad))
        )
        assert "not on this machine" in str(finished.error)


async def test_unknown_tools_and_crashing_tools_are_told_to_the_model(
    home: Home, repo: Path
) -> None:
    def crash(_ctx: ToolContext, _args: object) -> str:
        raise KeyError("x")

    tool = ToolSpec("crash", "", {"type": "object"}, "read", crash)
    calls = [ToolCall("a", "nope", {}), ToolCall("b", "crash", {}), replace(READ, problem="bad")]
    model = Scripted([calls, "ok"])
    await play(NativeEngine(home, model, [tool]), request(repo))
    results = model.requests[-1][-1].results
    assert [r.ok for r in results] == [False, False, False]
    assert "KeyError" in results[1].text
