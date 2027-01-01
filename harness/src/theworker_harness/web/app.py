"""The web API and the built page.

`create_app` makes the application; `serve` also binds it and keeps tasks moving. Local mode is for
the person at this computer. Hosted mode has accounts and runs nothing on the server (R11).
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import time
import webbrowser
from collections.abc import AsyncIterator, Callable, Collection, Mapping
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError
from starlette.types import Receive, Scope, Send

from .. import ics
from ..connect.shown import brief
from ..codemode import routes as codemode_routes
from ..home import Home
from ..store import events
from ..types import Access, Check, Contract, Engine, Limits, Look
from . import (
    about,
    ask_routes,
    auth,
    backend,
    connect_routes,
    machine_routes,
    model_routes,
    people_routes,
    record_routes,
    saved_routes,
    schedule_routes,
    skill_routes,
    undo_routes,
    usage_routes,
    views,
    wording,
)
from .deps import Body, Ctx, Owner, Short, State, Text, cookie_name, missing, need, session_of
from .hosted import HostedLimits, refused_contract, workspace_for
from .place import announced
from .security import LOOPBACK, Guard

STATIC = Path(__file__).parent / "static"
_LOG = logging.getLogger(__name__)
_LOCAL_ONLY_ENGINES = "Hosted mode cannot run Claude Code, Codex or commands on the server."


# --- What the page sends --------------------------------------------------------------------------


class Login(Body):
    token: Short | None = None
    name: Short | None = None
    password: Annotated[str, Field(max_length=auth.MAX_PASSWORD)] | None = None


class Signup(Body):
    invite: Short
    name: Short
    password: Annotated[str, Field(max_length=auth.MAX_PASSWORD)]


class NewChat(Body):
    engine: Short = "auto"
    model: Short | None = None
    workspace: Annotated[str, Field(max_length=1000)] | None = None
    title: Annotated[str, Field(max_length=120)] | None = None
    bot: Short | None = None


class NewMessage(Body):
    text: Text


class Withdraw(Body):
    message: Short | None = None  # None: all that wait


class TaskForm(Body):
    goal: Text
    title: Annotated[str, Field(max_length=120)] | None = None
    task_class: Annotated[str, Field(max_length=100)] = "general"  # the kind of work
    access: Access = "read_only"
    checks: Annotated[list[Check], Field(max_length=20)] = Field(default_factory=list)
    protected: Annotated[list[Short], Field(max_length=20)] = Field(default_factory=list)
    start_at: datetime | None = None
    rule: Short | None = None
    tz: Short = "UTC"
    max_attempts: Annotated[int, Field(ge=1, le=1000)] | None = None
    max_tokens: Annotated[int, Field(ge=1)] | None = None
    expires_at: datetime | None = None
    every: Short | None = None  # a repeat in words, as on the command line
    watch: Look | None = None  # start only when this changed
    only_on_change: bool = False
    # A job: these commands run, and no engine.
    run: Annotated[list[Annotated[str, Field(max_length=2000)]], Field(max_length=10)] = Field(
        default_factory=list
    )
    env: Annotated[list[Short], Field(max_length=20)] = Field(default_factory=list)
    tell: Literal["always", "change", "failure"] = "failure"
    if_it_fails: Literal["tell", "agent"] = "tell"
    # For a task that may become a repeating one: note what this look sees just before the work.
    remember: Look | None = None
    # For a repeating task that watches the same: the finished task that did its work once.
    follows: Short | None = None
    # Chosen by the sender. Sent again, for example after a lost answer, it gives the same task.
    key: Annotated[str, Field(min_length=16, max_length=200)] | None = None


class NewTask(TaskForm):
    engine: Short = "auto"
    model: Short | None = None
    workspace: Annotated[str, Field(max_length=1000)] | None = None
    bot: Short | None = None


class Schedule(Body):
    at: datetime


class Answer(Body):
    text: Text


class Confirm(Body):
    yes: bool
    note: Annotated[str, Field(max_length=2000)] = ""


class LimitChange(Body):
    """Only the fields that are sent change. null removes a token or money limit."""

    max_attempts: Annotated[int, Field(ge=1, le=1000)] | None = None
    max_tokens: Annotated[int, Field(ge=1)] | None = None
    max_microusd: Annotated[int, Field(ge=1)] | None = None


class Seen(Body):
    """The protected files as the page listed them: name, recorded hash, hash now."""

    files: Annotated[list[tuple[str, str | None, str | None]], Field(min_length=1, max_length=2000)]


class Decision(Body):
    yes: bool


class Reason(Body):
    reason: Annotated[str, Field(max_length=500)] = ""


class Expiry(Body):
    days: Annotated[int, Field(ge=1, le=3650)] | None = None


def _set_cookie(request: Request, response: Response, token: str) -> None:
    hosted: bool = request.app.state.web.hosted
    response.set_cookie(
        cookie_name(request),
        token,
        max_age=auth.SESSION_DAYS * 86400,
        path="/",
        httponly=True,
        samesite="strict",
        secure=hosted,
    )


def _check_engine(state: State, name: str) -> None:
    if name == "auto" or name in state.engines:
        return
    if state.hosted:
        raise HTTPException(403, _LOCAL_ONLY_ENGINES)
    raise HTTPException(400, f"There is no engine called {name!r}. See the Engines page.")


def _folder(state: State, owner: str, given: str | None) -> Path:
    if state.hosted:
        if given is not None:
            raise HTTPException(400, "Hosted mode gives each person one folder. Leave it empty.")
        return workspace_for(state.home, owner)
    return machine_routes.a_folder(Path(given) if given else state.default_workspace)


def _ways_out(state: State, owner: str, task: dict[str, Any]) -> None:
    """What the page needs to offer a way out of a wait."""
    task["changed_files"] = []
    task["limit_task"] = None
    task["limits_allowed"] = None
    if task["group"] == "done":
        return
    if task["protected"]:
        with contextlib.suppress(backend.Refused):  # an unreadable folder: the wait says why
            task["changed_files"] = backend.changed_files(state.home, owner, task["id"])
    if start := wording.limit_task(task["waiting_kind"], task["waiting_on"]):
        task["limit_task"] = views.task_starting(state.home, owner, start)
    if state.hosted:
        tokens, unknown = views.task_spend(state.home, task["id"])
        task["limits_allowed"] = {
            "max_attempts": state.limits.max_attempts,
            "max_tokens": tokens + state.limits.daily_tokens,
            "may_remove_tokens": unknown,
        }


def _within_the_operators_limits(
    state: State, task_id: str, changes: Mapping[str, int | None]
) -> None:
    most = state.limits.max_attempts
    if (changes.get("max_attempts") or 0) > most:
        raise HTTPException(403, f"This server allows at most {most} attempts for a task.")
    if "max_tokens" not in changes:
        return
    tokens, unknown = views.task_spend(state.home, task_id)
    ceiling = tokens + state.limits.daily_tokens
    wanted = changes["max_tokens"]
    # With a run of unknown size no number can be kept, so removing the limit is the way out. The
    # daily limit still holds.
    if wanted is None and not unknown:
        raise HTTPException(403, f"A hosted task keeps a token limit. Give at most {ceiling}.")
    if wanted is not None and wanted > ceiling:
        raise HTTPException(403, f"This server allows at most {ceiling} tokens for this task.")


def _new_task(
    state: State,
    owner: str,
    form: TaskForm,
    workspace: Path,
    engine: str,
    model: str | None,
    bot_id: str | None,
) -> str:
    job = bool(form.run)
    if job and state.hosted:
        raise HTTPException(403, "Hosted mode cannot run commands on the server.")
    if not job or form.if_it_fails == "agent":
        _check_engine(state, engine)
    if job and (bot_id or model):
        raise HTTPException(400, "A job uses no engine, so no bot and no model.")
    if job and form.task_class != "general":
        raise HTTPException(400, "Only work for an engine has a kind.")
    rule = schedule_routes.rule_from(form.every, form.rule)
    if (form.watch or form.only_on_change) and not rule:
        raise HTTPException(400, "Only a repeating task can watch something. Choose a repeat.")
    if form.only_on_change and form.watch is None:
        raise HTTPException(400, "Say what has to change.")
    if form.follows and form.watch is None:
        raise HTTPException(400, "Only a repeating task that watches something can go on from one.")
    if form.remember and rule:
        raise HTTPException(400, "A repeating task watches. Only a task that runs once remembers.")
    if form.follows:
        need(state, "tasks", owner, form.follows)
    schedule_routes.check_look(state, form.watch)
    schedule_routes.check_look(state, form.remember)
    access = form.access
    token_limit = form.max_tokens
    if state.hosted:
        if access != "read_only":
            raise HTTPException(403, "Hosted tasks can read files. They cannot change the server.")
        refusal = refused_contract(form.checks, form.protected)
        if refusal:
            raise HTTPException(403, refusal)
        places = 2 if rule else 1  # a repeating task and the run it makes
        if views.open_task_count(state.home, owner) + places > state.limits.max_open_tasks:
            raise HTTPException(
                429,
                f"You have {state.limits.max_open_tasks} open tasks, the most allowed."
                " Cancel or finish one.",
            )
        token_limit = min(token_limit or state.limits.daily_tokens, state.limits.daily_tokens)
        if (form.max_attempts or 0) > state.limits.max_attempts:
            most = state.limits.max_attempts
            raise HTTPException(403, f"This server allows at most {most} attempts for a task.")
    for moment in (form.start_at, form.expires_at):
        if moment is not None and moment.tzinfo is None:
            raise HTTPException(400, "Give times with a time zone.")
    given: dict[str, Any] = {"max_tokens": token_limit, "expires_at": form.expires_at}
    if form.max_attempts is not None:
        given["max_attempts"] = form.max_attempts
    extra = backend.Extra(form.watch, form.only_on_change, form.follows, form.remember, form.key)
    if job:
        return backend.create_job(
            state.home,
            owner,
            form.title or form.goal,
            workspace,
            commands=backend.commands_of(form.run),
            checks=form.checks,
            protected=form.protected,
            env=form.env,
            tell=form.tell,
            on_fail=form.if_it_fails,
            write=access != "read_only" and form.if_it_fails == "agent",
            engine=engine,
            limits=Limits(**given),
            start_at=form.start_at,
            rule=rule or None,
            tz=form.tz,
            extra=extra,
        )
    return backend.create_task(
        state.home,
        owner,
        form.goal,
        workspace,
        title=form.title or None,
        engine=engine,
        model=model,
        task_class=form.task_class,
        access=access,
        contract=backend.make_contract(workspace, form.checks or Contract().checks, form.protected),
        limits=Limits(**given),
        start_at=form.start_at,
        rule=rule or None,
        tz=form.tz,
        bot_id=bot_id,
        extra=extra,
    )


def _made(state: State, owner: str, form: TaskForm, make: Callable[[], str]) -> dict[str, Any]:
    made: dict[str, Any] = {"id": backend.make_once(state.home, owner, form.key, make)}
    if form.follows:
        made["knows_first_list"] = backend.knows_first_list(state.home, owner, made["id"])
    return made


class _Stream(StreamingResponse):
    def __init__(self, content: AsyncIterator[str], release: Callable[[], None]) -> None:
        super().__init__(content, media_type="text/event-stream")
        self.headers["x-accel-buffering"] = "no"
        self.release = release

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.release()


def create_app(
    home: Home,
    engines: Mapping[str, Engine],
    hosted: bool = False,
    *,
    token: str | None = None,
    allowed_hosts: Collection[str] = (),
    default_workspace: Path | None = None,
    hosted_limits: HostedLimits | None = None,
    max_streams: int = 6,
    stream_heartbeat_s: float = 15,
    stream_lifetime_s: float = 300,
    static_dir: Path = STATIC,
    proxies: Collection[str] = (),
    public_url: str | None = None,
) -> FastAPI:
    """The application. In local mode the start token is at `app.state.web.token`.

    `allowed_hosts` adds host names, with or without a port, to the loopback names. A hosted
    server behind a domain must list it. `proxies` adds addresses of reverse proxies, besides
    loopback, whose X-Forwarded-For names the client when failed sign-ins are counted.
    `public_url` is the https address people reach a hosted server at; signing in to a
    connection needs it there.
    """
    state = State(
        home,
        engines,
        hosted=hosted,
        token=token,
        default_workspace=default_workspace,
        limits=hosted_limits or HostedLimits(),
        proxies=proxies,
    )
    backend.configure_sign_in(home, hosted, public_url)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.web = state

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        # The default answer repeats what was sent, which may include a password.
        first = error.errors()[0]
        field = ".".join(str(p) for p in first["loc"] if p != "body") or "request"
        return JSONResponse({"detail": f"{field}: {first['msg']}"}, 422)

    @app.exception_handler(ValidationError)
    async def invalid_value(_: Request, error: ValidationError) -> JSONResponse:
        return JSONResponse({"detail": error.errors()[0]["msg"]}, 422)

    @app.exception_handler(auth.AuthError)
    async def refused_auth(_: Request, error: auth.AuthError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, error.status)

    def refused(_: Request, error: Exception) -> JSONResponse:
        status = 404 if isinstance(error, backend.Missing) else 409
        return JSONResponse({"detail": _why_not(error)}, status)

    for kind in backend.Errors:
        app.add_exception_handler(kind, refused)

    _session_routes(app)
    _chat_routes(app)
    _task_routes(app)
    _event_routes(app, max_streams, stream_heartbeat_s, stream_lifetime_s)
    _manage_routes(app)
    connect_routes.add_routes(app)
    schedule_routes.add_routes(app)
    usage_routes.add_routes(app)
    people_routes.add_routes(app)
    codemode_routes.add_routes(app)
    ask_routes.add_routes(app)
    record_routes.add_routes(app, _folder)
    about.add_routes(app)
    if not hosted:
        machine_routes.add_routes(app)
        ask_routes.add_local_routes(app)
        model_routes.add_routes(app)
        saved_routes.add_routes(app)
        undo_routes.add_routes(app)
        skill_routes.add_routes(app)
    _page_routes(app, static_dir)
    app.add_middleware(Guard, hosts={*LOOPBACK, *allowed_hosts}, hosted=hosted)
    return app


def _address(request: Request, proxies: Collection[str]) -> str | None:
    """Whose failed attempts these are. None when a proxy stands in front and does not say."""
    peer = request.client.host if request.client else "unknown"
    if not _is_proxy(peer, proxies):
        return peer
    # Each proxy appends the address it saw, so entries are believed from the right: past every
    # named proxy, the next one is the client. What stands further left the client wrote itself.
    forwarded = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
    for entry in reversed([e.strip() for e in forwarded]):
        if not _is_proxy(entry, proxies):
            return entry[:64] or None
    return None


def _is_proxy(address: str, proxies: Collection[str]) -> bool:
    if address in proxies:
        return True
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def _session_routes(app: FastAPI) -> None:
    @app.get("/api/me")
    def me(request: Request, state: Ctx) -> dict[str, Any]:
        owner = session_of(request)
        if owner is None:
            return {"signed_in": False, "hosted": state.hosted}
        row = state.home.db.read().execute("SELECT name FROM people WHERE id = ?", (owner,))
        return {
            "signed_in": True,
            "hosted": state.hosted,
            "name": row.fetchone()["name"],
            "server_admin": state.hosted and owner == auth.server_admin(state.home),
            "default_workspace": None if state.hosted else str(state.default_workspace),
        }

    @app.post("/api/login")
    def login(body: Login, request: Request, response: Response, state: Ctx) -> dict[str, bool]:
        if state.hosted:
            name = auth.normal_name(body.name or "").casefold()
            address = _address(request, state.proxies)
            if state.failures_by_name.blocked(name) or (
                address and state.failures_by_address.blocked(address)
            ):
                raise HTTPException(429, "Too many failed sign-ins. Wait 15 minutes, then retry.")
            owner = auth.authenticate(state.home, body.name or "", body.password or "")
            if owner is None:
                state.failures_by_name.hit(name)
                if address:
                    state.failures_by_address.hit(address)
                raise HTTPException(401, "That name and password do not match an account.")
            state.failures_by_name.forget(name)
            auth.close_session(state.home, request.cookies.get(cookie_name(request)))
            _set_cookie(request, response, auth.open_session(state.home, owner))
        else:
            address = request.client.host if request.client else "unknown"
            if state.failures_by_address.blocked(address):
                raise HTTPException(429, "Too many wrong tokens. Restart TheWorker.")
            if not hmac.compare_digest((body.token or "").encode(), (state.token or "").encode()):
                state.failures_by_address.hit(address)
                raise HTTPException(401, "That link is old. Use the one TheWorker just printed.")
            session = secrets.token_urlsafe(32)
            state.local_sessions.add(auth.digest(session))
            _set_cookie(request, response, session)
        return {"ok": True}

    @app.post("/api/signup")
    def signup(body: Signup, request: Request, response: Response, state: Ctx) -> dict[str, bool]:
        if not state.hosted:
            raise missing("page")
        address = _address(request, state.proxies)
        if address and state.failures_by_address.blocked(address):
            raise HTTPException(429, "Too many failed attempts. Wait 15 minutes, then retry.")
        try:
            owner = auth.signup(state.home, body.invite, body.name, body.password)
        except auth.AuthError:
            if address:
                state.failures_by_address.hit(address)
            raise
        backend.join_invited(state.home, body.invite, owner)
        _set_cookie(request, response, auth.open_session(state.home, owner))
        return {"ok": True}

    @app.post("/api/logout")
    def logout(request: Request, response: Response, state: Ctx) -> dict[str, bool]:
        token = request.cookies.get(cookie_name(request))
        if token:
            state.local_sessions.discard(auth.digest(token))
            auth.close_session(state.home, token)
        response.delete_cookie(
            cookie_name(request), path="/", secure=state.hosted, httponly=True, samesite="strict"
        )
        return {"ok": True}


def _chat_routes(app: FastAPI) -> None:
    @app.get("/api/overview")
    def overview(owner: Owner, state: Ctx) -> dict[str, Any]:
        seq = views.latest_seq(state.home, owner)  # before the reads, so nothing falls between
        return {
            "seq": seq,
            "chats": views.chat_rows(state.home, owner),
            "tasks": _task_rows(state, owner),
        }

    @app.get("/api/chats")
    def chats(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        return views.chat_rows(state.home, owner)

    @app.post("/api/chats")
    def new_chat(body: NewChat, owner: Owner, state: Ctx) -> dict[str, str]:
        _check_engine(state, body.engine)
        workspace = _folder(state, owner, body.workspace)
        ident = backend.create_chat(
            state.home,
            owner,
            workspace,
            engine=body.engine,
            model=body.model,
            title=body.title or "New chat",
            bot_id=body.bot,
        )
        return {"id": ident}

    @app.get("/api/chats/{chat_id}")
    def one_chat(chat_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        found = views.chat_detail(state.home, owner, chat_id)
        if found is None:
            raise missing("chat")
        if state.hosted:
            found["workspace"] = None
        found["busy"] = chat_id in state.running
        kept = backend.waiting(state.home, owner, chat_id)
        found["waiting"] = (
            None if kept is None else asdict(kept) | {"text": wording.for_page(kept.text)}
        )
        return _in_words(found, lambda: views.theirs(state.home, chat_id=chat_id))

    @app.post("/api/chats/{chat_id}/messages", status_code=202)
    async def say(chat_id: str, body: NewMessage, owner: Owner, state: Ctx) -> dict[str, bool]:
        found = views.chat_detail(state.home, owner, chat_id)
        if found is None:
            raise missing("chat")
        _check_engine(state, found["engine"])
        if not state.engines:
            raise HTTPException(409, "No engine is available. See the Engines page.")
        if chat_id in state.running:
            raise HTTPException(409, "The last message is still being answered.")
        if state.hosted:
            if sum(o == owner for o, _ in state.running.values()) >= 3:
                raise HTTPException(429, "Three answers are running. Wait for one to finish.")
            if views.tokens_since(state.home, owner, views.day_start()) >= (
                state.limits.daily_tokens
            ):
                raise HTTPException(429, "Today's token limit is used up. It resets at 00:00 UTC.")
        task = asyncio.create_task(_answer(state, owner, chat_id, body.text))
        state.running[chat_id] = (owner, task)
        task.add_done_callback(lambda _: state.running.pop(chat_id, None))
        return {"ok": True}

    @app.post("/api/chats/{chat_id}/stop")
    async def stop(chat_id: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "chats", owner, chat_id)
        running = state.running.get(chat_id)
        if running is not None:
            running[1].cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await running[1]
            with state.home.db.tx() as tx:
                events.emit(tx, owner, "chat_stopped", {}, chat_id=chat_id)
        # An answer to kept messages runs in the background: withdrawing them stops it.
        kept = backend.waiting(state.home, owner, chat_id)
        if kept is not None and kept.answering:
            backend.withdraw(state.home, owner, chat_id)
        return {"ok": True}

    @app.post("/api/chats/{chat_id}/withdraw")
    def withdraw(chat_id: str, body: Withdraw, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "chats", owner, chat_id)
        backend.withdraw(state.home, owner, chat_id, body.message)
        return {"ok": True}

    @app.post("/api/chats/{chat_id}/task")
    def chat_task(chat_id: str, body: TaskForm, owner: Owner, state: Ctx) -> dict[str, Any]:
        found = views.chat_detail(state.home, owner, chat_id)
        if found is None:
            raise missing("chat")
        workspace = (
            workspace_for(state.home, owner) if state.hosted else Path(str(found["workspace"]))
        )
        bot_id = found["bot"]["id"] if found["bot"] else None

        def make() -> str:
            return _new_task(state, owner, body, workspace, found["engine"], found["model"], bot_id)

        return _made(state, owner, body, make)


async def _answer(state: State, owner: str, chat_id: str, text: str) -> None:
    """Run one chat turn. The page follows it through the stored events."""
    try:
        async for _ in backend.send(state.home, state.engines, owner, chat_id, text, "read_only"):
            pass
    except asyncio.CancelledError:
        raise
    except Exception as error:
        _LOG.exception("a chat turn failed")
        shown = (
            _why_not(error) if isinstance(error, backend.Errors) else "The engine could not run."
        )
        with state.home.db.tx() as tx:
            events.emit(tx, owner, "chat_error", {"message": shown}, chat_id=chat_id)


def _why_not(error: Exception) -> str:
    """Only core names commands. What a service or a skill said may be in the other errors."""
    return wording.error(str(error)) if isinstance(error, backend.CoreError) else str(error)


def _in_words(found: dict[str, Any], theirs: wording.Theirs) -> dict[str, Any]:
    """What a chat and a task have in common."""
    return found | {
        "messages": [wording.message(m, theirs) for m in found["messages"]],
        "events": [
            e | {"data": wording.event(e["type"], e["data"], theirs)} for e in found["events"]
        ],
        "waiting_calls": [wording.call(c) for c in found["waiting_calls"]],
    }


def _task_rows(state: State, owner: str) -> list[dict[str, Any]]:
    """A run that a newer one replaced is "not judged", which is not the same as cancelled."""
    replaced = backend.not_judged_ids(state.home, owner)
    stops = backend.stops(state.home, owner)
    rows = [
        r | {"not_judged": r["id"] in replaced, "stop": stops.get(r["id"])}
        for r in views.task_rows(state.home, owner)
    ]
    return [
        wording.task(r, functools.partial(views.theirs, state.home, str(r["id"]))) for r in rows
    ]


def _task_routes(app: FastAPI) -> None:
    @app.get("/api/tasks")
    def all_tasks(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        return _task_rows(state, owner)

    @app.post("/api/tasks")
    def new_task(body: NewTask, owner: Owner, state: Ctx) -> dict[str, Any]:
        def make() -> str:
            workspace = _folder(state, owner, body.workspace)
            return _new_task(state, owner, body, workspace, body.engine, body.model, body.bot)

        return _made(state, owner, body, make)

    @app.get("/api/tasks/{task_id}")
    def one_task(task_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        found = views.task_detail(state.home, owner, task_id)
        if found is None:
            raise missing("task")
        _ways_out(state, owner, found)
        found["not_judged"] = task_id in backend.not_judged_ids(state.home, owner)
        found["stop"] = backend.stops(state.home, owner, task_id).get(task_id)
        for asked in found["approvals"]:
            asked["lines"] = backend.describe_proposal(asked["action"], asked["payload"])
        if state.hosted:
            found["workspace"] = None
        theirs = functools.partial(views.theirs, state.home, task_id=task_id)
        return _in_words(wording.task(found, theirs), theirs)

    @app.post("/api/tasks/{task_id}/limits")
    def limits(task_id: str, body: LimitChange, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        changes = {name: getattr(body, name) for name in body.model_fields_set}
        if not changes:
            raise HTTPException(400, "Give the limit to change.")
        if "max_attempts" in changes and changes["max_attempts"] is None:
            raise HTTPException(400, "A task always has a limit of attempts.")
        if state.hosted:
            _within_the_operators_limits(state, task_id, changes)
        backend.raise_limits(state.home, owner, task_id, changes)
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/accept")
    def accept(task_id: str, body: Seen, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        backend.accept_files(state.home, owner, task_id, body.files)
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/wake")
    def wake(task_id: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        backend.wake_now(state.home, owner, task_id)
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/cancel")
    def cancel(task_id: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        backend.cancel(state.home, owner, task_id)
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/answer")
    def answer(task_id: str, body: Answer, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        backend.answer(state.home, owner, task_id, body.text)
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/confirm")
    def confirm(task_id: str, body: Confirm, owner: Owner, state: Ctx) -> dict[str, str]:
        need(state, "tasks", owner, task_id)
        return {"status": backend.confirm_done(state.home, owner, task_id, body.yes, body.note)}

    @app.post("/api/tasks/{task_id}/schedule")
    def schedule(task_id: str, body: Schedule, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        if body.at.tzinfo is None:
            raise HTTPException(400, "Give the time with a time zone.")
        backend.reschedule(state.home, owner, task_id, body.at)
        return {"ok": True}

    @app.post("/api/approvals/{approval_id}")
    def decide(approval_id: str, body: Decision, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "approvals", owner, approval_id)
        backend.decide(state.home, owner, approval_id, body.yes)
        return {"ok": True}


def _event_routes(app: FastAPI, max_streams: int, heartbeat_s: float, lifetime_s: float) -> None:
    @app.get("/api/events")
    def stream(
        request: Request,
        owner: Owner,
        state: Ctx,
        after: int = 0,
        task: str | None = None,
        chat: str | None = None,
    ) -> StreamingResponse:
        if task is not None:
            need(state, "tasks", owner, task)
        if chat is not None:
            need(state, "chats", owner, chat)
        last = request.headers.get("last-event-id", "")
        start = int(last) if last.isdigit() else after
        if state.streams.get(owner, 0) >= max_streams:
            raise HTTPException(429, "Too many live views are open. Close a tab and retry.")
        state.streams[owner] = state.streams.get(owner, 0) + 1

        def release() -> None:
            state.streams[owner] -= 1

        async def follow() -> AsyncIterator[str]:
            seq = start
            deadline = time.monotonic() + lifetime_s
            beat = time.monotonic()
            yield "retry: 1000\n\n"
            while (
                not state.closing and time.monotonic() < deadline and session_of(request) == owner
            ):
                found = await asyncio.to_thread(
                    events.after, state.home.db, owner, seq, task_id=task, chat_id=chat, limit=200
                )
                conn = state.home.db.read()
                for event in found:
                    seq = event.seq
                    data = wording.event(
                        event.type,
                        views.with_findings(conn, owner, event.type, event.data),
                        functools.partial(views.theirs, state.home, event.task_id, event.chat_id),
                        folders=not state.hosted,
                    )
                    body = json.dumps({**asdict(event), "data": data})
                    yield f"id: {event.seq}\ndata: {body}\n\n"
                if found:
                    beat = time.monotonic()
                    continue
                if time.monotonic() - beat >= heartbeat_s:
                    yield ": still here\n\n"
                    beat = time.monotonic()
                await asyncio.sleep(0.15)

        return _Stream(follow(), release)


def _manage_routes(app: FastAPI) -> None:
    @app.get("/api/engines")
    def engines(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        rows = machine_routes.engine_rows(state, owner)
        return [row | {"detail": ""} for row in rows] if state.hosted else rows

    @app.get("/api/rewards")
    def rewards(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        return views.proof_counts(state.home, owner)

    @app.get("/api/skills")
    def skills(owner: Owner, state: Ctx) -> dict[str, Any]:
        listed = []
        for skill in backend.skill_list(state.home):
            listed.append(
                {
                    "digest": skill.digest,
                    "name": skill.name,
                    # Another person may have written these: what cannot be seen is written out.
                    "version": brief(skill.version, 64),
                    "description": brief(skill.description, 1_000),
                    "status": skill.status,
                    # A reason can name a task or its proof, which is somebody's own work.
                    "status_reason": None
                    if state.hosted or skill.status_reason is None
                    else brief(skill.status_reason, 500),
                    "approved": skill.approved,
                    "active": skill.active,
                    "expires_at": skill.expires_at,
                    # These say something about the machine and about other people's work.
                    "origin": None
                    if state.hosted or skill.origin is None
                    else brief(skill.origin, 500),
                    # A script that a run saved for a job of the person (docs/SAVED-WORK.md).
                    "saved": None if state.hosted else skill.origin == "saved",
                    "passed": None if state.hosted else skill.counts.passed,
                    "failed": None if state.hosted else skill.counts.failed,
                    "findings": [
                        asdict(f) | {"path": brief(f.path, 300)} for f in skill.findings
                    ],
                }
            )
        return {"can_change": not state.hosted, "skills": listed}

    def may_change(state: State) -> None:
        # Skills belong to the whole installation, so one hosted person may not change them.
        if state.hosted:
            raise HTTPException(403, "Only the server's operator can change skills.")

    @app.post("/api/skills/{digest}/approve")
    def approve(digest: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        may_change(state)
        backend.approve_skill(state.home, digest)
        return {"ok": True}

    @app.post("/api/skills/{digest}/suspend")
    def suspend(digest: str, body: Reason, owner: Owner, state: Ctx) -> dict[str, bool]:
        may_change(state)
        backend.suspend_skill(state.home, digest, body.reason or "Suspended from the web page.")
        return {"ok": True}

    @app.post("/api/skills/{digest}/rollback")
    def rollback(digest: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        may_change(state)
        backend.rollback_skill(state.home, digest)
        return {"ok": True}

    @app.post("/api/skills/{digest}/restore")
    def restore(digest: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        may_change(state)
        backend.restore_skill(state.home, digest)
        return {"ok": True}

    @app.post("/api/skills/{digest}/expire")
    def expire(digest: str, body: Expiry, owner: Owner, state: Ctx) -> dict[str, bool]:
        may_change(state)
        backend.expire_skill(state.home, digest, body.days)
        return {"ok": True}

    def feed_path(state: State, owner: str) -> dict[str, str]:
        return {"path": f"/calendar/{ics.secret(state.home, owner)}.ics"}

    @app.get("/api/calendar")
    def calendar(owner: Owner, state: Ctx) -> dict[str, Any]:
        return {
            **feed_path(state, owner),
            "wakes": [
                wording.wake(
                    row,
                    row["waiting_kind"],
                    functools.partial(views.theirs, state.home, task_id=row["task_id"]),
                )
                for row in views.wake_rows(state.home, owner)
            ],
        }

    @app.post("/api/calendar/rotate")
    def rotate(owner: Owner, state: Ctx) -> dict[str, str]:
        ics.rotate(state.home, owner)
        return feed_path(state, owner)


def _page_routes(app: FastAPI, static_dir: Path) -> None:
    @app.get("/calendar/{secret}.ics")
    def feed(secret: str, state: Ctx) -> Response:
        owner = ics.owner_for(state.home, secret)
        if owner is None:
            raise missing("calendar")
        return Response(ics.feed(state.home, owner), media_type="text/calendar; charset=utf-8")

    if (static_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

    # The sign-in pages are the same page. It asks the API, which checks the cookie, so that the
    # code from a service is never acted on by a request that lacks it.
    @app.get("/connect/{card_id}")
    @app.get("/oauth/{issuer}/callback")
    @app.get("/")
    def page() -> Response:
        index = static_dir / "index.html"
        if not index.is_file():
            raise HTTPException(
                404, "The page is not built. In webui run: pnpm install; pnpm build"
            )
        return FileResponse(index, headers={"cache-control": "no-cache"})


def launch_url(app: FastAPI, port: int) -> str:
    """The link to print. The token is in the fragment, which browsers do not send or log."""
    state: State = app.state.web
    base = f"http://127.0.0.1:{port}/"
    return base if state.token is None else f"{base}#token={state.token}"


class Server(uvicorn.Server):
    """Ends live views and running answers before uvicorn waits for open connections."""

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        state: State = self.config.app.state.web  # type: ignore[union-attr]
        state.closing = True
        for _, task in list(state.running.values()):
            task.cancel()
        await super().shutdown(sockets)


def server_config(app: FastAPI, host: str, port: int) -> uvicorn.Config:
    return uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,  # the address of a sign-in callback holds a code
        proxy_headers=False,
        timeout_graceful_shutdown=3,
    )


def serve(
    home: Home,
    engines: Mapping[str, Engine],
    *,
    hosted: bool = False,
    port: int = 8765,
    host: str = "127.0.0.1",
    allowed_hosts: Collection[str] = (),
    proxies: Collection[str] = (),
    public_url: str | None = None,
    default_workspace: Path | None = None,
    ticks: bool = True,
    open_browser: bool = False,
    announce: Callable[[str], None] = print,
    token: str | None = None,
    sockets: list[socket.socket] | None = None,
) -> None:
    """Serve until interrupted. Local mode always binds to 127.0.0.1.

    With `ticks` this process also runs due tasks, with the same engines the page offers.
    A `token` that is given belongs to who gave it: it is not shown in the link.
    `sockets` hold the port already (`place.bind`); without them it is taken here.
    """
    app = create_app(
        home,
        engines,
        hosted,
        token=token,
        allowed_hosts=allowed_hosts,
        proxies=proxies,
        public_url=public_url,
        default_workspace=default_workspace,
    )
    url = launch_url(app, port)
    config = server_config(app, host if hosted else "127.0.0.1", port)

    async def main() -> None:
        stop = asyncio.Event()
        state: State = app.state.web
        server = Server(config)
        beside: list[asyncio.Task[None]] = []

        def end() -> None:
            server.should_exit = True

        def work_ended(job: asyncio.Task[None]) -> None:
            if job.cancelled() or stop.is_set():
                return
            if error := job.exception():
                _LOG.error("due work is not run any more; start it again", exc_info=error)
            elif backend.is_stopped(home):  # by the person, maybe in another process
                end()

        ticker = None
        if ticks:
            state.works = True
            ticker = asyncio.create_task(backend.serve_ticks(home, state.engines, stop))
            ticker.add_done_callback(work_ended)
        if not hosted:
            state.end = end
            if ticks:
                state.keeper = backend.keeper(home)
                beside.append(asyncio.create_task(state.keeper.keep()))
        for one in sockets or []:
            one.listen(config.backlog)  # from here on a program that is early waits for its answer
        announce(f"Open {url.partition('#')[0] if token else url}")
        if open_browser and not hosted:
            webbrowser.open(url)
        try:
            await server.serve(sockets)
        finally:
            stop.set()
            if ticker is not None:
                await ticker
            for job in beside:  # last, so that the computer stays awake until all has ended
                job.cancel()
            await asyncio.gather(*beside, return_exceptions=True)

    with contextlib.ExitStack() as held, contextlib.suppress(KeyboardInterrupt):
        if not hosted and sockets:
            app.state.web.proof = held.enter_context(announced(home.path, port))
        asyncio.run(main())
