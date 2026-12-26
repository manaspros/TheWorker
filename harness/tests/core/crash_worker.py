"""A real worker process for test_crash.py. It stops at one stage and waits to be killed, or
works normally together with others."""

from __future__ import annotations

import asyncio
import socket
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, NoReturn

from core_support import Fake

from theworker_harness.core import contracts, life, tick
from theworker_harness.home import Home
from theworker_harness.types import EngineEvent, Finished, RunRequest, Started


def stop_here(*_: Any, **__: Any) -> NoReturn:
    print("reached", flush=True)
    while True:  # blocks the whole process, so the lease is not renewed either
        time.sleep(60)


async def stop_in_async(*_: Any, **__: Any) -> NoReturn:
    stop_here()


class Stuck(Fake):
    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        yield Started("s")
        (request.cwd / "half.txt").touch()
        stop_here()


class Careful(Fake):
    """Notices if anyone else works on the same task at the same time."""

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        with (request.cwd / "alone").open("x"):
            await asyncio.sleep(0.02)
        with (request.cwd / "starts").open("a") as file:
            file.write("x")
        (request.cwd / "alone").unlink()
        (request.cwd / "done.txt").touch()
        yield Finished("ok", "")


class Holding(Fake):
    """Holds the port of its task while it works. The port is free again when the process ends."""

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        with (request.cwd / "starts").open("a") as file:
            file.write("x")
        with socket.socket() as held:
            if sys.platform == "win32":
                held.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                held.bind(("127.0.0.1", int((request.cwd / "port").read_text())))
            except OSError:
                (request.cwd / "twice").touch()
            await asyncio.sleep(1)
            (request.cwd / "done.txt").touch()
        yield Finished("ok", "")


def stop_at(stage: str) -> Fake:
    def act(request: RunRequest) -> str:
        (request.cwd / "done.txt").touch()
        return "done"

    finish, close = tick.finish, life.close

    def after_finish(*args: Any, **options: Any) -> None:
        finish(*args, **options)
        stop_here()

    def inside_transaction(*args: Any, **options: Any) -> None:
        close(*args, **options)
        stop_here()

    match stage:
        case "claimed":
            tick._carry = stop_in_async
        case "running":
            return Stuck()
        case "engine ended":
            contracts.prove = stop_in_async
        case "proven":
            tick.finish = stop_here
        case "half stored":
            life.close = inside_transaction
        case "stored":
            tick.finish = after_finish
    return Fake(act)


if __name__ == "__main__":
    folder, stage = Path(sys.argv[1]), sys.argv[2]
    home = Home.open(folder)
    if stage == "together":
        print("ready", flush=True)
        sys.stdin.readline()
        asyncio.run(tick.tick(home, {"fake": Careful()}, max_parallel=4))
    elif stage == "serving":
        asyncio.run(tick.serve(home, {"fake": Holding()}, asyncio.Event()))
    else:
        asyncio.run(tick.tick(home, {"fake": stop_at(stage)}))
