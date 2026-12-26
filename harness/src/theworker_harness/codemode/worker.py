"""The process that runs one program. Started by `sandbox` as a script, with an empty environment.

It gets the program or its saved state on stdin and hands every call back on stdout. It imports
nothing of the harness and is told no path, key or name of the computer. Monty runs the program in a
process of its own under this one. This step between them is there because on Windows a child gets
every handle that its parent marks for inheritance, and the harness cannot vouch for its own.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import sysconfig
import threading
import time
from pathlib import Path
from typing import Any

import pydantic_monty

LINE = 16_000_000  # the longest message in either direction
PRINTED = 256_000  # bytes a program may print before it is stopped
_STATE = 8_000_000  # a saved state that is larger does not fit in a message
_ARGS = 1_000_000  # the longest arguments of one call
_MEMORY = 768 << 20  # for this process and the interpreter's together, as the system counts it


def binary() -> Path:
    """The interpreter, where installing the package puts it."""
    return Path(sysconfig.get_path("scripts")) / ("monty.exe" if os.name == "nt" else "monty")


def main() -> None:
    _close_in()
    asked = _read()
    threading.Thread(target=_end_with_the_harness, daemon=True).start()
    with pydantic_monty.Monty(
        binary_path=binary(), request_timeout=40, max_processes=1, max_checkouts_per_worker=None
    ) as pool:
        _run(pool, asked)


def _run(pool: Any, asked: dict[str, Any]) -> None:
    with pool.checkout(limits=asked["limits"], os_policy={"sleep": "zero"}) as session:
        out = pydantic_monty.CollectString(max_bytes=PRINTED)
        try:
            _drive(session, asked, out)
        except pydantic_monty.MontyError as error:
            _send({"t": "failed", "error": _cut(str(error), 4_000), "printed": out.output})


def _drive(session: Any, asked: dict[str, Any], out: Any) -> None:
    names = frozenset(asked["names"])
    if "state" in asked:
        state = base64.b64decode(asked["state"])
        step = session.load_snapshot(state, print_callback=out)
    else:
        step = session.feed_start(asked["code"], print_callback=out)
    while not isinstance(step, pydantic_monty.MontyComplete):
        if isinstance(step, pydantic_monty.NameLookupSnapshot):
            name = step.variable_name
            step = step.resume(value=_stub(name)) if name in names else step.resume()
        elif not isinstance(step, pydantic_monty.FunctionSnapshot):
            _send({"t": "failed", "error": "This kind of waiting is not supported.", "printed": ""})
            return
        elif step.is_os_function:
            # Files, environment, sleeping, imports from disk: none of it is answered.
            step = step.resume_not_handled()
        elif step.object_id is not None or step.function_name not in names:
            step = step.resume(_raise("NameError", f"name {step.function_name!r} is not defined"))
        else:
            step = _call(step, out)
            if step is None:
                return
    try:
        value = None if step.output is None else repr(step.output)
    except (ValueError, RecursionError, MemoryError, pydantic_monty.MontyError):
        value = "<a value that cannot be shown>"
    value = None if value is None else _cut(value, PRINTED)
    _send({"t": "done", "value": value, "printed": out.output})


def _call(step: Any, out: Any) -> Any:
    """Hand one call to the harness. None: it has the saved state, or wants no more."""
    try:
        line = json.dumps(
            {
                "t": "call",
                "name": step.function_name,
                "args": list(step.args),
                "kwargs": step.kwargs,
            },
            allow_nan=False,
        )
        if len(line) > _ARGS:
            raise ValueError("too long")
    except (TypeError, ValueError, RecursionError, OverflowError):
        why = "The arguments must be plain JSON values of a moderate size."
        return step.resume(_raise("TypeError", why))
    print(line, flush=True)
    answer = _read()
    if "return" in answer:
        return step.resume({"return_value": answer["return"]})
    if "raise" in answer:
        return step.resume(_raise("RuntimeError", answer["raise"]))
    if answer.get("dump"):
        state = step.dump()
        if len(state) > _STATE:
            _send({"t": "failed", "error": "The program holds too much to be saved.",
                   "printed": out.output})  # fmt: skip
        else:
            _send({"t": "state", "state": base64.b64encode(state).decode(), "printed": out.output})
    return None


def _stub(name: str) -> Any:
    def tool(*args: Any, **kwargs: Any) -> None:
        return None

    tool.__name__ = name
    return tool


def _raise(kind: str, message: str) -> Any:
    return {"exc_type": kind, "message": _cut(str(message), 4_000)}


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else text[:most] + " [cut]"


def _send(message: dict[str, Any]) -> None:
    print(json.dumps(message), flush=True)


def _read() -> Any:
    line = sys.stdin.readline(LINE)
    if not line.endswith("\n"):
        sys.exit(1)  # the harness is gone
    return json.loads(line)


def _end_with_the_harness() -> None:
    """A program that computes never reads or writes, so it would not notice. This looks whether
    the harness still holds its end of the pipe, without reading from it. Ending this process
    ends the interpreter below."""
    if sys.platform == "win32":
        import ctypes
        import msvcrt

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        pipe = ctypes.c_void_p(msvcrt.get_osfhandle(0))
        while kernel.PeekNamedPipe(pipe, None, 0, None, None, None):
            time.sleep(0.2)
    else:
        import select

        watch = select.poll()
        watch.register(0, 0)  # a hang-up is reported whatever was asked for
        while not watch.poll(200):
            pass
    os._exit(1)


def _close_in() -> None:
    """Before anything untrusted: the interpreter below gets none of our handles, cannot start
    programs of its own, is bounded by the system too, and dies with us."""
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CPU, (120, 120))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        return

    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = (
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        )

    class Extended(ctypes.Structure):
        _fields_ = (
            ("BasicLimitInformation", Basic),
            ("IoInfo", ctypes.c_ulonglong * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        )

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.SetHandleInformation.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.SetInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    )
    for number in (-10, -11, -12):  # stdin, stdout, stderr
        kernel.SetHandleInformation(kernel.GetStdHandle(number), 1, 0)  # not inheritable
    limits = Extended()
    # Kill all on close, this many processes, this much memory together.
    limits.BasicLimitInformation.LimitFlags = 0x2000 | 0x8 | 0x200
    limits.BasicLimitInformation.ActiveProcessLimit = 2
    limits.JobMemoryLimit = _MEMORY
    job = kernel.CreateJobObjectW(None, None)  # held until this process ends, never closed
    if not (
        job
        and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())
    ):
        sys.exit(f"could not bound the worker (Windows error {ctypes.get_last_error()})")


if __name__ == "__main__":
    main()
