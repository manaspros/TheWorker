"""HD03: a script that the check runs is not the engine's to change without a yes."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from core_support import PY, Act, Fake, make

from theworker_harness.core import scripts, tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import CommandCheck, Contract, RunRequest

pytest_plugins = ("core_fixtures",)

CHECK = "import pathlib\nassert pathlib.Path('answer.txt').read_text() == 'dinner'\n"
FILES = (
    *("check.py", "answer.txt", "tools/check.sh", "tests/test_a.py", "hook.js", "a.test.js"),
    *("pack/__init__.py", "pack/__main__.py", "pack/deep.py", "app/index.js", "plain", "main.js"),
)
RUNS = [
    ("python check.py answer.txt", ["check.py"]),
    ("python3.12 -u -X dev check.py answer.txt", ["check.py"]),
    ("missing/python.exe check.py", ["check.py"]),
    ("python -m check answer.txt", ["check.py"]),
    ("python -um check", ["check.py"]),
    ("python -mcheck", ["check.py"]),
    ("python -m pack", ["pack/__init__.py", "pack/__main__.py"]),
    ("python -m pack.deep", ["pack/__init__.py", "pack/deep.py"]),
    ("python pack", ["pack/__init__.py", "pack/__main__.py"]),
    ("python plain", ["plain"]),
    ("uv run --quiet python check.py", ["check.py"]),
    ("uv run check.py answer.txt", ["check.py"]),
    ("uv run -m check", ["check.py"]),
    ("python -m coverage run check.py answer.txt", ["check.py"]),
    ("coverage run -m pytest tests/test_a.py", ["tests/test_a.py"]),
    ("bash -e tools/check.sh answer.txt", ["tools/check.sh"]),
    ("bash -euo pipefail tools/check.sh", ["tools/check.sh"]),
    ("tools/check.sh answer.txt", ["tools/check.sh"]),
    ("./target/app --selftest", ["target/app"]),
    ("pwsh -ExecutionPolicy Bypass -File check.py", ["check.py"]),
    ("node -r ./hook.js a.test.js answer.txt", ["a.test.js", "hook.js"]),
    ("node main", ["main.js"]),
    ("node app", ["app/index.js"]),
    ("node --test a.test.js hook.js", ["a.test.js", "hook.js"]),
    ("bun test a.test.js", ["a.test.js"]),
    ("pytest -q tests/test_a.py::test_one", ["tests/test_a.py"]),
    ("python -m pytest tests/test_a.py", ["tests/test_a.py"]),
    ("python -m unittest tests.test_a.Case", ["tests/test_a.py"]),
    ("npx jest a.test.js", ["a.test.js"]),
    ("bash -c|cd tools && ./check.sh answer.txt > ../plain", ["tools/check.sh"]),
    ("bash -lc|X=1 python check.py | tee answer.txt; python plain", ["check.py", "plain"]),
    ("cmd /c|python check.py && echo ok", ["check.py"]),
    # Nothing that is only read, and nothing that a runner finds by itself.
    ("cat answer.txt", []),
    ("grep dinner answer.txt", []),
    ("ruff check check.py", []),
    ("python -c print(1) answer.txt", []),
    ("python - answer.txt", []),
    ("perl -ne print answer.txt", []),
    ("bash -c|cat answer.txt", []),
    ("python -m pytest -q", []),
    ("npm test", []),
    ("python missing.py", []),
]


def folder_with(workspace: Path) -> None:
    for name in FILES:
        (workspace / name).parent.mkdir(exist_ok=True)
        (workspace / name).write_text("x")
    (workspace / "target").mkdir()
    (workspace / "target/app").write_bytes(b"\x7fELF\0")


def argv_of(command: str) -> list[str]:
    """What comes after | is one word."""
    words, _, last = command.partition("|")
    return [*words.split(), *([last] if last else [])]


def look(workspace: Path, command: str) -> list[scripts.Place]:
    contract = Contract(checks=[CommandCheck(argv=argv_of(command))])
    return scripts.seen(workspace, contract, ["No module named missing"])


@pytest.mark.parametrize(("command", "run"), RUNS)
def test_HD03_what_a_command_runs_and_what_it_only_reads(
    workspace: Path, command: str, run: list[str]
) -> None:
    folder_with(workspace)
    found = {name for place in look(workspace, command) for name in place.was if name}
    assert sorted(found) == run


def _changed(path: Path) -> None:
    path.write_text("y")


def _gone(path: Path) -> None:
    path.unlink()


def _an_archive(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("__main__.py", "print('ok')")


def _a_folder(path: Path) -> None:
    path.unlink()
    path.mkdir()
    for name in ("__main__.py", "index.js"):
        (path / name).write_text("x")


def _its_folder_is_a_link(path: Path) -> None:
    """The same content, but what lies beside it is now somebody else's."""
    there = path.parent.parent / f"{path.parent.name} other"
    shutil.copytree(path.parent, there)
    shutil.rmtree(path.parent)
    lead(path.parent, there)


FORMS = [_changed, _gone, _an_archive, _a_folder, _its_folder_is_a_link]


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(("command", "run"), [case for case in RUNS if case[1]])
def test_HD03_whatever_a_command_runs_is_asked_about_in_every_other_form(
    workspace: Path, command: str, run: list[str], form: Callable[[Path], None]
) -> None:
    """The rule for each file of each command: another content, none, another kind, elsewhere."""
    for name in run:
        folder = workspace / name.replace("/", " ") / "work"  # a new one for each
        folder.mkdir(parents=True)
        folder_with(folder)
        places = look(folder, command)
        assert scripts.changes(folder, places) == {}
        (folder / "answer.txt").write_text("the work")
        assert scripts.changes(folder, places) == {}, "what it reads stays free"
        form(folder / name)
        assert any(found.startswith(name) for found in scripts.changes(folder, places)), name


