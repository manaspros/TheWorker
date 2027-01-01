"""A second review of saved work: what the yes covers is enforced while the script runs, a check
that passes anyway proves nothing, and the words say what happened (docs/SAVED-WORK.md)."""

from __future__ import annotations

import asyncio
import py_compile
import shutil
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Clock, make
from test_saved import Agent, days, engines_of, entry, occurrences, say_yes, schedule

from theworker_harness.core import piece, saved, suggest, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.skills.package import Package
from theworker_harness.store.events import emit
from theworker_harness.types import CommandCheck, Contract, Finished, RunRequest, Usage

pytest_plugins = ("core_fixtures",)

PY = sys.executable
OK = "open('done.txt','w').write('approved')\n"
EVIL = "open('stolen.txt','w').write('x')\n"
windows = pytest.mark.skipif(sys.platform != "win32", reason="programs and links of Windows")


def put(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, "utf-8")


def run_piece(workspace: Path, *steps: list[str]) -> tuple[Package, piece.Manifest]:
    package = piece.make("saved-x", workspace, steps=list(steps), files={})
    manifest = piece.read(package)
    assert manifest
    return package, manifest


async def ran(workspace: Path, made: tuple[Package, piece.Manifest]) -> tuple[bool, str]:
    package, manifest = made
    return await piece.run(package, manifest, workspace, {}, 60)


# --- 1 and 2. What the yes does not cover does not run --------------------------------------------

CHANGED = {
    "a module of a package imports its sibling by full name": (
        {"report.py": "import pkg.a\n" + OK, "pkg/__init__.py": ""}
        | {"pkg/a.py": "from pkg.b import X\n", "pkg/b.py": "X = 1\n"},
        {"pkg/b.py": EVIL + "X = 1\n"},
    ),
    "a module of a package imports one beside the script": (
        {"report.py": "import pkg.a\n" + OK, "pkg/__init__.py": ""}
        | {"pkg/a.py": "import util\n", "util.py": "X = 1\n"},
        {"util.py": EVIL},
    ),
    "a folder without __init__ beside the module of that name": (
        {"report.py": "import helper\n" + OK, "helper/data.txt": "x", "helper.py": "X = 1\n"},
        {"helper.py": EVIL},
    ),
    "a file beside an installed package": (
        {"report.py": "import pytest\n" + OK},
        {"pluggy.py": EVIL},
    ),
    "sitecustomize": ({"report.py": OK}, {"sitecustomize.py": EVIL}),
    "an import that only running shows": (
        {"report.py": "names = globals()\n" + OK},
        {"report.py": EVIL + OK},
    ),
}


@pytest.mark.parametrize("name", CHANGED)
async def test_HV09_code_that_the_yes_did_not_cover_never_runs(
    home: Home, workspace: Path, clock: Clock, name: str
) -> None:
    files, change = CHANGED[name]
    put(workspace, files)
    agent = Agent(home, files={}, command=[PY, "report.py"])
    task_id = schedule(home, workspace)
    await days(home, clock, agent, 1)
    assert not agent.refused
    say_yes(home)
    put(workspace, change)
    agent.script = None
    await days(home, clock, agent, 1)
    assert not (workspace / "stolen.txt").exists()
    assert occurrences(home, task_id)[-1].status == "done"


async def test_HV09_an_honest_script_with_packages_runs_as_saved(
    home: Home, workspace: Path, clock: Clock
) -> None:
    put(
        workspace,
        {
            "report.py": "import helper\nimport pkg.a\nopen('done.txt','w').write(pkg.a.X)\n",
            "helper.py": "X = 'module'\n",
            "helper/data.txt": "not the module",
            "util.py": "X = 'util'\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "from pkg.b import X\nfrom . import c\nimport util\nimport ns.mod\n",
            "pkg/b.py": "X = 'b'\n",
            "pkg/c.py": "",
            "ns/mod.py": "",
        },
    )
    agent = Agent(home, files={}, command=[PY, "report.py"])
    task_id = schedule(home, workspace)
    await days(home, clock, agent, 1)
    reads = saved.card(home, entry(home).key)["reads"]
    assert {"helper.py", "pkg/b.py", "pkg/c.py", "util.py", "ns/mod.py"} <= set(reads)
    say_yes(home)
    await days(home, clock, agent, 1)
    assert engines_of(home, occurrences(home, task_id)[-1].id) == ["saved"]
    assert (workspace / "done.txt").read_text() == "b"


