"""The switch over HTTP: `GET` and `POST /api/bots/{id}/code-mode`. The answer is `on`, whether
code mode is `possible` on this computer, and if not `why`, as a sentence for the person. Reading it
looks at files only. Turning it on runs the self-test, and a test that fails leaves it off with the
reason. A hosted server answers 403."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException

from ..connect import rows, site
from ..home import Home
from ..web.deps import Body, Ctx, Owner
from . import switch, where


class Switch(Body):
    on: bool


def _here(home: Home, person: str, bot_id: str) -> None:
    """Someone who may not see the bot gets 404 as everywhere, before anything about the server."""
    rows.bot(home.db.read(), bot_id, person)
    if site.is_hosted(home):
        raise HTTPException(403, where.HOSTED)


def _answer(on: bool) -> dict[str, Any]:
    why = where.unusable()
    return {"on": on, "possible": why is None, "why": why}


def add_routes(app: FastAPI) -> None:
    @app.get("/api/bots/{bot_id}/code-mode")
    def get(bot_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        _here(state.home, owner, bot_id)
        return _answer(switch.enabled(state.home, owner, bot_id))

    @app.post("/api/bots/{bot_id}/code-mode")
    def change(bot_id: str, body: Switch, owner: Owner, state: Ctx) -> dict[str, Any]:
        _here(state.home, owner, bot_id)
        switch.set_enabled(state.home, owner, bot_id, body.on)
        return _answer(body.on)
