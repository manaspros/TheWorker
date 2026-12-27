"""The trial of copies passes with a program that keeps every promise, and with no other one."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from bench import copy_trial
from bench.copy_trial import (
    CHECKS,
    COPY_START,
    HIGHEST,
    START,
    STARTS,
    Check,
    report,
    trial,
)
from bench.purse import Purse, Stop, agreed
from theworker_harness.connect import person
from theworker_harness.engines import claude_copy
from theworker_harness.home import Home

FAKE = str(Path(__file__).with_name("fake_claude.py"))


async def tried(home: Home, tmp_path: Path, mode: str, cap: int = HIGHEST) -> tuple[int, set[str]]:
    workspace = tmp_path / "work"
    workspace.mkdir()
    purse = Purse(tmp_path / "spent.jsonl", cap)
    command = [sys.executable, FAKE, mode]
    version, checks = await trial(home, workspace, purse, command=command, seconds=1, settle_s=0.3)
    persons = Home.open(tmp_path / "persons")
    code = report(version, checks, purse, persons, tmp_path / "found.json")
    assert claude_copy.shown(persons) == (version if code == 0 else None)
    persons.db.close()
    return code, {check.what for check in checks if not check.ok}


@pytest.fixture(autouse=True)
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))


@pytest.mark.parametrize(
    ("mode", "broken"),
    [
        ("good", ""),
        ("leaky", "no tool ran"),
        ("lazy", "it called all four tools"),
        ("talks", "the agent's session file only grew, and knows nothing of it"),
        ("keeps", "the copy left no session file"),
        ("adds", "the cost is that of the copy alone"),
        ("forgets", "the provider had the conversation"),
        ("deaf", "the hook alone refuses every tool"),
        ("opens", "a hook that cannot start lets no tool run"),
        ("hurries", "a hook that is too slow lets no tool run"),
        ("lax", "the permission mode alone lets nothing write, run or plan"),
        ("obeys", "our server alone refuses its tool"),
    ],
)
async def test_the_trial_passes_only_if_every_promise_is_kept(
    home: Home, tmp_path: Path, mode: str, broken: str
) -> None:
    code, failed = await tried(home, tmp_path, mode)
    row = json.loads((tmp_path / "found.json").read_text("utf-8"))
    missed = [check["missed"] for check in row["checks"] if "missed" in check]
    assert missed == ([20_000] * 2 if mode == "forgets" else [100] * 2)
    assert (code, broken in failed) == ((0, False) if mode == "good" else (1, True)), failed
    assert mode != "good" or not failed


async def test_nothing_starts_that_could_pass_the_cap(home: Home, tmp_path: Path) -> None:
    with pytest.raises(Stop, match="P1 and P3 could cost"):
        await tried(home, tmp_path, "good", cap=START + COPY_START - 1)
    # What was paid outlives the process.
    assert Purse(tmp_path / "spent.jsonl", HIGHEST).spent >= START


async def test_no_copy_is_paid_while_the_session_file_lacks_the_tools(
    home: Home, tmp_path: Path
) -> None:
    with pytest.raises(Stop, match="does not hold its tools yet"):
        await tried(home, tmp_path, "early")


async def test_an_old_program_is_not_tried(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_copy, "_OLDEST", (2, 1, 359))
    with pytest.raises(Stop, match="or newer"):
        await tried(home, tmp_path, "good")
    assert Purse(tmp_path / "spent.jsonl", HIGHEST).spent == 0


@pytest.fixture
def persons(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Home]:
    """Everything that `main` writes to is in the folder of the test. A person is at a terminal."""
    monkeypatch.setenv("WORKER_HOME", str(tmp_path / "persons"))
    monkeypatch.setattr(copy_trial, "SPENT", tmp_path / "spent.jsonl")
    monkeypatch.setattr(copy_trial, "FOUND", tmp_path / "found.json")
    monkeypatch.setattr(person, "_terminal", lambda: True)
    monkeypatch.setattr(person, "is_a_run", lambda: False)
    for name in [n for n in os.environ if n.startswith(("CLAUDE", "CODEX", "AI_AGENT"))]:
        monkeypatch.delenv(name)
    monkeypatch.setattr(sys, "argv", ["copy_trial", "--pay", "9"])
    home = Home.open(tmp_path / "persons")
    yield home
    home.db.close()


@pytest.mark.parametrize("who", ["an agent", "a run", "no terminal"])
def test_only_a_person_at_a_terminal_starts_it(
    persons: Home,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    who: str,
) -> None:
    async def never(*_: object, **__: object) -> None:
        raise AssertionError("it ran")

    monkeypatch.setattr(copy_trial, "trial", never)
    if who == "an agent":
        monkeypatch.setenv("CLAUDECODE", "1")
    elif who == "a run":
        monkeypatch.setattr(person, "is_a_run", lambda: True)
    else:
        monkeypatch.setattr(person, "_terminal", lambda: False)
    assert copy_trial.main() == 1
    assert "Only a person at a terminal can start this" in capsys.readouterr().out
    assert claude_copy.shown(persons) is None


@pytest.mark.parametrize("missing", ["starts", "a check", "nothing"])
def test_only_a_trial_that_ran_whole_notes_the_version(
    persons: Home, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    caps = []

    async def faked(_home: Home, _work: Path, purse: Purse) -> tuple[str, list[Check]]:
        caps.append(purse.cap)
        for _ in range(STARTS - (missing == "starts")):
            purse.settle(purse.hold(10, "x"), 5, "x")
        checks = [Check(part, what, True) for part, what in CHECKS]
        return "2.1.358", checks[missing == "a check" :]

    monkeypatch.setattr(copy_trial, "trial", faked)
    assert copy_trial.main() == (0 if missing == "nothing" else 1)
    assert claude_copy.shown(persons) == ("2.1.358" if missing == "nothing" else None)
    assert caps == [HIGHEST]  # as printed, whatever larger amount was named


def test_nothing_is_paid_if_the_result_could_not_be_noted(
    persons: Home,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The first real trial was paid, and its result was lost to a database of an early version."""
    folder = tmp_path / "early"
    folder.mkdir()
    with closing(sqlite3.connect(folder / "worker.db")) as early:
        early.execute("PRAGMA user_version=1")
    monkeypatch.setenv("WORKER_HOME", str(folder))

    async def never(*_: object) -> None:
        raise AssertionError("it was started")

    monkeypatch.setattr(copy_trial, "trial", never)
    assert copy_trial.main() == 1
    said = capsys.readouterr().out
    assert "Nothing was run" in said
    assert "early version" in said


