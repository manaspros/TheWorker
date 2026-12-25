"""Every call the web page makes into the core and the skills. No other module here imports them."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import ics
from ..connect import bots, broker, connections, signin
from ..connect.model import (
    AuthKind,
    Bot,
    CallRecord,
    Card,
    ClientApp,
    ConnectError,
    Connection,
    Done,
    Found,
    Member,
    Mode,
    Policy,
    Role,
    SignIn,
    Tool,
)
from ..connect.model import NotFound as NoSuch
from ..connect.presets import PRESETS
from ..core import approvals, chat, contracts, tasks, tick
from ..core.errors import CoreError, NotFound, Refused
from ..home import Home
from ..skills import registry as skills
from ..types import Access, Check, Contract, Engine, EngineEvent, Limits
from . import auth

__all__ = ["PRESETS", "ConnectError", "CoreError", "NoSuch", "NotFound", "Refused"]

Errors = (CoreError, skills.SkillError, ConnectError)
Missing = (NotFound, NoSuch)


def make_contract(workspace: Path, checks: Sequence[Check], protected: Sequence[str]) -> Contract:
    return contracts.record(workspace, checks, protected)


def create_task(
    home: Home,
    owner: str,
    goal: str,
    workspace: Path,
    *,
    title: str | None,
    engine: str,
    model: str | None,
    access: Access,
    contract: Contract,
    limits: Limits,
    start_at: datetime | None,
    rule: str | None,
    tz: str,
    bot_id: str | None,
) -> str:
    return tasks.create(
        home,
        owner,
        goal,
        workspace,
        title=title,
        engine=engine,
        model=model,
        access=access,
        contract=contract,
        limits=limits,
        start_at=start_at,
        rule=rule,
        tz=tz,
        bot_id=bot_id,
    )


def cancel(home: Home, owner: str, task_id: str) -> None:
    tasks.cancel(home, owner, task_id)


def wake_now(home: Home, owner: str, task_id: str) -> None:
    tasks.wake_now(home, owner, task_id)


def reschedule(home: Home, owner: str, task_id: str, at: datetime) -> None:
    tasks.reschedule(home, owner, task_id, at)


def answer(home: Home, owner: str, task_id: str, text: str) -> None:
    tasks.answer(home, owner, task_id, text)


def confirm_done(home: Home, owner: str, task_id: str, yes: bool, note: str) -> str:
    return tasks.confirm_done(home, owner, task_id, yes, note)


def raise_limits(home: Home, owner: str, task_id: str, changes: Mapping[str, int | None]) -> None:
    tasks.raise_limits(home, owner, task_id, **changes)


FileChange = tuple[str, str | None, str | None]


def changed_files(home: Home, owner: str, task_id: str) -> list[FileChange]:
    """Protected files that differ from the record: name, recorded hash, hash now."""
    return tasks.protected_changes(tasks.get(home, owner, task_id))[1]


def accept_files(home: Home, owner: str, task_id: str, seen: Sequence[FileChange]) -> None:
    """Take the protected files as they are, if they are still as the person was shown."""
    contract, changed = tasks.protected_changes(tasks.get(home, owner, task_id))
    if not changed:
        raise Refused("No protected file differs from the record any more.")
    if changed != list(seen):
        raise Refused("The files changed again since you looked. Check the new list.")
    tasks.accept_protected(home, owner, task_id, contract)


def decide(home: Home, owner: str, approval_id: str, yes: bool) -> None:
    approvals.decide(home, owner, approval_id, yes)


def create_chat(
    home: Home,
    owner: str,
    workspace: Path,
    *,
    engine: str,
    model: str | None,
    title: str,
    bot_id: str | None,
) -> str:
    return chat.create_chat(
        home, owner, workspace, title=title, engine=engine, model=model, bot_id=bot_id
    )


def send(
    home: Home,
    engines: Mapping[str, Engine],
    owner: str,
    chat_id: str,
    text: str,
    access: Access,
) -> AsyncIterator[EngineEvent]:
    return chat.send(home, engines, owner, chat_id, text, access=access)


async def serve_ticks(home: Home, engines: Mapping[str, Engine], stop: Any) -> None:
    await tick.serve(home, engines, stop)


# --- Skills ---------------------------------------------------------------------------------------


def skill_list(home: Home) -> list[skills.Skill]:
    return skills.list_(home)


def _digest(home: Home, digest: str) -> skills.Skill:
    for found in skills.list_(home):
        if found.digest == digest:
            return found
    raise NotFound("skill")


def approve_skill(home: Home, digest: str) -> None:
    _digest(home, digest)
    skills.approve(home, digest)


def suspend_skill(home: Home, digest: str, reason: str) -> None:
    """Suspend, then wake the open tasks that used it (HS03)."""
    _digest(home, digest)
    for suspended in skills.suspend(home, digest, reason):
        tasks.wake_tasks_using(home, suspended, reason)


def rollback_skill(home: Home, digest: str) -> None:
    result = skills.rollback(home, _digest(home, digest).name)
    for suspended in result.suspended:
        tasks.wake_tasks_using(home, suspended, "A skill this task used was rolled back.")


# --- Bots, connections and sign-ins. `connect` checks membership and roles itself. ----------------


def configure_sign_in(home: Home, hosted: bool, public_url: str | None) -> None:
    signin.configure(home, hosted=hosted, public_url=public_url)


def bot_list(home: Home, person: str) -> list[Bot]:
    return bots.list_(home, person)


def bot(home: Home, person: str, bot_id: str) -> Bot:
    return bots.get(home, person, bot_id)


def need_admin(home: Home, person: str, bot_id: str) -> Bot:
    """For what the page puts together itself. Everything `connect` does, it checks itself."""
    found = bots.get(home, person, bot_id)
    if found.role != "admin":
        raise ConnectError(f"Only an admin of {found.name} can do that.")
    return found


def create_bot(
    home: Home, by: str, name: str, instructions: str, engine: str, model: str | None
) -> str:
    return bots.create(home, by, name, instructions=instructions, engine=engine, model=model)


def update_bot(
    home: Home,
    by: str,
    bot_id: str,
    *,
    name: str | None,
    instructions: str | None,
    engine: str | None,
    model: str | None,
    enabled: bool | None,
) -> None:
    bots.update(
        home,
        by,
        bot_id,
        name=name,
        instructions=instructions,
        engine=engine,
        model=model,
        enabled=enabled,
    )


def members(home: Home, person: str, bot_id: str) -> list[Member]:
    return bots.members(home, person, bot_id)


def add_member(home: Home, by: str, bot_id: str, person: str, role: Role) -> None:
    if auth.disabled(home, person):
        raise Refused("That account was disabled.")
    bots.add_member(home, by, bot_id, person, role)


def disable_person(home: Home, person: str) -> None:
    """HB12 for a whole account. The caller has checked that this is the server's admin."""
    auth.disable(home, person)
    ics.rotate(home, person)  # the old calendar address stops working
    reason = "The server's admin disabled this account."
    for task in tasks.list_(home, person, open_only=True, limit=100_000):
        with contextlib.suppress(Refused):  # a subtask that ended with its parent
            tasks.cancel(home, person, task.id, reason)
    bots.drop_person(home, person)


