"""Task commands: exit codes, listing, reading, deciding."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from cli_support import Run, only_task, writes

from theworker_harness.cli.output import CliError
from theworker_harness.cli.tasks import match, split_command
from theworker_harness.core import holder, tasks
from theworker_harness.home import Home

pytest_plugins = ("cli_fixtures",)


def test_exit_0_when_proven(cli: Run, home: Home) -> None:
    writes(home, "out.txt", "ready")

    code, out = cli("do", "write it", "--file-check", "out.txt:ready")

    assert code == 0, out
    assert "Proven done." in out


def test_HD07_a_task_whose_checks_passed_before_it_is_not_called_proven(
    cli: Run, workspace: Path
) -> None:
    (workspace / "out.txt").write_text("ready", encoding="utf-8")

    code, out = cli("do", "write it", "--file-check", "out.txt:ready")

    assert code == 0, out
    assert "Done, but not checked: its checks passed before this run too" in out
    assert "Proven done." not in out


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
    task_id = only_task(cli)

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
    task_id = only_task(cli)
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
    task_id = only_task(cli)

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
    assert found["memory limit"]["detail"].endswith(" GB for one run with all that it starts")
    assert "memory" not in found  # nothing of ours runs


def test_doctor_shows_the_size_of_the_server_and_of_what_it_runs(cli: Run, home: Home) -> None:
    config = home.config_file.read_text("utf-8")
    home.config_file.write_text(f"{config}\n[limits]\nmemory_gb = 3\n", "utf-8")
    home.set_setting(holder.SERVER, holder.new_name())  # as `worker up` does
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        found = {f["check"]: f["detail"] for f in json.loads(cli("doctor", "--json")[1])}
    finally:
        child.communicate(b"\n")
    assert found["memory limit"].startswith("3 GB")
    assert re.match(rf"TheWorker \S+ [MG]B \(process {os.getpid()}\); ", found["memory"])
    assert re.search(r"python\S* with all it started \d+ MB", found["memory"])


def test_skills_from_adding_to_placing(cli: Run, tmp_path: Path, workspace: Path) -> None:
    folder = tmp_path / "tidy"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: tidy\ndescription: Keep files tidy.\n---\nPut things back.\n", encoding="utf-8"
    )
    code, out = cli("skills", "add", str(folder))
    assert code == 0, out
    digest = out.split("(")[1].split(")")[0]

    assert cli("skills", "approve", digest, "--yes")[0] == 0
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
    task_id = only_task(cli)
    assert cli("limits", task_id, "--max-usd", "1")[0] == 0

    code, out = cli("show", task_id, "--json")
    assert code == 0, out
    shown = json.loads(out)
    assert shown["limits"]["max_microusd"] == 1_000_000
    assert shown["runs"][0]["engine"] == "say"

    assert cli("limits", task_id, "--max-usd", "2")[0] == 0
    assert json.loads(cli("show", task_id, "--json")[1])["limits"]["max_microusd"] == 2_000_000
    assert cli("limits", task_id)[0] == 2
