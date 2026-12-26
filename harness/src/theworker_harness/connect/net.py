"""HTTP to servers that others chose. Every connection is checked when it is opened.

The `mcp` package refuses private addresses that are written as numbers in a discovery document. It
does not look up names. So the check is made here, on the addresses a name resolves to, and the
connection goes to exactly the address that was checked. That covers discovery, sign-in, token and
tool requests, and every redirect, because all of them open their connections here.

Hosted, only public addresses are allowed. On your own computer a server you chose may be private,
but a public one cannot send the harness into your network. Proxy settings of the system are not
used: behind a proxy, the proxy looks names up, and nothing here could check them.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import socket
from collections.abc import AsyncIterator, Iterable
from typing import Any
from urllib.parse import urlsplit

import httpcore2
import httpx2

from .site import ALLOW_VAR as ALLOW_VAR
from .site import Address, allowed_networks, is_public
from .site import check_url as check_url
from .site import is_hosted as is_hosted

_MOST_BYTES = 8 * 1024 * 1024  # of one answer
# They write addresses and arguments into the log, and those can have keys and private words.
for _name in ("httpx2", "httpcore2", "mcp.client"):
    logging.getLogger(_name).setLevel(logging.WARNING)
_TIMES = httpx2.Timeout(30.0, read=120.0)


_public = is_public


class PrivateAddress(httpx2.ConnectError):
    pass


class Net:
    """Makes HTTP clients for one connection. Remembers how its tool call fared on the wire."""

    def __init__(self, url: str, *, hosted: bool) -> None:
        self._host = _host(url)
        self._hosted = hosted
        self._home_is_private: bool | None = None
        self.call_left = False  # a tools/call request was handed to an open connection
        self.call_status: int | None = None  # of the last answer to one
        self.call_type = ""  # and its content type

    def client(self, auth: httpx2.Auth | None = None) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=_Transport(self), auth=auth, timeout=_TIMES, trust_env=False
        )

    async def addresses(self, host: str, port: int) -> list[str]:
        """What `host` resolves to, if all of it may be connected to."""
        found = await _resolve(host, port)
        if not found:
            raise httpx2.ConnectError(f"{host} has no address")
        private = [a for a in found if not _public(a)]
        if private and not await self._may_be_private(host, port, private):
            raise PrivateAddress(f"{host} is a private address, so it was not contacted")
        return [str(a) for a in found]

    async def _may_be_private(self, host: str, port: int, private: list[Address]) -> bool:
        if all(any(a in network for network in allowed_networks()) for a in private):
            return True
        if self._hosted:
            return False
        if host == self._host:
            return True
        if self._home_is_private is None:
            own = await _resolve(self._host, port)
            # One private address among public ones does not make it a service at home.
            self._home_is_private = all(not _public(a) for a in own)
        return self._home_is_private


class _Transport(httpx2.AsyncHTTPTransport):
    def __init__(self, net: Net) -> None:
        super().__init__(trust_env=False)
        self._net = net
        self._pool = httpcore2.AsyncConnectionPool(
            ssl_context=httpx2.create_ssl_context(), network_backend=_Backend(net)
        )

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        calls = _is_call(request)
        request.headers["Accept-Encoding"] = "identity"
        try:
            if calls:
                self._net.call_left, self._net.call_status = True, None
                self._net.call_type = ""
            response = await super().handle_async_request(request)
        except (httpx2.ConnectError, httpx2.ConnectTimeout):
            if calls:
                self._net.call_left = False  # no connection, so nothing was said
            raise
        if calls:
            self._net.call_status = response.status_code
            kind = response.headers.get("content-type", "").partition(";")[0]
            self._net.call_type = kind.strip().lower()
        packed = response.headers.get("content-encoding", "").strip().lower()
        if packed not in ("", "identity"):
            # Its size is only known once it is unpacked, which would be after the limit.
            await response.aclose()
            raise httpx2.ReadError("The answer is packed, which was not asked for")
        if isinstance(response.stream, httpx2.AsyncByteStream):
            response.stream = _Bounded(response.stream)
        return response


class _Bounded(httpx2.AsyncByteStream):
    def __init__(self, inner: httpx2.AsyncByteStream) -> None:
        self._inner = inner

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for part in self._inner:
            size += len(part)
            if size > _MOST_BYTES:
                raise httpx2.ReadError("The answer is too large")
            yield part

    async def aclose(self) -> None:
        await self._inner.aclose()


class _Backend(httpcore2.AsyncNetworkBackend):
    def __init__(self, net: Net) -> None:
        self._net = net
        self._real = httpcore2.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        last: Exception | None = None
        for address in await self._net.addresses(host, port):
            try:
                return await self._real.connect_tcp(
                    address, port, timeout, local_address, socket_options
                )
            except (httpcore2.ConnectError, httpcore2.ConnectTimeout) as error:
                last = error
        raise last or httpcore2.ConnectError("no address")

    async def connect_unix_socket(self, *_: Any, **__: Any) -> httpcore2.AsyncNetworkStream:
        raise httpcore2.ConnectError("not a network address")

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


async def _resolve(host: str, port: int) -> list[Address]:
    try:
        rows = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise httpx2.ConnectError(f"{host} was not found") from error
    texts = dict.fromkeys(str(row[4][0]).partition("%")[0] for row in rows)
    return [ipaddress.ip_address(text) for text in texts]


def _is_call(request: httpx2.Request) -> bool:
    if request.method != "POST" or b"tools/call" not in request.content:
        return False
    try:
        message = json.loads(request.content)
    except ValueError:
        return False
    return isinstance(message, dict) and message.get("method") == "tools/call"