def invite(home: Home, by: str, bot_id: str, role: Role) -> str:
    """A code that makes one account and makes it a member of this bot."""
    need_admin(home, by, bot_id)
    code = auth.create_invite(home)
    wanted = {"by": by, "bot": bot_id, "role": role}
    home.set_setting(_invite_key(code), json.dumps(wanted))
    return code


def join_invited(home: Home, code: str, person: str) -> None:
    """After a signup: into the bot the code was made for, if its maker is still an admin."""
    stored = home.setting(_invite_key(code.strip()))
    if stored is None:
        return
    with home.db.tx() as tx:
        tx.execute("DELETE FROM settings WHERE key = ?", (_invite_key(code.strip()),))
    wanted = json.loads(stored)
    with contextlib.suppress(ConnectError):
        bots.add_member(home, wanted["by"], wanted["bot"], person, wanted["role"])


def _invite_key(code: str) -> str:
    return f"web.invite-bot:{auth.digest(code)}"


def remove_member(home: Home, by: str, bot_id: str, person: str) -> None:
    bots.remove_member(home, by, bot_id, person)


def connection_list(home: Home, person: str, bot_id: str) -> list[Connection]:
    return connections.list_(home, person, bot_id)


def connection(home: Home, person: str, connection_id: str) -> Connection:
    return connections.get(home, person, connection_id)


