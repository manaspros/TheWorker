"""The port of a server, and the proof for a program of this person that the server on it is ours.

Anybody on this computer can listen on a port, so an answer from it says nothing. While a local
server runs, its data folder holds `serving/<port>.json`, which only this user can read. It has a
random key. Who can read it asks `POST /api/proof` a random question and compares the answer with

    HMAC-SHA256(key, "worker-proof 2\\n<address>\\n<question>"), in hex.

`<address>` is what the asking program connected to, such as `127.0.0.1:8765` or `[::1]:8765`. It
must be a number, never `localhost`, which is `::1` first on many computers.

- A program of another user does not know the key. It can listen on another port, or on our port of
  another address, and pass the question on to the real server. But the server signs the address at
  which the question reached it, so the answer is wrong for the address that was asked.
- A file that a crash left behind has a key that no running program knows, so nobody can answer.
- The key opens nothing. An engine runs as the same user and could read the file, so it must not
  hold anything that signs in: with that, an engine could say yes to its own requests.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import secrets
import socket
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..store.db import now

FOLDER = "serving"


class PortTaken(Exception):
    pass


def bind(host: str, port: int) -> list[socket.socket]:
    """Take the port, for `Server.serve(sockets=...)`. From here on no other program can."""
    if sys.platform == "win32":
        # A program on all addresses does not stop us from binding one of them, so it is looked
        # for first. A connection would tell as well, but Windows takes 2 s to say no to one.
        _bind(socket.AF_INET, ("0.0.0.0", port)).close()  # noqa: S104
    else:
        with socket.socket() as probe:  # macOS lets two programs share a port in that case
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise PortTaken
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)
    held: list[socket.socket] = []
    try:
        for family, address in dict.fromkeys((f, a) for f, _, _, _, a in found):
            held.append(_bind(family, address))
    except BaseException:
        for one in held:
            one.close()
        raise
    return held


def _bind(family: int, address: tuple[object, ...]) -> socket.socket:
    made = socket.socket(family, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            made.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:  # only lets a restart use a port whose old connections are still closing
            made.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            made.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        made.bind(address)
    except OSError as error:
        made.close()
        raise PortTaken from error
    return made


class Proof:
    def __init__(self, port: int) -> None:
        self.port = port
        self.key = secrets.token_hex(32)

    def answer(self, reached: tuple[str, int], question: str) -> str:
        """`reached`: our end of the connection, never what the request says about itself."""
        return answer(self.key, address(*reached), question)


def address(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def answer(key: str, address: str, question: str) -> str:
    text = f"worker-proof 2\n{address}\n{question}"
    return hmac.new(key.encode(), text.encode(), hashlib.sha256).hexdigest()


@contextmanager
def announced(home: Path, port: int) -> Iterator[Proof]:
    """The file is there while this runs. The port must be ours already."""
    proof = Proof(port)
    folder = home / FOLDER
    if sys.platform == "win32" and sys.version_info < (3, 12, 4):
        yield proof  # this Python cannot make a private folder, so nothing is written
        return
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)  # on Windows its files are private too
    for left in folder.glob("*.json"):  # by a crash
        if not _in_use(left):
            left.unlink(missing_ok=True)
    file = folder / f"{port}.json"
    data = {"pid": os.getpid(), "port": port, "key": proof.key, "started_at": now()}
    part = folder / f"{port}.{secrets.token_hex(4)}.part"
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
        json.dump(data, out)
    os.replace(part, file)
    try:
        yield proof
    finally:
        with contextlib.suppress(OSError, ValueError):
            if json.loads(file.read_text("utf-8"))["key"] == proof.key:
                file.unlink()


def _in_use(file: Path) -> bool:
    """Whether something still holds the port that this file names."""
    try:
        port = int(file.stem)
        _bind(socket.AF_INET, ("127.0.0.1", port)).close()
    except PortTaken:
        return True
    except (ValueError, OverflowError):
        return False
    return False