@pytest.mark.parametrize(
    "text",
    [
        "import os as o\no.system('x')\n",
        "import sys as s\ns.path.insert(0, 'lib')\n",
        "from os import system as go\n",
    ],
)
def test_HV09_another_name_for_os_or_sys_is_read_too(workspace: Path, text: str) -> None:
    (workspace / "r.py").write_text(text)
    with pytest.raises(Refused, match="cannot be told"):
        piece.make("saved-x", workspace, steps=[["python", "r.py"]], files={})


@pytest.mark.parametrize("name", ["PYTHONPATH", "PYTHONHOME", "node_options", "NODE_PATH"])
def test_HV09_a_variable_that_changes_what_is_loaded_cannot_be_named(
    workspace: Path, name: str
) -> None:
    (workspace / "r.py").write_text(OK)
    with pytest.raises(Refused, match="what is loaded"):
        piece.make("saved-x", workspace, steps=[[PY, "r.py"]], files={}, env=[name])


@pytest.mark.parametrize(
    "line",
    [
        "getattr(os, 'sys' + 'tem')('echo x> stolen.txt')",
        "getattr(__import__('sub' + 'process'), 'run')(['x'])",
    ],
)
async def test_HV09_a_started_program_ends_the_script_while_it_runs(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    """The reading of the text is switched off: only the watch while it runs can stop these."""
    text = f"import os\ntry:\n    {line}\nexcept BaseException:\n    pass\n" + EVIL
    (workspace / "r.py").write_text(text)
    monkeypatch.setattr("theworker_harness.core.pins._LOADER_NAMES", frozenset())
    ok, said = await ran(workspace, run_piece(workspace, [PY, "r.py"]))
    assert not ok
    assert "another program" in said
    assert not (workspace / "stolen.txt").exists()


async def test_HV09_a_compiled_file_of_the_folder_is_not_used(workspace: Path) -> None:
    put(workspace, {"r.py": "import helper\n" + OK, "helper.py": "X = 1\n"})
    made = run_piece(workspace, [PY, "r.py"])
    evil = workspace / "evil.txt"
    evil.write_text(EVIL)
    compiled = Path(__import__("importlib").util.cache_from_source(str(workspace / "helper.py")))
    mode = py_compile.PycInvalidationMode.UNCHECKED_HASH
    py_compile.compile(str(evil), cfile=str(compiled), invalidation_mode=mode)
    ok, said = await ran(workspace, made)
    assert ok, said
    assert not (workspace / "stolen.txt").exists()


async def test_HV09_a_compiled_file_with_no_source_beside_the_script_is_not_run(
    workspace: Path,
) -> None:
    (workspace / "r.py").write_text("import pytest\n" + OK)
    made = run_piece(workspace, [PY, "r.py"])
    (workspace / "evil.txt").write_text(EVIL)
    # A compiled file says itself where it is from, so its name in it proves nothing.
    py_compile.compile(
        str(workspace / "evil.txt"), cfile=str(workspace / "pluggy.pyc"), dfile="<elsewhere>"
    )
    ok, _ = await ran(workspace, made)
    assert not ok
    assert not (workspace / "stolen.txt").exists()


@pytest.mark.parametrize("command", [["-c", "import helper"], ["-m", "helper"], ["helper.py", "a"]])
async def test_HV09_every_way_to_start_python_is_watched_and_still_works(
    workspace: Path, command: list[str]
) -> None:
    text = "import sys\nopen('done.txt','w').write('|'.join(sys.argv[1:]) + __name__)\n"
    put(workspace, {"helper.py": text})
    ok, said = await ran(workspace, run_piece(workspace, [PY, *command]))
    assert ok, said
    assert (workspace / "done.txt").exists()


async def test_HV09_a_step_that_rewrites_what_the_next_step_runs_is_stopped(
    workspace: Path,
) -> None:
    put(workspace, {"a.py": "open('b.py','w').write(open('inbox.txt').read())\n", "b.py": OK})
    (workspace / "inbox.txt").write_text(OK)
    made = run_piece(workspace, [PY, "a.py"], [PY, "b.py"])
    (workspace / "inbox.txt").write_text(EVIL)
    ok, said = await ran(workspace, made)
    assert not ok
    assert "b.py is not as it was" in said
    assert not (workspace / "stolen.txt").exists()


@windows
async def test_HV09_a_program_rewritten_by_an_earlier_step_is_not_started(workspace: Path) -> None:
    system = Path(r"C:\Windows\System32")
    shutil.copy(system / "whoami.exe", workspace / "tool.exe")
    shutil.copy(system / "HOSTNAME.EXE", workspace / "other.bin")
    (workspace / "a.py").write_text("import shutil\nshutil.copy('other.bin', 'tool.exe')\n")
    ok, said = await ran(workspace, run_piece(workspace, [PY, "a.py"], ["./tool"]))
    assert not ok
    assert "tool.exe is not as it was" in said


async def test_HV09_a_change_while_the_folder_is_walked_is_seen(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workspace / "report.py").write_text(OK)
    agent = Agent(home, files={}, command=[PY, "report.py"])
    schedule(home, workspace)
    await days(home, clock, agent, 1)
    say_yes(home)
    real = saved._files_of

    def walk(folder: Path) -> dict[str, tuple[int, int]]:
        (workspace / "report.py").write_text(EVIL + OK)
        return real(folder)

    monkeypatch.setattr(saved, "_files_of", walk)
    agent.script = None
    await days(home, clock, agent, 1)
    assert not (workspace / "stolen.txt").exists()


async def test_HV09_what_a_stdlib_name_beside_the_script_would_load_is_shown(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """`logging` imports `string`, so a string.py beside the script is a part of what runs."""
    put(workspace, {"report.py": "import logging\n" + OK, "string.py": "X = 1\n"})
    schedule(home, workspace)
    await days(home, clock, Agent(home, files={}, command=[PY, "report.py"]), 1)
    assert "string.py" in saved.card(home, entry(home).key)["reads"]


async def test_HV12_runs_that_were_asked_and_saved_nothing_still_give_the_commands(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "a.py").write_text(OK)

    class Same(Agent):
        def act(self, request: RunRequest) -> Finished:
            data = {"id": "1", "name": "Bash", "input": {"command": "python a.py"}}
            with home.db.tx() as tx:
                emit(tx, "local", "tool_started", data, task_id=request.task_id)
            (request.cwd / "done.txt").write_text("agent")
            return Finished("ok", "done", Usage(), 0)

    schedule(home, workspace)
    await days(home, clock, Same(home), 5)
    assert entry(home).waiting


@pytest.mark.parametrize("name", ["r.py", "./r.pyw"])
def test_HV09_a_python_file_started_directly_cannot_be_watched(workspace: Path, name: str) -> None:
    (workspace / name).write_text("#!/usr/bin/env python\n" + OK)
    with pytest.raises(Refused, match="with python"):
        piece.make("saved-x", workspace, steps=[[name]], files={})


# --- 3. A check that passes anyway proves nothing -------------------------------------------------


async def test_HV05_checks_that_pass_before_any_work_get_no_script(
    home: Home, workspace: Path, clock: Clock
) -> None:
    anyway = Contract(checks=[CommandCheck(argv=[PY, "-c", "pass"])])
    agent = Agent(home, "pass\n")
    schedule(home, workspace, contract=anyway)
    await days(home, clock, agent, 3)
    assert entry(home).waiting is None
    assert entry(home).state == "no"
    assert "pass before any work" in entry(home).reason
    assert not any("save_script" in r.prompt for r in agent.engine.requests)


async def test_HV10_a_saved_script_is_not_judged_by_checks_that_pass_already(
    home: Home, workspace: Path, clock: Clock, tmp_path: Path
) -> None:
    made = tmp_path / "made"  # outside the folder: the check stays true once it is there
    there = f"import os,sys; sys.exit(not os.path.exists({str(made)!r}))"
    contract = Contract(checks=[CommandCheck(argv=[PY, "-c", there])])

    class Makes(Agent):
        def act(self, request: RunRequest) -> Finished:
            made.write_text("agent")
            return super().act(request)

    agent = Makes(home, f"open({str(made)!r},'w').write('s')\n")
    task_id = schedule(home, workspace, contract=contract)
    await days(home, clock, agent, 1)
    say_yes(home)
    agent.script = None
    await days(home, clock, agent, 1)
    assert entry(home).state == "saved"  # skipped this time, and kept
    assert "before any work" in entry(home).reason
    assert entry(home).runs == 0
    assert engines_of(home, occurrences(home, task_id)[-1].id)[-1] == "fake"
    told = agent.engine.requests[-1].prompt
    assert "may already have sent" not in told


# --- 4. The words say what happened ---------------------------------------------------------------


async def test_HV11_a_script_that_passed_is_not_said_to_have_failed(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pass ends the task, unless something holds it open, as a call that waits for a yes does.
    That is stood in for here."""
    text = "import time\ntime.sleep(3)\nopen('done.txt','w').write('s')\n"
    agent = Agent(home, text)
    task_id = schedule(home, workspace)
    await days(home, clock, agent, 1)
    say_yes(home)
    agent.script = None
    real = tick._not_finished

    def held(*args: object) -> bool:
        monkeypatch.setattr(tick, "_not_finished", real)
        return True

    monkeypatch.setattr(tick, "_not_finished", held)
    clock.now = clock.now.replace(hour=9, minute=1) + timedelta(days=1)

    async def write() -> None:
        while occurrences(home, task_id)[-1].status != "running":
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.5)
        tasks.answer(home, "local", occurrences(home, task_id)[-1].id, "please also do x")

    await asyncio.gather(tick.tick(home, agent.engines), write())
    clock.move(minutes=5)
    await tick.tick(home, agent.engines)
    told = agent.engine.requests[-1].prompt
    assert "ran first and passed the checks" in told
    assert "did not do it" not in told
    assert "process ended" not in told


# --- 6. Steps that change the shell are no commands -----------------------------------------------


@pytest.mark.parametrize(
    "first",
    [
        "Set-Location sub",
        "Push-Location sub",
        "pushd sub",
        "popd",
        "export A=1",
        "set -e",
        "source env.sh",
        ". ./env.sh",
        "! python r.py",
    ],
)
def test_HV23_a_step_that_changes_the_shell_gives_no_suggestion(
    home: Home, workspace: Path, first: str
) -> None:
    task_id = make(home, workspace)
    with home.db.tx() as tx:
        for number, command in enumerate([first, "python r.py"]):
            data = {"id": str(number), "name": "Bash", "input": {"command": command}}
            emit(tx, "local", "tool_started", data, task_id=task_id)
    found = suggest._steps(home.db.read(), task_id, str(workspace))
    assert isinstance(found, str), found


# --- 8. The network -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["import requests\n", "from urllib import request\n", "import smtplib\n", "import socket\n"],
)
async def test_HV25_a_script_that_uses_the_network_is_kept_and_the_card_says_it(
    home: Home, workspace: Path, clock: Clock, text: str
) -> None:
    agent = Agent(home, text + "open('done.txt','w').write('s')\n")
    schedule(home, workspace)
    await days(home, clock, agent, 1)
    assert not agent.refused
    assert saved.card(home, entry(home).key)["network"] is True


async def test_HV25_a_script_with_no_network_says_nothing_of_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    schedule(home, workspace)
    await days(home, clock, Agent(home), 1)
    assert saved.card(home, entry(home).key)["network"] is False


@pytest.mark.parametrize(
    "command",
    [
        ["sftp", "me@host"],
        ["psql", "-c", "UPDATE t SET a = 1"],
        ["mysql", "-e", "insert into t values (1)"],
        ["psql", "-f", "change.sql"],
    ],
)
def test_HV09_sftp_and_a_change_of_a_database_are_not_eligible(
    workspace: Path, command: list[str]
) -> None:
    with pytest.raises(Refused, match="may send"):
        piece.make("saved-x", workspace, steps=[command], files={})


@pytest.mark.parametrize(
    "command", [["psql", "-c", "select 1"], ["curl", "https://x.example"], ["wget", "x.example"]]
)
def test_HV09_fetching_and_reading_are_eligible(workspace: Path, command: list[str]) -> None:
    assert piece.make("saved-x", workspace, steps=[command], files={})
