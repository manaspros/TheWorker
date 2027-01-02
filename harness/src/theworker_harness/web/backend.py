"""Every call the web page makes into the core and the skills. No other module here imports them."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

from .. import ics
from ..autostart import paths
from ..autostart.awake import Keeper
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
from ..core import (
    approvals,
    chat,
    choices,
    clock,
    contracts,
    drops,
    jobs,
    model_counts,
    replays,
    saved,
    schedules,
    stream,
    tasks,
    tick,
    watches,
    why,
    work,
)
from ..core.commands import join_command, split_command
from ..core.errors import CoreError, NotFound, Refused
from ..core.schedule import anchored
from ..core.when import WhenError, describe_rule, parse_every
from ..core.workspace import same_place
from ..home import Home
from ..skills import registry as skills
from ..store.db import canonical, stamp
from ..types import Access, Check, Contract, Engine, EngineEvent, Limits, Look
from . import auth

__all__ = ["PRESETS", "ConnectError", "CoreError", "NoSuch", "NotFound", "Refused"]

Errors = (CoreError, skills.SkillError, ConnectError)
Missing = (NotFound, NoSuch)


_KEY = "task.key:"
_KEYS_KEPT = timedelta(days=30)


@dataclass(frozen=True)
class Extra:
    """What is stored together with a new task, or not at all."""

    watch: Look | None = None  # of a schedule
    only_on_change: bool = False
    follows: str | None = None  # the finished task whose work the schedule repeats
    remember: Look | None = None  # of a task that may become such a schedule
    key: str | None = None  # the same key makes one task


class _MadeBefore(Exception):
    pass


def make_once(home: Home, owner: str, key: str | None, make: Callable[[], str]) -> str:
    """The task that this key made, or a new one from `make`, which stores the key with it."""
    if made := made_with(home.db.read(), owner, key):
        return made
    try:
        return make()
    except _MadeBefore as made_meanwhile:
        return str(made_meanwhile)


def made_with(conn: sqlite3.Connection, owner: str, key: str | None) -> str | None:
    if key is None:
        return None
    row = conn.execute(
        "SELECT json_extract(value, '$.task') AS task FROM settings WHERE key = ?",
        (_key(owner, key),),
    ).fetchone()
    return row["task"] if row else None


def _key(owner: str, key: str) -> str:
    return f"{_KEY}{owner}:{sha256(key.encode()).hexdigest()}"


def _also(home: Home, owner: str, extra: Extra, planned: watches.Planned) -> tasks.Also:
    for look in (extra.watch, extra.remember):
        if look is not None:
            watches.check(home, owner, planned, look)

    def store(tx: sqlite3.Connection, task_id: str) -> None:
        if made := made_with(tx, owner, extra.key):
            raise _MadeBefore(made)  # this rolls the second task back
        if extra.key is not None:
            old = stamp(clock.now() - _KEYS_KEPT)
            tx.execute(
                "DELETE FROM settings WHERE key LIKE ? AND json_extract(value, '$.at') < ?",
                (f"{_KEY}%", old),
            )
            tx.execute(
                "INSERT INTO settings(key, value) VALUES (?,?)",
                (_key(owner, extra.key), canonical({"task": task_id, "at": clock.stamp()})),
            )
        if extra.watch is not None:
            full = None if extra.only_on_change else watches.A_DAY
            watches.put(tx, owner, task_id, extra.watch, full, extra.follows)
        if extra.remember is not None:
            watches.remember(tx, owner, task_id, extra.remember)

    return store


def knows_first_list(home: Home, owner: str, task_id: str) -> bool:
    watch = watches.get(home, owner, task_id)
    return watch is not None and watch.started_at is not None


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
    task_class: str,
    access: Access,
    contract: Contract,
    limits: Limits,
    start_at: datetime | None,
    rule: str | None,
    tz: str,
    bot_id: str | None,
    extra: Extra,
) -> str:
    return tasks.create(
        home,
        owner,
        goal,
        workspace,
        title=title,
        engine=engine,
        model=model,
        task_class=task_class,
        access=access,
        contract=contract,
        limits=limits,
        start_at=start_at,
        rule=rule,
        tz=tz,
        bot_id=bot_id,
        also=_also(home, owner, extra, watches.Planned(workspace, contract, bool(rule))),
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


# --- Messages that wait for the provider ----------------------------------------------------------


def waiting(home: Home, owner: str, chat_id: str) -> chat.Waiting | None:
    return chat.waiting(home, owner, chat_id)


def withdraw(home: Home, owner: str, chat_id: str, message_id: str | None = None) -> None:
    chat.withdraw(home, owner, chat_id, message_id)


# --- Schedules ------------------------------------------------------------------------------------


def for_reader(type_: str, data: dict[str, Any]) -> dict[str, Any]:
    return stream.for_reader(type_, data)


def rule_of_words(words: str) -> str:
    try:
        return parse_every(words)
    except WhenError as error:
        raise Refused(str(error)) from error


def rule_words(rule: str) -> str:
    return describe_rule(rule)


def preview(rule: str, tz: str, start_at: datetime | None) -> list[datetime]:
    """The times that a new schedule with this rule would have."""
    start = start_at or clock.now()
    fixed = anchored(rule, tz, start)
    return schedules.upcoming(fixed, tz, 5, start - timedelta(microseconds=1))


def schedule_list(home: Home, owner: str) -> list[schedules.Schedule]:
    return schedules.list_(home, owner)


def schedule(home: Home, owner: str, task_id: str) -> schedules.Schedule:
    return schedules.get(home, owner, task_id)


def not_checked(conn: sqlite3.Connection, task_id: str) -> contracts.NotChecked | None:
    return contracts.not_checked(conn, task_id)


def schedule_history(home: Home, owner: str, task_id: str) -> list[schedules.Entry]:
    return schedules.history(home, owner, task_id)


def pause(home: Home, owner: str, task_id: str, until: datetime | None) -> None:
    schedules.pause(home, owner, task_id, until)


def resume(home: Home, owner: str, task_id: str) -> None:
    schedules.resume(home, owner, task_id)


def run_once(home: Home, owner: str, task_id: str) -> str:
    return schedules.run_once(home, owner, task_id)


def remove_schedule(home: Home, owner: str, task_id: str) -> None:
    schedules.remove(home, owner, task_id)


def edit_schedule(
    home: Home,
    owner: str,
    task_id: str,
    *,
    rule: str | None,
    look: Look | None,
    only_on_change: bool,
    every_time: bool,
) -> None:
    """`every_time`: watch nothing from now on."""
    if rule is not None or look is not None or only_on_change:
        schedules.edit(home, owner, task_id, rule=rule, look=look, only_on_change=only_on_change)
    if every_time and watches.get(home, owner, task_id) is not None:
        watches.remove_watch(home, owner, task_id)


def watch_words(look: Look) -> str:
    return watches.describe(look)


def commands_of(lines: Sequence[str]) -> list[list[str]]:
    """Command lines split the way this computer does, without a shell."""
    try:
        return [split_command(line) for line in lines]
    except Exception as error:
        raise Refused(str(error).replace("--check", "A command")) from error


def job_view(home: Home, task: tasks.Task) -> dict[str, Any] | None:
    """What a job runs, for the page. Variables by name: their values are never stored."""
    job = jobs.of(home.db.read(), task)
    if job is None:
        return None
    return {
        "commands": [join_command(step.argv) for step in job.steps],
        "env": list(job.env),
        "tell": job.tell,
        "if_it_fails": job.on_fail,
        "timeout_s": job.steps[0].timeout_s,
    }


def plan_job(
    home: Home,
    owner: str,
    task_id: str,
    *,
    run: Sequence[str] | None,
    env: Sequence[str] | None,
    tell: jobs.Tell | None,
    on_fail: jobs.OnFail | None,
    timeout_s: float | None,
) -> jobs.Change:
    return jobs.plan(
        home,
        owner,
        task_id,
        commands=None if run is None else commands_of(run),
        env=env,
        tell=tell,
        on_fail=on_fail,
        timeout_s=timeout_s,
    )


def change_shown(planned: jobs.Change) -> dict[str, Any]:
    job = planned.job
    return {
        "commands": [join_command(step.argv) for step in job.steps],
        "env": list(job.env),
        "tell": job.tell,
        "if_it_fails": job.on_fail,
        "timeout_s": job.steps[0].timeout_s,
        "scripts": [asdict(s) for s in planned.scripts],
        "seen": planned.seen,
    }


def change_job(home: Home, owner: str, planned: jobs.Change, seen: str) -> None:
    if planned.seen != seen:
        raise Refused("It is not as you were shown it any more. Look again.")
    jobs.change(home, owner, planned)


def create_job(
    home: Home,
    owner: str,
    title: str,
    workspace: Path,
    *,
    commands: Sequence[Sequence[str]],
    checks: Sequence[Check],
    protected: Sequence[str],
    env: Sequence[str],
    tell: jobs.Tell,
    on_fail: jobs.OnFail,
    write: bool,
    engine: str,
    limits: Limits,
    start_at: datetime | None,
    rule: str | None,
    tz: str,
    extra: Extra,
) -> str:
    jobs.check_names(env)
    more = [c for c in checks if c.kind != "person"]
    done = jobs.contract(workspace, commands, extra=more, protect=protected)
    stored = jobs.settings(
        len(commands), env=env, tell=tell, on_fail=on_fail, write=write, engine=engine
    )
    return jobs.create(
        home,
        owner,
        title,
        workspace,
        done,
        stored,
        limits=limits,
        start_at=start_at,
        rule=rule,
        tz=tz,
        also=_also(home, owner, extra, watches.Planned(workspace, done, bool(rule))),
    )


def not_judged_ids(home: Home, owner: str) -> frozenset[str]:
    return schedules.not_judged_ids(home, owner)


def stops(home: Home, owner: str, *only: str) -> dict[str, dict[str, Any]]:
    """Why tasks stand still, as fixed words (`why.Word`), all or `only` these."""
    found = why.stops(home, owner, only or None)
    return {
        ident: asdict(stop) | {"next_try": stamp(stop.next_try) if stop.next_try else None}
        for ident, stop in found.items()
    }


def describe_proposal(action: str, payload: str | dict[str, Any]) -> list[str] | None:
    """What a person is shown before they say yes to a schedule. None for any other request."""
    if action not in schedules.ACTIONS:
        return None
    given = json.loads(payload) if isinstance(payload, str) else payload
    return schedules.describe_proposal(action, given)


def schedule_requests(home: Home, owner: str, task_id: str) -> list[approvals.Approval]:
    """The requests about this schedule that wait for an answer."""
    return [
        a
        for a in approvals.pending(home, owner)
        if a.task_id == task_id and a.action in schedules.ACTIONS
    ]


async def serve_ticks(home: Home, engines: Mapping[str, Engine], stop: Any) -> None:
    await tick.serve(home, engines, stop)


# --- All work together ----------------------------------------------------------------------------


def work_status(home: Home) -> dict[str, Any]:
    found = work.status(home)
    return {
        "state": found.state,
        "since": stamp(found.since) if found.since else None,
        "running": found.running,
        "next_due": stamp(found.next_due) if found.next_due else None,
    }


def is_stopped(home: Home) -> bool:
    return work.state(home) == "stopped"


def holds_our_data(home: Home, folder: Path) -> bool:
    return same_place(folder, home.path)


def pause_work(home: Home, owner: str) -> None:
    work.pause(home, owner)


def go_on_with_work(home: Home, owner: str) -> None:
    work.go_on(home, owner)


def stop_work(home: Home, owner: str) -> None:
    work.stop(home, owner)


def stay_awake(home: Home, owner: str, on: bool) -> None:
    work.stay_awake(home, owner, on)


def may_stay_awake(home: Home) -> bool:
    return work.may_stay_awake(home)


def keeper(home: Home) -> Keeper:
    return Keeper(lambda: work.needs_awake(home))


def look_for_engines(home: Home, owner: str) -> None:
    paths.refresh()
    work.look_for_engines(home, owner)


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
    skills.need_person()
    _digest(home, digest)
    for suspended in skills.suspend(home, digest, reason):
        tasks.wake_tasks_using(home, suspended, reason)


def rollback_skill(home: Home, digest: str) -> None:
    skills.need_person()
    result = skills.rollback(home, _digest(home, digest).name)
    for suspended in result.suspended:
        tasks.wake_tasks_using(home, suspended, "A skill this task used was rolled back.")


def restore_skill(home: Home, digest: str) -> None:
    _digest(home, digest)
    skills.restore(home, digest, "Restored from the web page.")


def expire_skill(home: Home, digest: str, days: int | None) -> None:
    _digest(home, digest)
    skills.set_expiry(home, digest, None if days is None else clock.now() + timedelta(days=days))


def saved_jobs(home: Home) -> dict[str, Any]:
    return {"enabled": saved.enabled(home), "jobs": [asdict(e) for e in saved.listing(home)]}


def saved_card(home: Home, key: str) -> dict[str, Any]:
    return saved.card(home, key)


def saved_yes(home: Home, key: str, digest: str) -> None:
    saved.yes(home, key, digest)


def saved_no(home: Home, key: str) -> None:
    saved.no(home, key)


def saved_off(home: Home, key: str) -> None:
    saved.off(home, key)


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


def change_connection(
    home: Home,
    by: str,
    connection_id: str,
    *,
    url: str,
    scopes: Sequence[str],
    issuer: str | None,
    client_id: str | None,
    client_secret: str | None,
) -> None:
    client = ClientApp(client_id, client_secret) if client_id else None
    connections.change(
        home, by, connection_id, url=url, scopes=scopes, issuer=issuer, client=client
    )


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
    key_in: str = "bearer",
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
        key_in=key_in,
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


def remove_connection(home: Home, by: str, connection_id: str) -> str | None:
    return connections.remove(home, by, connection_id)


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


# --- Models ---------------------------------------------------------------------------------------


def models_page(home: Home, owner: str) -> dict[str, Any]:
    """Everything that Settings, Models shows. Nothing is stored by looking."""
    conn = home.db.read()
    made = choices.all_(conn, owner)
    shown = [c for c in made if c.status in ("suggested", "yes")]
    ended = next((c for c in made if c.status == "stopped"), None)
    if ended is not None and ended.ended_at and clock.now() - ended.ended_at < _LATELY:
        shown.append(ended)
    seen = drops.look(home, owner)
    could, later = replays.numbers(home, owner)
    return {
        "lines": [_model_line(x) for x in model_counts.lines(home, owner)],
        "enough": model_counts.ENOUGH,
        "choices": [_choice(conn, home, c) for c in shown],
        "drops": [drops.in_words(d) for d in seen if d.dropped],
        "cannot_tell": list(dict.fromkeys(d.label for d in seen if d.dropped is None)),
        "could_be_replayed": asdict(could),
        "later": [asdict(x) for x in later],
    }


_LATELY = timedelta(days=30)


def _model_line(line: model_counts.Line) -> dict[str, Any]:
    more = {"label": line.label, "enough": line.enough, "per_proven": line.per_proven}
    return asdict(line) | more | {"folder": str(line.folder)}


def _choice(conn: sqlite3.Connection, home: Home, choice: choices.Choice) -> dict[str, Any]:
    found = choice.terms
    running = choice.status == "yes"
    return {
        "id": choice.id,
        "status": choice.status,
        "first": found.first.label,
        "usual": found.usual.label,
        "task_class": found.task_class,
        "folder": str(found.folder),
        "why": choice.why,
        "covers": choices.in_words(found),
        "account": choices.how_it_goes(choice, choices.account(conn, home, choice))
        if running
        else [],
    }


def decide_model(home: Home, owner: str, choice_id: str, yes: bool, usable: Sequence[str]) -> None:
    choices.decide(home, owner, choice_id, yes, usable)


def stop_model(home: Home, owner: str, choice_id: str) -> None:
    choices.stop(home, owner, choice_id)
