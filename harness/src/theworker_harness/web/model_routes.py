"""Settings, Models: what each model did here, and trying a cheaper one first.

The rules are in core, which the command line uses too. Only a local server has these routes: models
are chosen for this computer, by the person at it.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from . import backend
from .deps import Body, Ctx, Owner


class Decision(Body):
    yes: bool


def add_routes(app: FastAPI) -> None:
    @app.get("/api/models")
    def models(owner: Owner, state: Ctx) -> dict[str, Any]:
        return backend.models_page(state.home, owner)

    @app.post("/api/models/{choice_id}")
    def decide(choice_id: str, body: Decision, owner: Owner, state: Ctx) -> dict[str, Any]:
        usable = [found.name for found in state.capabilities() if found.available]
        backend.decide_model(state.home, owner, choice_id, body.yes, usable)
        return backend.models_page(state.home, owner)

    @app.post("/api/models/{choice_id}/stop")
    def stop(choice_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        backend.stop_model(state.home, owner, choice_id)
        return backend.models_page(state.home, owner)
