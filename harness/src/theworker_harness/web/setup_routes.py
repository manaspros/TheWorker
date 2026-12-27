"""Setting up a bot over HTTP: finding a service, programs, tests, the bot's skills, and the bot
as a file (docs/BOT-SETUP.md). `connect` and `skills` check who may do what, on every call.

No answer has a value that may be a secret. A pasted text is sent again to add something from it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import Field

from ..connect import adding, botfile, bring, commands, paste, registry, trying
from ..connect.model import ConnectError, Mode, Refused
from ..connect.paste import Candidate
from ..core import notices
from ..home import LOCAL_OWNER, Home
from ..skills import for_bots, source
from . import ask_routes
from .deps import Body, Ctx, Owner, Short

_LOG = logging.getLogger(__name__)
_Text = Annotated[str, Field(max_length=paste.LONGEST)]
_Value = Annotated[str, Field(max_length=20_000)]
_Words = Annotated[list[_Value], Field(min_length=1, max_length=200)]
_Names = Annotated[list[Short], Field(max_length=100)]


class Pasted(Body):
    text: _Text


class NewService(Body):
    """`what` is the pasted text, the id of a search result, or the id of the other program."""

    source: Literal["text", "registry", "settings"]
    what: _Text
    mark: Short
    name: Short | None = None
    keep: _Names = Field(default_factory=list)
    fill: Annotated[dict[Short, _Value], Field(max_length=100)] = Field(default_factory=dict)
    mode: Mode = "shared"
    as_written: bool = False


class NewCommand(Body):
    """Nothing given: look again at what the command is now."""

    words: _Words | None = None
    variables: _Names | None = None
    folder: Annotated[str, Field(max_length=1000)] | None = None
    as_written: bool = False


class Approval(Body):
    digest: Short
    any_version: bool = False


class VariableValue(Body):
    name: Short
    value: _Value | None  # null takes it away
    plain: bool = False  # it may be seen in what the program answers


class Seen(Body):
    """For a value that is there already."""

    name: Short
    plain: bool


class Try(Body):
    tool: Short
    arguments: dict[str, Any] = Field(default_factory=dict)


class NewSkill(Body):
    """One of the three."""

    github: Annotated[str, Field(max_length=2000)] | None = None
    folder: Annotated[str, Field(max_length=1000)] | None = None
    digest: Short | None = None  # approved here already


class SkillName(Body):
    name: Short


class SkillDecision(SkillName):
    digest: Short
    yes: bool


class BotText(Body):
    text: Annotated[str, Field(max_length=botfile.LONGEST)]


@dataclass
class _Copy:
    """The one job that brings the copy of the registry up to date."""

    job: asyncio.Task[None] | None = None
    problem: str | None = None

    def start(self, home: Home) -> None:
        if self.job is None or self.job.done():
            self.problem = None
            self.job = asyncio.create_task(self._refresh(home))

    @property
    def loading(self) -> bool:
        return self.job is not None and not self.job.done()

    async def _refresh(self, home: Home) -> None:
        try:
            await registry.refresh(home)
        except ConnectError as error:
            self.problem = str(error)
        except Exception as error:
            _LOG.warning("the registry could not be read: %s", type(error).__name__)
            self.problem = "The registry could not be read. Look at your network, then try again."


def _candidates(found: Sequence[Candidate]) -> list[dict[str, Any]]:
    return [{**asdict(c), "mark": c.mark} for c in found]


def add_routes(app: FastAPI) -> None:
    _finding_routes(app)
    _program_routes(app)
    _test_routes(app)
    _skill_routes(app)
    _file_routes(app)


def _finding_routes(app: FastAPI) -> None:
    copy = _Copy()

    @app.post("/api/services/read")
    def read(body: Pasted, owner: Owner, state: Ctx) -> dict[str, Any]:
        found = adding.read(state.home, body.text)
        return {
            "candidates": _candidates(found.candidates),
            "search": found.search,
            "unread": found.unread,
        }

    @app.get("/api/services/search")
    async def search(q: Short, owner: Owner, state: Ctx) -> dict[str, Any]:
        found = await asyncio.to_thread(adding.search, state.home, q)
        if found.old and copy.problem is None:
            copy.start(state.home)
        answer = {
            "hits": [{**asdict(h), "candidates": _candidates(h.candidates)} for h in found.hits],
            "updated_at": found.updated_at,
            "old": found.old,
            "loading": copy.loading,
            "problem": copy.problem,
        }
        copy.problem = None  # said once; the next search tries again
        return answer

    @app.get("/api/services/others")
    def others(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        return [
            {**asdict(o), "candidates": _candidates(o.candidates)} for o in bring.look(state.home)
        ]

    @app.post("/api/bots/{bot_id}/services")
    async def add(bot_id: str, body: NewService, owner: Owner, state: Ctx) -> dict[str, Any]:
        return asdict(await adding.add(state.home, owner, bot_id, **body.model_dump()))


def _program_routes(app: FastAPI) -> None:
    @app.get("/api/connections/{connection_id}/command")
    def one(connection_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        return asdict(commands.view(state.home, owner, connection_id))

    @app.post("/api/connections/{connection_id}/command")
    async def change(
        connection_id: str, body: NewCommand, owner: Owner, state: Ctx
    ) -> dict[str, Any]:
        return asdict(await commands.change(state.home, owner, connection_id, **body.model_dump()))

    @app.post("/api/connections/{connection_id}/approve")
    def approve(connection_id: str, body: Approval, owner: Owner, state: Ctx) -> dict[str, bool]:
        commands.approve(
            state.home, owner, connection_id, body.digest, any_version=body.any_version
        )
        return {"ok": True}

    @app.post("/api/connections/{connection_id}/prepare")
    async def prepare(connection_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        return asdict(await commands.prepare(state.home, owner, connection_id))

    @app.get("/api/programs/notices")
    def told(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        """Also what an agent says that another one must know, pairs of names, and what a
        schedule and a forget have to say. A forget may name folders, so a server leaves it out."""
        shown = not state.hosted
        kinds: list[notices.About] = ["ask", "name", "schedule"]
        if shown:
            kinds.append("forget")
        others = [
            t for about in kinds for t in ask_routes.told(state.home, owner, about, folders=shown)
        ]
        return [asdict(t) for t in commands.told(state.home, owner)] + others

    @app.post("/api/connections/{connection_id}/value")
    def value(connection_id: str, body: VariableValue, owner: Owner, state: Ctx) -> dict[str, Any]:
        commands.give(state.home, owner, connection_id, body.name, body.value, plain=body.plain)
        return asdict(commands.view(state.home, owner, connection_id))

    @app.post("/api/connections/{connection_id}/value-seen")
    def seen(connection_id: str, body: Seen, owner: Owner, state: Ctx) -> dict[str, Any]:
        commands.may_be_seen(state.home, owner, connection_id, body.name, body.plain)
        return asdict(commands.view(state.home, owner, connection_id))


def _test_routes(app: FastAPI) -> None:
    @app.post("/api/connections/{connection_id}/check")
    async def check(connection_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        return asdict(await trying.check(state.home, owner, connection_id))

    @app.post("/api/connections/{connection_id}/try")
    async def use(connection_id: str, body: Try, owner: Owner, state: Ctx) -> dict[str, Any]:
        return asdict(await trying.use(state.home, owner, connection_id, body.tool, body.arguments))

    @app.get("/api/connections/{connection_id}/tests")
    def tests(connection_id: str, owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        return [asdict(t) for t in trying.list_(state.home, owner, connection_id)]


def _skill_routes(app: FastAPI) -> None:
    @app.get("/api/bots/{bot_id}/skills")
    def listing(bot_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        found = for_bots.list_(state.home, owner, bot_id)
        try:
            available = for_bots.available(state.home, owner, bot_id)
        except Refused:  # a member looks at the list and changes nothing
            available = None
        return {
            "can_change": available is not None,
            "can_add": available is not None and owner == LOCAL_OWNER,
            "skills": [asdict(s) for s in found],
            "available": [
                {
                    "digest": s.digest,
                    "name": s.name,
                    "version": s.version,
                    "description": s.description,
                }
                for s in available or ()
            ],
        }

    @app.get("/api/bots/{bot_id}/skills/{digest}")
    def one(bot_id: str, digest: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        return asdict(for_bots.detail(state.home, owner, bot_id, digest))

    @app.post("/api/bots/{bot_id}/skills")
    def add(bot_id: str, body: NewSkill, owner: Owner, state: Ctx) -> dict[str, str]:
        given = [v for v in (body.github, body.folder, body.digest) if v]
        if len(given) != 1:
            raise HTTPException(400, "Give one of github, folder and digest.")
        home, where = state.home, given[0]
        if body.digest:
            name = for_bots.offer(home, owner, bot_id, where)
            return {"digest": where, "name": name}
        if body.folder and not Path(where).is_absolute():
            raise HTTPException(400, "Give the full path of the skill's folder.")
        digest, name = for_bots.add(
            home,
            owner,
            bot_id,
            lambda: (
                source.add_github(home, where)
                if body.github
                else source.add_folder(home, Path(where))
            ),
        )
        return {"digest": digest, "name": name}

    @app.post("/api/bots/{bot_id}/skills-zip")
    async def add_zip(
        bot_id: str, request: Request, owner: Owner, state: Ctx, name: Short = "a file"
    ) -> dict[str, str]:
        """The body is the zip itself."""
        data = await request.body()
        digest, called = await asyncio.to_thread(
            for_bots.add,
            state.home,
            owner,
            bot_id,
            lambda: source.add_zip(state.home, data, name),
        )
        return {"digest": digest, "name": called}

    @app.post("/api/bots/{bot_id}/skills/{digest}/fetch")
    def fetch(bot_id: str, digest: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        for_bots.fetch(state.home, owner, bot_id, digest)
        return {"ok": True}

    @app.post("/api/bots/{bot_id}/skills-decide")
    def decide(bot_id: str, body: SkillDecision, owner: Owner, state: Ctx) -> dict[str, bool]:
        for_bots.decide(state.home, owner, bot_id, body.name, body.digest, body.yes)
        return {"ok": True}

    @app.post("/api/bots/{bot_id}/skills-remove")
    def remove(bot_id: str, body: SkillName, owner: Owner, state: Ctx) -> dict[str, bool]:
        for_bots.take_away(state.home, owner, bot_id, body.name)
        return {"ok": True}


def _file_routes(app: FastAPI) -> None:
    @app.get("/api/bots/{bot_id}/file")
    def save(bot_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        return asdict(botfile.save(state.home, owner, bot_id))

    @app.post("/api/bot-files")
    def open_(body: BotText, owner: Owner, state: Ctx) -> dict[str, Any]:
        return asdict(botfile.open_(state.home, owner, body.text, engines=state.engines))
