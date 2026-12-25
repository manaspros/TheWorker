"""A chat message that the provider would not answer waits, and is answered once (HT05, HT06)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Clock, Fake, make, writes

from theworker_harness.core import caps, chat, pauses, tasks, tick
from theworker_harness.core.errors import NotFound, Refused
from theworker_harness.home import Home
from theworker_harness.store.events import after
from theworker_harness.types import (
    EngineEvent,
    Finished,
    Note,
    RunRequest,
    Started,
    TextDelta,
    Usage,
)

pytest_plugins = ("core_fixtures",)


def no(why: str = "down") -> Finished:
    return Finished("error", "", Usage(), 0, None, "no route", stopped=why)  # type: ignore[arg-type]


@dataclass
class Desk:
    """One chat, and a provider that can be switched off."""

    home: Home
    clock: Clock
    chat_id: str
    why: str | None = "down"
    engine: Fake = field(init=False)

    def __post_init__(self) -> None:
        self.engine = Fake(lambda r: no(self.why) if self.why else f"Reply to: {r.prompt}")

    async def say(self, text: str, access: str = "read_only") -> list[EngineEvent]:
        engines = {"fake": self.engine}
        sent = chat.send(self.home, engines, "local", self.chat_id, text, access=access)  # type: ignore[arg-type]
        return [e async for e in sent]

    async def tick(self, **later: float) -> int:
        """How many times the engine was asked."""
        before = len(self.engine.requests)
        self.clock.move(**later)
        await tick.tick(self.home, {"fake": self.engine})
        return len(self.engine.requests) - before

    @property
    def talk(self) -> list[tuple[str, str]]:
        return [(m.role, m.text) for m in chat.messages(self.home, "local", self.chat_id)]

    @property
    def waiting(self) -> chat.Waiting | None:
        return chat.waiting(self.home, "local", self.chat_id)

    def events(self, *types: str) -> list[tuple[str, dict[str, object]]]:
        found = after(self.home.db, "local", chat_id=self.chat_id, limit=1000)
        return [(e.type, dict(e.data)) for e in found if e.type in types]


@pytest.fixture
def desk(home: Home, workspace: Path, clock: Clock) -> Desk:
    return Desk(home, clock, chat.create_chat(home, "local", workspace, engine="fake"))


async def test_HT05_a_message_waits_and_is_answered_once_when_the_provider_is_back(
    desk: Desk,
) -> None:
    (*_, end) = await desk.say("What is new?")
    assert isinstance(end, Finished)
    assert (end.status, end.stopped) == ("error", "down")
    assert "fake does not answer at the moment. Your message is kept." in (end.error or "")
    assert desk.talk == [("person", "What is new?"), ("harness", end.error)]
    assert desk.waiting is not None
    assert desk.waiting.next_try == desk.clock.now + timedelta(minutes=1)
    assert desk.waiting.until == desk.clock.now + timedelta(hours=24)

    # Nobody else works, so the chat itself finds out when the provider is back.
    asked = [await desk.tick(minutes=1) for _ in range(60)]
    assert sum(asked) == 6  # after 1, 2, 5, 10, 15 and 15 minutes
    assert len(desk.talk) == 2  # and says nothing more
    desk.why = None
    assert sum([await desk.tick(minutes=1) for _ in range(30)]) == 1
    assert desk.talk[2:] == [("agent", "Reply to: What is new?")]
    assert not desk.waiting
    assert pauses.current(desk.home) == []
    assert [t for t, _ in desk.events("chat.waits", "chat.gave_up")] == ["chat.waits"]


async def test_HT05_several_messages_get_one_answer_in_their_order(desk: Desk) -> None:
    for text in ("First?", "Second?", "Third?"):
        (*_, end) = await desk.say(text)
        desk.clock.move(seconds=5)
    assert "Your 3 messages are kept" in (end.error or "")  # type: ignore[union-attr]
    desk.why = None
    assert await desk.tick(minutes=15) == 1
    prompt = desk.engine.requests[-1].prompt
    assert [prompt.count(t) for t in ("1. First?", "2. Second?", "3. Third?")] == [1, 1, 1]
    assert prompt.index("First?") < prompt.index("Second?") < prompt.index("Third?")
    assert "The conversation so far" not in prompt  # what waits is not told twice
    assert [role for role, _ in desk.talk].count("agent") == 1
    assert await desk.tick(hours=1) == 0


async def test_HT05_the_next_message_can_bring_the_answer_to_all(desk: Desk) -> None:
    await desk.say("First?")
    desk.why = None
    events = await desk.say("Are you back?")
    note, *_ = events
    assert isinstance(note, Note)
    assert (note.kind, note.data["why"]) == ("provider_paused", "down")  # before it is tried
    assert "1. First?\n\n2. Are you back?" in desk.engine.requests[-1].prompt
    assert desk.waiting is None
    assert await desk.tick(hours=1) == 0


async def test_HT05_chats_are_answered_when_a_task_finds_the_provider_back(
    desk: Desk, workspace: Path
) -> None:
    await desk.say("First?")
    other = Desk(desk.home, desk.clock, chat.create_chat(desk.home, "local", workspace))
    other.engine = desk.engine
    await other.say("Second?")
    make(desk.home, workspace, engine="fake")
    assert await desk.tick(minutes=2) == 1  # one tries for all three
    desk.why = None
    works = writes("done.txt")
    desk.engine.act = lambda r: works(r) if r.task_id else f"Reply to: {r.prompt}"
    assert await desk.tick(minutes=15) == 3
    assert [d.talk[-1][1] for d in (desk, other)] == ["Reply to: First?", "Reply to: Second?"]


async def test_HT05_a_withdrawn_message_is_never_answered(desk: Desk) -> None:
    for text in ("First?", "Second?"):
        await desk.say(text)
    assert desk.waiting is not None
    first, second = desk.waiting.messages
    chat.withdraw(desk.home, "local", desk.chat_id, first)
    assert ("person", "First?") not in desk.talk
    assert desk.waiting.messages == (second,)
    desk.why = None
    assert await desk.tick(minutes=15) == 1
    assert "First?" not in desk.engine.requests[-1].prompt
    assert desk.events("chat.withdrawn") == [("chat.withdrawn", {"messages": [first]})]
    with pytest.raises(Refused, match="does not wait"):
        chat.withdraw(desk.home, "local", desk.chat_id, second)
    with pytest.raises(NotFound):
        chat.withdraw(desk.home, "ann", desk.chat_id)


async def test_HT05_the_session_does_not_bring_a_withdrawn_message_back(desk: Desk) -> None:
    desk.engine.resume, desk.why = True, None
    await desk.say("Remember 7.")
    desk.why = "down"
    await desk.say("Delete it all!")
    chat.withdraw(desk.home, "local", desk.chat_id)
    desk.why = None
    await desk.say("Which number?")
    last = desk.engine.requests[-1]
    assert last.session_id is None
    assert "Remember 7." in last.prompt
    assert "Delete it all!" not in last.prompt


async def test_HT05_after_a_day_it_is_not_answered_and_the_chat_says_so(desk: Desk) -> None:
    await desk.say("Old question?")
    desk.clock.move(hours=23)
    await desk.say("New question?")
    desk.why = None
    assert await desk.tick(hours=1, minutes=1) == 1
    assert "Old question?" not in desk.engine.requests[-1].prompt.split("now says:")[-1]
    said = [text for role, text in desk.talk if role == "harness"]
    assert '"Old question?" is not answered by itself any more' in said[-1]
    assert len(desk.events("chat.gave_up")) == 1
    assert desk.talk[-1][0] == "agent"


async def test_HT05_nothing_is_tried_after_a_day_without_the_provider(desk: Desk) -> None:
    await desk.say("Old question?")
    await desk.tick(hours=24)
    assert desk.waiting is None
    asked = len(desk.engine.requests)
    assert await desk.tick(hours=5) == 0
    assert len(desk.engine.requests) == asked


@pytest.mark.parametrize(
    ("why", "what"), [("money", "You have to add credit"), ("key", "You have to put that right")]
)
async def test_HT06_the_person_is_told_what_to_do(desk: Desk, why: str, what: str) -> None:
    desk.why = why
    (*_, end) = await desk.say("Hello?")
    assert isinstance(end, Finished)
    assert what in (end.error or "")
    assert sum([await desk.tick(minutes=1) for _ in range(59)]) == 0
    assert await desk.tick(minutes=1) == 1
    pauses.try_now(desk.home, "local", "fake")
    desk.why = None
    assert await desk.tick() == 1


async def test_HT06_a_hosted_person_learns_no_more_than_they_need(
    desk: Desk, workspace: Path
) -> None:
    with desk.home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('ann','Ann','2027-01-01')")
    chat_id = chat.create_chat(desk.home, "ann", workspace, engine="fake", model="secret-model")
    desk.why = "key"
    async for _ in chat.send(desk.home, {"fake": desk.engine}, "ann", chat_id, "Hello?"):
        pass
    found = chat.waiting(desk.home, "ann", chat_id)
    assert found is not None
    assert "The person who runs this server has to put that right" in found.text
    assert "secret-model" not in found.text
    assert "doctor" not in found.text


async def test_HT05_a_new_reason_is_told_and_the_same_one_is_not(desk: Desk) -> None:
    await desk.say("Hello?")
    await desk.tick(minutes=1)
    assert len(desk.talk) == 2
    desk.why = "key"
    await desk.tick(minutes=2)
    assert "refused the key" in desk.talk[-1][1]


async def test_HT05_what_the_person_allowed_still_holds(desk: Desk) -> None:
    await desk.say("Write it down.", "workspace_write")
    desk.why = None
    await desk.tick(minutes=1)
    assert [r.access for r in desk.engine.requests] == ["workspace_write"] * 2


async def test_HT05_a_reply_that_had_begun_is_not_begun_again(desk: Desk) -> None:
    """Part of the answer was read already, and tools may have worked."""
    desk.engine.act = lambda r: Finished("error", "Half an", Usage(5), 1, None, "x", stopped="down")
    await desk.say("Hello?")
    assert desk.waiting is None
    assert "did not finish" in desk.talk[-1][1]


async def test_HT05_something_else_in_the_way_is_said_once(desk: Desk) -> None:
    desk.why = None
    await desk.say("Hello?")
    desk.why = "down"
    await desk.say("And now?")
    caps.set_caps(desk.home, "local", tokens=50, microusd=None)
    desk.why = None
    for _ in range(30):
        assert await desk.tick(minutes=1) == 0
    said = [t for role, t in desk.talk if role == "harness"]
    assert len(said) == 2
    assert "Your message still waits. The cap of 50 tokens" in said[-1]
    caps.set_caps(desk.home, "local", tokens=None, microusd=None)
    assert await desk.tick(minutes=6) == 1


# --- Stops and crashes ----------------------------------------------------------------------------


@dataclass
class Slow(Fake):
    """Answers only when it is let go."""

    began: asyncio.Event = field(default_factory=asyncio.Event)
    go: asyncio.Event = field(default_factory=asyncio.Event)

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        try:
            yield Started("s")
            self.began.set()
            await self.go.wait()
            yield TextDelta("Here.")
            yield Finished("ok", "Here.", Usage(5), 1)
        finally:
            self.closed += 1


async def wait_for_one(desk: Desk) -> Slow:
    await desk.say("Hello?")
    desk.clock.move(minutes=1)
    return Slow()


async def test_HT05_withdrawing_stops_the_answer_that_is_being_written(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chat, "_SIGN_S", 0.0)
    slow = await wait_for_one(desk)
    job = asyncio.create_task(tick.tick(desk.home, {"fake": slow}))
    await asyncio.wait_for(slow.began.wait(), 20)
    assert desk.waiting is not None
    assert desk.waiting.answering
    chat.withdraw(desk.home, "local", desk.chat_id)
    await asyncio.wait_for(job, 20)
    assert slow.closed == 1
    assert [role for role, _ in desk.talk] == ["harness"]


async def test_HT05_an_orderly_stop_keeps_the_message(desk: Desk) -> None:
    slow, stop = await wait_for_one(desk), asyncio.Event()
    job = asyncio.create_task(tick.serve(desk.home, {"fake": slow}, stop))
    await asyncio.wait_for(slow.began.wait(), 20)
    stop.set()
    await asyncio.wait_for(job, 20)
    assert desk.waiting is not None
    desk.why = None
    assert await desk.tick(minutes=5) == 1
    assert desk.talk[-1] == ("agent", "Reply to: Hello?")


async def test_HT05_an_answer_that_is_cut_off_twice_is_given_up(desk: Desk) -> None:
    for left in (True, False):
        slow = await wait_for_one(desk) if left else Slow()
        desk.clock.move(minutes=15)
        job = asyncio.create_task(chat.answer(desk.home, {"fake": slow}, "local", desk.chat_id))
        await asyncio.wait_for(slow.began.wait(), 20)
        with desk.home.db.tx() as tx:  # its process dies: no sign of life, and nobody cleans up
            tx.execute("UPDATE settings SET value = '2020-01-01' WHERE key LIKE 'chat.alive.%'")
            chat._recover(tx, None)
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
        assert (desk.waiting is not None) == left
    assert "cut off twice" in desk.talk[-1][1]


async def test_HT05_two_workers_give_one_answer(desk: Desk) -> None:
    await desk.say("Hello?")
    desk.why = None
    desk.clock.move(minutes=1)
    engines = {"fake": desk.engine}
    who = ("local", desk.chat_id)
    await asyncio.gather(*(chat.answer(desk.home, engines, *who) for _ in range(4)))
    assert len(desk.engine.requests) == 2
    assert [role for role, _ in desk.talk].count("agent") == 1
    assert tasks.list_(desk.home, "local") == []
