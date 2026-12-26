"""A bot with code mode on, the stand-in service, and an engine that runs one program."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from theworker_harness.codemode import switch
from theworker_harness.core import links
from theworker_harness.types import RunRequest

from ..connect.support import Call, Caller, Team

WRITE_TWICE = (
    "me = notes__whoami()\n"
    "print('I am', me)\n"
    "notes__add_note(text='first of ' + me)\n"
    "print('between')\n"
    "notes__add_note(text='second of ' + me)\n"
    "print('end')"
)


async def ready(team: Team, mode: str = "shared", *allow: str) -> None:
    """Connected, signed in, code mode on. `allow` names the tools that run without a yes."""
    await team.connect(mode)  # type: ignore[arg-type]
    if mode == "shared":
        await team.sign_in("ann", "team")
    else:
        await team.sign_in("ben", "bea")
    for tool in allow:
        team.allow(tool)
    switch.set_enabled(team.home, "ann", team.bot, True)


def runs(*programs: str) -> Callable[[Call, RunRequest], None]:
    """An engine whose first runs each give `run_code` one of these, and later ones nothing."""
    left = list(programs)

    def act(call: Call, request: RunRequest) -> None:
        if left:
            call("run_code", {"code": left.pop(0)})

    return act


async def program(team: Team, code: str, person: str = "ben") -> str:
    """One program in a new chat. Returns what the engine was told."""
    engine = Caller(team.home, runs(code))
    await team.say(engine, person, team.chat(person))
    return engine.said[-1]


def yes(team: Team, person: str = "ann") -> str:
    """The person says yes to the one card that waits for them."""
    from theworker_harness.connect import broker

    (card,) = team.cards(person)
    broker.decide(team.home, person, card.id, True, card.sign_in_id)
    return card.id


async def go_on(team: Team, engine: Caller | None = None) -> None:
    """What the harness does next: make cleared calls, continue programs, tell chats."""
    await team.step(engine)
    await links.programs_go_on(team.home)
    await team.step(engine)


def programs(team: Team) -> list[dict[str, Any]]:
    found = team.home.db.read().execute("SELECT * FROM programs ORDER BY rowid")
    return [dict(r) for r in found]


def log(team: Team) -> list[tuple[str, str]]:
    return [(e["tool"], e["result"]) for e in json.loads(programs(team)[-1]["log"])]


def saved(team: Team) -> list[str]:
    found = team.home.db.read().execute("SELECT id FROM secrets WHERE id LIKE 'program/%'")
    return [r["id"] for r in found]


def texts(team: Team) -> list[str]:
    return [note["text"] for note in team.service.notes]
