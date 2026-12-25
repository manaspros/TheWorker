"""HI01: the built wheel, installed two ways, used with nothing from this repository.

Every process of the installed environment runs under an audit hook (its `sitecustomize.py`)
that notes any file under the repository and any connection that leaves this computer.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parents[2]
REPOSITORY = HARNESS.parent
UV = shutil.which("uv") or "uv"
BASE_PYTHON = getattr(sys, "_base_executable", sys.executable)  # not this repository's .venv
SCRIPTS, EXE = ("Scripts", ".exe") if sys.platform == "win32" else ("bin", "")

GUARD = """
import atexit, os, sys

_repo = os.path.normcase(os.environ.get("GUARD_REPOSITORY", "")) + os.sep
_log = os.environ.get("GUARD_LOG", "")

def _note(kind, value):
    handle = os.open(_log, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    os.write(handle, f"{kind} {value}\\n".encode("utf-8", "replace"))
    os.close(handle)

def _inside(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if not isinstance(value, (str, os.PathLike)):
        return False
    path = os.path.normcase(os.path.abspath(os.fspath(value)))
    return (path + os.sep).startswith(_repo)

def _hook(event, args):
    if event in ("open", "os.listdir", "os.scandir", "os.chdir") and args and _inside(args[0]):
        _note("PATH", args[0])
    elif event == "import" and args[1] and _inside(args[1]):
        _note("PATH", args[1])
    elif event == "subprocess.Popen":
        for value in (args[0], args[2], *(args[1] if isinstance(args[1], list) else [])):
            if value and os.path.isabs(str(value)) and _inside(value):
                _note("PATH", value)
    elif event == "socket.connect" and isinstance(args[1], tuple):
        if args[1][0] not in ("127.0.0.1", "::1"):
            _note("NETWORK", args[1])
    elif event == "socket.getaddrinfo" and args[0] not in (None, "127.0.0.1", "::1", "localhost"):
        _note("NETWORK", args[0])

def _left_over():
    for entry in sys.path:
        if entry and _inside(entry):
            _note("PATH", entry)

if _log:
    _note("GUARDED", sys.argv[0] if hasattr(sys, "argv") else "")
    sys.addaudithook(_hook)
    atexit.register(_left_over)
"""


def clean_env(**extra: str) -> dict[str, str]:
    drop = ("KEY", "TOKEN", "SECRET", "PYTHON", "VIRTUAL_ENV", "WORKER_")
    env = {k: v for k, v in os.environ.items() if not any(word in k.upper() for word in drop)}
    return env | extra


def run(argv: list[str], env: dict[str, str], cwd: Path, expect: int = 0) -> str:
    done = subprocess.run(
        argv, env=env, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace", timeout=240
    )
    assert done.returncode == expect, f"{argv}: exit {done.returncode}\n{done.stdout}{done.stderr}"
    return done.stdout


@pytest.fixture(scope="module")
def wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dist")
    run([UV, "build", "--wheel", "--out-dir", str(out)], clean_env(), HARNESS)
    (built,) = out.glob("*.whl")
    return built


@dataclass
class Installed:
    worker: str
    python: str
    package: Path
    env: dict[str, str]
    folder: Path
    log: Path

    def __call__(self, *args: str) -> str:
        return run([self.worker, *args], self.env, self.folder)

    def seen(self, kind: str) -> list[str]:
        lines = self.log.read_text("utf-8").splitlines() if self.log.is_file() else []
        return [line for line in lines if line.startswith(kind + " ")]


@pytest.fixture(scope="module", params=["venv", "uv tool"])
def installed(
    request: pytest.FixtureRequest, wheel: Path, tmp_path_factory: pytest.TempPathFactory
) -> Installed:
    root = tmp_path_factory.mktemp("installed")
    if request.param == "venv":
        venv = root / "venv"
        run([UV, "venv", str(venv), "--python", BASE_PYTHON], clean_env(), root)
        python = venv / SCRIPTS / f"python{EXE}"
        run([UV, "pip", "install", "--python", str(python), str(wheel)], clean_env(), root)
        worker = venv / SCRIPTS / f"worker{EXE}"
    else:
        tools, bin_ = root / "tools", root / "bin"
        env = clean_env(UV_TOOL_DIR=str(tools), UV_TOOL_BIN_DIR=str(bin_))
        run([UV, "tool", "install", "--python", BASE_PYTHON, str(wheel)], env, root)
        python = tools / "theworker-harness" / SCRIPTS / f"python{EXE}"
        worker = bin_ / f"worker{EXE}"
    ask = "import sysconfig; print(sysconfig.get_path('purelib'))"
    packages = Path(run([str(python), "-c", ask], clean_env(), root).strip())
    (packages / "sitecustomize.py").write_text(GUARD, "utf-8")

    work, home = root / "work", root / "home"
    work.mkdir()
    home.mkdir()
    # The person's own Claude Code and Codex are not asked anything.
    (home / "config.toml").write_text(
        "[engines.claude]\nenabled = false\n[engines.codex]\nenabled = false\n"
        "[engines.say]\nargv = ['git', '--version']\n",
        "utf-8",
    )
    log = root / "guard.log"
    env = clean_env(
        WORKER_HOME=str(home),
        GUARD_REPOSITORY=str(REPOSITORY),
        GUARD_LOG=str(log),
        NO_COLOR="1",
        PYTHONUNBUFFERED="1",
        PYTHONUTF8="1",
    )
    return Installed(str(worker), str(python), packages / "theworker_harness", env, work, log)


def test_HI01_the_wheel_ships_the_starter_skills_and_the_built_page(wheel: Path) -> None:
    with zipfile.ZipFile(wheel) as archive:
        shipped = {name: archive.read(name) for name in archive.namelist()}
    expected = {}
    for folder, target in (
        (HARNESS / "skills", "theworker_harness/starter_skills"),
        (HARNESS / "src" / "theworker_harness" / "web" / "static", "theworker_harness/web/static"),
    ):
        for path in folder.rglob("*"):
            if path.is_file():
                expected[f"{target}/{path.relative_to(folder).as_posix()}"] = path.read_bytes()
    assert any(name.endswith("SKILL.md") for name in expected)
    assert any(name.endswith(".js") for name in expected)
    assert {name: shipped.get(name) for name in expected} == expected
    assert "theworker_harness/store/schema.sql" in shipped


def test_HI01_the_guard_notices_a_repository_file(installed: Installed, tmp_path: Path) -> None:
    """Without this, an empty log would prove nothing."""
    log = tmp_path / "control.log"
    code = f"open({str(HARNESS / 'pyproject.toml')!r}).close()"
    run([installed.python, "-c", code], {**installed.env, "GUARD_LOG": str(log)}, installed.folder)
    assert any(line.startswith("PATH ") for line in log.read_text("utf-8").splitlines())


def test_HI01_the_installed_worker_runs_without_the_repository(installed: Installed) -> None:
    where = "import theworker_harness; print(theworker_harness.__file__)"
    found = Path(run([installed.python, "-c", where], installed.env, installed.folder).strip())
    assert found.parent == installed.package
    assert REPOSITORY not in found.parents

    assert installed("--version").startswith("worker ")
    doctor = installed("doctor")
    assert "quick check: ok" in doctor
    assert "ready:" in doctor
    demo = installed("demo")
    assert "SCRIPTED DEMO" in demo
    assert "Proven done." in demo
    installed("skills", "list")
    installed("skills", "add", "--starters")
    listed = installed("skills", "list")
    for skill in (HARNESS / "skills").iterdir():
        assert skill.name in listed

    assert installed.seen("GUARDED"), "the guard never ran"
    assert installed.seen("PATH") == []
    assert installed.seen("NETWORK") == []


@pytest.fixture
def served(installed: Installed) -> Iterator[str]:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    output = installed.folder.parent / "web.log"
    with output.open("wb") as out:
        server = subprocess.Popen(
            [installed.worker, "web", "--port", str(port)],
            env=installed.env,
            cwd=installed.folder,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=sys.platform != "win32",
        )
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 60
        while True:
            assert server.poll() is None, output.read_text("utf-8", "replace")
            try:
                urllib.request.urlopen(base + "/", timeout=2).close()
                break
            except OSError:
                assert time.monotonic() < deadline, output.read_text("utf-8", "replace")
                time.sleep(0.1)  # a server that is starting gives no event to wait on
        yield base
    finally:
        _stop(server)


def _stop(server: subprocess.Popen[bytes]) -> None:
    """The `worker` launcher starts Python as a child, so the whole tree has to go."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(server.pid)], capture_output=True)
    else:
        os.killpg(server.pid, 15)
    server.wait(timeout=30)


def test_HI01_the_web_page_and_its_assets_come_from_the_wheel(
    installed: Installed, served: str
) -> None:
    def get(path: str) -> bytes:
        with urllib.request.urlopen(served + path, timeout=10) as answer:
            assert answer.status == 200, path
            return bytes(answer.read())

    static = installed.package / "web" / "static"
    page = get("/")
    assert page == (static / "index.html").read_bytes()
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.decode("utf-8"))
    assert assets, "the page names no assets"
    for asset in assets:
        assert get(asset) == (static / asset.lstrip("/")).read_bytes()
    assert installed.seen("PATH") == []
