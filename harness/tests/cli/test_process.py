"""What needs a process of its own or a whole session: the console, chat, the demo and help."""

from __future__ import annotations

import argparse
import os
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from cli_support import PYTHON, Run, run_module, writes

from theworker_harness.home import Home
from theworker_harness.types import EngineEvent, TextDelta

pytest_plugins = ("cli_fixtures",)


def test_a_console_that_is_not_utf8_never_crashes(cli: Run, home: Home, workspace: Path) -> None:
    done = run_module(home.path, workspace, "do", "नमस्ते → ✓", "--detach", PYTHONIOENCODING="ascii")
    assert done.returncode == 4, done.stderr
    listed = run_module(home.path, workspace, "tasks", PYTHONIOENCODING="cp1252")
    assert listed.returncode == 0, listed.stderr
    assert b"?" in listed.stdout
    assert b"Traceback" not in done.stderr + listed.stderr


def test_engine_text_cannot_move_the_cursor() -> None:
    from theworker_harness.cli.output import clean

    assert clean("a\x1b[2Jb\x1b]0;title\x07c\rd\te\n") == "abcd\te\n"


def test_chat_streams_replies_and_slash_commands_work(
    cli: Run, home: Home, workspace: Path
) -> None:
    done = run_module(
        home.path, workspace, stdin="hello\n/engine\n/tasks\n/nope\n/quit\n", NO_COLOR="1"
    )

    out = done.stdout.decode()
    assert done.returncode == 0, done.stderr
    assert "All done." in out
    assert "Using: auto" in out
    assert "No unfinished tasks." in out
    assert "There is no /nope." in out


def test_help_is_quick_because_heavy_modules_are_not_imported(tmp_path: Path) -> None:
    code = (
        "import sys\nfrom theworker_harness.cli.main import main\n"
        "try:\n    main(['--help'])\nexcept SystemExit:\n    pass\n"
        "heavy = {'pydantic', 'asyncio', 'sqlite3', 'httpx', 'fastapi', 'uvicorn', 'mcp', 'yaml'}\n"
        "print('LOADED', sorted(heavy & set(sys.modules)))\n"
    )

    done = subprocess.run(
        [PYTHON, "-c", code], capture_output=True, text=True, timeout=60, cwd=tmp_path
    )

    assert "LOADED []" in done.stdout, done.stdout + done.stderr


def test_every_command_has_help_with_an_example() -> None:
    from theworker_harness.cli.main import build_parser

    def walk(parser: argparse.ArgumentParser, path: str) -> None:
        for action in parser._actions:
            if hasattr(action, "choices") and isinstance(action.choices, dict):
                for name, child in action.choices.items():
                    assert "example:" in (child.epilog or ""), f"{path} {name}"
                    child.format_help()
                    walk(child, f"{path} {name}")

    walk(build_parser(), "worker")


def test_HI01_the_demo_runs_with_no_key_and_no_network(tmp_path: Path) -> None:
    guard = """
import socket, sys
real = socket.socket.connect
def connect(self, address):
    if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1"):
        raise AssertionError(f"the demo went to the network: {address}")
    return real(self, address)
def lookup(*args, **kwargs):
    raise AssertionError(f"the demo looked up a host: {args}")
socket.socket.connect = connect
socket.getaddrinfo = lookup
from theworker_harness.cli.main import main
sys.exit(main(["demo"]))
"""
    env = {
        key: value
        for key, value in os.environ.items()
        if not any(word in key.upper() for word in ("KEY", "TOKEN", "SECRET"))
    }
    env |= {"NO_COLOR": "1", "WORKER_HOME": str(tmp_path / "untouched")}

    done = subprocess.run(
        [PYTHON, "-c", guard], capture_output=True, text=True, env=env, timeout=60, cwd=tmp_path
    )

    out = done.stdout
    assert done.returncode == 0, out + done.stderr
    assert "SCRIPTED DEMO" in out
    assert "answers are written in advance" in out
    first, _, second = out.partition("Attempt 2")
    assert "The check says no, so it is not done." in first
    assert "Next attempt:" in first
    assert "tokens left the conversation" in first
    assert "small, for this demo only" in first
    # What is left of the handbook: the line that was needed, and none of the rest.
    assert "Books are taxed at 5 percent. Everything else" in first
    assert "Shift note" not in first
    assert "recall, id " in first
    assert "Proven done." in second
    assert not (tmp_path / "untouched").exists()


def test_ctrl_c_stops_the_reply_and_not_the_chat(cli: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    async def interrupted(*args: object, **kwargs: object) -> AsyncIterator[EngineEvent]:
        yield TextDelta("half an ans")
        raise KeyboardInterrupt

    lines = iter(["hello", "/quit"])
    monkeypatch.setattr("theworker_harness.core.chat.send", interrupted)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(lines))

    code, out = cli()

    assert code == 0, out
    assert "half an ans" in out
    assert "Reply stopped." in out
    assert next(lines, None) is None


def test_chat_task_makes_a_checked_task_and_runs_it(cli: Run, home: Home, workspace: Path) -> None:
    writes(home, "out.txt", "ready")
    (workspace / "check.py").write_text("open('out.txt')", encoding="utf-8")
    typed = f'/task tidy up\n"{PYTHON}" check.py\nn\n/quit\n'

    done = run_module(home.path, workspace, stdin=typed, NO_COLOR="1")

    out = done.stdout.decode()
    assert done.returncode == 0, done.stderr
    assert "done when: command" in out
    assert "Proven done." in out
