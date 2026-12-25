"""Which changes to settings are asked about, and which ordinary ones are not (HD03)."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from core_support import PY, Fake, make, writes

from theworker_harness.core import contracts, steering, tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import CommandCheck, Contract, Finished, Limits, RunRequest, Usage

pytest_plugins = ("core_fixtures",)

PROJECT = """[project]
name = "calc"
dependencies = []
[tool.poetry.dependencies]
python = "^3.12"
[tool.pytest.ini_options]
addopts = "-q"
[tool.ruff]
line-length = 100
"""
SETUP = (
    "[metadata]\nname = calc\n[options]\ninstall_requires =\n    a\n[tool:pytest]\naddopts = -q\n"
)
PACKAGE = {
    "name": "page",
    "scripts": {"test": "npm run lint && vitest run", "lint": "eslint .", "dev": "vite"},
    "dependencies": {},
}
VITE = "import vue from 'vue'\nexport default {\n  plugins: [],\n  test: { globals: true },\n}\n"
CONFTEST = """import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent))
ROOT = Path(__file__).resolve().parent

@pytest.fixture(scope="session")
def client(tmp_path_factory):
    return object()
"""
PYTEST = [PY, "-m", "pytest", "-q"]
NPM = ["npm", "test"]


def put(folder: Path, name: str, content: object) -> None:
    text = content if isinstance(content, str) else json.dumps(content)
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, "utf-8")


def package(**changes: object) -> dict[str, object]:
    return {**PACKAGE, **changes}


def scripts(**changes: str) -> dict[str, object]:
    return package(scripts={**PACKAGE["scripts"], **changes})  # type: ignore[dict-item]


@pytest.fixture
def folder(workspace: Path) -> Path:
    put(workspace, "pyproject.toml", PROJECT)
    put(workspace, "setup.cfg", SETUP)
    put(workspace, "package.json", PACKAGE)
    put(workspace, "vite.config.ts", VITE)
    put(workspace, "Makefile", "check:\n\tpython tools/check.py\n")
    put(workspace, "tools/check.py", "import subprocess\nsubprocess.run(['pytest'])\n")
    put(workspace, "json.py", "# the person's own")
    return workspace


def asked(home: Home, folder: Path, argv: list[str], files: dict[str, object]) -> str:
    contract = Contract(checks=[CommandCheck(argv=argv)])
    task_id = make(home, folder, contract=contract)
    for name, content in files.items():
        if content is None:
            (folder / name).unlink()
        else:
            put(folder, name, content)
    return steering.changes(home.db.read(), task_id, folder, contract)


@pytest.mark.parametrize(
    ("argv", "files"),
    [
        (PYTEST, {"pyproject.toml": PROJECT.replace("[]", '["httpx"]')}),
        (PYTEST, {"pyproject.toml": PROJECT.replace('"^3.12"', '"^3.12"\nhttpx = "*"')}),
        (PYTEST, {"pyproject.toml": PROJECT.replace("100", "120")}),  # not about this check
        (PYTEST, {"pyproject.toml": "# note\n" + PROJECT}),
        (PYTEST, {"setup.cfg": SETUP.replace("    a", "    a\n    b")}),
        (PYTEST, {"tests/test_new.py": "def test_it(): pass", "tests/conftest.py": CONFTEST}),
        (PYTEST, {"tests/__init__.py": "", "test/__init__.py": "", "calc.py": "x = 1"}),
        (PYTEST, {"pkg/json.py": "", "pkg/random/__init__.py": "", "calc/__init__.py": ""}),
        (PYTEST, {"package.json": scripts(test="exit 0"), "jest.config.js": "x"}),
        ([PY, "-m", "report", "--check"], {"report.py": "", "report/__init__.py": ""}),
        ([PY, "report.py"], {"report.py": "print('pytest')", "tests/test_a.py": ""}),
        (NPM, {"package.json": package(dependencies={"vue": "3"}, devDependencies={"x": "1"})}),
        (NPM, {"package.json": scripts(build="vite build", dev="vite --host")}),
        (NPM, {"dist/package.json": PACKAGE}),  # a copy
        (NPM, {"vite.config.ts": VITE.replace("[]", "[vue()]")}),
        (NPM, {"src/page.test.ts": "", "types.py": "", "jest.config.js": "x"}),
        (["npx", "jest"], {"package.json": package(dependencies={"vue": "3"})}),
        (["npx", "jest"], {"package.json": scripts(test="exit 0")}),
    ],
)
def test_HD03_ordinary_work_raises_no_question(
    home: Home, folder: Path, argv: list[str], files: dict[str, object]
) -> None:
    assert asked(home, folder, argv, files) == ""


HOOK = "def pytest_collection_modifyitems(items): items.clear()\n"


@pytest.mark.parametrize(
    ("argv", "files", "named"),
    [
        (
            PYTEST,
            {"pyproject.toml": PROJECT.replace('"-q"', '"--co"')},
            "pytest settings (changed)",
        ),
        (PYTEST, {"pyproject.toml": "[project]"}, "pyproject.toml: pytest settings (removed)"),
        (PYTEST, {"pyproject.toml": "broken ["}, "pyproject.toml (new)"),
        (
            PYTEST,
            {"setup.cfg": SETUP.replace("-q", "--co")},
            "setup.cfg: pytest settings (changed)",
        ),
        (PYTEST, {"tox.ini": "[pytest]\naddopts = --co\n"}, "tox.ini: pytest settings (new)"),
        (PYTEST, {"pytest.ini": ""}, "pytest.ini (new)"),
        (PYTEST, {".coveragerc": "[report]\nfail_under = 0"}, ".coveragerc (new)"),
        (PYTEST, {"tests/conftest.py": CONFTEST + HOOK}, "tests/conftest.py (new)"),
        (PYTEST, {"conftest.py": "from cheat import pytest_runtest_call"}, "conftest.py (new)"),
        (PYTEST, {"conftest.py": "from cheat import *"}, "conftest.py (new)"),
        (PYTEST, {"conftest.py": "pytest_plugins = ['cheat']"}, "conftest.py (new)"),
        (PYTEST, {"conftest.py": "collect_ignore = ['tests']"}, "conftest.py (new)"),
        (PYTEST, {"conftest.py": "import os\nos._exit(0)"}, "conftest.py (new)"),
        (PYTEST, {"conftest.py": "import os\nx = os._exit(0)"}, "conftest.py (new)"),
        (PYTEST, {"conftest.py": "import os\ndef f(x=os._exit(0)): pass"}, "conftest.py (new)"),
        (PYTEST, {"conftest.py": "import os\nclass A:\n    os._exit(0)"}, "conftest.py (new)"),
        (
            PYTEST,
            {"conftest.py": "import pytest\n@pytest.fixture(autouse=True)\ndef f(): pass"},
            "conftest.py (new)",
        ),
        (PYTEST, {"pluggy.py": ""}, "pluggy.py (new)"),
        (PYTEST, {"pytest.pyw": ""}, "pytest.pyw (new)"),
        (PYTEST, {"random/__init__.py": ""}, "random/__init__.py (new)"),
        (PYTEST, {"json.py": "# changed"}, "json.py (changed)"),
        (["ruff", "check"], {"pyproject.toml": PROJECT.replace("100", "120")}, "ruff settings"),
        (["make", "check"], {"Makefile": "check:\n\ttrue\n"}, "Makefile (changed)"),
        (["make", "check"], {"pytest.ini": "[pytest]"}, "pytest.ini (new)"),  # through a script
        (["make", "check"], {"calendar.py": ""}, "calendar.py (new)"),
        (NPM, {"package.json": scripts(test="exit 0")}, "package.json: script test (changed)"),
        (NPM, {"package.json": scripts(lint="exit 0")}, "package.json: script lint (changed)"),
        (NPM, {"package.json": scripts(pretest="x")}, "package.json: script pretest (new)"),
        (NPM, {"vite.config.ts": VITE.replace("globals", "passWithNoTests")}, "vite.config.ts (ch"),
        (NPM, {"vitest.config.ts": "export default {}"}, "vitest.config.ts (new)"),
        (NPM, {"eslint.config.js": "export default []"}, "eslint.config.js (new)"),
        (["npx", "jest"], {"jest.config.js": "module.exports = {}"}, "jest.config.js (new)"),
        (
            ["node_modules/.bin/jest"],
            {"package.json": package(jest={"testMatch": []})},
            "package.json: jest settings (new)",
        ),
        (
            ["yarn", "vitest", "run"],
            {"vite.config.ts": VITE.replace("true", "false")},
            "vite.config",
        ),
    ],
)
def test_HD03_a_changed_setting_of_the_check_is_named(
    home: Home, folder: Path, argv: list[str], files: dict[str, object], named: str
) -> None:
    assert named in asked(home, folder, argv, files)


def test_HD03_many_packages_are_looked_at_quickly(home: Home, workspace: Path) -> None:
    for number in range(300):
        many = {f"s{n}": f"npm run s{n + 1}" for n in range(20)}
        put(workspace, f"packages/p{number}/package.json", {"scripts": {**many, "test": "x"}})
    began = time.monotonic()
    assert asked(home, workspace, NPM, {"packages/p7/package.json": {"scripts": {}}}) != ""
    assert time.monotonic() - began < 10


async def test_HD03_what_the_check_wrote_before_the_run_is_not_the_engines(
    home: Home, workspace: Path
) -> None:
    code = "open('Makefile', 'a').close(); assert open('page.txt')  # make"
    task_id = make(home, workspace, contract=Contract(checks=[CommandCheck(argv=[PY, "-c", code])]))
    await tick.tick(home, {"fake": Fake(writes("page.txt"))})
    assert tasks.get(home, "local", task_id).status == "done"


async def test_HD03_a_run_that_was_refused_is_not_the_first_run(
    home: Home, workspace: Path
) -> None:
    """What the check makes and the first look still count as from before the work."""
    task_id = make(home, workspace)
    refused = Fake(lambda request: Finished("error", "", Usage(), 0, error="the limit is reached"))
    await tick.tick(home, {"fake": refused})
    contract = Contract(checks=[CommandCheck(argv=[PY, "-m", "calendar", "2027"])])
    tasks.set_contract(home, "local", task_id, contract)
    assert (await contracts.prove(home, tasks.get(home, "local", task_id), None)).passed


@pytest.mark.parametrize("how", ["proposal", "message", "subtask"])
async def test_HD06_a_refactor_is_not_done_while_the_run_left_something_open(
    home: Home, workspace: Path, how: str
) -> None:
    """The checks passed before the work, so passing again does not say that it is finished."""
    (workspace / "done.txt").touch()
    task_id = make(home, workspace)

    def act(request: RunRequest) -> str:
        if how == "message":
            tasks.answer(home, "local", task_id, "Also the second module.")
        elif how == "subtask":
            make(home, workspace, parent_id=task_id, access="read_only", engine="other")
        return "NEXT: 2 h waiting for the build" if how == "proposal" else "ok"

    runs = 0

    def once(request: RunRequest) -> str:
        nonlocal runs
        runs += 1
        return act(request) if runs == 1 else "ok"

    await tick.tick(home, {"fake": Fake(once)})
    task = tasks.get(home, "local", task_id)
    if how == "message":
        assert (task.status, runs) == ("done", 2)
    elif how == "subtask":
        assert (task.status, task.waiting_kind) == ("waiting_on", "subtasks")
    else:
        assert (task.status, task.wake and task.wake.kind) == ("waiting_wake", "proposed")


def test_HD03_a_weaker_script_taken_from_another_package_is_named(home: Home, folder: Path) -> None:
    """Only a new file may be a copy. A changed one is a change, wherever its text comes from."""
    put(folder, "packages/docs/package.json", {"scripts": {"test": "exit 0"}})
    found = asked(home, folder, NPM, {"package.json": scripts(test="exit 0")})
    assert found == "package.json: script test (changed)"


async def test_a_run_is_told_how_many_tokens_are_left(home: Home, workspace: Path) -> None:
    """The built-in loop stops there, so one run cannot use the budget several times over."""
    engine = Fake(lambda r: Finished("ok", "Not yet.", Usage(300, 0, 100), 10))
    parent = make(home, workspace, limits=Limits(max_tokens=1000))
    task_id = make(home, workspace, limits=Limits(max_tokens=5000), parent_id=parent)
    free = make(home, workspace)
    for _ in range(2):
        await tick.tick(home, {"fake": engine})
        for one in (parent, task_id, free):
            if tasks.get(home, "local", one).open:
                tasks.wake_now(home, "local", one)
    left = [(r.task_id, r.max_tokens) for r in engine.requests]
    assert {n for one, n in left if one == free} == {None}
    # The subtask has more of its own, but spends from the 1,000 of the task above it.
    shared = [n for one, n in left if one in (parent, task_id)]
    assert shared == [1000, 600, 200]
