"""An engine that uses its bot's connections, and what the web tests of them share."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from tests.connect.standin import Standin, sign_in
from theworker_harness.connect import bots, connections, rows, signin, tools
from theworker_harness.home import Home
from theworker_harness.types import (
    Capabilities,
    EngineEvent,
    Finished,
    RunRequest,
    Started,
    TextDelta,
    ToolContext,
    ToolError,
    Usage,
)

NEWS = "Calls that waited have ended:"


class Agent:
    """Calls one tool of its bot, then says what came of it. A goal that mentions a note writes
    one (which asks for approval); any other asks the service who it is."""

    def __init__(self, home: Home, name: str = "agent", *, local_only: bool = False) -> None:
        self.home = home
        self.name = name
        self.local_only = local_only

    def probe(self) -> Capabilities:
        return Capabilities(self.name, True, version="1", tools=True, local_only=self.local_only)

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        yield Started(session_id="s", model="stand-in")
        if NEWS in request.prompt:
            ended = re.search(r"<(data-\w+)>\n(.*?)\n</\1>", request.prompt.split(NEWS)[1], re.S)
            text = f"The call ended. {ended[2] if ended else ''}"
        else:
            text = await self._call(request)
        yield TextDelta(text)
        yield Finished(status="ok", text=text, usage=Usage(10, 0, 5))

    async def _call(self, request: RunRequest) -> str:
        row = (
            self.home.db.read()
            .execute(
                "SELECT r.task_id, r.chat_id, coalesce(t.owner, h.owner) AS owner FROM runs r"
                " LEFT JOIN tasks t ON t.id = r.task_id LEFT JOIN chats h ON h.id = r.chat_id"
                " WHERE r.id = ?",
                (request.run_id,),
            )
            .fetchone()
        )
        specs = {s.name: s for s in tools.for_run(self.home, request.run_id)}
        writes = "note" in (request.goal or request.prompt)
        spec = specs.get("notes__add_note" if writes else "notes__whoami")
        if spec is None:
            return "This run has no connection."
        context = ToolContext(
            request.run_id,
            row["owner"],
            Path(request.cwd),
            request.access,
            task_id=row["task_id"],
            chat_id=row["chat_id"],
        )
        args = {"text": "Ship it on Friday."} if writes else {}
        try:
            return await asyncio.to_thread(spec.handler, context, args)
        except ToolError as error:
            return str(error)


def make_bot(
    home: Home,
    by: str,
    service: Standin,
    *,
    name: str = "Release bot",
    mode: str = "per_person",
    engine: str = "agent",
) -> tuple[str, str]:
    """A bot with a connection to the stand-in, its tools known. Returns both ids."""
    bot = bots.create(home, by, name, engine=engine)
    connection = connections.add(
        home,
        by,
        bot,
        "notes",
        service.url,
        mode=mode,  # type: ignore[arg-type]
        scopes=("read", "write"),
        issuer=service.issuer,
    )
    return bot, connection


def read_tools(home: Home, admin: str, connection: str, service: Standin) -> None:
    """Sign the admin in as far as needed to read the tool list, as they would on the page."""
    signin.configure(home, hosted=False)

    async def go() -> None:
        card = signin.ask(home, admin, connection)
        url = await signin.start(
            home, admin, card, session_id="setup", base_url="http://127.0.0.1:8765"
        )
        back = await asyncio.to_thread(sign_in, url, "team")
        await signin.finish(home, admin, back, session_id="setup")
        await connections.refresh_tools(home, admin, connection)

    # In its own thread: a browser test has a loop running in this one already.
    with ThreadPoolExecutor(1) as pool:
        pool.submit(asyncio.run, go()).result()


def forget_sign_in(home: Home, person: str) -> None:
    for held in signin.mine(home, person):
        signin.sign_out(home, person, held.id)


def path_and_query(address: str) -> dict[str, str]:
    parts = urlsplit(address)
    return {"path": parts.path, "query": parts.query}


def admins_of(home: Home, bot: str) -> list[str]:
    return rows.admins(home.db.read(), bot)
