"""Suggest a cheaper model that has not been tried. Nothing begins without the person's yes.

What is suggested is a price and no proof: nobody knows yet whether the model can do the work. It
has to be a model that the person listed or that is in the config, its price has to be known, and
there has to be enough work of this kind that it could take part in. No model is called for this.
"""

from __future__ import annotations

import logging
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

from ..connect.person import is_a_run
from ..home import Home
from ..store.db import parse_time
from . import cheaper, choices, clock, drops, life, models, notices
from .choices import Choice, Terms
from .errors import Refused
from .model_counts import Try, place, tries

PROVEN = 5  # tasks of this kind, before a trial of it is worth a question
_EVERY = timedelta(hours=1)
_LOOKED = "models.looked_at"
_log = logging.getLogger(__name__)


def look_if_due(home: Home, usable: Sequence[str]) -> None:
    """For the clockwork, which calls this often."""
    row = home.db.read().execute("SELECT value FROM settings WHERE key = ?", (_LOOKED,)).fetchone()
    now = clock.now()
    if row is not None and abs(now - parse_time(row["value"])) < _EVERY:
        return
    try:
        with home.db.tx() as tx:
            tx.execute(
                "INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (_LOOKED, clock.stamp())
            )
        drops.tell(home, home.owner)
        look(home, home.owner, usable)
    except Exception:  # due work must not wait for it
        _log.exception("could not look at the models")


def look(home: Home, owner: str, usable: Sequence[str]) -> None:
    """Take back what is out of date, and suggest at most one model for each kind of work in a
    folder. `usable` are the engines that can run now."""
    if owner != home.owner or is_a_run() or not usable or not models.readable(home):
        return
    conn = home.db.read()
    for old in choices.all_(conn, owner):
        if old.status == "suggested" and not _stands(home, old, usable):
            with home.db.tx() as tx:
                tx.execute(
                    "DELETE FROM model_choices WHERE id = ? AND status = 'suggested'", (old.id,)
                )
    listed = models.listed(home)
    if not listed:
        return
    known = choices.all_(conn, owner)
    for (task_class, _), done in _work(conn, home, owner).items():
        folder = done[-1].folder
        if len({t.task_id for t in done if t.passed}) < PROVEN or any(
            c.status in ("suggested", "yes")
            and (c.terms.task_class, place(c.terms.folder)) == (task_class, place(folder))
            for c in known
        ):
            continue
        found = [
            (share, made)
            for model in listed
            if (made := _terms(home, owner, model.engine, model.name, task_class, folder, usable))
            and (share := _share(home, owner, made)) is not None
            and share <= cheaper.HALF
            and not _tried(conn, home, owner, made)
            and not _decided(conn, known, made)
        ]
        if found:
            share, made = min(found, key=lambda f: (f[0], f[1].first.label))
            _suggest(home, owner, made, share)


def _work(conn: sqlite3.Connection, home: Home, owner: str) -> dict[tuple[str, str], list[Try]]:
    """The judged tries at tasks that a cheaper model could have begun."""
    found: dict[tuple[str, str], list[Try]] = defaultdict(list)
    open_to_it: dict[str, bool] = {}
    for one in tries(conn, home, owner):
        if one.passed is None:
            continue
        if one.task_id not in open_to_it:
            open_to_it[one.task_id] = choices.barred(life.load(conn, one.task_id)) is None
        if open_to_it[one.task_id]:
            found[one.task_class, place(one.folder)].append(one)
    return found


def _terms(
    home: Home,
    owner: str,
    engine: str,
    name: str | None,
    task_class: str,
    folder: Path,
    usable: Sequence[str],
    limit: choices.Limit | None = None,
) -> Terms | None:
    try:
        return choices.terms(home, owner, engine, name, task_class, folder, usable, limit)
    except Refused:
        return None


def _stands(home: Home, old: Choice, usable: Sequence[str]) -> bool:
    was, conn = old.terms, home.db.read()
    if was.first not in models.listed(home):
        return False
    now = _terms(
        home,
        old.owner,
        was.first.engine,
        was.first.name,
        was.task_class,
        was.folder,
        usable,
        was.limit,
    )
    if now != was or _tried(conn, home, old.owner, was):
        return False
    versions = (choices.said_before(conn, was.first), choices.said_before(conn, was.usual))
    share = _share(home, old.owner, was)
    return (
        versions == (old.first_version, old.usual_version)
        and share is not None
        and share <= cheaper.HALF
    )


def _tried(conn: sqlite3.Connection, home: Home, owner: str, made: Terms) -> bool:
    first, version = made.first, choices.said_before(conn, made.first)
    return any(
        t.engine == first.engine
        and not t.cut_off
        and place(t.folder) == place(made.folder)
        and (t.model == version if version else models.same(first.name, t.asked or t.model))
        for t in tries(conn, home, owner, made.task_class)
    )


def _decided(conn: sqlite3.Connection, known: Sequence[Choice], made: Terms) -> bool:
    """Whether the person has answered this for these versions of the two models."""
    now = (choices.said_before(conn, made.first), choices.said_before(conn, made.usual))
    return any(
        c.status != "suggested"
        and c.terms.task_class == made.task_class
        and place(c.terms.folder) == place(made.folder)
        and (c.terms.first, c.terms.usual) == (made.first, made.usual)
        and all(
            was is None or is_ is None or was == is_
            for was, is_ in zip((c.first_version, c.usual_version), now, strict=True)
        )
        for c in known
    )


def _share(home: Home, owner: str, made: Terms) -> float | None:
    """The price of the new model as a share of the usual one's, at the tokens that the usual one
    used for such tasks. None if either price is not known."""
    conn = home.db.read()
    usual = choices.usual_tries(conn, home, owner, made.task_class, made.folder, made.usual)
    priced = [(t.cost, t.tokens) for t in usual if t.cost is not None]
    cost = sum(c for c, _ in priced)
    if len(priced) < cheaper.PRICED_BEFORE or not cost:
        return None
    tokens = (
        float(sum(t[0] for _, t in priced)),
        float(sum(t[1] for _, t in priced)),
        float(sum(t[2] for _, t in priced)),
    )
    if not tokens[0] + tokens[2]:
        return None
    if price := models.price(home, made.first):
        return price.cost(tokens) / cost
    version = choices.said_before(conn, made.first)
    if version is None:
        return None
    own = [
        t
        for t in tries(conn, home, owner)
        if (t.engine, t.model) == (made.first.engine, version) and t.cost and not t.cut_off
    ]
    used = sum(t.tokens[0] + t.tokens[2] for t in own)
    if len(own) < cheaper.PRICED or not used:
        return None
    return sum(t.cost or 0 for t in own) / used * (tokens[0] + tokens[2]) / cost


def _suggest(home: Home, owner: str, made: Terms, share: float) -> None:
    first, usual = made.first.label, made.usual.label
    part = f"about {share:.0%}" if share >= 0.01 else "under 1%"
    why = (
        f"For as many tokens as {usual} used here, {first} costs {part} of its price. This is a"
        " price and no proof: whether it can do this work is not known. The most it can lose is"
        f" {choices.amount(made.limit)} and one run."
    )
    with home.db.tx() as tx:
        choices.add(tx, home, owner, made, "suggested", why)
        text = (
            f"{first} could try first at work of the kind {made.task_class!r} in {made.folder}."
            f" {why} You decide, in Settings under Models or with `worker models`."
        )
        notices.tell(tx, owner, "model", text)
