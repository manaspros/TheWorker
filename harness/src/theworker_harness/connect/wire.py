"""One conversation with a connection's server: signed as the setting says, through the guard."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

import httpx2
import mcp_types as types
from mcp.client.client import Client
from mcp.client.oauth import (
    AuthorizationRequiredError,
    BearerAuth,
    OAuthApp,
    OAuthError,
    OAuthSteps,
    RegisteredClient,
    ServerSettings,
    StepContext,
    StoredTokens,
    Tokens,
)
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ..home import Home
from . import child, commands, net, rows, site, vault
from .model import ConnectError, Stopped
from .net import Net
from .rows import Link
from .vault import OAuthRecords, Vault

CLIENT_NAME = "TheWorker"
CALLBACK = "/oauth/{issuer_hash}/callback"
OPEN_S = 60.0  # to connect, sign and read the tool list
_PAGES = 20
_MOST_TOOLS = 500
_MOST_CHARS = 30_000  # of one tool's description and schema
_MOST_IN_ALL = 4_000_000  # of all of them
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Offer:
    """A tool as the server describes it now."""

    name: str
    description: str
    schema: dict[str, Any]
    read_only: bool

    @property
    def pin(self) -> str:
        whole = json.dumps(
            [self.name, self.description, self.schema, self.read_only], sort_keys=True
        )
        return hashlib.sha256(whole.encode()).hexdigest()


class OnlySigned(httpx2.Auth):
    """Never lets a request go out without a token. The SDK would send it without one when none is
    stored, and a server that answers anybody would then act for nobody we can name."""

    def __init__(self, inner: httpx2.Auth) -> None:
        self._inner = inner

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        flow = self._inner.async_auth_flow(request)
        try:
            ready = await anext(flow)
            while True:
                if "Authorization" not in ready.headers:
                    raise AuthorizationRequiredError(reason="no_tokens")
                response = yield ready
                try:
                    ready = await flow.asend(response)
                except StopAsyncIteration:
                    return
        finally:
            await flow.aclose()


class Nobody(httpx2.Auth):
    """Asks without a sign-in, and says so when that is what the server minds. The SDK reports only
    that there was some error."""

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        response = yield request
        if response.status_code in (401, 403):
            raise AuthorizationRequiredError(reason="no_tokens")


class _Header(httpx2.Auth):
    """For a service that wants its key in a header of its own."""

    def __init__(self, name: str, key: str) -> None:
        self._name, self._key = name, key

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        request.headers[self._name] = self._key
        response = yield request
        if response.status_code == 401:
            raise AuthorizationRequiredError(reason="no_tokens")


class _InAddress(httpx2.Auth):
    """For a service that wants its key in the address. It is put in here, at the last moment, so
    that the SDK, which logs addresses, never has it."""

    def __init__(self, url: str, key: str) -> None:
        self._shown = httpx2.URL(url)
        self._real = httpx2.URL(url.replace("{key}", quote(key, safe="")))

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        if request.url == self._shown:
            request.url = self._real
        response = yield request
        if response.status_code in (401, 403):
            raise AuthorizationRequiredError(reason="no_tokens")


class _Steps(OAuthSteps):
    """Notes what a refresh gave before the SDK stores it. The SDK forgets it if the person signs
    out in between, and then nobody could revoke it."""

    def __init__(self, home: Home, held: Link) -> None:
        self._home, self._held = home, held

    async def refresh(self, ctx: StepContext, tokens: Tokens, /, **params: str | None) -> Tokens:
        renewed = await super().refresh(ctx, tokens, **params)

        def note() -> None:
            with self._home.db.tx() as tx:
                rows.keep_renewed(tx, Vault(self._home), ctx, tokens, renewed, self._held.id)

        try:
            await asyncio.to_thread(note)
        except Exception as error:  # the old tokens are used up, so the SDK must get the new ones
            _log.warning("a renewed sign-in could not be noted: %s", type(error).__name__)
        return renewed


def app(home: Home, held: Link, base_url: str | None = None) -> OAuthApp:
    """The SDK's client for this one connection."""
    conn = home.db.read()
    issuer: str | None = rows.setting(conn, rows.ISSUER + held.id)
    secret = Vault(home).get(conn, f"client/{held.id}")
    client = None
    if held.client_id is not None:
        client = RegisteredClient(
            issuer=issuer or "", client_id=held.client_id, client_secret=secret or None
        )
    # Google gives no refresh token unless it is asked in its own way.
    google = urlsplit(issuer or "").hostname == "accounts.google.com"
    settings = ServerSettings(
        client=client,
        issuer=None if client else issuer,
        scopes=held.scopes or None,
        authorization_params={"access_type": "offline", "prompt": "consent"} if google else {},
    )
    hosted = net.is_hosted(home)
    return OAuthApp(
        CLIENT_NAME,
        store=OAuthRecords(home),
        redirect_uri=None if base_url is None else base_url + CALLBACK,
        server_settings={held.url: settings},
        http_client_factory=lambda: Net(held.url, hosted=hosted).client(),
        steps=_Steps(home, held),
    )


