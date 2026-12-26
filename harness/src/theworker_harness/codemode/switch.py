"""Code mode on or off for one bot. Switching it on first runs one line in the interpreter."""

from __future__ import annotations

from ..connect import broker, rows, site
from ..connect.model import Refused
from ..home import Home
from . import where
from .sandbox import Sandbox, SandboxError


class NotHere(Refused):
    """This kind of server never runs programs. The web answers 403."""


def self_test(home: Home) -> None:
    """Raises `Refused` with the reason if a program cannot run here."""
    if site.is_hosted(home):
        raise NotHere(where.HOSTED)
    if why := where.unusable():
        raise Refused(why)
    try:
        with Sandbox((), code="print(6 * 7)") as box:
            answer = box.receive()
    except (SandboxError, OSError) as error:
        raise Refused(f"Code mode cannot run here: {error}") from None
    if answer.get("t") != "done" or answer.get("printed") != "42\n":
        why = str(answer.get("error", "a wrong answer"))[:300]
        raise Refused(f"Code mode cannot run here: {why}")


def enabled(home: Home, person: str, bot_id: str) -> bool:
    """Whether programs run for this bot: a stored switch counts for nothing on a hosted server."""
    stored = bool(rows.bot(home.db.read(), bot_id, person)["code_mode"])
    return stored and not site.is_hosted(home)


def set_enabled(home: Home, by: str, bot_id: str, on: bool) -> None:
    """Admins only. Switching it off ends the programs that wait."""
    rows.need_admin(home.db.read(), bot_id, by)
    if on:
        self_test(home)
    with home.db.tx() as tx:
        rows.need_admin(tx, bot_id, by)
        tx.execute("UPDATE bots SET code_mode = ? WHERE id = ?", (int(on), bot_id))
        if not on:
            broker.cancel_programs(tx, bot_id, "Code mode was switched off.")
