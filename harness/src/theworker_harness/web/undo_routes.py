"""Put back what a task or a reply changed in its folder, from its page (docs/UNDO.md).

Local only: these routes do not exist on a hosted server (R11). The person sees the same preview as
at the command line, and confirms exactly what they saw.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Query

from ..core import pictures, undo
from ..core.errors import CoreError
from .deps import Body, Ctx, Owner, Short, State, need

Id = Annotated[str, Query(max_length=200)]
Kind = Literal["undo", "redo"]


class Put(Body):
    id: Short
    kind: Kind = "undo"
    seen: Short  # the preview that the person confirmed
    also_changed: bool = False


def _need(state: State, owner: str, ident: str) -> None:
    need(state, "chats" if ident.startswith("chat_") else "tasks", owner, ident)


def _plan(state: State, ident: str, kind: Kind) -> undo.Plan:
    undo.recover(state.home)
    return undo.plan(state.home, ident=ident, kind=kind)


def add_routes(app: FastAPI) -> None:
    @app.get("/api/undo/said")
    def said(owner: Owner, state: Ctx, id: Id) -> list[dict[str, Any]]:
        """That files were put back, or that there is no picture of a run."""
        _need(state, owner, id)
        column = "chat_id" if id.startswith("chat_") else "task_id"
        rows = state.home.db.read().execute(
            f"SELECT seq, at, type, data FROM events WHERE owner = ? AND {column} = ?"  # noqa: S608
            " AND type IN (?, ?) ORDER BY seq DESC LIMIT 10",
            (owner, id, undo.RESTORED, pictures.NONE),
        )
        return [
            {"at": r["at"], "text": json.loads(r["data"])["text"], "kind": r["type"]} for r in rows
        ]

    @app.get("/api/undo")
    def preview(owner: Owner, state: Ctx, id: Id, kind: Kind = "undo") -> dict[str, Any]:
        _need(state, owner, id)
        try:
            made = _plan(state, id, kind)
        except CoreError as error:
            return {"why": str(error)}
        return {
            "folder": str(made.folder),
            "seen": made.digest,
            "busy": undo.busy(state.home, made.folder),
            "notes": list(made.notes),
            "changes": [
                {"name": c.name, "action": c.action, "conflict": c.conflict, "forced": c.forced}
                for c in made.changes
            ],
        }

    @app.get("/api/undo/diff")
    def diff(
        owner: Owner,
        state: Ctx,
        id: Id,
        name: Annotated[str, Query(max_length=4_000)],
        kind: Kind = "undo",
    ) -> dict[str, str]:
        _need(state, owner, id)
        return {"diff": undo.diff(_plan(state, id, kind), name)}

    @app.post("/api/undo")
    def put(body: Put, owner: Owner, state: Ctx) -> dict[str, Any]:
        _need(state, owner, body.id)
        made = _plan(state, body.id, body.kind)
        if made.digest != body.seen:
            raise undo.Stale("The folder has changed since you looked. Look again.")
        result = undo.apply(state.home, owner, made, also_changed=body.also_changed)
        return {"changed": result.changed, "left": result.left}
