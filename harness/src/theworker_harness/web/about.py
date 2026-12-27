"""What a server says about itself before a sign-in, so that a desktop app can tell whether an
address leads to a TheWorker server that it can work with. It proves nothing: anybody can answer
like this. So the app gives a server no more trust for the right answer."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from .deps import Ctx

# What the page and the app expect from each other. Raise it only when an older app can no longer
# show this page. `desktop/src/places.ts` holds the numbers that an app knows.
SPEAKS = 1


def add_routes(app: FastAPI) -> None:
    @app.get("/api/about")
    def about(state: Ctx) -> dict[str, Any]:
        return {"what": "theworker", "speaks": SPEAKS, "hosted": state.hosted}
