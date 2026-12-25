from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from core_support import Clock, Fake

from theworker_harness.core import chat, tasks
from theworker_harness.core.errors import NotFound, Refused
from theworker_harness.home import Home
from theworker_harness.store.events import after
from theworker_harness.types import EngineEvent, Finished, RunRequest, Started, TextDelta, Usage

pytest_plugins = ("core_fixtures",)


async def say(home: Home, engine: Fake, chat_id: str, text: str) -> list[EngineEvent]:
    return [e async for e in chat.send(home, {"fake": engine}, "local", chat_id, text)]


async def test_a_chat_streams_stores_and_resumes(home: Home, workspace: Path) -> None:
    engine = Fake(lambda r: "Hello you", resume=True)
    chat_id = chat.create_chat(home, "local", workspace)
    events = await say(home, engine, chat_id, "Hi")
    assert [type(e) for e in events] == [Started, TextDelta, Finished]
    assert [(m.role, m.text) for m in chat.messages(home, "local", chat_id)] == [
        ("person", "Hi"),
        ("agent", "Hello you"),
    ]
    stored = [e.type for e in after(home.db, "local", chat_id=chat_id)]
    assert stored == [
        "chat.created",
        "message",
        "run.started",
        "started",
        "text",
        "finished",
        "message",
    ]
    await say(home, engine, chat_id, "And now?")
    assert [r.session_id for r in engine.requests] == [None, "session-1"]
    assert engine.requests[1].prompt == "And now?"
    assert [r.access for r in engine.requests] == ["read_only"] * 2
    assert chat.get_chat(home, "local", chat_id).engine == "fake"


async def test_an_engine_that_cannot_resume_gets_the_conversation(
    home: Home, workspace: Path
) -> None:
    engine = Fake(lambda r: "My name is Fake")
    chat_id = chat.create_chat(home, "local", workspace)
    await say(home, engine, chat_id, "Who are you?")
    await say(home, engine, chat_id, "Really?")
    assert engine.requests[1].session_id is None
    assert "Who are you?" in engine.requests[1].prompt
    assert "My name is Fake" in engine.requests[1].prompt


async def test_one_reply_at_a_time_and_leaving_stops_the_engine(
    home: Home, workspace: Path
) -> None:
    engine = Fake(pause=30)
    chat_id = chat.create_chat(home, "local", workspace)
    first = chat.send(home, {"fake": engine}, "local", chat_id, "Hi")
    await anext(first)
    with pytest.raises(Refused, match="still coming"):
        await say(home, Fake(), chat_id, "Hello?")
    await first.aclose()
    assert engine.closed == 1
    (run,) = home.db.read().execute("SELECT * FROM runs").fetchall()
    assert run["status"] == "cancelled"
    assert (await say(home, Fake(), chat_id, "Hello?"))[-1] == Finished(
        "ok", "I am done.", Usage(100, 0, 10), 1000, 0
    )


async def test_a_reply_whose_process_died_does_not_block_the_chat(
    home: Home, workspace: Path, clock: Clock
) -> None:
    chat_id = chat.create_chat(home, "local", workspace)
    dead = chat.send(home, {"fake": Fake(pause=30)}, "local", chat_id, "Hi")
    await anext(dead)
    clock.move(seconds=61)
    assert (await say(home, Fake(), chat_id, "Again"))[-1].status == "ok"  # type: ignore[union-attr]
    before = chat.messages(home, "local", chat_id)
    assert any("cut off" in m.text for m in before)
    await dead.aclose()
    assert chat.messages(home, "local", chat_id) == before
    statuses = [r["status"] for r in home.db.read().execute("SELECT status FROM runs")]
    assert statuses == ["lost", "ok"]


async def test_a_broken_engine_still_ends_with_one_finish(home: Home, workspace: Path) -> None:
    def act(request: RunRequest) -> str:
        raise RuntimeError("no key")

    chat_id = chat.create_chat(home, "local", workspace)
    events = await say(home, Fake(act), chat_id, "Hi")
    finish = events[-1]
    assert isinstance(finish, Finished)
    assert (finish.status, "no key" in (finish.error or "")) == ("error", True)
    assert "no key" in chat.messages(home, "local", chat_id)[-1].text


async def test_a_chat_becomes_a_task_with_only_its_goal(home: Home, workspace: Path) -> None:
    chat_id = chat.create_chat(home, "local", workspace)
    await say(home, Fake(lambda r: "a secret plan"), chat_id, "my private words")
    task_id = chat.to_task(home, "local", chat_id, "Write the report")
    task = tasks.get(home, "local", task_id)
    assert (task.goal, task.engine, task.status) == ("Write the report", "fake", "waiting_wake")
    assert tasks.messages(home, "local", task_id) == []
    stored = [str(e.data) for e in after(home.db, "local", task_id=task_id)]
    assert not any("secret" in s or "private" in s for s in stored)
    with pytest.raises(Refused):
        chat.to_task(home, "local", chat_id, "x" * 5000)


async def test_chats_belong_to_one_person(home: Home, workspace: Path) -> None:
    chat_id = chat.create_chat(home, "local", workspace)
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('eve','Eve','x')")
    for ident in (chat_id, "chat_nope"):
        for call in (chat.get_chat, chat.messages):
            with pytest.raises(NotFound):
                call(home, "eve", ident)
        with pytest.raises(NotFound):
            chat.to_task(home, "eve", ident, "g")
        with pytest.raises(NotFound):
            await anext(chat.send(home, {"fake": Fake()}, "eve", ident, "hi"))
    assert chat.list_chats(home, "eve") == []


async def test_someone_on_a_server_gets_no_local_engine(home: Home, workspace: Path) -> None:
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('eve','Eve','x')")
    chat_id = chat.create_chat(home, "eve", workspace)
    engine = Fake(local_only=True)
    with pytest.raises(Refused):
        await anext(chat.send(home, {"fake": engine}, "eve", chat_id, "hi"))
    assert engine.requests == []
    with pytest.raises(Refused):
        await anext(chat.send(home, {"fake": engine}, "local", chat_id, "hi", access="full"))
    await asyncio.sleep(0)
