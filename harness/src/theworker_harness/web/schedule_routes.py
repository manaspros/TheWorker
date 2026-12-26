"""Schedules over HTTP: the list, one schedule with its history, and what a person does with it.

The rules are in `core/schedules.py`, which the command line uses too. Unknown and not yours look
the same.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from functools import partial
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import Field

from ..types import CommandLook, Look
from . import backend, views, wording
from .deps import Body, Ctx, Owner, Short, State, need


class Preview(Body):
    every: Short | None = None
    rule: Short | None = None
    tz: Short = "UTC"
    start_at: datetime | None = None


class Edit(Body):
    every: Short | None = None
    watch: Look | None = None
    only_on_change: bool = False
    every_time: bool = False  # watch nothing from now on


class JobEdit(Body):
    """What is not given stays."""

    run: Annotated[list[Annotated[str, Field(max_length=2000)]], Field(max_length=10)] | None = None
    env: Annotated[list[Short], Field(max_length=20)] | None = None
    tell: Literal["always", "change", "failure"] | None = None
    if_it_fails: Literal["tell", "agent"] | None = None
    timeout_s: Annotated[float, Field(ge=1, le=3600)] | None = None


class JobChange(JobEdit):
    seen: Short  # from the preview: the yes covers exactly what was shown


class Pause(Body):
    until: datetime | None = Field(default=None)


def rule_from(every: str | None, rule: str | None) -> str | None:
    """A rule in words, as on the command line, or the rule itself."""
    return backend.rule_of_words(every) if every else rule


def check_look(state: State, look: Look | None) -> None:
    if state.hosted and isinstance(look, CommandLook):
        raise HTTPException(403, "Hosted mode cannot run commands on the server.")


def _entry(state: State, task_id: str, entry: Any) -> dict[str, Any]:
    theirs = partial(views.theirs, state.home, task_id=task_id)
    return asdict(entry) | {"text": wording.for_page(entry.text, theirs)}


def _row(state: State, found: Any) -> dict[str, Any]:
    task, last = found.task, found.last
    theirs = partial(views.theirs, state.home, task_id=task.id)
    return {
        "id": task.id,
        "title": task.title,
        "goal": task.goal,
        "kind": found.kind,
        "state": found.state,
        "when": backend.rule_words(found.rule),
        "tz": found.tz,
        "watch": backend.watch_words(found.watch.look) if found.watch else None,
        "only_on_change": bool(found.watch) and found.watch.full_every is None,
        "next": list(found.next),
        "last": _entry(state, task.id, last) if last else None,
        "tokens_7d": found.tokens_7d,
        "unreported_7d": found.unreported_7d,
        "wrong": [wording.for_page(text, theirs) for text in found.wrong],
        "change": found.change,
        "not_judged": found.not_judged,
        "awaiting": found.awaiting,
        "folder": None if state.hosted else str(task.workspace),
        "job": backend.job_view(state.home, task),
    }


def _requests(state: State, owner: str, task_id: str) -> list[dict[str, Any]]:
    return [
        {
            "id": a.id,
            "action": a.action,
            "expires_at": a.expires_at,
            "lines": backend.describe_proposal(a.action, a.payload),
        }
        for a in backend.schedule_requests(state.home, owner, task_id)
    ]


def add_routes(app: FastAPI) -> None:
    @app.get("/api/schedules")
    def all_schedules(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        found = backend.schedule_list(state.home, owner)
        rows = [_row(state, s) | {"requests": _requests(state, owner, s.task.id)} for s in found]
        return list(_plain(rows))

    @app.get("/api/schedules/{task_id}")
    def one(task_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        need(state, "tasks", owner, task_id)
        history = backend.schedule_history(state.home, owner, task_id)
        return dict(_plain({"history": [_entry(state, task_id, e) for e in history]}))

    @app.post("/api/schedules/preview")
    def preview(body: Preview, owner: Owner, state: Ctx) -> dict[str, Any]:
        rule = rule_from(body.every, body.rule)
        if rule is None:
            raise HTTPException(400, "Say when it should run.")
        if body.start_at is not None and body.start_at.tzinfo is None:
            raise HTTPException(400, "Give the time with a time zone.")
        times = backend.preview(rule, body.tz, body.start_at)
        return {"when": backend.rule_words(rule), "tz": body.tz, "next": times}

    @app.post("/api/schedules/{task_id}/pause")
    def pause(task_id: str, body: Pause, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        if body.until is not None and body.until.tzinfo is None:
            raise HTTPException(400, "Give the time with a time zone.")
        backend.pause(state.home, owner, task_id, body.until)
        return {"ok": True}

    @app.post("/api/schedules/{task_id}/resume")
    def resume(task_id: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        backend.resume(state.home, owner, task_id)
        return {"ok": True}

    @app.post("/api/schedules/{task_id}/run")
    def run(task_id: str, owner: Owner, state: Ctx) -> dict[str, str]:
        need(state, "tasks", owner, task_id)
        return {"id": backend.run_once(state.home, owner, task_id)}

    @app.post("/api/schedules/{task_id}/remove")
    def remove(task_id: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        backend.remove_schedule(state.home, owner, task_id)
        return {"ok": True}

    def planned(state: State, owner: str, task_id: str, body: JobEdit) -> Any:
        need(state, "tasks", owner, task_id)
        if state.hosted:
            raise HTTPException(403, "Hosted mode cannot run commands on the server.")
        return backend.plan_job(
            state.home,
            owner,
            task_id,
            run=body.run,
            env=body.env,
            tell=body.tell,
            on_fail=body.if_it_fails,
            timeout_s=body.timeout_s,
        )

    @app.post("/api/schedules/{task_id}/job/preview")
    def job_preview(task_id: str, body: JobEdit, owner: Owner, state: Ctx) -> dict[str, Any]:
        return backend.change_shown(planned(state, owner, task_id, body))

    @app.post("/api/schedules/{task_id}/job")
    def job_change(task_id: str, body: JobChange, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.change_job(state.home, owner, planned(state, owner, task_id, body), body.seen)
        return {"ok": True}

    @app.post("/api/schedules/{task_id}/edit")
    def edit(task_id: str, body: Edit, owner: Owner, state: Ctx) -> dict[str, bool]:
        need(state, "tasks", owner, task_id)
        check_look(state, body.watch)
        if not (body.every or body.watch or body.only_on_change or body.every_time):
            raise HTTPException(400, "Say what to change: the time or what it watches.")
        backend.edit_schedule(
            state.home,
            owner,
            task_id,
            rule=rule_from(body.every, None),
            look=body.watch,
            only_on_change=body.only_on_change,
            every_time=body.every_time,
        )
        return {"ok": True}


def _plain(value: Any) -> Any:
    """Times as text, so that the same words can be put in place as elsewhere."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    return value
