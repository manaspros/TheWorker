"""Questions about a task: `GET` and `POST /api/tasks/{id}/asks`. The task never hears of them.

The page asks as the person who is signed in, and only about tasks. The person's own Claude Code
and Codex sessions are not reachable from here.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI, Request
from pydantic import Field

from ..core import answering, asking, asks, notices
from ..core.asking import Asker
from ..core.asks import Ask
from ..core.errors import Refused
from ..home import Home
from ..types import Engine
from . import wording
from .connect_routes import later
from .deps import Body, Ctx, Owner, State, need


class Question(Body):
    question: str = Field(min_length=1, max_length=asking.MAX_CHARS)


class Pair(Body):
    of: str = Field(min_length=1, max_length=200)
    to: str = Field(min_length=1, max_length=200)


def told(
    home: Home, owner: str, about: notices.About = "ask", *, folders: bool = False
) -> list[dict[str, Any]]:
    """What an agent says that another one must know, or proposes as a name, newest first."""
    return [
        {
            "seq": n.seq,
            "at": n.at,
            "about": n.about,
            "text": wording.for_page(n.text, lambda n=n: [n.theirs])  # type: ignore[misc]
            + wording.in_folder(n.folder if folders else ""),
        }
        for n in notices.recent(home, owner, about=about)
    ]


def _shown(state: State, ask: Ask) -> dict[str, Any]:
    title = None
    if ask.task_id is not None:
        query = "SELECT title FROM tasks WHERE id = ? AND owner = ?"
        row = state.home.db.read().execute(query, (ask.task_id, ask.owner)).fetchone()
        title = row["title"] if row else None
    lost = ask.ended_at is None and not ask.open
    return {
        "id": ask.id,
        "by": ask.asked_by,
        "by_task": title,
        "question": ask.question,
        "way": ask.way,
        "status": "failed" if lost else ask.status,
        "open": ask.open,
        "text": ask.answer.get("text", ""),
        "why": "The answer was cut off." if lost else ask.answer.get("why", ""),
        "quotes": ask.answer.get("quotes", []),
        "dropped": ask.answer.get("dropped", 0),
        "changed": ask.answer.get("changed", []),
        "pair": None if state.hosted else ask.answer.get("pair"),
        "step": ask.step,
        "step_at": ask.step_at,
        "used_model": ask.engine is not None,
        "cost_microusd": ask.cost_microusd,
        "created_at": ask.created_at,
    }


def add_routes(app: FastAPI) -> None:
    @app.get("/api/tasks/{task_id}/asks")
    def earlier(task_id: str, owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        need(state, "tasks", owner, task_id)
        return [_shown(state, ask) for ask in asks.about(state.home, owner, task_id)]

    @app.post("/api/tasks/{task_id}/asks")
    async def ask(
        task_id: str, body: Question, request: Request, owner: Owner, state: Ctx
    ) -> dict[str, str]:
        """The answer comes later, into the list."""
        need(state, "tasks", owner, task_id)
        question = asking.plain(body.question)
        if not question:
            raise Refused("Write a question.")
        asker = Asker(owner, "person")
        other = await asyncio.to_thread(asking.open_task, state.home, asker, task_id)
        ask_id, known = await asyncio.to_thread(
            answering.put, state.home, asker, other, question, asks.AT_ONCE
        )
        if not known:

            def engines() -> dict[str, Engine]:
                able = {found.name for found in state.capabilities() if found.available}
                return {name: e for name, e in state.engines.items() if name in able}

            work = answering.answer(
                state.home, ask_id, asker, other, question, engines, answering.the_person
            )
            later(request.app, work)
        return {"id": ask_id}


def add_local_routes(app: FastAPI) -> None:
    @app.post("/api/ask-pairs")
    def allow(body: Pair, owner: Owner, state: Ctx) -> dict[str, bool]:
        """What agents of one provider said may be read by another. The command takes it back."""
        asks.allow(state.home, owner, body.of, body.to, True)
        return {"ok": True}
