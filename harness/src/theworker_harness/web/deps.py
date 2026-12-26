"""What every route needs to know: the running harness, and who is asking."""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..autostart.awake import Keeper
from ..home import Home
from ..types import Capabilities, Engine
from . import auth, views
from .hosted import HostedLimits, allowed_engines
from .place import Proof


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


Short = Annotated[str, Field(max_length=200)]
Text = Annotated[str, Field(min_length=1, max_length=20_000)]


class State:
    def __init__(
        self,
        home: Home,
        engines: Mapping[str, Engine],
        *,
        hosted: bool,
        token: str | None,
        default_workspace: Path | None,
        limits: HostedLimits,
        proxies: Collection[str],
    ) -> None:
        self.home = home
        self.hosted = hosted
        self.limits = limits
        self.proxies = frozenset(proxies)
        self.engines = allowed_engines(home, engines, limits) if hosted else dict(engines)
        self.token = None if hosted else (token or secrets.token_urlsafe(32))
        self.default_workspace = default_workspace or Path.cwd()
        # Local sessions live in memory, so a restart and its new token end them.
        self.local_sessions: set[str] = set()
        self.running: dict[str, tuple[str, asyncio.Task[None]]] = {}
        self.streams: dict[str, int] = {}
        self.closing = False
        # Set by `serve`; the first and the last only for a local server.
        self.proof: Proof | None = None
        self.end: Callable[[], None] | None = None
        self.works = False  # whether this process also runs due work
        self.keeper: Keeper | None = None
        self.failures_by_name = auth.RateLimit(5, 900)
        self.failures_by_address = auth.RateLimit(20, 900)
        self._capabilities: tuple[float, list[Capabilities]] | None = None

    def capabilities(self) -> list[Capabilities]:
        """Probing can start a program, so the answer is kept for half a minute."""
        if self._capabilities is None or time.monotonic() - self._capabilities[0] > 30:
            self._capabilities = (time.monotonic(), [e.probe() for e in self.engines.values()])
        return self._capabilities[1]

    def forget_capabilities(self) -> None:
        self._capabilities = None


def _state(request: Request) -> State:
    found: State = request.app.state.web
    return found


def cookie_name(request: Request) -> str:
    if _state(request).hosted:
        return "__Host-worker"
    return f"worker_{request.url.port or 80}"


def session_of(request: Request) -> str | None:
    """The owner of the request's cookie, or None."""
    state = _state(request)
    token = request.cookies.get(cookie_name(request))
    if state.hosted:
        return auth.session_owner(state.home, token)
    if token and auth.digest(token) in state.local_sessions:
        return state.home.owner
    return None


def owner_of(request: Request) -> str:
    owner = session_of(request)
    if owner is None:
        raise HTTPException(401, "Sign in first.")
    return owner


Owner = Annotated[str, Depends(owner_of)]
Ctx = Annotated[State, Depends(_state)]


def missing(what: str) -> HTTPException:
    return HTTPException(404, f"There is no such {what}.")


def need(state: State, table: str, owner: str, ident: str) -> None:
    """Unknown and somebody else's look the same (HW02)."""
    if not views.owns(state.home, table, owner, ident):
        raise missing(table.removesuffix("s"))
