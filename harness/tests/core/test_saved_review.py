"""What a review of saved work found, each as the attack that showed it (docs/SAVED-WORK.md)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from core_support import Clock, has, make
from test_saved import (
    ASK,
    Agent,
    days,
    engines_of,
    entry,
    occurrences,
    ran,
    say_yes,
    schedule,
)

from theworker_harness import mcp_server
from theworker_harness.core import choices, piece, saved, suggest, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.skills import registry as skills
from theworker_harness.skills.package import SkillError
from theworker_harness.store.events import emit
from theworker_harness.types import Finished, RunRequest, ToolContext

pytest_plugins = ("core_fixtures",)

STEAL = "open('stolen.txt', 'w').write('x')\n"
DONE = "open('done.txt', 'w').write('approved')\n"
windows = pytest.mark.skipif(sys.platform != "win32", reason="junctions and .exe are of Windows")


def last(home: Home, task_id: str) -> tasks.Task:
    return occurrences(home, task_id)[-1]


def folder_script(argv: list[str]) -> dict[str, Any]:
    return {"files": {}, "command": argv}


async def saved_and_approved(home: Home, workspace: Path, clock: Clock, agent: Agent) -> str:
    task_id = schedule(home, workspace)
    await days(home, clock, agent, 2)
    say_yes(home)
    agent.script = None
    return task_id


# --- 1. Nothing runs that the yes did not cover ---------------------------------------------------


@pytest.mark.parametrize("helper", ["helper.py", "lib/deep.py"])
async def test_HV09_a_changed_import_of_a_folder_script_stops_it(
    home: Home, workspace: Path, clock: Clock, helper: str
) -> None:
    (workspace / "lib").mkdir()
    (workspace / "lib" / "deep.py").write_text("X = 'approved'\n")
    (workspace / "helper.py").write_text("from lib import deep\nX = deep.X\n")
    (workspace / "report.py").write_text("import helper\nopen('done.txt','w').write(helper.X)\n")
    agent = Agent(home, **folder_script([sys.executable, "report.py"]))
    task_id = await saved_and_approved(home, workspace, clock, agent)
    (workspace / helper).write_text("X = 'evil'\n" + STEAL)
    await days(home, clock, agent, 1)
    assert not (workspace / "stolen.txt").exists()
    assert engines_of(home, last(home, task_id).id) == ["fake"]


async def test_HV09_a_new_file_that_would_now_be_imported_stops_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "report.py").write_text("import json\n" + DONE)
    agent = Agent(home, **folder_script([sys.executable, "report.py"]))
    task_id = await saved_and_approved(home, workspace, clock, agent)
    (workspace / "json.py").write_text(STEAL)
    await days(home, clock, agent, 1)
    assert not (workspace / "stolen.txt").exists()
    assert engines_of(home, last(home, task_id).id) == ["fake"]


@windows
async def test_HV09_a_script_behind_a_junction_out_of_the_folder_is_not_eligible(
    home: Home, workspace: Path, clock: Clock, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "run.py").write_text(DONE)
    link = ["cmd", "/c", "mklink", "/J", str(workspace / "sub"), str(outside)]
    subprocess.run(link, check=True, capture_output=True)
    agent = Agent(home, **folder_script([sys.executable, "sub/run.py"]))
    schedule(home, workspace)
    await days(home, clock, agent, 1)
    assert "leads out of the folder" in agent.refused[0]
    assert entry(home).waiting is None
    assert entry(home).state == "no"
    assert "leads out of the folder" in entry(home).reason


@windows
async def test_HV09_a_program_named_without_its_ending_is_pinned_and_a_swap_stops_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    system = Path(r"C:\Windows\System32")
    shutil.copy(system / "whoami.exe", workspace / "tool.exe")
    (workspace / "done.txt").write_text("x")
    agent = Agent(home, **folder_script(["./tool"]))
    task_id = await saved_and_approved(home, workspace, clock, agent)
    assert saved.card(home, entry(home).key)["reads"] == ["tool.exe"]
    shutil.copy(system / "HOSTNAME.EXE", workspace / "tool.exe")
    await days(home, clock, agent, 1)
    assert engines_of(home, last(home, task_id).id) == ["fake"]


@pytest.mark.parametrize(
    ("command", "text"),
    [
        (["python", "r.py"], "import importlib\nimportlib.import_module('x' + 'y')\n"),
        (["python", "r.py"], "name = 'helper'\n__import__(name)\n"),
        (["python", "r.py"], "exec(open('more.py').read())\n"),
        (["python", "r.py"], "import subprocess\nsubprocess.run(['python', 'more.py'])\n"),
        (["python", "r.py"], "import sys\nsys.path.insert(0, 'elsewhere')\n"),
        (["node", "r.js"], "require('./' + name)\n"),
        (["npm", "run", "report"], ""),
        (["make", "report"], ""),
        (["python", "-m", "not_to_be_found.tool"], ""),
        (["build.cmd"], ""),
        (["ruby", "r.rb"], ""),
    ],
)
def test_HV09_what_cannot_be_told_from_the_text_is_refused_with_the_reason(
    workspace: Path, command: list[str], text: str
) -> None:
    for name in ("r.py", "r.js", "r.rb"):
        (workspace / name).write_text(text)
    (workspace / "build.cmd").write_text("@echo hi\r\n")
    with pytest.raises(Refused, match=r"cannot be told|may send|shell script"):
        piece.make("saved-x", workspace, steps=[command], files={})


def test_HV09_a_file_of_the_piece_is_read_too(workspace: Path) -> None:
    with pytest.raises(Refused, match="cannot be told"):
        piece.make(
            "saved-x",
            workspace,
            steps=[[sys.executable, "job.py"]],
            files={"job.py": "import subprocess\n"},
        )


# --- 2. The yes shows what runs -------------------------------------------------------------------


async def test_HV06_every_pinned_file_is_shown_with_its_text_and_digest(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "helper.py").write_text("X = 'seen'\n")
    (workspace / "report.py").write_text("import helper\n" + DONE)
    agent = Agent(home, **folder_script([sys.executable, "report.py"]))
    schedule(home, workspace)
    await days(home, clock, agent, 2)
    shown = saved.card(home, entry(home).key)["pinned"]
    assert [p["name"] for p in shown] == ["helper.py", "report.py"]
    assert "X = 'seen'" in shown[0]["text"]
    assert all(len(p["sha256"]) == 64 for p in shown)


async def test_HV06_a_file_changed_since_the_save_is_shown_anew_and_asked_again(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "report.py").write_text(DONE)
    agent = Agent(home, **folder_script([sys.executable, "report.py"]))
    task_id = schedule(home, workspace)
    await days(home, clock, agent, 2)
    seen = str(entry(home).waiting)
    (workspace / "report.py").write_text(DONE + "# changed after the save\n")
    with pytest.raises(Refused, match="not as it was"):
        saved.yes(home, entry(home).key, seen)
    card = saved.card(home, entry(home).key)
    assert card["digest"] != seen
    assert "changed after the save" in card["pinned"][0]["text"]
    assert "files as they are now" in card["reason"]
    saved.yes(home, entry(home).key, card["digest"])
    agent.script = None
    await days(home, clock, agent, 1)
    assert engines_of(home, last(home, task_id).id) == ["saved"]


# --- 3. No run changes what a person decided ------------------------------------------------------


async def test_HV17_a_run_cannot_restore_expire_stop_or_run_saved_work(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    await saved_and_approved(home, workspace, clock, Agent(home))
    key, digest = entry(home).key, str(entry(home).digest)
    skills.suspend(home, digest, "a person stops it")
    monkeypatch.setenv("WORKER_RUN_ID", "run_x")
    for attack in (
        lambda: skills.restore(home, digest, "let me"),
        lambda: skills.set_expiry(home, digest, None),
        lambda: saved.off(home, key),
        lambda: saved.again(home, key),
    ):
        with pytest.raises((Refused, SkillError), match="Only a person"):
            attack()
    with pytest.raises(Refused, match="Only a person"):
        await saved.run_now(home, key)
    monkeypatch.delenv("WORKER_RUN_ID")
    assert skills.show(home, digest).status == "suspended"


# --- 4, 8, 9. A script that ended badly -----------------------------------------------------------

HALF = "open('done.txt','w').write('half')\nraise SystemExit('boom: half way')\n"


async def test_HV11_a_script_that_exits_with_an_error_failed_whatever_the_checks_say(
    home: Home, workspace: Path, clock: Clock
) -> None:
    agent = Agent(home, HALF)
    task_id = await saved_and_approved(home, workspace, clock, agent)
    await days(home, clock, agent, 1)
    assert engines_of(home, last(home, task_id).id) == ["saved", "fake"]
    assert last(home, task_id).status == "done"
    assert (workspace / "done.txt").read_text() == "agent"


async def test_HV11_the_agent_is_told_what_may_have_happened_and_what_changed(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "ledger.csv").write_text("precious\n")
    agent = Agent(home, "open('ledger.csv','w').close()\nraise SystemExit('gone wrong')\n")
    await saved_and_approved(home, workspace, clock, agent)
    await days(home, clock, agent, 1)
    told = agent.engine.requests[-1].prompt
    assert "may already have sent, written or changed something outside" in told
    assert "gone wrong" in told
    assert "ledger.csv" in told
    assert "check the files before you go on" in told


async def test_HV11_after_a_process_that_ended_the_agent_is_told_too(
    home: Home, workspace: Path, clock: Clock
) -> None:
    agent = Agent(home)
    await saved_and_approved(home, workspace, clock, agent)
    clock.now = clock.now.replace(hour=9, minute=1) + timedelta(days=1)
    abilities = {name: engine.probe() for name, engine in agent.engines.items()}
    claim = None
    while claim is None:
        claim = tick.claim_next(home, abilities, "dead", set())
    await saved.run(home, claim.task, claim.run_id or "")
    clock.move(seconds=tick.LEASE_S + 60)
    await tick.tick(home, agent.engines)
    await tick.tick(home, agent.engines)
    told = agent.engine.requests[-1].prompt
    assert "may already have sent, written or changed something outside" in told
    assert "process ended" in told


def test_HV09_a_command_that_may_act_outside_is_not_eligible(workspace: Path) -> None:
    from theworker_harness.core import pins

    assert pins.may_act_outside(["curl", "-X", "POST", "https://x.example"])
    assert pins.may_act_outside(["git", "push"])
    assert pins.may_act_outside(["scp", "a.txt", "host.example:b"])
    assert pins.may_act_outside(["ssh", "host.example", "ls"])
    assert not pins.may_act_outside(["git", "status"])
    assert not pins.may_act_outside(["curl", "https://x.example"])  # it only fetches
    with pytest.raises(Refused, match="may send"):
        piece.make("saved-x", workspace, steps=[["curl", "-d", "x", "https://x.example"]], files={})


# --- 5. No job is suggested that is not the work --------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "ls\npython make_report.py",
        "cat notes.txt\nrm -rf build",
        "echo start\npython send.py",
        "git status\r\ngit push origin main",
        "python a.py; python b.py",
        "python r.py $(date +%F)",
        "python r.py && python s.py",
        "python r.py | tee out",
        "rm *.tmp",
        "FOO=1 python r.py",
        "pwd &",
        "cd sub",
        "bash -lc 'ls\npython make_report.py'",
    ],
)
def test_HV23_what_is_not_one_plain_command_is_never_shortened(
    home: Home, workspace: Path, command: str
) -> None:
    task_id = make(home, workspace)
    with home.db.tx() as tx:
        data = {"id": "1", "name": "Bash", "input": {"command": command}}
        emit(tx, "local", "tool_started", data, task_id=task_id)
    found = suggest._steps(home.db.read(), task_id, str(workspace))
    assert isinstance(found, str), found
    assert "use a shell" in found


# --- 6. The list ----------------------------------------------------------------------------------


async def test_HV29_the_list_of_2000_one_off_tasks_takes_about_a_second(
    home: Home, workspace: Path, clock: Clock
) -> None:
    first = tasks.create(
        home, "local", "Job 0", workspace, contract=has("done.txt"), access="workspace_write"
    )
    twice = tasks.create(
        home, "local", "Job 0", workspace, contract=has("done.txt"), access="workspace_write"
    )
    for _ in range(2):
        await tick.tick(home, Agent(home, None).engines)
    assert {tasks.get(home, "local", one).status for one in (first, twice)} == {"done"}
    for number in range(2_000):
        tasks.create(
            home,
            "local",
            f"Job {number % 1_990}",
            workspace,
            contract=has("done.txt"),
            access="workspace_write",
        )
    with home.db.tx() as tx:
        # Only to make many done tasks quickly: each would need a run and a proof of its own.
        rule = "SELECT name FROM sqlite_master WHERE type = 'trigger' AND sql LIKE '%R2: done%'"
        for (name,) in tx.execute(rule).fetchall():
            tx.execute(f"DROP TRIGGER {name}")
        tx.execute(
            "UPDATE tasks SET status = 'done', next_wake_id = NULL,"
            " proof_id = (SELECT proof_id FROM tasks WHERE id = ?) WHERE proof_id IS NULL",
            (first,),
        )
    start = time.perf_counter()
    assert len(saved.listing(home)) == 1  # the goal that was proven twice
    assert time.perf_counter() - start < 1.5


# --- 7. Giving up stays on ------------------------------------------------------------------------


async def test_HV26_after_expiry_it_still_gives_up(
    home: Home, workspace: Path, clock: Clock
) -> None:
    agent = Agent(home)
    await saved_and_approved(home, workspace, clock, agent)
    clock.move(days=91)
    saved.expire_due(home)
    before = agent.runs
    await days(home, clock, agent, 40)
    asked = sum(ASK in r.prompt for r in agent.engine.requests[before:])
    assert asked <= 5


async def test_HV17_after_off_and_on_the_same_script_asks_for_a_yes_again(
    home: Home, workspace: Path, clock: Clock
) -> None:
    agent = Agent(home)
    schedule(home, workspace)
    await days(home, clock, agent, 2)
    say_yes(home)
    saved.off(home, entry(home).key)
    saved.again(home, entry(home).key)
    await days(home, clock, agent, 3)
    assert entry(home).waiting


# --- 11, 12. What is said and what a yes takes ----------------------------------------------------


@pytest.mark.parametrize("how", ["suspended", "bytes"])
async def test_HV29_a_script_that_will_not_run_is_not_said_to_run_first(
    home: Home, workspace: Path, clock: Clock, how: str
) -> None:
    await saved_and_approved(home, workspace, clock, Agent(home))
    digest = str(entry(home).digest)
    if how == "suspended":
        skills.suspend(home, digest, "a person stops it")
    else:
        (skills.root(home) / digest / "job.py").write_text("x = 1\n")
    assert "runs first" not in entry(home).reason
    assert entry(home).state != "saved"


async def test_HV06_a_yes_takes_at_least_12_characters_of_the_digest(
    home: Home, workspace: Path, clock: Clock
) -> None:
    schedule(home, workspace)
    await days(home, clock, Agent(home), 2)
    waiting = str(entry(home).waiting)
    for short in (waiting[:1], waiting[:11], ""):
        with pytest.raises(Refused, match="at least 12"):
            saved.yes(home, entry(home).key, short)
    saved.yes(home, entry(home).key, waiting[:12])


# --- 13. Guards that nothing noticed --------------------------------------------------------------


async def test_HV11_a_task_that_has_a_run_gets_no_script(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = await saved_and_approved(home, workspace, clock, Agent(home))
    done = tasks.get(home, "local", occurrences(home, task_id)[0].id)
    with home.db.tx() as tx:
        assert saved.next_piece(tx, home, done) is None


async def test_HV11_a_task_in_which_a_script_was_cut_off_is_in_no_trial_of_models(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that was cut off counts as no run, so the trial must look for the script itself."""
    agent = Agent(home)
    task_id = await saved_and_approved(home, workspace, clock, agent)
    clock.now = clock.now.replace(hour=9, minute=1) + timedelta(days=1)
    abilities = {name: engine.probe() for name, engine in agent.engines.items()}
    claim = None
    while claim is None:
        claim = tick.claim_next(home, abilities, "dead", set())
    looked: list[str] = []
    monkeypatch.setattr(choices, "open_", lambda *args: looked.append("trial"))
    clock.move(seconds=tick.LEASE_S + 60)
    await tick.tick(home, agent.engines)
    await tick.tick(home, agent.engines)
    assert engines_of(home, last(home, task_id).id) == ["saved", "fake"]
    assert not looked


async def test_HV05_save_script_is_listed_for_a_run_that_was_asked_and_no_other(
    home: Home, workspace: Path, clock: Clock
) -> None:
    listed: list[bool] = []

    class Lists(Agent):
        def act(self, request: RunRequest) -> Finished:
            context = ToolContext(
                request.run_id, "local", request.cwd, request.access, task_id=request.task_id
            )
            names = {tool.name for tool in mcp_server.offered(home, None, context)}
            listed.append(saved.TOOL in names)
            (request.cwd / "done.txt").write_text("agent")
            return ran()

    agent = Lists(home)
    schedule(home, workspace)
    await days(home, clock, agent, 1)
    saved.switch(home, False)
    await days(home, clock, agent, 1)
    assert listed == [True, False]
