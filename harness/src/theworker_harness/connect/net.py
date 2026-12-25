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
import os
import socket
from collections.abc import AsyncIterator, Iterable
from typing import Any
from urllib.parse import urlsplit

import httpcore2
import httpx2

from ..home import Home
from .model import Refused

ALLOW_VAR = "WORKER_CONNECT_ALLOW"  # networks the operator allows in hosted mode, with commas
SITE = "connect.site"
_MOST_BYTES = 8 * 1024 * 1024  # of one answer
_TIMES = httpx2.Timeout(30.0, read=120.0)

Address = ipaddress.IPv4Address | ipaddress.IPv6Address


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
        if all(any(a in network for network in _allowed()) for a in private):
            return True
        if self._hosted:
            return False
        if host == self._host:
            return True
        if self._home_is_private is None:
            own = await _resolve(self._host, port)
            self._home_is_private = any(not _public(a) for a in own)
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
        try:
            if calls:
                self._net.call_left, self._net.call_status = True, None
            response = await super().handle_async_request(request)
        except (httpx2.ConnectError, httpx2.ConnectTimeout):
            if calls:
                self._net.call_left = False  # no connection, so nothing was said
            raise
        if calls:
            self._net.call_status = response.status_code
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


def is_hosted(home: Home) -> bool:
    """As the page said when it started. A home where people have passwords is always hosted, so
    that forgetting to say so does not open the network."""
    site = json.loads(home.setting(SITE) or "{}")
    if site.get("hosted"):
        return True
    row = home.db.read().execute("SELECT 1 FROM people WHERE password_hash IS NOT NULL LIMIT 1")
    return row.fetchone() is not None


def own_address(home: Home, base_url: str) -> str:
    """Where browsers reach this harness: the public address, or this computer's own."""
    site = json.loads(home.setting(SITE) or "{}")
    if public := site.get("public_url"):
        return str(public)
    if is_hosted(home):
        raise Refused("Start the server with --public-url https://... so that people can sign in.")
    parts = urlsplit(base_url)
    number = _number(parts.hostname or "")
    if parts.scheme != "http" or not (number and number.is_loopback):
        raise Refused("Open the page at http://127.0.0.1 to sign in. Other addresses need https.")
    return f"{parts.scheme}://{parts.netloc}"


def check_url(url: str, *, hosted: bool) -> str:
    """The address an admin gave, tidied, or `Refused`."""
    url = url.strip()
    try:
        parts = urlsplit(url)
        host, _port = parts.hostname or "", parts.port
    except ValueError:
        raise Refused(f"{url} is not a web address.") from None
    if parts.scheme not in ("http", "https") or not host:
        raise Refused(f"{url} is not a web address. It starts with https://")
    if "@" in parts.netloc or parts.fragment or any(c.isspace() for c in url) or "\\" in url:
        raise Refused("Give the address without a name, password, space or # part.")
    number = _number(host)
    allowed = number is not None and any(number in network for network in _allowed())
    loopback = host == "localhost" or (number is not None and number.is_loopback)
    if parts.scheme == "http" and not (loopback and (allowed or not hosted)):
        raise Refused(
            "Use an https:// address. Without it, others on the way can read the sign-in."
        )
    if hosted and not allowed and (host == "localhost" or (number and not _public(number))):
        raise Refused("This server does not connect to private addresses.")
    return url


def host_of(url: str) -> str:
    """The host and port, to show."""
    return urlsplit(url).netloc


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


async def _resolve(host: str, port: int) -> list[Address]:
    try:
        rows = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise httpx2.ConnectError(f"{host} was not found") from error
    texts = dict.fromkeys(str(row[4][0]).partition("%")[0] for row in rows)
    return [ipaddress.ip_address(text) for text in texts]


def _number(host: str) -> Address | None:
    try:
        # `inet_aton` also reads short and hexadecimal forms, as the system's resolver does.
        return ipaddress.ip_address(host if ":" in host else socket.inet_aton(host))
    except (OSError, ValueError):
        return None


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _public(address: Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address):
        inner = address.ipv4_mapped or address.sixtofour
        if address in _NAT64:
            inner = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        if inner is not None:
            return _public(inner)
        if address.teredo is not None:
            return False
    return address.is_global and not address.is_multicast


def _allowed() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    given = os.environ.get(ALLOW_VAR, "")
    return [ipaddress.ip_network(part.strip()) for part in given.split(",") if part.strip()]


def _is_call(request: httpx2.Request) -> bool:
    if request.method != "POST" or b"tools/call" not in request.content:
        return False
    try:
        message = json.loads(request.content)
    except ValueError:
        return False
    return isinstance(message, dict) and message.get("method") == "tools/call"
