"""The trial of copies passes with a program that keeps every promise, and with no other one."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from bench import copy_trial
from bench.copy_trial import HIGHEST, START, report, trial
from bench.purse import Purse, Stop, agreed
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
    ],
)
async def test_the_trial_passes_only_if_every_promise_is_kept(
    home: Home, tmp_path: Path, mode: str, broken: str
) -> None:
    code, failed = await tried(home, tmp_path, mode)
    assert (code, broken in failed) == ((0, False) if mode == "good" else (1, True)), failed
    assert mode != "good" or not failed


async def test_nothing_starts_that_could_pass_the_cap(home: Home, tmp_path: Path) -> None:
    with pytest.raises(Stop, match="P1 and P3 could cost"):
        await tried(home, tmp_path, "good", cap=2 * START - 1)
    # What was paid outlives the process.
    assert Purse(tmp_path / "spent.jsonl", HIGHEST).spent >= START


def test_without_a_yes_it_only_prints(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def never(*_: object, **__: object) -> None:
        raise AssertionError("it ran")

    monkeypatch.setattr(copy_trial, "trial", never)
    for args, code in (([], 0), (["--pay", "0.2"], 1)):
        monkeypatch.setattr(sys, "argv", ["copy_trial", *args])
        assert copy_trial.main() == code
        out = capsys.readouterr().out
        assert out.startswith("The highest cost is $0.216")
        assert out.count("claude -p ") == 3
        assert out.count("--fork-session --resume ") == 2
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
    assert not agreed(0.21, HIGHEST)
    assert agreed(0.22, HIGHEST)


def test_two_runs_at_the_same_time_share_one_cap(tmp_path: Path) -> None:
    file = tmp_path / "spent.jsonl"
    one, two = Purse(file, 100), Purse(file, 100)
    first = one.hold(60, "a")
    with pytest.raises(Stop, match="only .* is left"):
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
