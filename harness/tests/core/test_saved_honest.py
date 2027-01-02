"""A third review of saved work: nothing that stops an honest job (docs/SAVED-WORK.md)."""

from __future__ import annotations

import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Clock, make
from test_saved import Agent, days, engines_of, entry, occurrences, say_yes, schedule
from test_saved_guard import OK, put, ran, run_piece

from theworker_harness.core import piece, saved, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.types import CommandCheck, Contract, Finished, RunRequest

pytest_plugins = ("core_fixtures",)
PY = sys.executable
CLEAN = "from pathlib import Path\nfor p in Path('.').glob('*.tmp'):\n    p.unlink()\n"


def check(code: str) -> Contract:
    return Contract(checks=[CommandCheck(argv=[PY, "-c", code])])


class Cleans(Agent):
    def act(self, request: RunRequest) -> Finished:
        for path in request.cwd.glob("*.tmp"):
            path.unlink()
        return super().act(request)


def skips(home: Home) -> int:
    query = "SELECT count(*) FROM events WHERE data LIKE '%not run today%'"
    return int(home.db.read().execute(query).fetchone()[0])


async def test_HV10_a_quiet_day_skips_the_script_and_keeps_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    contract = check("import glob,sys; sys.exit(bool(glob.glob('*.tmp')))")
    agent = Cleans(home, CLEAN)
    task_id = schedule(home, workspace, contract=contract)
    yes = []
    for day in range(7):
        if day not in (3, 4):
            (workspace / "x.tmp").write_text("x")
        await days(home, clock, agent, 1)
        if entry(home).waiting:
            say_yes(home)
            yes.append(day)
    engines = [engines_of(home, o.id) for o in occurrences(home, task_id)]
    assert yes == [0]
    assert engines[3:] == [["saved", "fake"], ["saved", "fake"], ["saved"], ["saved"]]
    assert entry(home).state == "saved"
    assert sum("save_script" in r.prompt for r in agent.engine.requests) == 1
    assert skips(home) == 1
    assert "0" not in saved.find(home, entry(home).key)["recent"]  # counted against nothing


async def test_HV10_a_check_that_holds_since_the_first_day_skips_and_says_so_once(
    home: Home, workspace: Path, clock: Clock
) -> None:
    contract = check("import glob,sys; sys.exit(not glob.glob('*one.tx*'))")
    agent = Agent(home)
    task_id = schedule(home, workspace, contract=contract)
    await days(home, clock, agent, 1)
    say_yes(home)
    await days(home, clock, agent, 4)
    assert engines_of(home, occurrences(home, task_id)[-1].id) == ["saved", "fake"]
    assert entry(home).state == "saved"
    assert "before any work" in entry(home).reason
    assert skips(home) == 1
    assert occurrences(home, task_id)[-1].status == "done"


async def test_HV05_one_off_tasks_seen_once_leave_no_row(home: Home, workspace: Path) -> None:
    agent = Agent(home, None)
    for number in range(5):
        tasks.create(
            home,
            "local",
            f"Refactor module {number}",
            workspace,
            access="workspace_write",
            contract=check("pass"),
        )
        await tick.tick(home, agent.engines)
    assert home.db.read().execute("SELECT count(*) FROM saved_jobs").fetchone()[0] == 0
    assert saved.listing(home) == []


@pytest.mark.parametrize("months", [3, 4, 12])
async def test_HV26_a_schedule_that_would_outlast_its_script_is_not_asked(
    home: Home, workspace: Path, clock: Clock, months: int
) -> None:
    agent = Agent(home)
    rule = f"FREQ=MONTHLY;INTERVAL={months};BYMONTHDAY=1;BYHOUR=9"
    task_id = make(home, workspace, rule=rule, access="workspace_write")
    for _ in range(3):
        wake = tasks.get(home, "local", task_id).wake
        assert wake
        clock.now = wake.due_at + timedelta(minutes=1)
        await tick.tick(home, agent.engines)
        await tick.tick(home, agent.engines)
    assert not any("save_script" in r.prompt for r in agent.engine.requests)
    assert entry(home).state == "no"
    assert "90 days" in entry(home).reason


async def test_HV26_a_schedule_every_other_month_is_still_asked(
    home: Home, workspace: Path, clock: Clock
) -> None:
    agent = Agent(home)
    rule = "FREQ=MONTHLY;INTERVAL=2;BYMONTHDAY=1;BYHOUR=9"
    task_id = make(home, workspace, rule=rule, access="workspace_write")
    wake = tasks.get(home, "local", task_id).wake
    assert wake
    clock.now = wake.due_at + timedelta(minutes=1)
    await tick.tick(home, agent.engines)
    await tick.tick(home, agent.engines)
    assert entry(home).waiting