def tools(home: Home, person: str, connection_id: str) -> list[Tool]:
    return connections.tools(home, person, connection_id)


async def look(home: Home, by: str, bot_id: str, url: str, base_url: str) -> Found:
    return await connections.look(home, by, bot_id, url, base_url=base_url)


def add_connection(
    home: Home,
    by: str,
    bot_id: str,
    name: str,
    url: str,
    *,
    auth: AuthKind,
    mode: Mode,
    scopes: Sequence[str],
    issuer: str | None,
    client_id: str | None,
    client_secret: str | None,
) -> str:
    app = ClientApp(client_id, client_secret or None) if client_id else None
    return connections.add(
        home,
        by,
        bot_id,
        name,
        url,
        auth=auth,
        mode=mode,
        scopes=scopes,
        issuer=issuer,
        client=app,
    )


async def refresh_tools(home: Home, by: str, connection_id: str) -> list[str]:
    return await connections.refresh_tools(home, by, connection_id)


def set_policy(
    home: Home, by: str, connection_id: str, tool: str, policy: Policy, pin: str
) -> None:
    connections.set_policy(home, by, connection_id, tool, policy, pin=pin)


def use_own_accounts(home: Home, by: str, connection_id: str) -> None:
    connections.use_own_accounts(home, by, connection_id)


def turn_connection(home: Home, by: str, connection_id: str, on: bool) -> None:
    connections.turn(home, by, connection_id, on)


def remove_connection(home: Home, by: str, connection_id: str) -> None:
    connections.remove(home, by, connection_id)


def ask_sign_in(home: Home, person: str, connection_id: str) -> str:
    return signin.ask(home, person, connection_id)


def ask_shared(home: Home, by: str, connection_id: str) -> str:
    return signin.ask_shared(home, by, connection_id)


def _answered(home: Home, person: str, card: Card) -> bool:
    """Between the sign-in and the harness picking the call up (about a second), `connect` still
    lists it, as something to allow. It is not: the connection may use the sign-in already."""
    if card.kind != "allow" or card.tool is None:
        return False
    return connections.get(home, person, card.connection_id).signed_in


def cards(home: Home, person: str, also: str | None) -> list[Card]:
    found = [c for c in broker.cards(home, person) if not _answered(home, person, c)]
    if also and all(c.id != also for c in found):
        with contextlib.suppress(ConnectError):
            found.append(card(home, person, also))
    return found


def card(home: Home, person: str, card_id: str) -> Card:
    found = signin.card(home, person, card_id)
    if _answered(home, person, found):
        raise ConnectError("Nothing waits for you here any more.")
    return found


async def start_sign_in(
    home: Home, person: str, card_id: str, session_id: str, base_url: str
) -> str:
    return await signin.start(home, person, card_id, session_id=session_id, base_url=base_url)


async def finish_sign_in(home: Home, person: str, callback_url: str, session_id: str) -> Done:
    return await signin.finish(home, person, callback_url, session_id=session_id)


def allow(home: Home, person: str, card_id: str, sign_in_id: str | None) -> Done:
    return signin.allow(home, person, card_id, sign_in_id)


def confirm_sign_in(home: Home, person: str, other_id: str, yes: bool) -> Done:
    return signin.confirm(home, person, other_id, yes)


def give_key(home: Home, person: str, card_id: str, key: str) -> Done:
    return signin.give_key(home, person, card_id, key)


def decide_call(home: Home, person: str, call_id: str, yes: bool, sign_in_id: str | None) -> None:
    broker.decide(home, person, call_id, yes, sign_in_id)


def cancel_call(home: Home, person: str, call_id: str) -> None:
    broker.cancel(home, person, call_id)


def my_sign_ins(home: Home, person: str) -> list[SignIn]:
    return signin.mine(home, person)


def sign_out(home: Home, person: str, sign_in_id: str) -> None:
    signin.sign_out(home, person, sign_in_id)


async def revoke_ended(home: Home) -> None:
    await signin.revoke_ended(home)


def call_record(home: Home, person: str, bot_id: str, before: str | None) -> list[CallRecord]:
    return broker.record(home, person, bot_id, before=before)
