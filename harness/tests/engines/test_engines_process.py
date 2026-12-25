"""The process runner: whole tree killed, clean environment, no shell."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from engine_support import pid_alive

from theworker_harness.engines.process import ChildProcess, clean_env, resolve_program

_SPAWN = (
    "import subprocess, sys, pathlib, time\n"
    "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "pathlib.Path('pid').write_text(str(c.pid))\n"
    "print('ready', flush=True)\n"
)


async def _dead(pid: int) -> bool:
    for _ in range(100):  # the kill is immediate; the exit takes the OS a moment
        if not pid_alive(pid):
            return True
        await asyncio.sleep(0.02)
    return False


async def _start(
    code: str, cwd: Path, timeout_s: float = 30, line_limit: int = 1_000_000
) -> ChildProcess:
    argv = [sys.executable, "-c", code]
    env = clean_env()
    return await ChildProcess.start(
        argv, cwd=cwd, env=env, timeout_s=timeout_s, line_limit=line_limit
    )


async def test_HE04_timeout_kills_the_grandchild(tmp_path: Path) -> None:
    async with await _start(_SPAWN + "time.sleep(60)", tmp_path, timeout_s=2) as process:
        assert [line.text async for line in process.lines()] == ["ready"]
        await process.wait()
        assert process.timed_out
    assert await _dead(int((tmp_path / "pid").read_text()))


async def test_HE04_cancel_kills_the_grandchild(tmp_path: Path) -> None:
    ready = asyncio.Event()

    async def run() -> None:
        async with await _start(_SPAWN + "time.sleep(60)", tmp_path) as process:
            async for _ in process.lines():
                ready.set()

    task = asyncio.create_task(run())
    await asyncio.wait_for(ready.wait(), 20)
    pid = int((tmp_path / "pid").read_text())
    assert pid_alive(pid)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await _dead(pid)


async def test_HE04_a_leftover_grandchild_holding_stdout_is_killed_on_exit(tmp_path: Path) -> None:
    async with asyncio.timeout(20):
        async with await _start(_SPAWN, tmp_path) as process:
            assert [line.text async for line in process.lines()] == ["ready"]
            assert await process.wait() == 0
            assert not process.timed_out
    assert await _dead(int((tmp_path / "pid").read_text()))


async def test_long_lines_are_cut_and_marked_and_the_next_line_is_whole(tmp_path: Path) -> None:
    code = "print('a' * 500000); print('next'); print('no newline', end='')"
    async with await _start(code, tmp_path, line_limit=1000) as process:
        lines = [line async for line in process.lines()]
    assert [(len(x.text), x.truncated) for x in lines] == [(1000, True), (4, False), (10, False)]


async def test_a_large_prompt_reaches_stdin_as_utf8(tmp_path: Path) -> None:
    code = (
        "import sys; d = sys.stdin.buffer.read()\n"
        "sys.stdout.buffer.write(f'{len(d)} {d[-6:].decode()}'.encode())"
    )
    prompt = "x" * 1_000_000 + "€€"
    process = await ChildProcess.start(
        [sys.executable, "-c", code], cwd=tmp_path, env=clean_env(), prompt=prompt, timeout_s=30
    )
    async with process:
        assert [line.text async for line in process.lines()] == ["1000006 €€"]


async def test_stderr_keeps_the_tail(tmp_path: Path) -> None:
    code = "import sys; sys.stderr.write('a' * 100000 + 'the end'); sys.exit(2)"
    async with await _start(code, tmp_path) as process:
        assert await process.wait() == 2
    assert process.stderr_tail.endswith("the end")
    assert len(process.stderr_tail) <= 8000


def test_HE07_clean_env_drops_keys_and_the_surrounding_agents_variables() -> None:
    source = {
        "Path": "p",
        "HOME": "h",
        "LC_ALL": "C",
        "CLAUDECODE": "1",
        "CLAUDE_CODE_SESSION_ID": "s",
        "CODEX_SANDBOX": "s",
        "ANTHROPIC_API_KEY": "a",
        "OPENAI_API_KEY": "o",
        "AWS_SECRET_ACCESS_KEY": "w",
        "GITHUB_TOKEN": "g",
        "MY_PASSWORD": "m",
        "DATABASE_URL": "d",
    }
    assert clean_env(source=source) == {"Path": "p", "HOME": "h", "LC_ALL": "C"}
    asked = clean_env(("OPENAI_API_KEY",), {"EXTRA": "1"}, source)
    assert set(asked) == {"Path", "HOME", "LC_ALL", "OPENAI_API_KEY", "EXTRA"}


def test_an_npm_cmd_shim_is_started_as_node_and_the_script(tmp_path: Path) -> None:
    script = tmp_path / "node_modules" / "tool" / "cli.js"
    script.parent.mkdir(parents=True)
    script.write_text("", "utf-8")
    node = tmp_path / "node.exe"
    node.write_text("", "utf-8")
    shim = tmp_path / "tool.cmd"
    shim.write_text(
        '@ECHO off\r\nIF EXIST "%dp0%\\node.exe" (\r\n  SET "_prog=%dp0%\\node.exe"\r\n)\r\n'
        '"%_prog%"  "%dp0%\\node_modules\\tool\\cli.js" %*\r\n',
        "utf-8",
    )
    shim.chmod(0o755)
    assert resolve_program(str(shim), {}) == [str(node), str(script)]

    other = tmp_path / "other.bat"
    other.write_text("@echo %*\r\n", "utf-8")
    other.chmod(0o755)
    with pytest.raises(FileNotFoundError, match="batch file"):
        resolve_program(str(other), {})


def test_a_program_in_the_current_folder_is_not_picked_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "planted.exe" if sys.platform == "win32" else "planted"
    (tmp_path / name).write_text("", "utf-8")
    (tmp_path / name).chmod(0o755)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FileNotFoundError, match="not on PATH"):
        resolve_program("planted", {"PATH": "."})
