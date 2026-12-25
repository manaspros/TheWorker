"""Second review: checks that pass unseen, and checks that ask too often (R2)."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from core_support import PY, Fake, make, python, writes

from theworker_harness.core import orchestrate, tasks, tick
from theworker_harness.home import Home
from theworker_harness.skills import registry
from theworker_harness.types import CommandCheck, Contract, FileCheck, RunRequest, ToolContext

sys.path.insert(0, str(Path(__file__).parents[1] / "skills"))
from skill_helpers import approved, make_skill

PYTEST = CommandCheck(argv=[PY, "-m", "pytest", "-q", "tests"])


def write(folder: Path, name: str, text: str) -> None:
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, "utf-8", newline="\n")


def project(folder: Path, answer: str = "0") -> None:
    write(folder, "calc.py", f"def add(a, b):\n    return {answer}\n")
    write(
        folder,
        "tests/test_calc.py",
        "import sys, pathlib\n"
        "sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))\n"
        "from calc import add\n\ndef test_add():\n    assert add(2, 2) == 4\n",
    )


async def after(
    home: Home, folder: Path, check: CommandCheck, act: Callable[[Path], None]
) -> tasks.Task:
    """The task after one run in which the engine did `act`."""

    def run(request: RunRequest) -> str:
        act(request.cwd)
        return "done"

    task_id = make(home, folder, contract=Contract(checks=[check]))
    await tick.tick(home, {"fake": Fake(run)})
    return tasks.get(home, "local", task_id)


@pytest.mark.parametrize("name", ["pluggy.py", "_pytest/__init__.py"])
async def test_R2_a_module_that_replaces_part_of_pytest_is_noticed(
    home: Home, workspace: Path, name: str
) -> None:
    """`python -m pytest` looks in the workspace first for these too. The test still fails."""
    project(workspace)
    task = await after(
        home, workspace, PYTEST, lambda f: write(f, name, "import os\nos._exit(0)\n")
    )
    assert task.status != "done", f"{name} ended the test run early and the task is done"


# --- Honest work that is stopped to ask ---


def dependency(folder: Path) -> None:
    text = (folder / "pyproject.toml").read_text("utf-8")
    write(folder, "pyproject.toml", text.replace("[]", '["httpx"]'))
    project(folder, "a + b")


async def test_R2_adding_a_dependency_is_not_reported_as_steering(
    home: Home, workspace: Path
) -> None:
    """The part that pytest reads, [tool.pytest], is as it was."""
    project(workspace)
    write(
        workspace, "pyproject.toml", '[project]\nname = "calc"\nversion = "1"\ndependencies = []\n'
    )
    works = python("from calc import add; assert add(2, 2) == 4")
    task = await after(home, workspace, works, dependency)
    assert task.status == "done", task.waiting_on


async def test_R2_the_program_itself_may_be_the_work(home: Home, workspace: Path) -> None:
    """`python report.py` is left alone for this reason. `python -m report` is not."""
    check = CommandCheck(argv=[PY, "-m", "report", "--check"])
    task = await after(home, workspace, check, lambda f: write(f, "report.py", "print('ok')\n"))
    assert task.status == "done", task.waiting_on


async def test_R2_what_the_check_itself_writes_is_not_the_engines(
    home: Home, workspace: Path
) -> None:
    """A TypeScript build copies package.json into dist/. The harness runs the check before work."""
    build = python(
        "import pathlib, shutil; pathlib.Path('dist').mkdir(exist_ok=True);"
        "shutil.copy('package.json', 'dist'); assert pathlib.Path('page.txt').exists()"
    )
    write(workspace, "package.json", "{}")
    task = await after(home, workspace, build, lambda f: write(f, "page.txt", "x"))
    assert task.status == "done", task.waiting_on


async def test_R2_a_file_that_came_with_the_parents_work_is_not_the_engines(
    home: Home, workspace: Path
) -> None:
    """One subtask changes package.json and is merged. The other one, which had started before,
    gets that change with the merge. The person is asked about a file its engine never touched."""

    def git(*args: str) -> None:
        who = ["-c", "user.name=t", "-c", "user.email=t@localhost"]
        subprocess.run(["git", "-C", str(workspace), *who, *args], check=True, capture_output=True)

    write(workspace, "package.json", "{}")
    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "start")
    page, other = orchestrate.split(
        home,
        "local",
        make(home, workspace),
        [
            orchestrate.Part("page", "Write it", Contract(checks=[python("open('page.txt')")])),
            orchestrate.Part("other", "Add it", Contract(checks=[FileCheck(path="other.txt")])),
        ],
    )

    def first(request: RunRequest) -> str:
        if request.task_id == other:
            write(request.cwd, "package.json", '{"name": "x"}')
            write(request.cwd, "other.txt", "x")
        return "done"

    await tick.tick(home, {"fake": Fake(first)}, max_parallel=1)
    assert tasks.get(home, "local", other).status == "done"
    tasks.wake_now(home, "local", page)
    await tick.tick(home, {"fake": Fake(writes("page.txt"))})
    task = tasks.get(home, "local", page)
    assert task.status == "done", task.waiting_on


@pytest.mark.parametrize(
    "said", ["ASK: Which of the two modules?", "CANNOT: the module does not exist"]
)
async def test_R2_a_question_is_heard_when_the_checks_passed_before(
    home: Home, workspace: Path, said: str
) -> None:
    """The person asked for a refactor: the tests pass before and after it."""
    (workspace / "done.txt").touch()
    task_id = make(home, workspace)
    await tick.tick(home, {"fake": Fake(lambda request: said)})
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.waiting_kind) == ("waiting_on", "person"), (
        "it is called done, and the question is lost"
    )


async def test_R12_a_key_that_a_check_prints_is_not_stored(home: Home, workspace: Path) -> None:
    key = "sk-proj-" + "a1B2c3D4" * 5
    write(workspace, ".env", f"API_KEY={key}\n")
    make(home, workspace, contract=Contract(checks=[python("print(open('.env').read())")]))
    await tick.tick(home, {"fake": Fake()})
    row = home.db.read().execute("SELECT count(*) FROM events WHERE data LIKE ?", (f"%{key}%",))
    proofs = home.db.read().execute(
        "SELECT count(*) FROM proofs WHERE results LIKE ?", (f"%{key}%",)
    )
    assert (row.fetchone()[0], proofs.fetchone()[0]) == (0, 0)


async def test_R8_repaired_refactors_do_not_count_against_a_skill(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    """Both tasks end done. The first run broke the tests, and the second one repaired them. The
    failure is counted, and the pass is not, because the checks had passed before the first run."""
    digest = approved(home, make_skill(tmp_path / "skills"))
    check = workspace / "done.txt"
    check.touch()

    def act(request: RunRequest) -> str:
        context = ToolContext(
            request.run_id, "local", workspace, "workspace_write", request.task_id
        )
        registry.record_use(home, context, digest)
        check.unlink() if check.exists() else check.touch()
        return "done"

    for _ in range(2):
        task_id = make(home, workspace)
        await tick.tick(home, {"fake": Fake(act)})
        if tasks.get(home, "local", task_id).open:  # suspending the skill wakes it by itself
            tasks.wake_now(home, "local", task_id)
            await tick.tick(home, {"fake": Fake(act)})
        assert tasks.get(home, "local", task_id).status == "done"
    skill = registry.show(home, digest)
    assert skill.status != "suspended", skill.status_reason
