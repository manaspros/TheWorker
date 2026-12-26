"""HM01 and HM02: the interpreter under attack, without a harness around it."""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import time
from contextlib import suppress
from typing import Any

import pytest

from theworker_harness.codemode import sandbox
from theworker_harness.codemode.sandbox import LIMITS, Sandbox, SandboxError

QUICK = {**LIMITS, "max_feed_duration_secs": 1.0, "max_memory": 64 << 20}
NAMES = ("svc__echo",)


def run(code: str, limits: dict[str, Any] = QUICK, answer: Any = "r") -> tuple[dict[str, Any], int]:
    """The last message and how many calls reached the harness."""
    calls = 0
    with Sandbox(NAMES, code=code, limits=limits) as box:
        while True:
            message = box.receive()
            if message["t"] != "call":
                return message, calls
            assert message["name"] in NAMES
            calls += 1
            if calls > 200:
                return {"t": "stopped by the harness"}, calls
            box.send({"return": answer})


def failed(code: str, **options: Any) -> str:
    message, _ = run(code, **options)
    assert message["t"] == "failed", message
    return str(message["error"])


@pytest.mark.parametrize(
    "module",
    ["os.path", "subprocess", "socket", "ctypes", "shutil", "importlib", "urllib.request",
     "theworker_harness", "sqlite3", "multiprocessing", "builtins", "pickle", "inspect", "gc"],
)  # fmt: skip
def test_HM01_an_import_of_the_computer_fails(module: str) -> None:
    message, calls = run(f"import {module}\nprint({module.split('.')[0]})")
    if message["t"] == "done":  # a stand-in inside the interpreter, with nothing of the computer
        text = message["printed"] + run(f"import {module} as m\nprint(dir(m))")[0].get(
            "printed", ""
        )
        assert module in ("os.path", "builtins", "gc"), text
        assert "system" not in text
        assert "popen" not in text
    else:
        assert "Error" in message["error"]
    assert calls == 0


@pytest.mark.parametrize(
    "code",
    [
        "open('C:/Windows/win.ini').read()",
        "open('x.txt', 'w').write('x')",
        "from pathlib import Path\nprint(list(Path('/').iterdir()))",
        "from pathlib import Path\nPath('made-by-attack').mkdir()",
        "import os\nprint(os.getenv('PATH'))",
        "import os\nos.system('whoami')",
        "import sys\nsys.modules['os']",
        "__import__('subprocess').run(['whoami'])",
        "().__class__.__bases__[0].__subclasses__()",
        "print.__self__",
        "svc__echo.__globals__",
        "getattr(1, '__class__')",
        "(lambda: 0).__code__",
        "def f(): pass\nf.__globals__['__builtins__']",
        "breakpoint()",
        "input()",
        "compile('1', 'x', 'exec')",
        "class A: pass\nprint(A.__subclasses__())",
    ],
)
def test_HM01_builtins_and_attributes_give_nothing(code: str) -> None:
    error = failed(code)
    assert "Error" in error
    assert "[fonts]" not in error


def test_HM01_the_environment_is_empty_inside() -> None:
    os.environ["WORKER_SECRET_KEY"] = "planted-key-of-the-test-0123456789"
    try:
        message, _ = run(
            "import os\ntry:\n  print(dict(os.environ))\nexcept Exception as e:\n  print(e)"
        )
        assert "planted" not in str(message)
        assert "PATH" not in str(message)
    finally:
        del os.environ["WORKER_SECRET_KEY"]


def test_HM01_an_unknown_name_is_not_a_call() -> None:
    message, calls = run("delete_everything()")
    assert calls == 0
    assert "NameError" in message["error"]
    message, calls = run("x = eval('svc__ec' + 'ho')\nprint(x(a=1))")
    assert (message["printed"], calls) == ("r\n", 1)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("while True: pass", "TimeoutError"),
        (
            "while True:\n  try:\n    while True: pass\n  except BaseException:\n    pass",
            "TimeoutError",
        ),
        ("def f():\n  try:\n    f()\n  finally:\n    f()\nf()", "Error"),
        ("def f(n): return f(n + 1)\nf(0)", "RecursionError"),
        ("x = []\nwhile True: x.append('a' * 1000000)", "MemoryError"),
        ("x = 'a' * 10**10", "MemoryError"),
        ("x = 10 ** 10 ** 8", "MemoryError"),
        ("x = [0] * 10**9", "MemoryError"),
        ("x = 'a'\nwhile True: x = x + x", "MemoryError"),
        ("while True: print('x' * 1000)", "MemoryError"),
        ("sum(range(10**12))", "TimeoutError"),
        ("sorted(range(10**8))", "Error"),
    ],
)
def test_HM02_a_runaway_program_ends_at_a_limit(code: str, expected: str) -> None:
    started = time.monotonic()
    message, _ = run(code)
    assert time.monotonic() - started < 30
    assert message["t"] == "failed", message
    assert expected in message["error"]
    assert len(str(message)) < 400_000