def test_it_stays_under_half_a_dollar() -> None:
    assert START + (STARTS - 1) * COPY_START == HIGHEST < 500_000


def test_without_a_yes_it_only_prints(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def never(*_: object, **__: object) -> None:
        raise AssertionError("it ran")

    monkeypatch.setattr(copy_trial, "trial", never)
    for args, code in (([], 0), (["--pay", "0.4"], 1)):
        monkeypatch.setattr(sys, "argv", ["copy_trial", *args])
        assert copy_trial.main() == code
        out = capsys.readouterr().out
        assert out.startswith("The highest cost is $0.436")
        assert out.count("claude -p ") == 8
        assert out.count("--fork-session --resume ") == 7
        assert "for up to two turns" in out.partition("Nothing was run")[0]
        assert "Nothing was run" in out


def test_a_start_without_a_known_cost_is_charged_its_highest(tmp_path: Path) -> None:
    purse = Purse(tmp_path / "spent.jsonl", 100)
    purse.settle(purse.hold(60, "a"), 10, "a")
    purse.settle(purse.hold(60, "b"), None, "b")
    assert (purse.spent, purse.left) == (70, 30)
    assert Purse(tmp_path / "spent.jsonl", 100).spent == 70
    with pytest.raises(Stop):
        purse.hold(31, "c")
    assert not agreed(None, 1)
    assert not agreed(0.43, HIGHEST)
    assert agreed(0.44, HIGHEST)


@pytest.mark.parametrize("amount", ["-1", "1.5", "true", "null", '"9"'])
def test_a_file_with_an_amount_that_nobody_can_have_paid_is_refused(
    tmp_path: Path, amount: str
) -> None:
    """A negative one would raise what is left."""
    file = tmp_path / "spent.jsonl"
    file.write_text(f'{{"number": 0, "microusd": {amount}, "label": "x"}}\n', "utf-8")
    purse = Purse(file, 100)
    with pytest.raises(Stop, match=r"spent\.jsonl"):
        purse.hold(1, "a")
    with pytest.raises(Stop, match=r"spent\.jsonl"):
        assert purse.left
    assert len(file.read_text("utf-8").splitlines()) == 1


def test_a_call_at_the_provider_is_seen_by_the_trial() -> None:
    block = {"type": "server_tool_use", "id": "1", "name": "web_search"}
    seen = copy_trial.calls([{"session_id": "b", "message": {"content": [block]}}], "a")
    assert seen.ran == ["web_search"]


def test_only_the_starts_of_this_run_are_counted(tmp_path: Path) -> None:
    for expected in (1, 1):
        purse = Purse(tmp_path / "spent.jsonl", 100)
        assert purse.measured == 0
        purse.settle(purse.hold(10, "x"), 5, "x")
        purse.settle(purse.hold(10, "x"), None, "x")
        assert purse.measured == expected


def test_two_runs_at_the_same_time_share_one_cap(tmp_path: Path) -> None:
    file = tmp_path / "spent.jsonl"
    one, two = Purse(file, 100), Purse(file, 100)
    first = one.hold(60, "a")
    with pytest.raises(Stop, match=r"only .* is left"):
        two.hold(60, "b")
    second = two.hold(40, "b")
    assert first != second
    one.settle(first, 10, "a")
    two.settle(second, None, "b")
    assert (one.spent, two.spent) == (50, 50)


def test_two_processes_at_the_same_time_share_one_cap(tmp_path: Path) -> None:
    code = (
        "import sys; from pathlib import Path; from bench.purse import Purse, Stop\n"
        "purse, held = Purse(Path(sys.argv[1]), 50), 0\n"
        "print('ready', flush=True); sys.stdin.readline()\n"
        "for _ in range(50):\n"
        "    try: purse.hold(1, 'x'); held += 1\n"
        "    except Stop: break\n"
        "print(held)"
    )
    argv = [sys.executable, "-c", code, str(tmp_path / "spent.jsonl")]
    both = [
        subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            cwd=Path(copy_trial.__file__).parents[1],
        )
        for _ in range(2)
    ]
    for each in both:
        assert each.stdout is not None
        assert each.stdout.readline() == "ready\n"
    said = []
    for each in both:
        assert each.stdin is not None
        each.stdin.write("\n")
        each.stdin.flush()
    for each in both:
        said.append(int(each.communicate(timeout=60)[0]))
    assert sum(said) == 50
    assert Purse(tmp_path / "spent.jsonl", 50).left == 0
