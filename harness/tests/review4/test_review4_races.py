"""Review 4: two harness processes, stopping, and programs beside each other."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from theworker_harness.codemode import run
from theworker_harness.connect import broker
from theworker_harness.core import links, tick

from ..codemode.support import WRITE_TWICE, go_on, programs, ready, runs, texts, yes
from ..connect.support import Caller, Team

HOLDER = Path(__file__).with_name("holder.py")


async def test_a_process_that_paused_a_program_does_not_end_it_in_the_hands_of_the_next(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Process A pauses the program at its second write and still cleans up. The person says yes,
    process B (such as `worker chat`) makes the call and goes on. Then A gets to its last line."""
    await ready(team)
    engine = Caller(team.home, runs(WRITE_TWICE + "\nnotes__add_note(text='third')"))
    await team.say(engine, "ben", team.chat("ben"))
    yes(team)
    await broker.step(team.home)

    tell, resume = run._tell, run._resume
    claimed, a_is_done = threading.Event(), threading.Event()
    b: list[threading.Thread] = []

    def resume_in_b(*args):  # type: ignore[no-untyped-def]
        if b:
            claimed.set()
            a_is_done.wait(20)
        return resume(*args)

    def tell_in_a(*args):  # type: ignore[no-untyped-def]
        if b:
            return tell(*args)
        yes(team)
        team.allow("add_note")
        asyncio.run(broker.step(team.home))
        b.append(threading.Thread(target=run._continue, args=(team.home, programs(team)[0]["id"])))
        b[0].start()
        assert claimed.wait(20)
        try:
            return tell(*args)
        finally:
            a_is_done.set()

    monkeypatch.setattr(run, "_resume", resume_in_b)
    monkeypatch.setattr(run, "_tell", tell_in_a)
    await links.programs_go_on(team.home)
    assert b, "the program did not pause, or `_tell` was not called after it had"
    await asyncio.to_thread(b[0].join, 30)
    await go_on(team, engine)

    assert texts(team) == ["first of team", "second of team", "third"], engine.requests[-1].prompt


async def test_a_stopped_harness_makes_no_more_calls(team: Team) -> None:
    """`serve` returns when it is told to stop. Its programs must stop with it."""
    await ready(team, "shared", "whoami")
    code = "notes__add_note(text='go')\nfor i in range(8):\n    notes__whoami()"
    engine = Caller(team.home, runs(code))
    await team.say(engine, "ben", team.chat("ben"))
    yes(team)
    await broker.step(team.home)
    team.service.knobs.slow_s = 0.5
    stop = asyncio.Event()
    serving = asyncio.create_task(tick.serve(team.home, {}, stop))
    while len(team.service.calls) < 2:
        await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(serving, 20)
    at_stop = len(team.service.calls)
    await asyncio.sleep(3)
    after = len(team.service.calls)
    while programs(team)[0]["status"] == "going":  # let the thread end before the home is closed
        await asyncio.sleep(0.1)
    assert after <= at_stop + 1, f"{after - at_stop} more calls after the harness had stopped"


async def test_a_slow_program_does_not_hold_up_those_of_others(team: Team) -> None:
    """Ben's program goes on and calls a slow service. Cat's program, which has no call left, gets
    its yes a moment later."""
    await ready(team, "shared", "whoami")
    slow = "notes__add_note(text='slow')\nfor i in range(9):\n    notes__whoami()"
    await team.say(Caller(team.home, runs(slow)), "ben", team.chat("ben"))
    yes(team)
    await broker.step(team.home)
    quick = "notes__add_note(text='cat')\nprint('ok')"
    await team.say(Caller(team.home, runs(quick)), "cat", team.chat("cat"))

    stop = asyncio.Event()
    serving = asyncio.create_task(tick.serve(team.home, {}, stop))
    while programs(team)[0]["status"] != "going":
        await asyncio.sleep(0.05)
    yes(team)
    while len(texts(team)) < 2:
        await asyncio.sleep(0.05)
    team.service.knobs.slow_s = 2
    started = time.monotonic()
    while programs(team)[1]["status"] != "over" and time.monotonic() - started < 30:
        await asyncio.sleep(0.1)
    waited = time.monotonic() - started
    while programs(team)[0]["status"] == "going":
        await asyncio.sleep(0.1)
    stop.set()
    await serving
    assert waited < 6, f"a program with no call left waited {waited:.0f} s for the slow one"


def test_nothing_goes_on_computing_after_the_harness_was_killed() -> None:
    from ..codemode.probe import tree

    child = subprocess.Popen([sys.executable, str(HOLDER)], stdout=subprocess.PIPE, text=True)
    assert child.stdout is not None
    worker = int(child.stdout.readline())
    below = tree(worker)
    assert "monty.exe" in below.values()
    for pid in tree(child.pid):
        if pid not in below:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=False)
    started = time.monotonic()
    while any(pid in tree(pid) for pid in below) and time.monotonic() - started < 45:
        time.sleep(0.25)
    took = time.monotonic() - started
    child.stdout.close()
    assert took < 5, f"the interpreter went on for {took:.0f} s"


def test_a_huge_answer_is_cut_before_it_is_cleaned() -> None:
    """This runs in the event loop, once for each call. CONNECTIONS.md cuts first; for a program the
    whole answer, up to 8 MB, is cleaned and then cut to 500,000 characters."""
    timed = []
    for size in (broker.PROGRAM_CHARS, 8_000_000):
        text = ("sk-" * (size // 3 + 1))[:size]
        started = time.perf_counter()
        broker._clean(text, {"a-token-of-the-test"})
        timed.append(time.perf_counter() - started)
    assert timed[1] < 5 * timed[0], f"{timed[1]:.1f} s for what is mostly thrown away"
