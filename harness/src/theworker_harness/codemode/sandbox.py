"""The harness's end of the worker process. What comes back from it is not trusted."""

from __future__ import annotations

import base64
import contextlib
import json
import os
import queue
import subprocess as subprocess  # tests replace its Popen, to fail a start
import sys
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from .worker import LINE

LIMITS: dict[str, Any] = {
    "max_feed_duration_secs": 30.0,  # computing; waiting for a call does not count
    "max_memory": 128 << 20,
    "max_recursion_depth": 200,
    "max_suspensions": 2_000,  # calls are counted by `run`; this also counts name lookups
}
_ANSWER_S = 60.0  # for the next message: computing, and starting up
_SCRIPT = Path(__file__).with_name("worker.py")


class Stopped(Exception):
    """Whoever asked for the next message does not want it any more."""


class SandboxError(Exception):
    """The worker could not run or stopped answering. The text is for the model."""


class Sandbox:
    """One worker for one run of a program, from its start or from a saved state."""

    def __init__(
        self,
        names: Iterable[str],
        *,
        code: str | None = None,
        state: bytes | None = None,
        limits: dict[str, Any] | None = None,
    ) -> None:
        asked: dict[str, Any] = {"names": sorted(names), "limits": limits or LIMITS}
        if state is None:
            asked["code"] = code
        else:
            asked["state"] = base64.b64encode(state).decode()
        self._asked = asked
        self._lines: queue.Queue[str | None] = queue.Queue(maxsize=4)

    def __enter__(self) -> Self:
        windows = sys.platform == "win32"
        root = os.environ.get("SYSTEMROOT", r"C:\Windows") if windows else "/"
        try:
            self._process = self._start(windows, root)
        except OSError:
            raise SandboxError("The interpreter could not be started.") from None
        threading.Thread(target=self._pump, daemon=True).start()
        try:
            self.send(self._asked)
        except SandboxError:
            self.close()
            raise
        return self

    def _start(self, windows: bool, root: str) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            [sys.executable, "-I", str(_SCRIPT)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"SystemRoot": root} if windows else {},
            cwd=root,
            close_fds=True,
            start_new_session=not windows,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    @property
    def pid(self) -> int:
        return self._process.pid

    def send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message).encode() + b"\n"
        if len(line) > LINE:
            raise SandboxError("The program or a result is too large for the interpreter.")
        assert self._process.stdin is not None  # noqa: S101
        try:
            self._process.stdin.write(line)
            self._process.stdin.flush()
        except OSError:
            raise SandboxError("The interpreter stopped.") from None

    def receive(self, stopped: Callable[[], bool] | None = None) -> dict[str, Any]:
        """The next message: `call`, `state`, `done` or `failed`. `stopped` is asked meanwhile."""
        deadline = time.monotonic() + _ANSWER_S
        while True:
            try:
                line = self._lines.get(timeout=0.1)
                break
            except queue.Empty:
                if stopped is not None and stopped():
                    self.close()
                    raise Stopped from None
                if time.monotonic() >= deadline:
                    self.close()
                    raise SandboxError("The interpreter took too long and was stopped.") from None
        if line is None:
            raise SandboxError("The interpreter stopped, perhaps at its memory limit.")
        try:
            message = json.loads(line)
            if message["t"] not in ("call", "state", "done", "failed"):
                raise ValueError
        except (ValueError, TypeError, KeyError, RecursionError):
            self.close()
            raise SandboxError("The interpreter sent something unreadable.") from None
        return dict(message)

    def close(self) -> None:
        with contextlib.suppress(OSError):
            if sys.platform != "win32":
                import signal

                if self._process.poll() is None:
                    os.killpg(self._process.pid, signal.SIGKILL)
            self._process.kill()
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            if self._process.stdin:
                self._process.stdin.close()
            self._process.wait(10)

    def _pump(self) -> None:
        assert self._process.stdout is not None  # noqa: S101
        with contextlib.suppress(OSError, ValueError):
            while True:
                line = self._process.stdout.readline(LINE)
                if not line.endswith(b"\n"):
                    break
                self._lines.put(line.decode("utf-8", "replace"))
        self._lines.put(None)
