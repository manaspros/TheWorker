"""Where the tokens went, over HTTP. The rules are in `core/usage.py` and `core/forecast.py`.

In a hosted server a person sees their own work, and no folder of the server.
"""

from __future__ import annotations

from dataclasses import asdict
from functools import partial
from typing import Any

from fastapi import FastAPI, HTTPException

from ..core import forecast, usage
from . import wording
from .deps import Ctx, Owner


def add_routes(app: FastAPI) -> None:
    @app.get("/api/usage")
    def spent(
        owner: Owner, state: Ctx, days: int = 7, by: str = "purpose", tz: str | None = None
    ) -> dict[str, Any]:
        if state.hosted and by == "folder":
            raise HTTPException(403, "Hosted mode shows no folders of the server.")
        return usage.report(state.home, owner, days=days, by=by, tz=tz)

    @app.get("/api/usage/week")
    def week(owner: Owner, state: Ctx) -> dict[str, Any]:
        found = forecast.week(state.home, owner)
        titles = [p.title for p in found.schedules]
        say = partial(wording.for_page, theirs=lambda: titles)
        return {
            "wont_fit": [say(line) for line in found.wont_fit],
            "uses_most": say(found.uses_most),
            "limits": found.limits,
            "tokens": found.tokens,
            "rests_on": found.rests_on,
            "not_counted": found.not_counted,
            "schedules": [
                asdict(p) | {"days": None, "rests_on": p.rests_on} for p in found.schedules
            ],
        }
