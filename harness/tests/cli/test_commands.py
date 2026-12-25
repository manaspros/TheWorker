from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest

from theworker_harness.cli.main import main
from theworker_harness.cli.output import CliError
from theworker_harness.cli.tasks import match, split_command
from theworker_harness.core import tasks
from theworker_harness.home import Home
from theworker_harness.types import EngineEvent, TextDelta

PYTHON = sys.executable
Run = Callable[..., tuple[int, str]]


@pytest.fixture
def cli(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Run:
    """`worker` in the workspace, with one engine: a command that only says it is done."""
    script = "import sys; sys.stdin.read(); print('All done.')"
    home.config_file.write_text(
        "[engines.claude]\nenabled = false\n[engines.codex]\nenabled = false\n"
        "[engines.native]\nenabled = false\n"
        f"[engines.say]\nargv = {json.dumps([PYTHON, '-c', script])}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("WORKER_HOME", str(home.path))
    monkeypatch.setenv("TZ", "Asia/Kolkata")
    monkeypatch.setenv("NO_COLOR", "1")
    # The real Task Scheduler is never asked: this is about the commands.
    monkeypatch.setattr("theworker_harness.cli.render.nothing_will_wake_it", lambda home: None)

    def run(*args: str) -> tuple[int, str]:
        try:
            code = main(list(args))
        except SystemExit as stop:
            code = int(stop.code or 0)
        out, err = capsys.readouterr()
        return code, out + err

    return run


def _only_task(run: Run) -> str:
    code, out = run("tasks", "--json")
    assert code == 0
    (task,) = json.loads(out)
    return str(task["id"])


def test_exit_0_when_proven(cli: Run, workspace: Path) -> None:
    (workspace / "out.txt").write_text("ready", encoding="utf-8")

    code, out = cli("do", "write it", "--file-check", "out.txt:ready")

    assert code == 0, out
    assert "Proven done." in out


def test_exit_4_when_it_will_continue_and_says_exactly_when(cli: Run) -> None:
    code, out = cli("do", "write it", "--file-check", "out.txt")

    assert code == 4, out
    assert "Not done yet." in out
    assert "It continues by itself:" in out
    assert "Asia/Kolkata (UTC+05:30)" in out


def test_exit_3_when_only_the_person_can_say_and_confirm_finishes_it(cli: Run) -> None:
    code, out = cli("do", "think about names")

    assert code == 3, out
    assert "waiting on you" in out
    task_id = _only_task(cli)

    code, out = cli("confirm", task_id[:9], "--yes")

    assert code == 0, out
    assert "Proven done." in out


@pytest.mark.parametrize(
    "args",
    [
        ("do",),
        ("do", "x", "--at", "tomorrow"),
        ("do", "x", "--check", "a && b"),
        ("do", "x", "--engine", "nothing"),
        ("confirm", "abc"),
        ("nonsense",),
    ],
)
def test_exit_2_for_wrong_usage_and_no_task_is_left(cli: Run, args: tuple[str, ...]) -> None:
    code, out = cli(*args)

    assert code == 2, out
    assert cli("tasks", "--json")[1].strip() == "[]"


def test_exit_1_for_an_unknown_task(cli: Run) -> None:
    code, out = cli("show", "zzz")

    assert code == 1
    assert "No task starts with" in out


def test_a_later_start_and_a_repeat_echo_the_time_and_are_listed_in_order(cli: Run) -> None:
    code, out = cli("do", "later", "--at", "tomorrow 9am")
    assert code == 4, out
    assert "Understood:" in out
    assert "09:00 Asia/Kolkata (UTC+05:30)" in out
    code, out = cli("do", "often", "--every", "30m")
    assert code == 4, out
    assert "every 30 minutes" in out

    code, out = cli("next", "--json")

    assert [w["title"] for w in json.loads(out)] == ["often", "later"]


def test_any_unique_prefix_names_a_task_and_an_ambiguous_one_is_refused(cli: Run) -> None:
    cli("do", "one", "--detach")
    task_id = _only_task(cli)
    hex_part = task_id.split("_")[1]

    for wanted in (task_id, task_id[:8], hex_part[:4]):
        code, out = cli("show", wanted)
        assert code == 0, out
        assert task_id in out

    with pytest.raises(CliError, match="matches 2") as refused:
        match("ab", ["tsk_ab1", "tsk_ab2"], "task")
    assert refused.value.code == 2


def test_log_answer_wake_why_and_cancel(cli: Run) -> None:
    cli("do", "one", "--file-check", "never.txt")
    task_id = _only_task(cli)

    code, out = cli("log", task_id)
    assert code == 0
    assert "attempt 1 with say" in out
    assert "All done." in out

    code, out = cli("answer", task_id, "look again")
    assert code == 0, out
    code, out = cli("wake", task_id)
    assert code == 4, out

    code, out = cli("why", task_id)
    assert code == 0, out
    assert "say" in out
    assert "FAILED" in out

    assert cli("cancel", task_id)[0] == 0
    code, out = cli("wake", task_id)
    assert code == 1
    assert "already ended" in out


def test_calendar_export_and_link(cli: Run, workspace: Path) -> None:
    cli("do", "one", "--at", "tomorrow 9am")

    code, out = cli("calendar", "--export", "wakes.ics")
    assert code == 0, out
    assert (workspace / "wakes.ics").read_bytes().count(b"BEGIN:VEVENT") == 1

    first = cli("calendar", "--url")[1].strip()
    assert first.startswith("http://127.0.0.1:")
    assert cli("calendar", "--url", "--rotate")[1].strip() != first


def test_engines_and_doctor(cli: Run) -> None:
    code, out = cli("engines", "--json")
    assert code == 0
    assert [e["name"] for e in json.loads(out)] == ["say"]

    code, out = cli("doctor", "--json")
    found = {f["check"]: f for f in json.loads(out)}
    assert code == 0, out
    assert found["engines"]["result"] == "ok"
    assert found["time zone"]["detail"] == "Asia/Kolkata"


def test_skills_from_adding_to_placing(cli: Run, tmp_path: Path, workspace: Path) -> None:
    folder = tmp_path / "tidy"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: tidy\ndescription: Keep files tidy.\n---\nPut things back.\n", encoding="utf-8"
    )
    code, out = cli("skills", "add", str(folder))
    assert code == 0, out
    digest = out.split("(")[1].split(")")[0]

    assert cli("skills", "approve", digest)[0] == 0
    assert "tidy" in cli("skills", "list")[1]
    assert "Put things back." in cli("skills", "show", "tidy")[1]
    assert cli("skills", "place", "tidy", "--for", "claude")[0] == 0
    assert (workspace / ".claude/skills/tidy/SKILL.md").exists()
    assert cli("skills", "unplace", "tidy", "--for", "claude")[0] == 0
    assert not (workspace / ".claude/skills/tidy").exists()
    assert cli("skills", "suspend", "tidy")[0] == 0
    code, out = cli("skills", "log", "tidy")
    assert code == 0, out
    assert "intact" in out


@pytest.mark.parametrize(
    ("text", "argv"),
    [
        ('python -c "print(1 + 1)"', ["python", "-c", "print(1 + 1)"]),
        ("python -m pytest -q", ["python", "-m", "pytest", "-q"]),
    ],
)
def test_check_commands_are_split_without_a_shell(text: str, argv: list[str]) -> None:
    assert split_command(text) == argv


@pytest.mark.skipif(sys.platform != "win32", reason="Windows paths")
def test_check_commands_keep_windows_backslashes() -> None:
    assert split_command(r"tools\check.exe C:\work") == [r"tools\check.exe", r"C:\work"]


def _run_module(
    home: Path, cwd: Path, *args: str, stdin: str = "", **env: str
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [PYTHON, "-m", "theworker_harness.cli", "--home", str(home), *args],
        cwd=cwd,
        input=stdin.encode(),
        capture_output=True,
        env={**os.environ, **env},
        timeout=60,
    )


def test_a_console_that_is_not_utf8_never_crashes(cli: Run, home: Home, workspace: Path) -> None:
    done = _run_module(home.path, workspace, "do", "नमस्ते → ✓", "--detach", PYTHONIOENCODING="ascii")
    assert done.returncode == 4, done.stderr
    listed = _run_module(home.path, workspace, "tasks", PYTHONIOENCODING="cp1252")
    assert listed.returncode == 0, listed.stderr
    assert b"?" in listed.stdout
    assert b"Traceback" not in done.stderr + listed.stderr


def test_engine_text_cannot_move_the_cursor() -> None:
    from theworker_harness.cli.output import clean

    assert clean("a\x1b[2Jb\x1b]0;title\x07c\rd\te\n") == "abcd\te\n"


def test_chat_streams_replies_and_slash_commands_work(
    cli: Run, home: Home, workspace: Path
) -> None:
    done = _run_module(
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
    (workspace / "check.py").write_text("raise SystemExit(0)", encoding="utf-8")
    typed = f'/task tidy up\n"{PYTHON}" check.py\nn\n/quit\n'

    done = _run_module(home.path, workspace, stdin=typed, NO_COLOR="1")

    out = done.stdout.decode()
    assert done.returncode == 0, done.stderr
    assert "done when: command" in out
    assert "Proven done." in out


def test_a_tick_that_cannot_load_its_engines_is_not_a_heartbeat(cli: Run, home: Home) -> None:
    home.config_file.write_text("[engines.x]\nfoo = 1\n", encoding="utf-8")

    code, out = cli("tick")

    assert code == 1
    assert "needs `argv` or `preset`" in out
    assert home.setting("last_tick") is None


def test_approve_and_deny_show_the_action_and_decide_it(
    cli: Run, home: Home, workspace: Path
) -> None:
    ids = [
        tasks.create(home, home.owner, goal, workspace, engine="say", access="full")
        for goal in ("first", "second")
    ]
    code, out = cli("tick")
    assert code == 0, out

    code, out = cli("show", ids[0])
    assert "worker approve" in out, out

    code, out = cli("approve", ids[0])
    assert code == 0, out
    assert "Allowing: full_access" in out
    code, out = cli("deny", ids[1])
    assert code == 0, out
    assert "Refusing: full_access" in out
    assert cli("approve", ids[1])[0] == 1


def test_show_as_json_and_raising_a_limit(cli: Run) -> None:
    cli("do", "one", "--file-check", "never.txt")
    task_id = _only_task(cli)
    assert cli("limits", task_id, "--max-usd", "1")[0] == 0

    code, out = cli("show", task_id, "--json")
    assert code == 0, out
    shown = json.loads(out)
    assert shown["limits"]["max_microusd"] == 1_000_000
    assert shown["runs"][0]["engine"] == "say"

    assert cli("limits", task_id, "--max-usd", "2")[0] == 0
    assert json.loads(cli("show", task_id, "--json")[1])["limits"]["max_microusd"] == 2_000_000
    assert cli("limits", task_id)[0] == 2