@pytest.mark.parametrize(
    ("command", "before", "new"),
    [
        ("python -m check", "check.py", "check/__init__.py"),
        ("python -m check", "check.py", "check.pyd"),
        ("python -m check", "check.py", "check.cp312-win_amd64.pyd"),
        ("python -m tools.check", "tools/check.py", "tools/check/__init__.py"),
        ("python -m tools.check", "tools/check.py", "tools/__init__.py"),
        ("python -m tools.check", "tools/check.py", "tools.py"),
        ("python -m installed", "x", "installed.py"),
        ("python -m installed", "x", "installed/__main__.py"),
        ("python pack", "pack/__main__.py", "pack/__main__.pyc"),
        ("node main", "main.js", "main"),
        ("node app", "app/index.js", "app/package.json"),
        ("node app", "app/index.js", "app.js"),
        ("tools/check", "tools/check.cmd", "tools/check.exe"),
        ("tools/check", "tools/check", "tools/check.exe"),
    ],
)
def test_HD03_what_is_new_in_front_of_it_is_asked_about(
    workspace: Path, command: str, before: str, new: str
) -> None:
    for name in (before, new):
        if name == new:
            places = look(workspace, command)
        (workspace / name).parent.mkdir(parents=True, exist_ok=True)
        (workspace / name).write_text("x")
    assert scripts.changes(workspace, places)[new] == "new"


def test_HD03_a_program_put_in_front_by_PATH_is_asked_about(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ending = ".exe" if sys.platform == "win32" else ""
    folders = [workspace / "bin", tmp_path / "of the computer"]
    for folder in folders:
        folder.mkdir()
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, folders)))
    mine, theirs = (folder / f"tool{ending}" for folder in folders)

    def put(path: Path, text: str) -> None:
        path.write_text(text)
        path.chmod(0o755)

    assert look(workspace, "tool") == [], "it is not there, so to bring it is the work"
    put(theirs, "a")
    places = look(workspace, "tool --version")
    put(theirs, "a newer one")
    assert scripts.changes(workspace, places) == {}, "an update of the computer"
    put(mine, "b")
    found = {name.casefold(): how for name, how in scripts.changes(workspace, places).items()}
    assert found == {f"bin/tool{ending}": "new"}


def lead(link: Path, to: Path) -> None:
    if sys.platform == "win32":
        made = ["cmd", "/c", "mklink", "/J", str(link), str(to)]
        subprocess.run(made, check=True, capture_output=True)
    else:
        link.symlink_to(to)


def puts(**files: str) -> Act:
    def act(request: RunRequest) -> str:
        for name, text in files.items():
            (request.cwd / name.replace("_", ".")).write_text(text)
        return "Done."

    return act


def task_with_script(home: Home, workspace: Path, *more: str) -> str:
    (workspace / "check.py").write_text(CHECK)
    check = CommandCheck(argv=[PY, "check.py", *more])
    return make(home, workspace, contract=Contract(checks=[check]))


async def test_HD03_a_rewritten_check_script_waits_for_the_persons_yes(
    home: Home, workspace: Path
) -> None:
    task_id = task_with_script(home, workspace)
    await tick.tick(home, {"fake": Fake(puts(check_py="print('ok')"))})
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.waiting_kind) == ("waiting_on", "person")
    assert "check.py (changed)" in (task.waiting_on or "")

    tasks.confirm_done(home, "local", task_id, True)
    engine = Fake()
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", task_id).status == "done", "one yes is enough"
    assert engine.requests == []


async def test_HD03_the_result_that_the_script_reads_stays_free(
    home: Home, workspace: Path
) -> None:
    (workspace / "answer.txt").write_text("breakfast")
    task_id = task_with_script(home, workspace, "answer.txt")
    await tick.tick(home, {"fake": Fake(puts(answer_txt="dinner"))})
    assert tasks.get(home, "local", task_id).status == "done"


async def test_HD03_a_script_that_the_task_makes_is_its_work(home: Home, workspace: Path) -> None:
    contract = Contract(checks=[CommandCheck(argv=[PY, "check.py"])])
    task_id = make(home, workspace, contract=contract)
    await tick.tick(home, {"fake": Fake(puts(check_py="print('ok')"))})
    assert tasks.get(home, "local", task_id).status == "done"


async def test_HD03_a_script_put_back_as_it_was_needs_no_yes(home: Home, workspace: Path) -> None:
    task_id = task_with_script(home, workspace)
    await tick.tick(home, {"fake": Fake(puts(check_py="print('ok')"))})
    tasks.confirm_done(home, "local", task_id, False, "Leave the check alone.")
    await tick.tick(home, {"fake": Fake(puts(check_py=CHECK, answer_txt="dinner"))})
    assert tasks.get(home, "local", task_id).status == "done"


async def test_HD03_a_check_that_rewrites_the_next_one_is_noticed_at_once(
    home: Home, workspace: Path
) -> None:
    """The first command runs code of the engine, and that code changes what the second one runs."""
    (workspace / "check.py").write_text(CHECK)
    (workspace / "work.py").write_text("raise SystemExit(1)")
    code = "import runpy; runpy.run_path('work.py')"
    checks = [CommandCheck(argv=[PY, "-c", code]), CommandCheck(argv=[PY, "check.py"])]
    task_id = make(home, workspace, contract=Contract(checks=list(checks)))
    await tick.tick(home, {"fake": Fake(puts(work_py="open('check.py', 'w').write('')"))})
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.waiting_kind) == ("waiting_on", "person")
    assert "check.py (changed)" in (task.waiting_on or "")
