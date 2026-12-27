"""What was said before, found by its words: `GET /api/record?words=…`. Only one's own."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import FastAPI, Query
from pydantic import Field

from ..context.place import Reach
from ..context.records import PAGE_TOKENS, Records
from .deps import Ctx, Owner

Name = Annotated[str, Field(max_length=200)]


def add_routes(app: FastAPI) -> None:
    @app.get("/api/record")
    def record(
        owner: Owner,
        state: Ctx,
        words: Annotated[str, Query(max_length=1_000)] = "",
        also: Annotated[list[Name], Query(max_length=20)] = [],  # noqa: B006  (never changed)
    ) -> dict[str, Any]:
        found = Records(state.home.db).search(owner, words, Reach(), others=also, limit=PAGE_TOKENS)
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
            "names_left": found.names_left,
        }