async def test_HV05_the_list_gives_the_true_reason_after_a_quiet_day(
    home: Home, workspace: Path, clock: Clock
) -> None:
    contract = check("import glob,sys; sys.exit(not glob.glob('*one.tx*'))")
    agent = Agent(home, None)  # asked on day 1, saves nothing
    schedule(home, workspace, contract=contract)
    await days(home, clock, agent, 2)
    said = entry(home)
    assert said.state == "not yet"
    assert "before the work" in said.reason
    assert "Not eligible" not in said.reason


def venv(folder: Path) -> str:
    """A virtual environment in the folder, with a package installed in it that runs a file the
    way jinja2 runs a template."""
    subprocess.run([PY, "-m", "venv", "--without-pip", str(folder / ".venv")], check=True)
    windows = sys.platform == "win32"
    version = f"python{sys.version_info[0]}.{sys.version_info[1]}"
    site = folder / ".venv" / ("Lib" if windows else f"lib/{version}") / "site-packages"
    render = "def render(path):\n    exec(compile(open(path).read(), path, 'exec'), {})\n"
    (site / "templating.py").write_text(render)
    return str(Path(".venv") / ("Scripts/python.exe" if windows else "bin/python"))


def site_of(folder: Path) -> Path:
    return next(folder.glob(".venv/**/site-packages"))


async def test_HV09_a_data_file_that_an_installed_package_runs_passes(workspace: Path) -> None:
    python = venv(workspace)
    put(workspace, {"job.py": "import templating\ntemplating.render('templates/r.html')\n"})
    put(workspace, {"templates/r.html": OK})
    ok, said = await ran(workspace, run_piece(workspace, [python, "job.py"]))
    assert ok, said
    assert (workspace / "done.txt").exists()


async def test_HV09_code_of_the_folder_that_runs_a_data_file_is_still_checked(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("theworker_harness.core.pins._LOADER_NAMES", frozenset())
    line = "exec(compile(open('data.txt').read(), 'data.txt', 'exec'))\n"
    put(workspace, {"job.py": line, "data.txt": OK})
    ok, said = await ran(workspace, run_piece(workspace, [PY, "job.py"]))
    assert not ok
    assert "data.txt" in said


@pytest.mark.parametrize(
    "text",
    [
        "import multiprocessing\n",
        "from multiprocessing import Pool\n",
        "from concurrent.futures import ProcessPoolExecutor\n",
        "import concurrent.futures as f\nf.ProcessPoolExecutor()\n",
    ],
)
def test_HV09_other_processes_are_refused_when_saving(workspace: Path, text: str) -> None:
    (workspace / "r.py").write_text(text)
    with pytest.raises(Refused, match="other processes"):
        piece.make("saved-x", workspace, steps=[[PY, "r.py"]], files={})


FINDER = "__editable___app_finder"


@pytest.mark.parametrize("kind", ["path", "finder"])
async def test_HV09_an_editable_install_of_the_folder_is_pinned(workspace: Path, kind: str) -> None:
    python = venv(workspace)
    put(workspace, {"src/app/__init__.py": "from app.more import X\n"})
    put(workspace, {"src/app/more.py": "X = 1\n"})
    put(workspace, {"job.py": "import app\n" + OK})
    site = site_of(workspace)
    if kind == "path":
        (site / "_app.pth").write_text(str(workspace / "src") + "\n")
    else:
        hook = (
            "import sys\nfrom importlib.machinery import PathFinder\n"
            f"MAPPING = {{'app': {str(workspace / 'src' / 'app')!r}}}\n"
            "class F:\n    @classmethod\n    def find_spec(cls, name, path=None, target=None):\n"
            "        if name in MAPPING:\n"
            f"            return PathFinder.find_spec(name, [{str(workspace / 'src')!r}])\n"
            "def install():\n    sys.meta_path.append(F)\n"
        )
        (site / f"{FINDER}.py").write_text(hook)
        (site / "_app.pth").write_text(f"import {FINDER}; {FINDER}.install()\n")
    made = run_piece(workspace, [python, "job.py"])
    assert {"src/app/__init__.py", "src/app/more.py"} <= {name for name, _ in made[1].reads}
    ok, said = await ran(workspace, made)
    assert ok, said
    (workspace / "src/app/more.py").write_text("X = 2\n")
    ok, said = await ran(workspace, made)
    assert not ok
    assert "src/app/more.py" in said


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
async def test_HV08_a_script_that_prints_a_check_mark_runs(workspace: Path, stream: str) -> None:
    (workspace / "r.py").write_text(
        f"import sys\nprint('done \\u2713 \\u20ac', file=sys.{stream})\n"
        "open('n.txt', 'w').write('\\u2713')\n"
    )
    ok, said = await ran(workspace, run_piece(workspace, [PY, "r.py"]))
    assert ok, said
    assert "\u2713" in said or stream == "stderr"
