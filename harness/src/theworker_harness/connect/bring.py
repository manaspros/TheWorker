"""What other programs on this computer have set up already, to bring it in.

Their settings are read when a person asks, and at no other time. Nothing is written to them and
nothing in them is started. This exists on a person's own computer only (R11).
"""

from __future__ import annotations

import json
import os
import sys
import tomllib
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..home import Home
from . import paste, site
from .model import NotFound, Refused
from .paste import Candidate, Item

# Their settings are looked for under this folder and nowhere else, when it is set. For tests.
FROM_VAR = "WORKER_SETTINGS_FROM"
_LONGEST = 50_000_000


@dataclass(frozen=True)
class Other:
    """One program and what its settings say. It has no value that may be a secret."""

    id: str
    name: str
    found: bool
    candidates: tuple[Candidate, ...]
    unread: tuple[str, ...]


@dataclass(frozen=True)
class _Program:
    id: str
    name: str
    paths: tuple[Path, ...]
    load: Callable[[bytes], Any]


def _json(data: bytes) -> Any:
    return json.loads(paste._without_comments(data.decode("utf-8-sig")))


def _toml(data: bytes) -> Any:
    return tomllib.loads(data.decode("utf-8-sig"))


def _programs() -> list[_Program]:
    chosen = os.environ.get(FROM_VAR)
    env: Mapping[str, str] = {} if chosen else os.environ
    user = Path(chosen) if chosen else Path.home()
    if sys.platform == "win32":
        apps = Path(env.get("APPDATA") or user / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        apps = user / "Library" / "Application Support"
    else:
        apps = Path(env.get("XDG_CONFIG_HOME") or user / ".config")
    claude = Path(env.get("CLAUDE_CONFIG_DIR") or user)
    codex = Path(env.get("CODEX_HOME") or user / ".codex")
    return [
        _Program("claude-code", "Claude Code", (claude / ".claude.json",), _json),
        _Program("codex", "Codex", (codex / "config.toml",), _toml),
        _Program("cursor", "Cursor", (user / ".cursor" / "mcp.json",), _json),
        _Program("vscode", "VS Code", (apps / "Code" / "User" / "mcp.json",), _json),
        _Program(
            "claude-desktop",
            "Claude Desktop",
            (apps / "Claude" / "claude_desktop_config.json",),
            _json,
        ),
    ]


def _need_local(home: Home) -> None:
    if site.is_hosted(home):
        raise Refused(
            "A server does not read the settings of other programs. Do this on your own computer."
        )


def look(home: Home) -> list[Other]:
    """Every program that is known here, also those that are not on this computer."""
    _need_local(home)
    listed = []
    for program in _programs():
        found = [p for p in program.paths if p.is_file()]
        items, unread = _read(program, found)
        listed.append(
            Other(
                program.id,
                program.name,
                bool(found),
                tuple(i.candidate for i in items),
                tuple(unread),
            )
        )
    return listed


def items(home: Home, id_: str) -> list[Item]:
    _need_local(home)
    program = next((p for p in _programs() if p.id == id_), None)
    if program is None:
        raise NotFound("program to bring in from")
    return _read(program, [p for p in program.paths if p.is_file()])[0]


def _read(program: _Program, paths: list[Path]) -> tuple[list[Item], list[str]]:
    items: list[Item] = []
    unread: list[str] = []
    for path in paths:
        try:
            with open(path, "rb") as handle:  # read, and never written
                data = handle.read(_LONGEST + 1)
            if len(data) > _LONGEST:
                raise ValueError("too long")
            settings = program.load(data)
        except (OSError, ValueError, RecursionError):
            unread.append(
                f"The settings of {program.name} could not be read. They were not changed."
            )
            continue
        for table in _tables(settings):
            try:
                found = paste.from_settings({"mcpServers": table}, program.name)
            except paste._Unread as error:
                unread.append(str(error))
                continue
            items += found.items
            unread += found.unread
    once: dict[str, Item] = {}
    for item in items:
        once.setdefault(item.candidate.mark, item)
    return list(once.values())[: paste.MOST], unread


def _tables(settings: Any) -> Iterator[dict[str, Any]]:
    """The services for everything, then those that Claude Code keeps for single folders."""
    if not isinstance(settings, dict):
        return
    projects = settings.get("projects")
    inside = projects.values() if isinstance(projects, dict) else ()
    for place in (settings, *inside):
        if not isinstance(place, dict):
            continue
        for key in ("mcpServers", "mcp_servers", "servers"):
            if isinstance(place.get(key), dict) and place[key]:
                yield place[key]