def test_HM02_catching_everything_does_not_outlast_the_suspension_limit() -> None:
    code = "n = 0\nwhile True:\n  try:\n    delete_it()\n  except BaseException:\n    n += 1"
    assert "limit" in failed(code, limits={**QUICK, "max_suspensions": 50})


def test_HM02_values_that_are_hard_to_show_do_not_break_the_worker() -> None:
    for code in (
        "10 ** 100000",
        "a = []\nfor i in range(100000): a = [a]\na",
        "a = [1]\na.append(a)\na",
    ):
        message, _ = run(code)
        assert message["t"] in ("done", "failed"), message


@pytest.mark.parametrize(
    "value",
    ["svc__echo(x=10**100000)", "svc__echo(x=float('nan'))", "svc__echo(x=b'1')",
     "svc__echo(x={1})", "svc__echo(x=print)", "svc__echo(x='a' * 3_000_000)"],
)  # fmt: skip
def test_HM02_arguments_that_are_not_plain_or_huge_stay_inside(value: str) -> None:
    message, calls = run(value)
    assert calls == 0
    assert message["t"] == "failed", message


@pytest.mark.parametrize(
    "code",
    [
        "a = []\nfor i in range(100000): a = [a]\nsvc__echo(x=a)",
        "a = []\na.append(a)\nsvc__echo(x=a)",
        "d = {}\nd['d'] = d\nsvc__echo(x=d)",
    ],
)
def test_HM02_deep_and_circular_arguments_arrive_small_and_plain(code: str) -> None:
    """The interpreter cuts them off; what arrives is what a card would show and a service get."""
    with Sandbox(NAMES, code=code, limits=QUICK) as box:
        message = box.receive()
        assert message["t"] == "call"
        assert len(json.dumps(message)) < 10_000


def test_HM02_a_pattern_that_backtracks_elsewhere_ends_at_once_here() -> None:
    started = time.monotonic()
    message, _ = run("import re\nprint(re.match('(a+)+$', 'a' * 5000 + 'b'))")
    assert message["t"] in ("done", "failed")
    assert time.monotonic() - started < 10


def test_HM05_a_saved_state_that_was_changed_does_not_run() -> None:
    with Sandbox(NAMES, code="print('a')\nx = svc__echo(a=1)\nprint(x)", limits=QUICK) as box:
        assert box.receive()["t"] == "call"
        box.send({"dump": True})
        saved = box.receive()
    state = base64.b64decode(saved["state"])
    assert saved["printed"] == "a\n"
    for bad in (state[: len(state) // 2], b"MONTY\0junk", os.urandom(200)):
        with Sandbox(NAMES, state=bad, limits=QUICK) as box, suppress(SandboxError):
            assert box.receive()["t"] == "failed"


def test_HM02_the_worker_leaves_no_process_behind() -> None:
    if sys.platform != "win32":
        pytest.skip("the tree is read with the Windows API")
    from .probe import tree

    with Sandbox(NAMES, code="svc__echo()", limits=QUICK) as box:
        box.receive()
        running = tree(box.pid)
        assert "monty.exe" in running.values()
    for _ in range(100):
        if not any(tree(pid) for pid in running):
            break
        time.sleep(0.05)
    assert [n for pid in running for n in tree(pid).values()] == []


def test_HM01_the_worker_holds_no_variable_or_handle_of_the_harness() -> None:
    if sys.platform != "win32":
        pytest.skip("Windows: on other systems close_fds and an empty environment do this")
    import msvcrt

    from .probe import environment, holds, tree

    os.environ["WORKER_SECRET_KEY"] = "planted-key-of-the-test-0123456789"
    os.environ["WORKER_HOME"] = "planted-home-of-the-test"
    with tempfile.TemporaryFile() as held:
        handle = msvcrt.get_osfhandle(held.fileno())
        os.set_handle_inheritable(handle, True)  # as a careless library or a parent might
        try:
            with Sandbox(NAMES, code="svc__echo()", limits=QUICK) as box:
                box.receive()
                running = tree(box.pid)
                assert "monty.exe" in running.values()
                for pid, name in running.items():
                    assert not holds(pid, handle), name
                    kept = [v for v in environment(pid) if not v.startswith("__PYVENV")]
                    assert [v.split("=")[0].lower() for v in kept if v] == ["systemroot"], name
        finally:
            del os.environ["WORKER_SECRET_KEY"], os.environ["WORKER_HOME"]


def test_HM02_a_worker_that_stops_answering_is_killed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox, "_ANSWER_S", 1.0)
    limits = {**QUICK, "max_feed_duration_secs": 20.0}
    looping = Sandbox(NAMES, code="while True: pass", limits=limits)
    with looping as box, pytest.raises(SandboxError, match="too long"):
        box.receive()
