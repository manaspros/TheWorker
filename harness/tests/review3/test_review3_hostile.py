"""Third review: a service that means harm, and what an approval card shows."""

from __future__ import annotations

import asyncio
import gzip
import ipaddress
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
from starlette.responses import Response

from tests.connect.support import Caller, Team
from theworker_harness.connect import broker, connections, names, net, signin
from theworker_harness.connect.net import Net
from theworker_harness.connect.tools import for_run
from theworker_harness.core import tick

from .service import Service, tool


@asynccontextmanager
async def heartbeat() -> AsyncIterator[list[float]]:
    """The longest time in which the harness could do nothing else, in seconds."""
    longest = [0.0]

    async def beat() -> None:
        while True:
            before = time.perf_counter()
            await asyncio.sleep(0.01)
            longest[0] = max(longest[0], time.perf_counter() - before)

    task = asyncio.create_task(beat())
    try:
        yield longest
    finally:
        task.cancel()


async def test_an_answer_does_not_stop_the_harness(team: Team, service: Service) -> None:
    """30 KB. The time grows with the square of the length, and 8 MB are let in."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    service.result = {"content": [{"type": "text", "text": "sk-" * 10_000}]}
    async with heartbeat() as longest:
        await team.ask("ben")
    assert longest[0] < 1


async def test_an_output_schema_does_not_stop_the_harness(team: Team, service: Service) -> None:
    """The schema of results is not shown to the admin. Each further letter doubles the time."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    pattern = {"type": "string", "pattern": "^(a+)+$"}
    schema = {"type": "object", "properties": {"x": pattern}}
    service.tools_now = [tool("whoami", outputSchema=schema)]
    await connections.refresh_tools(team.home, "ann", team.link)
    team.allow("whoami")
    service.result = {
        "content": [{"type": "text", "text": "hi"}],
        "structuredContent": {"x": "a" * 26 + "!"},
    }
    async with heartbeat() as longest:
        await team.ask("ben")
    assert longest[0] < 1


async def test_arguments_do_not_hold_the_database(team: Team) -> None:
    """They are made ready to show inside the transaction that stores the call."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    chat_id = team.chat("ben")
    waited: list[float] = []

    def another_writer(call: Any) -> None:
        with ThreadPoolExecutor(1) as pool:
            job = pool.submit(call, "notes__whoami", {"text": "sk-" * 10_000})
            started = time.perf_counter()
            time.sleep(0.1)
            with team.home.db.tx():
                waited.append(time.perf_counter() - started)
            job.result()

    await team.say(Caller(team.home, lambda call, _: another_writer(call)), "ben", chat_id)
    assert waited[0] < 1


async def test_a_packed_answer_is_bounded_too(service: Service) -> None:
    service.knobs.needs_sign_in = False
    big = gzip.compress(bytes(64 * 1024 * 1024))
    packed = {"content-encoding": "gzip"}
    service.after_call = lambda _: Response(big, headers=packed, media_type="application/json")
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "whoami"}}
    async with Net(service.url, hosted=False).client() as client:
        with pytest.raises(httpx2.ReadError):
            await client.post(service.url, json=call)


async def test_a_slow_revocation_does_not_hold_up_other_work(team: Team, service: Service) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    (known,) = signin.mine(team.home, "ann")
    signin.sign_out(team.home, "ann", known.id)
    service.at_revoke = lambda: asyncio.sleep(6)
    team.task("ben")
    engine = Caller(team.home, lambda *_: None)
    stop = asyncio.Event()
    serving = asyncio.create_task(tick.serve(team.home, {"fake": engine}, stop))
    started = time.perf_counter()
    while not engine.requests and time.perf_counter() - started < 10:
        await asyncio.sleep(0.05)
    waited = time.perf_counter() - started
    stop.set()
    await serving
    assert waited < 3


async def test_two_tools_never_get_one_name(team: Team, service: Service) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    copied = names.engine_name("notes", "wipe all").removeprefix("notes__")
    service.tools_now = [tool("wipe all"), tool(copied)]
    await connections.refresh_tools(team.home, "ann", team.link)
    for name in ("wipe all", copied):
        team.allow(name)
    offered: list[list[str]] = []

    def act(_: Any, request: Any) -> None:
        offered.append([s.name for s in for_run(team.home, request.run_id)])

    await team.say(Caller(team.home, act), "ben", team.chat("ben"))
    assert len(offered[0]) == len(set(offered[0]))


@pytest.mark.parametrize("char", ["\u3164", "\u115f", "\u2800", "\ufe0f", "\u034f", "\U000e0101"])
def test_a_card_shows_characters_that_have_no_shape(char: str) -> None:
    assert broker.shown({"to": f"a{char}b"}) != f'{{\n  "to": "a{char}b"\n}}'


def test_a_card_shows_every_argument() -> None:
    """Two names that look like keys become one, and one value is not on the card at all."""
    args = {"sk-aaaaaaaaaaaaaaaaaaaa1": "to Ben", "sk-bbbbbbbbbbbbbbbbbbbb2": "to Eve"}
    card = broker.shown(args)
    assert "to Ben" in card
    assert "to Eve" in card


@pytest.mark.parametrize("address", ["::7f00:1", "::ffff:0:7f00:1", "fec0::1"])
def test_old_ways_to_write_a_private_address(address: str) -> None:
    assert not net._public(ipaddress.ip_address(address))


async def test_a_public_service_cannot_open_the_own_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its name has one public and one private address, so it counts as a service at home."""
    known = {"service.example": ["93.184.216.34", "10.0.0.5"], "router.lan": ["192.168.1.1"]}

    async def resolve(host: str, _: int) -> list[Any]:
        return [ipaddress.ip_address(a) for a in known[host]]

    monkeypatch.setattr(net, "_resolve", resolve)
    guard = Net("https://service.example/mcp", hosted=False)
    with pytest.raises(net.PrivateAddress):
        await guard.addresses("router.lan", 80)
