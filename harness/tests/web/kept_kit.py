"""An engine whose provider can be switched off, for the web tests of kept messages."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from theworker_harness.types import (
    Capabilities,
    EngineEvent,
    Finished,
    RunRequest,
    Started,
    TextDelta,
    Usage,
)


class Provider:
    """Refuses with `why`, answers when it is None, and waits while `held` is set."""

    def __init__(self, why: str | None = "down") -> None:
        self.name = "fake"
        self.why = why
        self.held = False
        self.requests: list[RunRequest] = []

    def probe(self) -> Capabilities:
        return Capabilities("fake", True, version="1")

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        yield Started(session_id="s", model="fake-model")
        while self.held:
            await asyncio.sleep(0.02)
        if self.why:
            yield Finished("error", "", Usage(), 0, None, "no route", stopped=self.why)  # type: ignore[arg-type]
            return
        yield TextDelta("The answer to what you wrote.")
        yield Finished("ok", "The answer to what you wrote.", Usage(10, 0, 5))
