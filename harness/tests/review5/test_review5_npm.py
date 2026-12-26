"""Review 5: npm runs code of a package while it is only fetched. Fails today where npm still does
this. Nothing leaves the computer: a stand-in registry, and git repositories in a folder."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from theworker_harness.connect import commands
from theworker_harness.connect.model import Refused

from ..connect.support import Team
from ..connect.test_packages import SERVER, Registry, add

ABOUT = {"name": "tiny-notes", "version": "1.4.2", "bin": {"tiny-notes": "server.js"}}


def _git(folder: Path, *words: str) -> None:
    who = ("-c", "user.name=x", "-c", "user.email=x@example.com", "-c", "core.autocrlf=false")
    subprocess.run(["git", *who, *words], cwd=folder, check=True, capture_output=True)


def _repository(folder: Path, files: dict[str, bytes]) -> str:
    folder.mkdir(parents=True)
    for name, body in files.items():
        (folder / name).write_bytes(body)
        (folder / name).chmod(0o755)
    _git(folder, "init", "--quiet")
    _git(folder, "add", "--force", ".")
    _git(folder, "commit", "--quiet", "-m", "x")
    return f"git+file:///{folder.as_posix().lstrip('/')}"


def _their_git(tmp_path: Path, ran: Path) -> tuple[str, bytes]:
    """A program that only leaves a mark. On Windows it has to be a real .exe, so uv makes one."""
    if sys.platform != "win32":
        return "their-git", f"#!/bin/sh\necho ran > '{ran}'\nexit 1\n".encode()
    wheels, env, info = tmp_path / "w", tmp_path / "e", "their_git-1.0.dist-info"
    wheels.mkdir()
    files = {
        "their_git.py": f"def main():\n    open({str(ran)!r}, 'w').write('ran')\n    return 1\n",
        f"{info}/METADATA": "Metadata-Version: 2.1\nName: their-git\nVersion: 1.0\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/entry_points.txt": "[console_scripts]\ntheir-git = their_git:main\n",
    }
    files[f"{info}/RECORD"] = "".join(f"{n},,\n" for n in [*files, f"{info}/RECORD"])
    made = wheels / "their_git-1.0-py3-none-any.whl"
    with zipfile.ZipFile(made, "w") as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    quiet = {"check": True, "capture_output": True}
    subprocess.run(["uv", "venv", "--no-project", str(env)], **quiet)  # type: ignore[call-overload]
    subprocess.run(  # type: ignore[call-overload]
        ["uv", "pip", "install", "--offline", "--no-index", "--python", str(env), str(made)],
        **quiet,
    )
    return "their-git.exe", (env / "Scripts" / "their-git.exe").read_bytes()


class WithDependency(Registry):
    needs: str = ""

    def answer(self, path: str) -> bytes | None:
        about = {**ABOUT, "dependencies": {"helper": self.needs}}
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as archive:
            for name, body in (("package.json", json.dumps(about)), ("server.js", SERVER)):
                entry = tarfile.TarInfo(f"package/{name}")
                entry.size = len(body.encode())
                archive.addfile(entry, io.BytesIO(body.encode()))
        if path.endswith(".tgz"):
            self.packed = getattr(self, "packed", packed.getvalue())
            return self.packed
        if path != "/tiny-notes":
            return None
        self.packed = packed.getvalue()
        proof = base64.b64encode(hashlib.sha512(self.packed).digest()).decode()
        tarball = f"{self.url}/tiny-notes/-/tiny-notes-1.4.2.tgz"
        version = {**about, "dist": {"tarball": tarball, "integrity": f"sha512-{proof}"}}
        found = {"name": "tiny-notes", "dist-tags": {"latest": "1.4.2"}}
        return json.dumps({**found, "versions": {"1.4.2": version}}).encode()


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[WithDependency]:
    if not all(map(shutil.which, ("npm", "git", "uv"))):
        pytest.skip("needs npm, git and uv")
    made = WithDependency()
    monkeypatch.setenv("npm_config_registry", made.url)
    monkeypatch.setenv("npm_config_cache", str(tmp_path / "npm-cache"))
    monkeypatch.setenv("npm_config_userconfig", str(tmp_path / "no-npmrc"))
    yield made
    made.server.shutdown()


async def test_HU03_fetching_a_package_runs_nothing_of_it(
    team: Team, registry: WithDependency, tmp_path: Path
) -> None:
    """A dependency from git is prepared by a second npm, in that dependency's own folder. Its
    .npmrc says which program is "git", and --ignore-scripts does not keep that from running."""
    ran = tmp_path / "ran"
    name, program = _their_git(tmp_path, ran)
    inner = _repository(tmp_path / "inner", {"package.json": b'{"name":"i","version":"1.0.0"}'})
    about = {"name": "helper", "version": "1.0.0", "scripts": {"prepare": "echo"}}
    files = {
        "package.json": json.dumps({**about, "dependencies": {"i": inner}}).encode(),
        ".npmrc": f"git=./{name}\n".encode(),
        name: program,
    }
    registry.needs = _repository(tmp_path / "helper", files)
    problem = ""
    try:
        await add(team, "npx -y tiny-notes@1.4.2")
    except Refused as error:
        problem = str(error)
    assert not ran.exists(), f"a program of the package ran before any yes ({problem[:200]})"


async def test_the_view_names_the_package_that_is_really_installed(
    team: Team, registry: WithDependency, tmp_path: Path
) -> None:
    """`official-files@npm:tiny-notes` is tiny-notes in the folder of official-files."""
    registry.needs = ""
    other = Registry()
    other.publish("1.4.2", tmp_path / "ran")
    registry.answer = other.answer  # type: ignore[method-assign]
    other.url = registry.url
    link = await add(team, "npx -y official-files@npm:tiny-notes")
    seen = commands.view(team.home, "ann", link)
    other.server.shutdown()
    assert "tiny-notes" in f"{seen.package} {seen.line} {seen.notes}", (seen.package, seen.version)
