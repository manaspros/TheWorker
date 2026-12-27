"""Which settings go with what is being forgotten. A key that is not named here stays.

A setting is found by an id at its place, never by a word. The id of a person may be a word such as
`local`, which a publisher of skills or a kind of work can be called too.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ..home import Home

PLACEMENTS = "skills.placements"
_ID = re.compile(r"[A-Za-z0-9_-]+")


@dataclass(frozen=True)
class _Key:
    ids: tuple[str, ...] = ()  # kinds of what an id in the rest of the key stands for
    person: bool = False  # the rest begins with a person
    fields: Mapping[str, str] = field(default_factory=dict)  # of its value, and what each names
    value: tuple[str, ...] = ()  # kinds of ids anywhere in its value
    owner: bool = False  # the value is a person


_LINK = _Key(ids=("connection",))
KEYS: dict[str, _Key] = {
    "ask.pair.": _Key(),  # begins with a person, inside JSON: see `goes`
    "ask.run.": _Key(ids=("run",)),
    "calendar_secret:": _Key(person=True),
    "chat.alive.": _Key(ids=("run",)),
    "chat.waits.": _Key(ids=("chat",)),
    "connect.altered.": _LINK,
    "connect.ask.": _Key(fields={"connection": "connection", "person": "person"}),
    "connect.changed.": _LINK,
    "connect.flow.": _Key(fields={"connection": "connection", "person": "person", "card": "call"}),
    "connect.issuer.": _LINK,
    "connect.read.": _LINK,
    "connect.result.": _Key(ids=("call",)),
    "connect.run.": _Key(ids=("run",), value=("connection",)),
    "connect.wanted.": _LINK,
    "engine.": _Key(ids=("session",)),
    "hint.job.": _Key(ids=("task",)),
    "mcp.token.": _Key(fields={"run_id": "run"}),
    "program.claim.": _Key(ids=("program",)),
    "task.key:": _Key(person=True, fields={"task": "task"}),
    "told.": _Key(ids=("task", "run", "connection", "bot")),
    "told.model.drop.": _Key(person=True),
    "trial.": _Key(ids=("run",)),
    "web.invite-bot:": _Key(fields={"by": "person", "bot": "bot"}),
    "web.login:": _Key(owner=True),
    "web.session:": _Key(fields={"owner": "person"}),
}
STAYS = (
    "ask.copies",
    "ask.copy.",
    "ask.outside_microusd",
    "ask.shown.",
    "connect.seal",
    "connect.site",
    "models.looked_at",
    "skills.",  # what a person approved, of whom, and where it lies. See `drop_placements`
    "web.invite:",
    "work.",
)


def goes(ids: Mapping[str, set[str]], key: str, value: str) -> bool:
    try:
        return _goes(ids, key, value)
    except (ValueError, LookupError, AttributeError):  # not as we write it, so it proves nothing
        return False


def _goes(ids: Mapping[str, set[str]], key: str, value: str) -> bool:
    prefix = max((p for p in KEYS if key.startswith(p)), key=len, default=None)
    if prefix is None:
        return False
    rule, rest = KEYS[prefix], key[len(prefix) :]
    people = ids.get("person", set())
    if prefix == "ask.pair.":
        return str(json.loads(rest)[0]) in people
    if rule.person and re.split(r"[.:]", rest)[0] in people:
        return True
    if rule.owner and value in people:
        return True
    if any(not ids.get(kind, set()).isdisjoint(_ID.findall(rest)) for kind in rule.ids):
        return True
    if any(not ids.get(kind, set()).isdisjoint(_ID.findall(value)) for kind in rule.value):
        return True
    if not rule.fields:
        return False
    kept = json.loads(value)
    return any(kept.get(name) in ids.get(kind, ()) for name, kind in rule.fields.items())


def drop_placements(tx: sqlite3.Connection, home: Home, tasks: set[str]) -> None:
    """Where skills were put into a work folder that goes. The places of all others stay."""
    row = tx.execute("SELECT value FROM settings WHERE key = ?", (PLACEMENTS,)).fetchone()
    if row is None:
        return
    placed = json.loads(row["value"])
    folders = [Path(p).resolve() for p in (home.path / "worktrees" / task for task in tasks)]
    kept = {p: r for p, r in placed.items() if not any(map(Path(p).is_relative_to, folders))}
    if kept != placed:
        tx.execute(
            "UPDATE settings SET value = ? WHERE key = ?",
            (json.dumps(kept, sort_keys=True, separators=(",", ":")), PLACEMENTS),
        )
