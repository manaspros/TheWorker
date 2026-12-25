"""An event loop that does not wait: when nothing is left to do, it goes on to the next timer.

The real harness loop can then live through a day in minutes, with its own waits, leases and
retries, and nothing in it has to be replaced. While a thread works, the loop's time runs like a
clock on the wall, because the thread may be waiting for something that a timer has to do.

It cannot see child processes, so whatever runs in it must not start any.
"""

from __future__ import annotations

import asyncio
import selectors
import time
from asyncio import Future
from collections.abc import Callable
from typing import Any

_LOOK_S = 0.02  # how long to wait for a thread before the timers are looked at again


class SkipLoop(asyncio.SelectorEventLoop):
    def __init__(self, start_s: float = 0.0) -> None:
        self.now_s = start_s
        self.in_threads = 0
        super().__init__(_Selector(self))

    def time(self) -> float:
        return self.now_s

    def run_in_executor(  # type: ignore[override]
        self, executor: Any, func: Callable[..., Any], *args: Any
    ) -> Future[Any]:
        work: Future[Any] = super().run_in_executor(executor, func, *args)
        self.in_threads += 1
        work.add_done_callback(self._returned)
        return work

    def _returned(self, _: Future[Any]) -> None:
        self.in_threads -= 1


class _Selector(selectors.DefaultSelector):
    def __init__(self, loop: SkipLoop) -> None:
        super().__init__()
        self._loop = loop

    def select(self, timeout: float | None = None) -> list[Any]:
        if timeout is not None and timeout <= 0:
            return list(super().select(0))
        if self._loop.in_threads or timeout is None:
            began = time.perf_counter()
            ready = list(super().select(_LOOK_S if timeout is None else min(timeout, _LOOK_S)))
            self._loop.now_s += time.perf_counter() - began
            return ready
        ready = list(super().select(0))
        if not ready:
            self._loop.now_s += timeout
        return ready