@asynccontextmanager
async def session(
    home: Home,
    held: Link,
    principal: str | None,
    sign_in_id: str | None,
    run_id: str | None = None,
) -> AsyncIterator[tuple[ClientSession, Net]]:
    """`principal` None asks without a sign-in, which only the tool list may do. A program stays
    open for the run `run_id`, if there is one."""
    if site.is_program(held.url):
        async with child.session(home, held, run_id) as of:
            yield of, _said_so(held.url)
        return
    wire = Net(held.url, hosted=net.is_hosted(home))
    auth: httpx2.Auth = Nobody()
    if principal is not None and held.auth == "key":
        key = Vault(home).get(home.db.read(), f"key/{sign_in_id}")
        if key is None:
            raise AuthorizationRequiredError(reason="no_tokens")
        if held.key_in == "address":
            auth = _InAddress(held.url, key)
        elif held.key_in.startswith("header:"):
            auth = _Header(held.key_in.removeprefix("header:"), key)
        else:
            auth = BearerAuth(key)
    elif principal is not None and held.auth == "oauth":
        auth = OnlySigned(app(home, held).auth(held.url, user_id=principal, account=held.client_id))
    async with wire.client(auth) as http:
        transport = streamable_http_client(
            held.url, http_client=http, keep_open_on_network_error=True
        )
        # A check of results would run patterns that the server chose, which can take for ever.
        async with Client(transport, cache=None, validate_tool_results=False) as client:
            yield client.session, wire


def _said_so(url: str) -> Net:
    """How a call to a program fared. Whether it was read is not known, so it counts as sent, and
    an answer from a program is always one of the protocol."""
    wire = Net(url, hosted=False)
    wire.call_left, wire.call_status, wire.call_type = True, 200, "application/json"
    return wire


async def offers(of: ClientSession) -> dict[str, Offer]:
    """The server's tools by name. One that is too large to show to an admin is left out."""
    found: dict[str, Offer] = {}
    room = _MOST_IN_ALL
    cursor: str | None = None
    for _ in range(_PAGES):
        params = types.PaginatedRequestParams(cursor=cursor) if cursor else None
        page = await of.list_tools(params=params)
        for tool in page.tools:
            hints = tool.annotations
            offer = Offer(
                tool.name,
                tool.description or "",
                dict(tool.input_schema),
                bool(hints and hints.read_only_hint),
            )
            size = len(offer.description) + len(json.dumps(offer.schema))
            if size <= min(_MOST_CHARS, room) and len(offer.name) <= 128:
                found[offer.name] = offer
                room -= size
            if len(found) == _MOST_TOOLS:
                return found
        cursor = page.next_cursor
        if not cursor:
            break
    return found


def in_use(home: Home, held: Link, principal: str | None, sign_in_id: str | None) -> set[str]:
    """Every secret that a request of this connection carries, to look for in what comes back."""
    conn, store = home.db.read(), Vault(home)
    found = {store.get(conn, f"client/{held.id}"), store.get(conn, f"key/{sign_in_id}")}
    if site.is_program(held.url):
        found |= commands.secrets_of(home, conn, held.id)
    record = principal and store.get(
        conn, vault.tokens_id(principal, held.url, held.client_id or "")
    )
    if record and (tokens := StoredTokens.model_validate_json(record).tokens):
        found |= {tokens.access_token, tokens.refresh_token}
        found.add(tokens.client.client_secret if tokens.client else None)
    return {text for text in found if text}


def plainly(error: BaseException) -> str:
    """Why it did not work, in one line, without what a server wrote."""
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    if isinstance(error, net.PrivateAddress):
        return str(error)
    if isinstance(error, ConnectError):
        return str(error).rstrip(".")
    if isinstance(error.__cause__, net.PrivateAddress):
        return str(error.__cause__)
    if isinstance(error, TimeoutError):
        return "it did not answer in time"
    if isinstance(error, OAuthError):
        return " ".join(str(error).split())[:300]
    return "it could not be reached, or did not answer as an MCP server does"


def stopped(error: BaseException) -> Stopped | None:
    return next((one for one in _chain(error) if isinstance(one, Stopped)), None)


def _chain(error: BaseException) -> list[BaseException]:
    """It, and everything that led to it."""
    chain: list[BaseException] = []
    todo: list[BaseException | None] = [error]
    while todo:
        one = todo.pop()
        if one is None or one in chain:
            continue
        chain.append(one)
        todo += [one.__cause__, one.__context__]
        todo += one.exceptions if isinstance(one, BaseExceptionGroup) else []
    return chain


def reason(error: BaseException) -> str:
    """One word for why a service could not be used, see `trying`."""
    if needs_sign_in(error):
        return "sign_in"
    chain = _chain(error)
    for one in chain:
        if isinstance(one, Stopped):
            return one.reason
        if isinstance(one, net.PrivateAddress):
            return "private"
    if any(isinstance(one, TimeoutError | httpx2.TimeoutException) for one in chain):
        return "no_answer"
    if any(isinstance(one, httpx2.TransportError) for one in chain):
        return "unreachable"
    return "no_service"


def needs_sign_in(error: BaseException) -> AuthorizationRequiredError | None:
    if isinstance(error, AuthorizationRequiredError):
        return error
    if isinstance(error, BaseExceptionGroup):
        for inner in error.exceptions:
            if found := needs_sign_in(inner):
                return found
    return None
