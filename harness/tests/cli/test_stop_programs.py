"""`worker stop` and the programs of code mode, which `tick` and `chat` also continue. The process
that runs them is a real one, and the stop comes from another."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from tests.codemode.conftest import service  # noqa: F401 - a fixture
from tests.codemode.support import programs, ready, runs
from tests.connect.conftest import no_real_settings, team  # noqa: F401 - fixtures
from tests.connect.support import Caller, Team
from theworker_harness.connect import broker
from theworker_harness.core import links, work

EIGHT = "notes__add_note(text='go')\nfor i in range(8):\n    notes__whoami()"
# `worker chat` right after the person said yes to a card of its chat.
CHAT = """
import sys
from pathlib import Path
from theworker_harness.cli import chat, signin
from theworker_harness.home import Home
home = Home.open(Path(sys.argv[1]))
cards = [["one"], []]
chat._cards = lambda _: cards.pop(0) if cards else []
signin.handle = lambda *_: True
session = chat.Session(home, {}, Path.cwd(), "auto", None, "read_only")
session.chat_id = "chat"
chat._serve_bot(session)
"""


async def _due(team: Team, code: str) -> None:  # noqa: F811
    """A program whose first write was approved and made, so that it may go on."""
    (team.home.path / "config.toml").write_text(
        "".join(f"[engines.{name}]\nenabled = false\n" for name in ("claude", "codex")), "utf-8"
    )
    await team.say(Caller(team.home, runs(code)), "ben", team.chat("ben"))
    for card in team.cards("ann"):
        broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    await broker.step(team.home)


def start(team: Team, way: str) -> subprocess.Popen[str]:  # noqa: F811
    home = str(team.home.path)
    args = ["-c", CHAT, home]
    if way == "tick":
        args = ["-m", "theworker_harness.cli", "--home", home, "tick"]
    return subprocess.Popen(
        [sys.executable, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )  # fmt: skip


@pytest.mark.parametrize("way", ["tick", "chat"])
async def test_a_stop_ends_the_programs_of_another_process(team: Team, way: str) -> None:  # noqa: F811
    await ready(team, "shared", "whoami")
    await _due(team, EIGHT)
    team.service.knobs.slow_s = 1
    process = start(team, way)
    try:
        deadline = time.monotonic() + 40
        while len(team.service.calls) < 3:  # the note, and two of the eight
            assert process.poll() is None, process.communicate()[0]
            assert time.monotonic() < deadline
            time.sleep(0.05)
        work.stop(team.home, team.home.owner)
        at_stop = len(team.service.calls)
        said, _ = process.communicate(timeout=20)
    finally:
        process.kill()
        process.wait()
    assert len(team.service.calls) <= at_stop + 2
    assert "All work is stopped" in said
    assert programs(team)[0]["ended_at"] is not None


@pytest.mark.parametrize("way", ["tick", "chat"])
async def test_no_program_starts_while_work_is_held(team: Team, way: str) -> None:  # noqa: F811
    await ready(team, "shared", "whoami")
    await _due(team, EIGHT)
    before = len(team.service.calls)
    for hold in (work.stop, work.pause):
        hold(team.home, team.home.owner)
        said, _ = start(team, way).communicate(timeout=60)
        assert "All work is " in said
        await links.programs_go_on(team.home)
        assert len(team.service.calls) == before
        assert programs(team)[0]["status"] == "waiting"
    work.go_on(team.home, team.home.owner)
    said, _ = start(team, way).communicate(timeout=60)
    assert programs(team)[0]["status"] == "over", said
    assert len(team.service.calls) == before + 8
