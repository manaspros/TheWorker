"""What was said before, found by its words: `GET /api/record?words=…`, and the names that mean
the same. Only one's own."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Query
from pydantic import Field

from ..context.names import Names
from ..context.place import Reach
from ..context.records import PAGE_TOKENS, Records
from ..core import names
from ..core.errors import CoreError
from ..memory.load import NotAnswered
from .deps import Body, Ctx, Owner, State

Name = Annotated[str, Field(max_length=200)]


class TwoNames(Body):
    name: Name
    other: Name
    folder: Annotated[str, Field(max_length=1000)] | None = None


def add_routes(app: FastAPI, folder_of: Callable[[State, str, str | None], Path]) -> None:
    _name_routes(app, folder_of)

    @app.get("/api/record")
    def record(
        owner: Owner,
        state: Ctx,
        words: Annotated[str, Query(max_length=1_000)] = "",
    ) -> dict[str, Any]:
        try:
            found = Records(state.home.db).search(owner, words, Reach(), limit=PAGE_TOKENS)
        except NotAnswered as error:
            raise CoreError(str(error)) from error
        return {
            "hits": [
                {
                    "at": h.at,
                    "first_at": h.first_at,
                    "times": h.times,
                    "kind": h.kind,
                    "text": h.text,
                    "work": h.work,
                    "title": h.title,
                    "mark": h.mark,
                    "by_program": h.by_program,
                    "found_as": h.found_as,
                }
                for h in found.hits
            ],
            "more": found.more,
            "general": found.general,
            "behind": found.behind,
            "nowhere": found.nowhere,
        }


def _name_routes(app: FastAPI, folder_of: Callable[[State, str, str | None], Path]) -> None:
    @app.get("/api/names")
    def stored(owner: Owner, state: Ctx) -> dict[str, Any]:
        """All pairs, and the folders for which one can be stored. A hosted person has only one."""
        here = [] if state.hosted else [str(state.default_workspace)]
        known = [] if state.hosted else names.folders(state.home, owner)
        return {
            "pairs": [
                {
                    "id": pair.id,
                    "name": pair.name,
                    "other": pair.other,
                    "status": pair.status,
                    "at": pair.at,
                    "folder": None if state.hosted else pair.folder,
                }
                for pair in Names(state.home.db).all(owner)
            ],
            "folders": list(dict.fromkeys([*here, *known])),
        }

    @app.post("/api/names")
    def store(body: TwoNames, owner: Owner, state: Ctx) -> dict[str, str]:
        folder = folder_of(state, owner, body.folder)
        return {"id": names.add(state.home, owner, folder, body.name, body.other)}

    @app.post("/api/names/{pair_id}/yes")
    def agree(pair_id: str, owner: Owner, state: Ctx) -> dict[str, bool]:
        names.yes(state.home, owner, pair_id)
        return {"ok": True}

    @app.post("/api/names/{pair_id}/undo")
    def undo(pair_id: str, owner: Owner, state: Ctx) -> dict[str, Any]:
        """Also where the two names still mean the same, as only that folder was meant."""
        done = names.undo(state.home, owner, pair_id)
        still = [] if state.hosted else sorted({pair.folder for pair in done.still})
        return {"ok": True, "still": still, "joined": done.joined or bool(done.still)}
