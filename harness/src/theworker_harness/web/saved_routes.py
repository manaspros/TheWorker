"""Schedules, Saved work: the scripts that do a job without a model, and the yes for them.

The rules are in core/saved.py, which the command line uses too. Only a local server has these
routes: a saved script runs commands on this computer, as its owner (R11).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import FastAPI
from pydantic import Field

from . import backend
from .deps import Body, Ctx, Owner


class Yes(Body):
    digest: Annotated[str, Field(min_length=64, max_length=71)]


def add_routes(app: FastAPI) -> None:
    @app.get("/api/saved")
    def saved_work(owner: Owner, state: Ctx) -> dict[str, Any]:
        return backend.saved_jobs(state.home)

    @app.get("/api/saved/{key}")
    def saved_card(key: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        return backend.saved_card(state.home, key)

    @app.post("/api/saved/{key}/yes")
    def saved_yes(key: str, body: Yes, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.saved_yes(state.home, key, body.digest)
        return {"ok": True}

    @app.post("/api/saved/{key}/no")
    def saved_no(key: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.saved_no(state.home, key)
        return {"ok": True}

    @app.post("/api/saved/{key}/off")
    def saved_off(key: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        backend.saved_off(state.home, key)
        return {"ok": True}
