"""Accounts of a hosted server, for its admin."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request

from . import auth, backend
from .connect_routes import later
from .deps import Ctx, Owner, State


def _admin_only(state: State, owner: str) -> None:
    if not state.hosted or owner != auth.server_admin(state.home):
        raise HTTPException(404, "There is nothing at this address.")


def add_routes(app: FastAPI) -> None:
    @app.get("/api/people")
    def people(owner: Owner, state: Ctx) -> list[dict[str, Any]]:
        _admin_only(state, owner)
        return [
            {"id": person, "name": name, "disabled": off, "you": person == owner}
            for person, name, off in auth.accounts(state.home)
        ]

    @app.post("/api/people/{person}/disable")
    async def disable(person: str, request: Request, owner: Owner, state: Ctx) -> dict[str, bool]:
        _admin_only(state, owner)
        if person == owner:
            raise HTTPException(
                409, "You are this server's admin. Without your account nobody could manage it."
            )
        if person not in {found for found, _, _ in auth.accounts(state.home)}:
            raise HTTPException(404, "There is no such account.")
        backend.disable_person(state.home, person)
        later(request.app, backend.revoke_ended(state.home))
        return {"ok": True}
