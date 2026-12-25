"""A team with a bot, and an engine that calls the bot's tools as a real one does."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from theworker_harness.connect import bots, broker, connections, signin
from theworker_harness.connect.model import Card, ClientApp, Done, Mode
from theworker_harness.connect.tools import for_run
from theworker_harness.core import chat, links, tasks, tick
from theworker_harness.home import Home
from theworker_harness.store.db import now
from theworker_harness.types import (
    Capabilities,
    Contract,
    EngineEvent,
    FileCheck,
    Finished,
    RunRequest,
    Started,
    TextDelta,
    ToolContext,
    ToolError,
    Usage,
)

from .standin import Standin, sign_in

BASE = "http://127.0.0.1:8765"
DONE = Contract(checks=[FileCheck(path="done.txt")])
Call = Callable[[str, dict[str, Any]], str]


class Clock:
    """Starts now, and moves by hand."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now

    def move(self, **by: float) -> None:
        self.now += timedelta(**by)


def check_rules(home: Home) -> None:
    """R1: a waiting task has one pending wake, and no other task has any."""
    wrong = home.db.read().execute(
        "SELECT t.id FROM tasks t WHERE (t.status LIKE 'waiting%') <>"
        " (SELECT count(*) FROM wakes w WHERE w.task_id = t.id AND w.status = 'pending')"
    )
    assert wrong.fetchall() == []


@dataclass
class Caller:
    """An engine that does `act`. `act` runs in a thread and calls tools by name, and gets the text
    of a refusal back like a model does."""

    home: Home
    act: Callable[[Call, RunRequest], str | None]
    name: str = "fake"
    requests: list[RunRequest] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    offered: list[list[str]] = field(default_factory=list)

    def probe(self) -> Capabilities:
        return Capabilities(self.name, True, tools=True, resume=True, local_only=False)

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        row = (
            self.home.db.read()
            .execute(
                "SELECT coalesce(t.owner, c.owner) AS owner, r.task_id, r.chat_id FROM runs r"
                " LEFT JOIN tasks t ON t.id = r.task_id LEFT JOIN chats c ON c.id = r.chat_id"
                " WHERE r.id = ?",
                (request.run_id,),
            )
            .fetchone()
        )
        context = ToolContext(
            request.run_id, row["owner"], request.cwd, "read_only", row["task_id"], row["chat_id"]
        )
        specs = {s.name: s for s in for_run(self.home, request.run_id)}
        self.offered.append(sorted(specs))

        def call(name: str, args: dict[str, Any]) -> str:
            if name not in specs:
                self.said.append(f"REFUSED: there is no tool {name}")
                return self.said[-1]
            try:
                text = specs[name].handler(context, args)
            except ToolError as error:
                text = f"REFUSED: {error}"
            self.said.append(text)
            return text

        yield Started(f"session-{len(self.requests)}", "fake-model")
        text = await asyncio.to_thread(self.act, call, request) or "I am done."
        yield TextDelta(text)
        yield Finished("ok", text, Usage(100, 0, 10), 1000, exit_code=0)


def adds(text: str = "hello") -> Callable[[Call, RunRequest], None]:
    """Adds one note in its first run, and only says what it was told afterwards."""
    started: list[int] = []

    def act(call: Call, request: RunRequest) -> None:
        if not started:
            started.append(1)
            call("notes__add_note", {"text": text})

    return act


class Team:
    def __init__(self, home: Home, workspace: Path, service: Standin) -> None:
        self.home, self.workspace, self.service = home, workspace, service
        with home.db.tx() as tx:
            for person in ("ann", "ben", "cat"):
                tx.execute(
                    "INSERT INTO people(id, name, created_at) VALUES (?,?,?)",
                    (person, person.title(), now()),
                )
        self.bot = bots.create(home, home.owner, "Helper", instructions="Be brief.")
        bots.add_member(home, home.owner, self.bot, "ann", "admin")
        bots.add_member(home, home.owner, self.bot, "ben")
        bots.add_member(home, home.owner, self.bot, "cat")
        self.link = ""

    async def connect(
        self,
        mode: Mode = "shared",
        *,
        bot: str | None = None,
        name: str = "notes",
        client: ClientApp | None = None,
        scopes: tuple[str, ...] = (),
    ) -> str:
        """The connection, with its tools read while the list is open to anybody."""
        self.link = connections.add(
            self.home,
            "ann",
            bot or self.bot,
            name,
            self.service.url,
            mode=mode,
            client=client,
            scopes=scopes,
            issuer=self.service.issuer,
        )
        before, self.service.knobs.open_list = self.service.knobs.open_list, True
        await connections.refresh_tools(self.home, "ann", self.link)
        self.service.knobs.open_list = before
        return self.link

    def allow(self, tool: str, policy: str = "allow", link: str | None = None) -> None:
        found = connections.tools(self.home, "ann", link or self.link)
        pin = next(t.pin for t in found if t.tool == tool)
        connections.set_policy(self.home, "ann", link or self.link, tool, policy, pin=pin)  # type: ignore[arg-type]

    async def begin(self, person: str, card_id: str, account: str) -> str:
        """Up to the moment where the browser is sent back. Returns that address."""
        url = await signin.start(
            self.home, person, card_id, session_id=f"browser-{person}", base_url=BASE
        )
        return await asyncio.to_thread(sign_in, url, account)

    async def finish(self, person: str, back: str) -> Done:
        return await signin.finish(self.home, person, back, session_id=f"browser-{person}")

    async def sign_in(self, person: str, account: str, card_id: str | None = None) -> Done:
        """To the end: if it is another account than before, the person says yes to that."""
        card_id = card_id or signin.ask(self.home, person, self.link)
        done = await self.finish(person, await self.begin(person, card_id, account))
        return signin.confirm(self.home, person, done.other.id, True) if done.other else done

    def task(self, person: str, **options: Any) -> str:
        options = {"contract": DONE, "access": "read_only", "bot_id": self.bot, **options}
        return tasks.create(self.home, person, "Do the thing", self.workspace, **options)

    def chat(self, person: str) -> str:
        return chat.create_chat(self.home, person, self.workspace, bot_id=self.bot)

    async def say(self, engine: Caller, person: str, chat_id: str, text: str = "Go") -> None:
        async for _ in chat.send(self.home, {"fake": engine}, person, chat_id, text):
            pass

    async def ask(
        self, person: str, tool: str = "whoami", args: dict[str, Any] | None = None
    ) -> str:
        """One call in a new chat of this person. Returns what the engine was told."""
        engine = Caller(self.home, lambda call, _: call(f"notes__{tool}", args or {}))
        await self.say(engine, person, self.chat(person))
        return engine.said[-1]

    async def tick(self, engine: Caller) -> list[str]:
        return await tick.tick(self.home, {"fake": engine})

    async def step(self, engine: Caller | None = None) -> None:
        await links.step(self.home, {"fake": engine} if engine else {})

    def cards(self, person: str) -> list[Card]:
        return broker.cards(self.home, person)

    def calls(self) -> list[dict[str, Any]]:
        rows = self.home.db.read().execute("SELECT * FROM calls ORDER BY rowid")
        return [dict(r) for r in rows]
