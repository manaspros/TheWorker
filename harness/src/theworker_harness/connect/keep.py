"""What stays open for the length of one run, such as a program that serves tools.

Each is held by a task of its own, because what was opened in a task has to be closed there. It is
closed when the run ends, or as soon as it may no longer be used.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

LOOK_S = 2.0  # how soon something that may not go on is ended


class _Held[T]:
    def __init__(
        self, open_: Callable[[], AbstractAsyncContextManager[T]], alive: Callable[[T], bool]
    ) -> None:
        self.ready: asyncio.Future[T] = asyncio.get_running_loop().create_future()
        self.over = False
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._own(open_, alive))

    async def _own(
        self, open_: Callable[[], AbstractAsyncContextManager[T]], alive: Callable[[T], bool]
    ) -> None:
        try:
            async with open_() as opened:
                if not self.ready.done():
                    self.ready.set_result(opened)
                while not self._stop.is_set() and alive(opened):
                    try:
                        await asyncio.wait_for(self._stop.wait(), LOOK_S)
                    except TimeoutError:
                        continue
        except Exception as error:
            if not self.ready.done():
                self.ready.set_exception(error)
        finally:
            self.over = True
            if not self.ready.done():
                self.ready.cancel()

    async def close(self) -> None:
        self._stop.set()
        if not self.ready.done():
            self._task.cancel()  # it is still being opened
        await asyncio.gather(self._task, return_exceptions=True)
        if self.ready.done() and not self.ready.cancelled():
            self.ready.exception()  # looked at, so asyncio does not complain that nobody did


class _Run:
    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.held: dict[str, _Held[Any]] = {}


_RUNS: dict[str, _Run] = {}


@asynccontextmanager
async def run(run_id: str) -> AsyncIterator[None]:
    """Everything that `use` opens for this run is closed at the end, also when it is cancelled."""
    _RUNS[run_id] = _Run()
    try:
        yield
    finally:
        found = _RUNS.pop(run_id).held.values()
        closing = asyncio.gather(*(h.close() for h in found), return_exceptions=True)
        try:
            await asyncio.shield(closing)
        except asyncio.CancelledError:
            await closing
            raise


@asynccontextmanager
async def use[T](
    run_id: str | None,
    key: str,
    open_: Callable[[], AbstractAsyncContextManager[T]],
    alive: Callable[[T], bool],
) -> AsyncIterator[T]:
    """The one that this run has open under `key`, or a new one. Outside of a run, or in another
    event loop than the run's, it is opened for this use alone."""
    mine = _RUNS.get(run_id or "")
    if mine is None or mine.loop is not asyncio.get_running_loop():
        async with open_() as opened:
            yield opened
        return
    held: _Held[T] | None = mine.held.get(key)
    if held is None or held.over or (held.ready.done() and not _good(held, alive)):
        if held is not None:
            await held.close()
        held = mine.held[key] = _Held(open_, alive)
    yield await asyncio.shield(held.ready)


def _good[T](held: _Held[T], alive: Callable[[T], bool]) -> bool:
    if held.ready.cancelled() or held.ready.exception() is not None:
        return False
    return alive(held.ready.result())
