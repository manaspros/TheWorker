"""From a candidate that a person was shown to a connection of a bot.

The page gets no value that may be a secret, so it cannot send one back. It names the same source
again, with the mark of what was shown, and which of the values may go into the vault.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from typing import Literal

from ..home import Home
from . import bring, commands, connections, paste, registry, rows, signin, site
from .model import Mode, Refused
from .paste import Candidate, Item

type From = Literal["text", "registry", "settings"]


@dataclass(frozen=True)
class Added:
    connection_id: str
    # approve: look at the command. key: `card` asks for it. check: all is there, so test it.
    next: Literal["approve", "key", "check"]
    card: str | None = None


def read(home: Home, text: str) -> paste.Reading:
    found = _read(home, text)
    return replace(found, items=tuple(_here(home, i) for i in found.items))


def _read(home: Home, text: str) -> paste.Reading:
    longest = paste.LONGEST_ON_A_SERVER if site.is_hosted(home) else paste.LONGEST
    return paste.read(text, longest=longest)


def search(home: Home, words: str) -> registry.Found:
    found = registry.search(home, words)
    hits = tuple(
        replace(hit, candidates=tuple(_possible(home, c) for c in hit.candidates))
        for hit in found.hits
    )
    return replace(found, hits=hits)


def _possible(home: Home, candidate: Candidate) -> Candidate:
    if candidate.kind == "program" and site.is_hosted(home):
        return replace(candidate, problem=commands.ON_A_SERVER)
    return candidate


def _here(home: Home, item: Item) -> Item:
    return replace(item, candidate=_possible(home, item.candidate))


def _shown(home: Home, source: From, what: str, mark: str) -> Item:
    if source == "text":
        items = list(_read(home, what).items)
    elif source == "registry":
        items = registry.items(home, what)
    else:
        items = bring.items(home, what)
    found = next((i for i in (_here(home, i) for i in items) if i.candidate.mark == mark), None)
    if found is None:
        raise Refused("This is not what you were shown any more. Look at it again.")
    return found


async def add(
    home: Home,
    by: str,
    bot_id: str,
    source: From,
    what: str,
    mark: str,
    *,
    name: str | None = None,
    keep: Collection[str] = (),
    fill: Mapping[str, str] | None = None,
    mode: Mode = "shared",
    as_written: bool = False,
) -> Added:
    """`what` is the pasted text, the entry's id in the registry, or the other program's id."""
    rows.need_admin(home.db.read(), bot_id, by)
    item = await asyncio.to_thread(_shown, home, source, what, mark)
    found = item.candidate
    if found.problem:
        raise Refused(found.problem)
    if found.kind == "program":
        made = await commands.add(
            home, by, bot_id, item, name=name, keep=keep, fill=fill, as_written=as_written
        )
        return Added(made, "approve")
    if found.key_in is None or found.url is None:
        raise Refused("Look first how people sign in at this address, then add it.")
    made = connections.add(
        home,
        by,
        bot_id,
        name or found.name,
        found.url,
        auth="key",
        mode=mode,
        key_in=found.key_in,
    )
    card = signin.ask(home, by, made)
    key = next((v for n, v in item.values.items() if n in keep), None)
    if key is None:
        return Added(made, "key", card)
    try:
        signin.give_key(home, by, card, key)
    except Refused:  # what stood there was no key; the card asks for one
        return Added(made, "key", card)
    return Added(made, "check")
