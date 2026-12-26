"""Bots, connections, sign-ins and calls over HTTP.

Who is asking comes from the session cookie and from nowhere else. `connect` checks on every call
that this person is a member or an admin; the few reads the page puts together itself go through
`backend.need_admin` or a `connect` read first. Unknown and not yours look the same.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from dataclasses import asdict
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from pydantic import Field

from ..connect.model import ACCOUNT_WORDS, AuthKind, Card, Done, Mode, Policy, Role
from ..home import LOCAL_OWNER
from . import auth, backend, setup_routes, views, wording
from .deps import Body, Ctx, Owner, Short, State, cookie_name

Name = Annotated[str, Field(max_length=60)]
Address = Annotated[str, Field(max_length=2000)]
Instructions = Annotated[str, Field(max_length=20_000)]


class NewBot(Body):
    name: Name
    instructions: Instructions = ""
    engine: Short = "auto"
    model: Short | None = None


class BotChange(Body):
    name: Name | None = None
    instructions: Instructions | None = None
    engine: Short | None = None
    model: Short | None = None
    enabled: bool | None = None


class NewMember(Body):
    name: Short
    role: Role = "member"


class Invitation(Body):
    role: Role = "member"


class Look(Body):
    url: Address


class NewConnection(Body):
    name: Short
    url: Address
    auth: AuthKind = "oauth"
    mode: Mode = "shared"
    key_in: Short = "bearer"  # or header:<Name>, or address with {key} in the url
    scopes: Annotated[list[Short], Field(max_length=100)] = Field(default_factory=list)
    issuer: Address | None = None
    client_id: Annotated[str, Field(max_length=500)] | None = None
    client_secret: Annotated[str, Field(max_length=2000)] | None = None


class ConnectionChange(Body):
    url: Address
    scopes: Annotated[list[Short], Field(max_length=100)] = Field(default_factory=list)
    issuer: Address | None = None
    client_id: Annotated[str, Field(max_length=500)] | None = None
    client_secret: Annotated[str, Field(max_length=2000)] | None = None


class ModeChange(Body):
    mode: Mode


class ToolChange(Body):
    tool: Short
    policy: Policy
    pin: Short


class Switch(Body):
    on: bool


class Key(Body):
    key: Annotated[str, Field(max_length=4096)]


class Decision(Body):
    yes: bool
    # The sign-in on the card that was answered: a yes is for that account only.
    sign_in_id: Short | None


class Use(Body):
    sign_in_id: Short | None


class Confirmation(Body):
    other: Short
    yes: bool


class Callback(Body):
    """The address the service sent the browser back to, without scheme and host."""

    path: Annotated[str, Field(max_length=200, pattern=r"^/oauth/[^/?#]+/callback$")]
    query: Annotated[str, Field(max_length=12_000)]


_Jobs = set[asyncio.Task[None]]


def later(app: FastAPI, work: Coroutine[Any, Any, None]) -> None:
    """Telling services about ended sign-ins must not hold the answer up."""
    jobs: _Jobs = app.state.revoking
    job = asyncio.create_task(work)
    jobs.add(job)
    job.add_done_callback(jobs.discard)


async def _read_tools(state: State, owner: str, connection_id: str) -> str | None:
    """After an admin's first sign-in, so that the tools are there without pressing anything.
    Returns why they could not be read, if they could not."""
    try:
        found = backend.connection(state.home, owner, connection_id)
        backend.need_admin(state.home, owner, found.bot_id)
    except (*backend.Errors, *backend.Missing):
        return None  # a member's sign-in: reading the tools is the admins' business
    if backend.tools(state.home, owner, connection_id):
        return None
    try:
        await backend.refresh_tools(state.home, owner, connection_id)
    except (*backend.Errors, *backend.Missing) as error:
        return str(error)
    return None


async def _ended(request: Request, state: State, owner: str, done: Done) -> dict[str, Any]:
    """What the page is told after a sign-in. With `other`, nothing has changed yet."""
    connection = backend.connection(state.home, owner, done.connection_id)
    later(request.app, backend.revoke_ended(state.home))
    unread = None if done.other else await _read_tools(state, owner, done.connection_id)
    return {
        **asdict(done),
        "connection": connection.name,
        "account": connection.account,
        "tools_error": unread,
    }


def _base(request: Request) -> str:
    return f"{request.url.scheme}://{request.url.netloc}"


def _browser(request: Request) -> str:
    """Names this browser session, so that a sign-in ends in the one that began it."""
    return auth.digest(request.cookies.get(cookie_name(request), ""))


def _card(card: Card) -> dict[str, Any]:
    return wording.card(asdict(card))


def _bot_engine(state: State, engine: str | None) -> None:
    if engine is None or engine == "auto" or engine in state.engines:
        return
    if state.hosted:
        raise HTTPException(403, "Hosted mode cannot run Claude Code, Codex or commands.")
    raise HTTPException(400, f"There is no engine called {engine!r}. See the Engines page.")


def _members(state: State, viewer: str, bot_id: str) -> list[dict[str, Any]]:
    names = views.person_names(state.home, viewer)
    return [
        {
            **asdict(m),
            "name": names.get(m.person, m.name),
            "operator": state.hosted and m.person == LOCAL_OWNER,
        }
        for m in backend.members(state.home, viewer, bot_id)
    ]


def add_routes(app: FastAPI) -> None:
    app.state.revoking = set()
    _bot_routes(app)
    _connection_routes(app)
    _sign_in_routes(app)
    setup_routes.add_routes(app)


def _bot_routes(app: FastAPI) -> None:
    @app.get("/api/bots")
    def bot_list(owner: Owner, state: Ctx) -> dict[str, Any]:
        found = backend.bot_list(state.home, owner)
        # A server's first admin is made by its operator, at the command line.
        can_create = not state.hosted or any(b.role == "admin" for b in found)
        return {"can_create": can_create, "bots": [asdict(b) for b in found]}

    @app.post("/api/bots")
    def new_bot(body: NewBot, owner: Owner, state: Ctx) -> dict[str, str]:
        _bot_engine(state, body.engine)
        made = backend.create_bot(
            state.home, owner, body.name, body.instructions, body.engine, body.model
        )
        return {"id": made}

    @app.get("/api/bots/{bot_id}")
    def one_bot(bot_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        bot = backend.bot(state.home, owner, bot_id)
        listed = []
        for found in backend.connection_list(state.home, owner, bot_id):
            row = asdict(found)
            row["account_words"] = ACCOUNT_WORDS[found.mode]
            row["tools"] = [asdict(t) for t in backend.tools(state.home, owner, found.id)]
            listed.append(row)
        return {
            "bot": asdict(bot),
            "you": owner,
            "hosted": state.hosted,
            "members": _members(state, owner, bot_id),
            "connections": listed,
            "presets": [asdict(p) for p in backend.PRESETS] if bot.role == "admin" else [],
        }

    @app.post("/api/bots/{bot_id}")
    def change_bot(bot_id: str, body: BotChange, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.need_admin(state.home, owner, bot_id)
        _bot_engine(state, body.engine)
        backend.update_bot(state.home, owner, bot_id, **body.model_dump())
        return {"ok": True}

    @app.post("/api/bots/{bot_id}/members")
    def add_member(bot_id: str, body: NewMember, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.need_admin(state.home, owner, bot_id)  # before saying whether a name exists
        person = auth.person_named(state.home, body.name)
        if person is None:
            raise HTTPException(
                404, f"Nobody here is called {body.name}. Make an invite for someone new."
            )
        backend.add_member(state.home, owner, bot_id, person, body.role)
        return {"ok": True}

    @app.post("/api/bots/{bot_id}/members/{person}/remove")
    async def remove_member(
        bot_id: str, person: str, request: Request, owner: Owner, state: Ctx
    ) -> dict[str, bool]:
        backend.remove_member(state.home, owner, bot_id, person)
        later(request.app, backend.revoke_ended(state.home))
        return {"ok": True}

    @app.post("/api/bots/{bot_id}/invite")
    def invite(bot_id: str, body: Invitation, owner: Owner, state: Ctx) -> dict[str, str]:
        backend.need_admin(state.home, owner, bot_id)
        if not state.hosted:
            raise HTTPException(409, "On your own computer there is one person. No invites.")
        return {"code": backend.invite(state.home, owner, bot_id, body.role)}

    @app.get("/api/bots/{bot_id}/calls")
    def calls(
        bot_id: str, owner: Owner, state: Ctx, before: str | None = None
    ) -> list[dict[str, Any]]:
        names = views.person_names(state.home, owner)
        listed = []
        for entry in backend.call_record(state.home, owner, bot_id, before):
            row = asdict(entry)
            row["actor_name"] = names.get(entry.actor, entry.actor_name)
            row["decided_by"] = names.get(entry.decided_by or "", entry.decided_by)
            listed.append(row)
        return listed


def _connection_routes(app: FastAPI) -> None:
    def admin_of(state: State, owner: str, connection_id: str) -> None:
        found = backend.connection(state.home, owner, connection_id)
        backend.need_admin(state.home, owner, found.bot_id)

    @app.post("/api/bots/{bot_id}/look")
    async def look(
        bot_id: str, body: Look, request: Request, owner: Owner, state: Ctx
    ) -> dict[str, Any]:
        return asdict(await backend.look(state.home, owner, bot_id, body.url, _base(request)))

    @app.post("/api/bots/{bot_id}/connections")
    async def add(bot_id: str, body: NewConnection, owner: Owner, state: Ctx) -> dict[str, str]:
        given = body.model_dump()
        name, url = given.pop("name"), given.pop("url")
        made = backend.add_connection(state.home, owner, bot_id, name, url, **given)
        if body.auth == "none":
            await backend.refresh_tools(state.home, owner, made)
        return {"id": made}

    @app.get("/api/connections/{connection_id}/effects")
    def effects(connection_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        admin_of(state, owner, connection_id)
        return views.change_effects(state.home, connection_id)

    @app.post("/api/connections/{connection_id}/mode")
    async def mode(
        connection_id: str, body: ModeChange, request: Request, owner: Owner, state: Ctx
    ) -> dict[str, str | None]:
        if body.mode == "shared":
            # Nothing changes until the bot's account is signed in at the card.
            return {"card": backend.ask_shared(state.home, owner, connection_id)}
        backend.use_own_accounts(state.home, owner, connection_id)
        later(request.app, backend.revoke_ended(state.home))
        return {"card": None}

    @app.post("/api/connections/{connection_id}/signin")
    def ask(connection_id: str, owner: Owner, state: Ctx) -> dict[str, str]:
        return {"card": backend.ask_sign_in(state.home, owner, connection_id)}

    @app.post("/api/connections/{connection_id}/refresh")
    async def refresh(connection_id: str, owner: Owner, state: Ctx) -> dict[str, list[str]]:
        return {"switched_off": await backend.refresh_tools(state.home, owner, connection_id)}

    @app.post("/api/connections/{connection_id}/tools")
    def tool(connection_id: str, body: ToolChange, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.set_policy(state.home, owner, connection_id, body.tool, body.policy, body.pin)
        return {"ok": True}

    @app.post("/api/connections/{connection_id}/edit")
    async def edit(
        connection_id: str, body: ConnectionChange, request: Request, owner: Owner, state: Ctx
    ) -> dict[str, bool]:
        backend.change_connection(state.home, owner, connection_id, **body.model_dump())
        later(request.app, backend.revoke_ended(state.home))
        return {"ok": True}

    @app.post("/api/connections/{connection_id}/turn")
    def turn(connection_id: str, body: Switch, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.turn_connection(state.home, owner, connection_id, body.on)
        return {"ok": True}

    @app.post("/api/connections/{connection_id}/remove")
    async def remove(
        connection_id: str, request: Request, owner: Owner, state: Ctx
    ) -> dict[str, Any]:
        left = backend.remove_connection(state.home, owner, connection_id)
        later(request.app, backend.revoke_ended(state.home))
        return {"ok": True, "left": left}  # a folder in which the program left something


def _sign_in_routes(app: FastAPI) -> None:
    @app.get("/api/cards")
    def cards(owner: Owner, state: Ctx, also: str | None = None) -> list[dict[str, Any]]:
        """What waits for this person. `also` is a card the page asked for itself, such as a
        first sign-in, with no call waiting: it is listed while it is theirs and open."""
        return [_card(c) for c in backend.cards(state.home, owner, also)]

    @app.get("/api/cards/{card_id}")
    def card(card_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        return _card(backend.card(state.home, owner, card_id))

    @app.post("/api/cards/{card_id}/start")
    async def start(card_id: str, request: Request, owner: Owner, state: Ctx) -> dict[str, str]:
        url = await backend.start_sign_in(
            state.home, owner, card_id, _browser(request), _base(request)
        )
        if urlsplit(url).scheme not in ("http", "https"):
            raise HTTPException(409, "The service gave a sign-in address that is not a web page.")
        return {"url": url}

    @app.post("/api/signin/finish")
    async def finish(body: Callback, request: Request, owner: Owner, state: Ctx) -> dict[str, Any]:
        address = f"{_base(request)}{body.path}?{body.query}"
        done = await backend.finish_sign_in(state.home, owner, address, _browser(request))
        return await _ended(request, state, owner, done)

    @app.post("/api/signin/confirm")
    async def confirm(
        body: Confirmation, request: Request, owner: Owner, state: Ctx
    ) -> dict[str, Any]:
        done = backend.confirm_sign_in(state.home, owner, body.other, body.yes)
        return await _ended(request, state, owner, done)

    @app.post("/api/cards/{card_id}/allow")
    def allow(card_id: str, body: Use, owner: Owner, state: Ctx) -> dict[str, Any]:
        return asdict(backend.allow(state.home, owner, card_id, body.sign_in_id))

    @app.post("/api/cards/{card_id}/key")
    async def key(card_id: str, body: Key, owner: Owner, state: Ctx) -> dict[str, Any]:
        done = backend.give_key(state.home, owner, card_id, body.key)
        why = await _read_tools(state, owner, done.connection_id)
        return {**asdict(done), "tools_error": why}

    @app.post("/api/cards/{card_id}/decide")
    def decide(card_id: str, body: Decision, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.decide_call(state.home, owner, card_id, body.yes, body.sign_in_id)
        return {"ok": True}

    @app.post("/api/calls/{call_id}/cancel")
    def cancel(call_id: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.cancel_call(state.home, owner, call_id)
        return {"ok": True}

    @app.get("/api/signins")
    def sign_ins(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        names = views.person_names(state.home, owner)
        return [
            {**asdict(s), "made_by": names.get(s.made_by, s.made_by)}
            for s in backend.my_sign_ins(state.home, owner)
        ]

    @app.post("/api/signins/{sign_in_id}/remove")
    async def sign_out(
        sign_in_id: str, request: Request, owner: Owner, state: Ctx
    ) -> dict[str, bool]:
        backend.sign_out(state.home, owner, sign_in_id)
        later(request.app, backend.revoke_ended(state.home))
        return {"ok": True}
