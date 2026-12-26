"""Which addresses a connection may have, and which address is our own. Plain rules: see `net` for
the check when a connection is opened."""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import sqlite3
from urllib.parse import urlsplit

from ..home import Home
from .model import Refused

ALLOW_VAR = "WORKER_CONNECT_ALLOW"  # networks the operator allows in hosted mode, with commas
SITE = "connect.site"
PROGRAM = "program:"  # + digest: the address of a program on this computer, see `commands`

Address = ipaddress.IPv4Address | ipaddress.IPv6Address


def is_hosted(home: Home) -> bool:
    """As the page said when it started. A home where people have passwords is always hosted, so
    that forgetting to say so does not open the network."""
    return hosted_in(home.db.read())


def hosted_in(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (SITE,)).fetchone()
    if row and json.loads(row["value"] or "{}").get("hosted"):
        return True
    row = conn.execute("SELECT 1 FROM people WHERE password_hash IS NOT NULL LIMIT 1")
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
    allowed = number is not None and any(number in network for network in allowed_networks())
    loopback = host == "localhost" or (number is not None and number.is_loopback)
    if parts.scheme == "http" and not (loopback and (allowed or not hosted)):
        raise Refused(
            "Use an https:// address. Without it, others on the way can read the sign-in."
        )
    if hosted and not allowed and (host == "localhost" or (number and not is_public(number))):
        raise Refused("This server does not connect to private addresses.")
    return url


def is_program(url: str) -> bool:
    return url.startswith(PROGRAM)


def host_of(url: str) -> str:
    """The host and port, to show."""
    return "The program" if is_program(url) else urlsplit(url).netloc


def _number(host: str) -> Address | None:
    try:
        # `inet_aton` also reads short and hexadecimal forms, as the system's resolver does.
        return ipaddress.ip_address(host if ":" in host else socket.inet_aton(host))
    except (OSError, ValueError):
        return None


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
# The only IPv6 addresses given out for public use. Older and special forms are outside of it, and
# some of those lead to an IPv4 address.
_GLOBAL6 = ipaddress.ip_network("2000::/3")


def is_public(address: Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address):
        inner = address.ipv4_mapped or address.sixtofour
        if address in _NAT64:
            inner = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        if inner is not None:
            return is_public(inner)
        if address.teredo is not None or address not in _GLOBAL6:
            return False
    return address.is_global and not address.is_multicast


def allowed_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    given = os.environ.get(ALLOW_VAR, "")
    return [ipaddress.ip_network(part.strip()) for part in given.split(",") if part.strip()]
