"""A bot as a file, without its secrets, and a bot from such a file (docs/BOT-SETUP.md, 6).

The file says what a bot is, and nothing about who uses it. Whatever could be a key stays out, and
what is left out is named. Opening one starts and fetches nothing and contacts nobody: the bot is
off, and every service, program, tool and skill in it has to be approved here.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..codemode import switch
from ..engines.redact import Redactor
from ..home import Home
from ..skills import for_bots
from . import bots, commands, connections, paste, rows, site
from .model import AuthKind, ConnectError, Mode, Policy, Refused

FORMAT = 1  # also in `File`
LONGEST = 1_000_000
_Name = Annotated[str, Field(max_length=100)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Service(_Strict):
    name: _Name
    tools: dict[Annotated[str, Field(max_length=128)], Policy] = Field(
        default_factory=dict, max_length=500
    )


class Remote(_Service):
    kind: Literal["remote"]
    url: str = Field(max_length=2000)
    auth: AuthKind
    mode: Mode
    scopes: list[_Name] = Field(default_factory=list, max_length=100)
    key_in: str = Field(default="bearer", max_length=100)


class Program(_Service):
    kind: Literal["program"]
    command: list[str] = Field(min_length=1, max_length=200)
    variables: list[_Name] = Field(default_factory=list, max_length=100)
    package: str | None = Field(default=None, max_length=200)


class Skill(_Strict):
    name: str = Field(max_length=64)
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    version: str = Field(default="", max_length=64)
    source: str = Field(default="", max_length=500)


class File(_Strict):
    theworker_bot: Literal[1]
    name: _Name
    instructions: str = Field(default="", max_length=20_000)
    engine: _Name = "auto"
    model: _Name | None = None
    code_mode: bool = False
    services: list[Annotated[Remote | Program, Field(discriminator="kind")]] = Field(
        default_factory=list, max_length=100
    )
    skills: list[Skill] = Field(default_factory=list, max_length=200)


@dataclass(frozen=True)
class Saved:
    name: str  # for the file
    text: str
    left_out: tuple[str, ...]  # sentences


@dataclass(frozen=True)
class Opened:
    bot_id: str
    name: str
    left_out: tuple[str, ...]
    next: tuple[str, ...]  # what has to be done before the bot can work


def save(home: Home, by: str, bot_id: str) -> Saved:
    conn = home.db.read()
    rows.need_admin(conn, bot_id, by)
    bot = bots.get(home, by, bot_id)
    left: list[str] = []
    instructions = Redactor().text(bot.instructions)
    if instructions != bot.instructions:
        left.append("Something in the instructions looks like a key. It is left out.")
    services: list[Remote | Program] = []
    for held in connections.list_(home, by, bot_id):
        tools = {t.tool: t.policy for t in connections.tools(home, by, held.id)}
        try:
            if held.kind == "program":
                services.append(_program(home, by, held.id, held.name, tools))
                continue
            url, has_key = paste.without_key(held.url)
            key_in, auth = ("address", "key") if has_key else (held.key_in, held.auth)
            services.append(
                Remote(
                    kind="remote",
                    name=held.name,
                    url=url,
                    auth=auth,  # type: ignore[arg-type]
                    mode=held.mode,
                    scopes=list(held.scopes),
                    key_in=key_in,
                    tools=tools,
                )
            )
            if held.client_id:
                left.append(f"{held.name}: the app that you registered there is left out.")
        except Refused as error:
            left.append(f"{held.name} is left out. {error}")
    skills = [
        Skill(name=s.name, digest=s.digest, version=s.version or "", source=_source(s.origin))
        for s in for_bots.list_(home, by, bot_id)
        if s.state == "on"
    ]
    left += [
        f"The skill {s.name} came from this computer. Give its files along, or the other side"
        " cannot have it."
        for s in skills
        if not s.source
    ]
    made = File(
        theworker_bot=1,
        name=bot.name,
        instructions=instructions,
        engine=bot.engine,
        model=bot.model,
        code_mode=switch.enabled(home, by, bot_id),
        services=services,
        skills=skills,
    )
    text = json.dumps(made.model_dump(), ensure_ascii=False, indent=2) + "\n"
    return Saved(f"{paste.slug(bot.name)}.bot.json", text, tuple(left))


def _program(
    home: Home, by: str, connection_id: str, name: str, tools: dict[str, Policy]
) -> Program:
    asked, variables, package = commands.as_asked(home, by, connection_id)
    if any(paste.hide(asked, variables)[1].values()) or paste.key_in_the_open(asked):
        raise Refused("Something in its command looks like a key.")
    return Program(
        kind="program",
        name=name,
        command=list(asked),
        variables=list(variables),
        package=package,
        tools=tools,
    )


def _source(origin: str) -> str:
    """Only a public place. A path or a private index says something about this computer."""
    return origin if origin.startswith("github:") else ""


def open_(home: Home, by: str, text: str, *, engines: Collection[str]) -> Opened:
    """`engines` are the names of the ones that can be chosen here."""
    made = _read(text)
    left: list[str] = []
    if made.engine != "auto" and made.engine not in engines:
        left.append(f"There is no engine {made.engine[:60]!r} here. The bot takes what is here.")
        made = made.model_copy(update={"engine": "auto", "model": None})
    steps: list[str] = []
    bot_id = bots.create(
        home,
        by,
        _free_name(home, made.name),
        instructions=made.instructions,
        engine=made.engine,
        model=made.model,
        enabled=False,
    )
    for service in made.services:
        try:
            if isinstance(service, Program):
                with home.db.tx() as tx:
                    connection_id = commands.add_from_file(
                        tx,
                        home,
                        bot_id,
                        service.name,
                        service.command,
                        service.variables,
                        service.package,
                    )
                    connections.as_from_file(tx, connection_id, service.tools)
                steps.append(f"{service.name}: look at the program, and say yes if you trust it.")
                continue
            if paste.without_key(service.url)[1] != (service.key_in == "address"):
                raise Refused("There is a key in its address.")
            connections.add(
                home,
                by,
                bot_id,
                service.name,
                service.url,
                auth=service.auth,
                mode=service.mode,
                scopes=service.scopes,
                key_in=service.key_in,
                from_file=service.tools,
            )
            wants = {"oauth": "sign in, and ", "key": "give it a key, and ", "none": ""}
            steps.append(f"{service.name}: {wants[service.auth]}look at its tools.")
        except ConnectError as error:
            left.append(f"{service.name[:60]!r} is left out. {error}")
    with home.db.tx() as tx:
        rows.need_admin(tx, bot_id, by)
        for skill in made.skills:
            if not for_bots.valid(skill.name):
                left.append(f"The skill {skill.name[:60]!r} is left out. Its name is not possible.")
                continue
            for_bots.put(tx, bot_id, skill.name, "waits", skill.digest, _source(skill.source), by)
            steps.append(f"The skill {skill.name}: read it, and decide.")
    if made.code_mode and not site.is_hosted(home):
        steps.append("Code mode was on. Switch it on if you want that here too.")
    steps.append("Switch the bot on.")
    return Opened(bot_id, bots.get(home, by, bot_id).name, tuple(left), tuple(steps))


def _read(text: str) -> File:
    if len(text) > LONGEST:
        raise Refused("This file is too large for a bot.")
    try:
        raw = json.loads(text)
    except (ValueError, RecursionError):
        raise Refused("This is not a bot's file: it is no JSON.") from None
    version = raw.get("theworker_bot") if isinstance(raw, dict) else None
    if version is None:
        raise Refused("This is not a bot's file.")
    if version != FORMAT:
        raise Refused("This bot's file is from another version of the app. Update the app first.")
    try:
        return File.model_validate(raw)
    except ValidationError as error:
        # Where, and not what: a value in it could be a key.
        where = ".".join(str(part) for part in error.errors()[0]["loc"])[:100]
        raise Refused(f"This bot's file is broken at {where}.") from None


def _free_name(home: Home, name: str) -> str:
    taken = {r["name"] for r in home.db.read().execute("SELECT name FROM bots")}
    name = " ".join(name.split())
    number, free = 2, name
    while free in taken:
        free, number = f"{name[:50]} ({number})", number + 1
    return free
