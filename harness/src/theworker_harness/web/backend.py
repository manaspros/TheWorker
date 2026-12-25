"""Every call the web page makes into the core and the skills. No other module here imports them."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from ..core import approvals, chat, contracts, tasks, tick
from ..core.errors import CoreError, NotFound, Refused
from ..home import Home
from ..skills import registry as skills
from ..types import Access, Check, Contract, Engine, EngineEvent, Limits

__all__ = ["CoreError", "NotFound", "Refused"]

Errors = (CoreError, skills.SkillError)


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
    home: Home, owner: str, workspace: Path, *, engine: str, model: str | None, title: str
) -> str:
    return chat.create_chat(home, owner, workspace, title=title, engine=engine, model=model)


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
