"""The loop and its limits, with scripted models."""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections.abc import AsyncGenerator, Sequence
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
from theworker_harness.native.http import ModelError
from theworker_harness.native.models import ChatModel, Price, Reply, Scripted
from theworker_harness.types import (
    Access,
    EngineEvent,
    Finished,
    Note,
    RunRequest,
    TextDelta,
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


async def test_HX03_the_loop_says_when_a_finding_goes_stale(home: Home, repo: Path) -> None:
    edit = ToolCall("e", "edit_file", {"path": "src/net.py", "old": "= 41", "new": "= 50"})
    model = Scripted([ToolCall("f", "find", {"question": ASK}), edit, "done"])
    tools = context_tools(home, Scripted([GREP, report()]))
    events = await play(NativeEngine(home, model, tools, search="find"), request(repo))
    last = model.requests[-1]
    assert last[-1].role == "harness"
    assert "src/net.py changed" in last[-1].text
    assert [e.kind for e in events if isinstance(e, Note)] == ["stale"]
    # Nothing that was already sent was rewritten.
    assert last[: len(model.requests[-2])] == model.requests[-2]


async def test_HX05_a_run_that_died_in_the_middle_can_go_on(home: Home, repo: Path) -> None:
    path = home.path / "sessions" / ("s_" + "0" * 20 + ".jsonl")
    session = Session(path)
    session.add(Message("person", "start"))
    session.add(Message("agent", calls=(READ, GREP)))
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


@pytest.mark.parametrize("search", ["auto", "find", "keep"])
async def test_every_kind_of_search_offers_what_it_describes(
    home: Home, repo: Path, search: Search
) -> None:
    seen: list[set[str]] = []

    def look(system: str, _messages: object, tools: Sequence[ToolSpec]) -> str:
        seen.append({t.name for t in tools})
        assert ("call find" in system) == ("find" in seen[-1])
        return "ok"

    await play(NativeEngine(home, Scripted([look]), search=search), request(repo))
    assert ("find" in seen[0]) == (search == "find")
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


@pytest.mark.parametrize("name", ["find", "recall", "read_file", "run_command", "ping"])
def test_an_extra_tool_may_not_take_a_name_in_use(home: Home, name: str) -> None:
    def tool(name: str) -> ToolSpec:
        return ToolSpec(name, "", schema([]), "read", lambda _ctx, _args: "")

    with pytest.raises(ValueError, match=name):
        NativeEngine(home, Scripted([]), extra_tools=[tool("ping"), tool(name)])


@pytest.mark.parametrize("access", ["read_only", "workspace_write", "full"])
@pytest.mark.parametrize("search", ["auto", "find", "keep"])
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
    # The lower of the two limits counts, whichever side it comes from.
    for engine_limit, run_limit in ((2_000, None), (None, 2_000), (2_000, 9_000), (9_000, 2_000)):
        model = forever()
        engine = NativeEngine(home, model, max_tokens=engine_limit)
        tokens = end(await play(engine, request(repo, max_tokens=run_limit)))
        assert "The limit for this run is 2,000" in str(tokens.error)
        assert tokens.stopped is None  # our own limit says nothing about the provider
        used = tokens.usage.input_tokens + tokens.usage.output_tokens
        assert 2_000 <= used < 9_000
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


async def test_a_watched_model_is_asked_in_place_of_the_chosen_one(home: Home, repo: Path) -> None:
    """How hosted mode counts each answer while the run goes on."""
    answers: list[Reply] = []

    class Watch:
        def __init__(self, inner: ChatModel) -> None:
            self.inner, self.name, self.priced = inner, inner.name, inner.priced

        async def stream(
            self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
        ) -> AsyncGenerator[TextDelta | Reply, None]:
            async for part in self.inner.stream(system, messages, tools):
                if isinstance(part, Reply):
                    answers.append(part)
                yield part

    class Small(Scripted):
        window = 1_000

    (repo / "long.md").write_text("plain words\n" * 400, "utf-8")
    long = ToolCall("a", "read_file", {"path": "long.md"})
    model = Small([long, replace(long, id="b"), "done"], name="small")
    engine = NativeEngine(home, model)
    one, name = engine.watched(None, Watch)
    events = await play(one, request(repo))
    assert (name, len(answers)) == ("small", 3)
    assert end(events).usage.input_tokens == sum(a.usage.input_tokens for a in answers)
    # Its window is still known, so the run made room at three quarters of it.
    assert [e.kind for e in events if isinstance(e, Note)] == ["cut"]
    # The engine itself is as it was.
    model._at = 2
    await play(engine, request(repo))
    assert len(answers) == 3
    with pytest.raises(ModelError, match="No model is set"):
        NativeEngine(home).watched(None, Watch)


async def test_what_a_connected_service_answered_cannot_be_recalled_by_another_task(
    home: Home, repo: Path
) -> None:
    def find_customer(_ctx: ToolContext, _args: Any) -> str:
        return "Customer 7 owes 300. " * 1_500  # longer than what goes into the conversation

    crm = ToolSpec("crm__find_customer", "", {"type": "object"}, "control", find_customer)
    model = Scripted([ToolCall("a", "crm__find_customer", {}), "done"])
    await play(NativeEngine(home, model, extra_tools=[crm]), request(repo))
    (result,) = model.requests[1][-1].results
    found = re.search(r"recall with id ([0-9a-f]+)", result.text)
    assert found

    ask = [ToolCall("r", "recall", {"id": found[1]}), ToolCall("l", "recall", {})]
    here, there = Scripted([ask, "done"]), Scripted([ask, "done"])
    await play(NativeEngine(home, here), request(repo))
    await play(NativeEngine(home, there), request(repo, run_id="run2"))
    assert "owes 300" in str(here.requests[1][-1])
    assert "owes 300" not in str(there.requests)
    assert "no stored text" in str(there.requests[1][-1])
