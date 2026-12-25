"""Every message that waits on the person names a command, and running it gets them out."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from theworker_harness.cli.main import main
from theworker_harness.core import orchestrate, tasks
from theworker_harness.home import Home
from theworker_harness.types import Contract, FileCheck, Limits

Run = Callable[..., tuple[int, str]]
MISSING = Contract(checks=[FileCheck(path="out.txt")])


@pytest.fixture
def engine(tmp_path: Path, home: Home) -> Path:
    """A command engine. It runs the Python in the returned file, in the task's folder."""
    act = tmp_path / "act.py"
    act.write_text("", encoding="utf-8")
    script = tmp_path / "engine.py"
    script.write_text(
        f"import sys\nsys.stdin.read()\nexec(open({str(act)!r}, encoding='utf-8').read())\n",
        encoding="utf-8",
    )
    home.config_file.write_text(
        "[engines.claude]\nenabled = false\n[engines.codex]\nenabled = false\n"
        "[engines.native]\nenabled = false\n"
        f"[engines.say]\nargv = {json.dumps([sys.executable, str(script)])}\n",
        encoding="utf-8",
    )
    return act


@pytest.fixture
def cli(
    home: Home,
    engine: Path,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Run:
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("WORKER_HOME", str(home.path))
    monkeypatch.setenv("TZ", "Asia/Kolkata")
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr("theworker_harness.cli.render.nothing_will_wake_it", lambda home: None)

    def run(*args: str) -> tuple[int, str]:
        try:
            code = main(list(args))
        except SystemExit as stop:
            code = int(stop.code or 0)
        out, err = capsys.readouterr()
        return code, out + err

    return run


def make(home: Home, workspace: Path, **given: object) -> str:
    given.setdefault("contract", MISSING)
    return tasks.create(home, home.owner, "write it", workspace, engine="say", **given)  # type: ignore[arg-type]


def waiting(home: Home, task_id: str) -> str:
    task = tasks.get(home, home.owner, task_id)
    assert task.status == "waiting_on", (task.status, task.wake)
    assert task.waiting_kind in ("person", "approval", "budget")
    return task.waiting_on or ""


def named(cli: Run, message: str, command: str, **fill: str) -> str:
    """Run the command of this name exactly as the message writes it."""
    found = [c for c in re.findall(r"`worker ([^`]+)`", message) if c.startswith(command)]
    assert found, f"the message names no `worker {command}`: {message}"
    words = shlex.split(found[0])
    words = [fill.get(word, word) for word in words]
    code, out = cli(*words)
    assert code in (0, 3, 4), out
    return out


def not_stuck(home: Home, task_id: str, message: str) -> None:
    assert (tasks.get(home, home.owner, task_id).waiting_on or "") != message


@pytest.mark.parametrize("command", ["answer", "cancel"])
def test_too_many_attempts(cli: Run, home: Home, workspace: Path, command: str) -> None:
    task_id = make(home, workspace, limits=Limits(max_attempts=1))
    cli("wake", task_id)
    cli("wake", task_id)
    message = waiting(home, task_id)
    assert "tried 1 times" in message

    named(cli, message, command)

    task = tasks.get(home, home.owner, task_id)
    assert task.status == "cancelled" if command == "cancel" else task.attempts == 0


def test_runs_that_change_nothing(cli: Run, home: Home, workspace: Path) -> None:
    task_id = make(home, workspace, limits=Limits(max_no_progress=1))
    for _ in range(3):
        cli("wake", task_id)
    message = waiting(home, task_id)
    assert "changed nothing" in message

    named(cli, message, "answer", **{"your advice": "write out.txt"})

    assert tasks.get(home, home.owner, task_id).no_progress == 0


@pytest.mark.parametrize(
    ("limits", "option", "words"),
    [
        (Limits(max_tokens=1000), "max_tokens", "how many tokens"),
        (Limits(max_microusd=1_000_000), "max_microusd", "cost of 1 run(s) is unknown"),
    ],
)
def test_a_limit_that_cannot_be_counted_can_be_removed(
    cli: Run, home: Home, workspace: Path, limits: Limits, option: str, words: str
) -> None:
    task_id = make(home, workspace, limits=limits)
    cli("wake", task_id)
    cli("wake", task_id)
    message = waiting(home, task_id)
    assert words in message
    _, report = cli("show", task_id)
    assert "worker answer" not in report

    named(cli, message, "limits")

    assert getattr(tasks.get(home, home.owner, task_id).limits, option) is None
    cli("wake", task_id)
    assert tasks.get(home, home.owner, task_id).waiting_kind != "budget"


@pytest.mark.parametrize(
    ("limits", "option", "fill"),
    [
        (Limits(max_tokens=10), "max_tokens", {"N": "5000"}),
        (Limits(max_microusd=10), "max_microusd", {"AMOUNT": "5"}),
    ],
)
def test_a_limit_that_is_used_up_can_be_raised(
    cli: Run, home: Home, workspace: Path, limits: Limits, option: str, fill: dict[str, str]
) -> None:
    task_id = make(home, workspace, limits=limits)
    cli("wake", task_id)
    with home.db.tx() as tx:  # as an engine that reports both would have stored it
        usage = json.dumps({"input_tokens": 90, "output_tokens": 10, "known": True})
        tx.execute("UPDATE runs SET usage = ?, cost_microusd = 100", (usage,))
    cli("wake", task_id)
    message = waiting(home, task_id)
    assert "is used up" in message
    # A command engine could not count the higher limit either, so that is said instead.
    before = tasks.get(home, home.owner, task_id).limits
    words = next(c for c in re.findall(r"`worker ([^`]+)`", message)).split()
    code, out = cli(*[fill.get(w, w) for w in words])
    assert (code, "none` instead" in out) == (2, True), out
    assert tasks.get(home, home.owner, task_id).limits == before

    named(cli, message, "limits", **dict.fromkeys(fill, "none"))

    assert getattr(tasks.get(home, home.owner, task_id).limits, option) is None


def test_do_refuses_a_money_limit_that_cannot_be_counted(cli: Run) -> None:
    code, out = cli("do", "write it", "--max-usd", "1")

    assert code == 2, out
    assert "does not report what a run costs" in out
    assert cli("tasks", "--json")[1].strip() == "[]"


@pytest.mark.parametrize("way", ["accept", "wake"])
def test_changed_protected_files(
    cli: Run, home: Home, engine: Path, workspace: Path, way: str
) -> None:
    rules = workspace / "rules.txt"
    rules.write_text("strict\n", encoding="utf-8")
    (workspace / "old.txt").write_text("x", encoding="utf-8")
    engine.write_text(
        "import os\nopen('rules.txt', 'w').write('lax\\n')\nopen('out.txt', 'w').write('done')\n"
        "os.path.exists('old.txt') and os.remove('old.txt')\n",
        encoding="utf-8",
    )
    cli("do", "write it", "--file-check", "out.txt", "--protect", "*s.txt", "--protect", "old*")
    (row,) = tasks.list_(home, home.owner)
    message = waiting(home, row.id)
    assert "rules.txt" in message

    if way == "accept":
        code, out = cli("accept", row.id[:12])  # not a terminal, so nothing is taken
        assert code == 2, out
        assert re.search(r"changed +rules.txt +\w{12} -> \w{12}", out), out
        assert re.search(r"removed +old.txt +\w{12}", out), out
        out = cli("accept", row.id[:12], "--yes")[1]
    else:
        rules.write_text("strict\n", encoding="utf-8")
        (workspace / "old.txt").write_text("x", encoding="utf-8")
        engine.write_text("", encoding="utf-8")
        out = named(cli, message, "wake")

    assert tasks.get(home, home.owner, row.id).status == "done", out


def test_accept_asks_and_takes_a_yes(
    cli: Run, home: Home, engine: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workspace / "rules.txt").write_text("strict\n", encoding="utf-8")
    engine.write_text(
        "open('rules.txt', 'w').write('lax\\n')\nopen('out.txt', 'w').write('done')\n",
        encoding="utf-8",
    )
    cli("do", "write it", "--file-check", "out.txt", "--protect", "rules.txt")
    (row,) = tasks.list_(home, home.owner)
    message = waiting(home, row.id)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert named(cli, message, "accept")
    assert waiting(home, row.id) == message

    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    named(cli, message, "accept")

    assert tasks.get(home, home.owner, row.id).status == "done"


def git(folder: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false"]
    subprocess.run(["git", "-C", str(folder), *identity, *args], check=True, capture_output=True)


def test_work_that_cannot_be_merged(cli: Run, home: Home, engine: Path, workspace: Path) -> None:
    git(workspace, "init")
    (workspace / "readme.txt").write_text("one\n", encoding="utf-8")
    git(workspace, "add", "-A")
    git(workspace, "commit", "-m", "start")
    parent = make(home, workspace, access="workspace_write")
    part = orchestrate.Part("a", "a", Contract(checks=[FileCheck(path="a")]))
    (child,) = orchestrate.split(home, home.owner, parent, [part])
    theirs = workspace / "readme.txt"
    engine.write_text(f"open('a', 'w')\nopen({str(theirs)!r}, 'a').write('mine')\n", "utf-8")
    cli("wake", child)
    message = waiting(home, child)
    assert "uncommitted changes" in message
    git(workspace, "commit", "-am", "mine")

    named(cli, message, "wake")

    assert tasks.get(home, home.owner, child).status == "done"


def test_a_needed_task_that_ended(cli: Run, home: Home, workspace: Path) -> None:
    first = make(home, workspace)
    second = make(home, workspace, needs=[first])
    cli("cancel", first)
    cli("wake", second)
    message = waiting(home, second)

    named(cli, message, "cancel")

    assert tasks.get(home, home.owner, second).status == "cancelled"


@pytest.mark.parametrize("line", ["ASK: which colour?", "CANNOT: there is no network"])
def test_what_the_engine_asks_is_shown_with_the_reply(
    cli: Run, home: Home, engine: Path, workspace: Path, line: str
) -> None:
    engine.write_text(f"print({line!r})\n", encoding="utf-8")
    task_id = make(home, workspace)
    _, report = cli("wake", task_id)
    message = waiting(home, task_id)
    (reply,) = re.findall(r'worker answer (\S+) "your answer"', report)

    code, out = cli("answer", reply, "blue")

    assert code == 0, out
    not_stuck(home, task_id, message)


def test_full_access_approval_and_refusal(cli: Run, home: Home, workspace: Path) -> None:
    task_id = make(home, workspace, access="full")
    _, report = cli("wake", task_id)
    assert waiting(home, task_id).startswith("This task wants full access")
    assert cli("deny", re.findall(r"worker deny (\S+)", report)[0])[0] == 0
    _, report = cli("wake", task_id)
    assert "You refused full access." in waiting(home, task_id)
    (reply,) = re.findall(r'worker answer (\S+) "your answer"', report)

    cli("answer", reply, "yes, go on")
    _, report = cli("wake", task_id)
    assert cli("approve", re.findall(r"worker approve (\S+)", report)[0])[0] == 0
    cli("wake", task_id)

    assert tasks.runs(home, home.owner, task_id)
