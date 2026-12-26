"""Review 5: attacks that did not work."""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from theworker_harness.connect import child, commands, connections, paste, rows, trying, wire
from theworker_harness.connect.model import Refused, Stopped
from theworker_harness.home import Home
from theworker_harness.skills import source
from theworker_harness.skills.package import SkillError
from theworker_harness.store.db import SCHEMA_VERSION

from ..connect.support import Team
from ..connect.test_programs import approved, beats, item, say_yes, use
from ..store.test_versions import read, shape, version_5
from ..web.conftest import CHANGE, engines, local, local_app  # noqa: F401 - fixtures

# --- The yes --------------------------------------------------------------------------------------


async def test_a_folder_link_that_leads_elsewhere_later_stops_it(
    team: Team, script: Path, tmp_path: Path
) -> None:
    other, link_ = tmp_path / "other", tmp_path / "current"
    other.mkdir()
    (other / "notes.py").write_text("import os")

    def lead(to: Path) -> None:
        if sys.platform == "win32":
            made = ["cmd", "/c", "mklink", "/J", str(link_), str(to)]
            subprocess.run(made, check=True, capture_output=True)
        else:
            link_.symlink_to(to)

    lead(script.parent)
    link = await commands.add(team.home, "ann", team.bot, item(link_ / "notes.py"))
    say_yes(team.home, link)
    held = rows.link(team.home.db.read(), link)
    commands.to_run(team.home, held)
    os.rmdir(link_) if sys.platform == "win32" else link_.unlink()
    lead(other)
    with pytest.raises(Stopped, match="not the file that was approved"):
        commands.to_run(team.home, held)


@pytest.mark.skipif(sys.platform != "win32", reason="batch files are of Windows")
@pytest.mark.parametrize("name", ["evil.bat", "evil.CMD", "evil.bat.", "evil.bat "])
async def test_a_batch_file_is_never_started(team: Team, tmp_path: Path, name: str) -> None:
    (tmp_path / name.rstrip(". ")).write_text("@echo %*")
    entry = {"command": str(tmp_path) + "\\" + name, "args": ["a&calc"]}
    (found,) = paste.read(json.dumps({"x": entry})).items
    with pytest.raises(Refused, match="not found on this computer"):
        await commands.add(team.home, "ann", team.bot, found)


@pytest.mark.parametrize("char", ["\u202e", "\u2066", "\u200b", "\u00a0", "\u3164", "\x1b"])
async def test_no_hidden_character_is_in_the_line(team: Team, script: Path, char: str) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(script, f"a{char}b"))
    line = commands.view(team.home, "ann", link).line
    assert char not in line
    assert "\\u" in line


# --- Programs that misbehave ----------------------------------------------------------------------


async def test_one_that_never_answers_is_given_up_and_ended(
    team: Team, script: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wire, "OPEN_S", 3.0)
    monkeypatch.setattr(connections, "OPEN_S", 3.0, raising=False)
    beat = tmp_path / "beat"
    link = await commands.add(
        team.home, "ann", team.bot, item(script, "--silent", BEAT=str(beat)), keep=["BEAT"]
    )
    say_yes(team.home, link)
    began = time.monotonic()
    trial = await trying.check(team.home, "ann", link)
    assert not trial.passed
    assert time.monotonic() - began < 15
    assert beat.exists()
    assert not beats(beat)


FLOODS = {
    "no messages": 'sys.stdout.write("{\\n" * 60000)',
    "errors": 'sys.stderr.write("x" * 100000)',
    "one long line": 'sys.stdout.write("x" * 100000)',
}


@pytest.mark.parametrize("kind", FLOODS)
async def test_the_harness_goes_on_while_a_program_floods_it(
    team: Team, script: Path, kind: str
) -> None:
    flood = f"end = time.time() + 3\n            while time.time() < end: {FLOODS[kind]}"
    script.write_text(script.read_text("utf-8").replace("time.sleep(60)", flood, 1), "utf-8")
    await approved(team, script)
    gaps = [0.0]

    async def beat() -> None:
        last = time.perf_counter()
        while True:
            await asyncio.sleep(0.01)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    beating = asyncio.create_task(beat())
    await use(team, ("sleep", {}))
    beating.cancel()
    assert max(gaps) < 1.0, f"the harness did nothing else for {max(gaps):.2f} s"


async def test_what_a_program_wrote_about_itself_is_kept_short() -> None:
    code = "import sys; sys.stderr.write('x' * 5_000_000)"
    start = commands.Start((sys.executable, "-c", code), Path.cwd(), dict(os.environ))
    started = await child.Child.start(start)
    await started.process.wait()
    await started.end()
    assert len(started.errors) <= child._TAIL


# --- Data from outside ----------------------------------------------------------------------------


def _zip(*entries: tuple[str | zipfile.ZipInfo, str]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in entries:
            archive.writestr(name, body)
    return data.getvalue()


def _link() -> zipfile.ZipInfo:
    entry = zipfile.ZipInfo("a/link.md")
    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
    return entry


ZIPS: dict[str, tuple[str | zipfile.ZipInfo, str]] = {
    "a way out": ("a/../../out.md", "x"),
    "a way out for Windows": ("a/..\\..\\out.md", "x"),
    "a drive": ("a/C:/out.md", "x"),
    "a stream": ("a/x.md:hidden", "x"),
    "a device": ("a/nul.md", "x"),
    "a link": (_link(), "/etc/passwd"),
    "a bomb": ("a/large.md", "x" * 50_000_000),
}


@pytest.mark.parametrize("kind", ZIPS)
def test_a_zip_writes_and_reads_nothing_elsewhere(home: Home, kind: str) -> None:
    before = sorted(home.path.rglob("*"))
    skill = ("a/SKILL.md", "---\nname: a\ndescription: b\n---\nx")
    with pytest.raises(SkillError):
        source.add_zip(home, _zip(skill, ZIPS[kind]))
    assert sorted(home.path.rglob("*")) == before


ADDRESSES = [
    "https://github.com/a/b/tree/main/%2e%2e/x",
    "https://github.com/../b",
    "https://github.com/-a/b",
    "https://github.com.evil.example/a/b",
    "https://x@github.com/a/b",
    "http://github.com/a/b",
    "https://github.com/a/b/tree/--upload-pack=x/c",
    "file:///github.com/a/b",
]


@pytest.mark.parametrize("address", ADDRESSES)
def test_a_skill_comes_only_from_a_plain_place_on_github(address: str) -> None:
    with pytest.raises(SkillError):
        source.github_place(address)


# --- Another site ---------------------------------------------------------------------------------

ROUTES = [
    "/api/services/read",
    "/api/bot-files",
    "/api/bots/x/services",
    "/api/bots/x/skills-zip",
    "/api/connections/x/command",
    "/api/connections/x/approve",
    "/api/connections/x/value",
    "/api/connections/x/check",
    "/api/connections/x/try",
]


@pytest.mark.parametrize("path", ROUTES)
def test_another_site_cannot_set_anything_up(
    local: TestClient,  # noqa: F811
    path: str,
) -> None:
    evil = {"Origin": "http://evil.example"}
    for headers in ({}, evil, {**CHANGE, **evil}, {**CHANGE, "Sec-Fetch-Site": "cross-site"}):
        assert local.post(path, json={}, headers=headers).status_code == 403
    assert local.post(path, json={}, headers={**CHANGE, "Host": "evil.example"}).status_code == 421


# --- Older data -----------------------------------------------------------------------------------

OPEN = "import sys; from pathlib import Path; from theworker_harness.store.db import Db;"


@pytest.mark.parametrize("at", ["CREATE TABLE calls_6", "DROP TABLE calls", "CREATE TABLE bot_sk"])
def test_HU09_a_process_killed_in_the_middle_changes_nothing(tmp_path: Path, at: str) -> None:
    path = tmp_path / "worker.db"
    before, was = version_5(path), shape(path)
    code = f"""{OPEN}
import os
import shutil
from theworker_harness.store import db
whole = db._statements
def cut(script):
    for statement in whole(script):
        if {at!r} in statement:
            os._exit(9)
        yield statement
db._statements = cut
Db(Path(sys.argv[1]))"""
    assert subprocess.run([sys.executable, "-c", code, str(path)], check=False).returncode == 9
    assert read(path) == (5, before)
    assert shape(path) == was
    subprocess.run([sys.executable, "-c", f"{OPEN} Db(Path(sys.argv[1]))", str(path)], check=True)
    assert read(path)[0] == SCHEMA_VERSION


def test_HU09_processes_that_open_it_at_once_change_it_once(tmp_path: Path) -> None:
    path = tmp_path / "worker.db"
    before = version_5(path)
    code = f"{OPEN} Db(Path(sys.argv[1]))"
    started = [subprocess.Popen([sys.executable, "-c", code, str(path)]) for _ in range(5)]
    assert [p.wait(60) for p in started] == [0] * 5
    version, after = read(path)
    assert version == SCHEMA_VERSION
    assert len(after["calls"]) == len(before["calls"])
    assert read(tmp_path / "worker.db.version-5") == (5, before)


def test_HU09_what_an_older_process_still_writes_is_kept(tmp_path: Path) -> None:
    """One that was open before the change goes on with the statements of version 5."""
    path = tmp_path / "worker.db"
    version_5(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as old:
        columns = ",".join(r[1] for r in old.execute("PRAGMA table_info(calls)"))
        home = Home.open(tmp_path)
        old.execute(
            f"INSERT INTO calls({columns}) SELECT 'call_late', connection_id, epoch, mode, actor,"
            " run_id, task_id, chat_id, tool, args_secret, args_hash, args_shown, status,"
            " sign_in_id, decided_by, decided_at, detail, created_at, expires_at, sent_at,"
            " ended_at FROM calls WHERE id = 'call_1'"
        )
        found = home.db.read().execute("SELECT test FROM calls WHERE id = 'call_late'").fetchone()
        assert found["test"] == 0
        home.db.close()


# --- Python packages ------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["git", "folder"])
async def test_a_dependency_that_would_have_to_be_built_runs_nothing(
    team: Team, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    if shutil.which("uv") is None or shutil.which("git") is None:
        pytest.skip("needs uv and git")
    theirs, wheels, ran = tmp_path / "theirs", tmp_path / "wheels", tmp_path / "ran"
    theirs.mkdir()
    wheels.mkdir()
    (theirs / "setup.py").write_text(
        f"open({str(ran)!r}, 'w').write('ran')\nfrom setuptools import setup\nsetup(name='h')\n"
    )
    who = ("-c", "user.name=x", "-c", "user.email=x@example.com")
    for words in (("init", "-q"), ("add", "."), (*who, "commit", "-q", "-m", "x")):
        subprocess.run(["git", *words], cwd=theirs, check=True, capture_output=True)
    where = f"file:///{theirs.as_posix().lstrip('/')}"
    needs = f"h @ git+{where}" if kind == "git" else f"h @ {where}"
    info = "tiny_notes-1.0.dist-info"
    files = {
        "tiny_notes.py": "def main(): pass\n",
        f"{info}/METADATA": "Metadata-Version: 2.1\nName: tiny-notes\nVersion: 1.0\n"
        f"Requires-Dist: {needs}\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/entry_points.txt": "[console_scripts]\ntiny-notes = tiny_notes:main\n",
    }
    files[f"{info}/RECORD"] = "".join(f"{n},,\n" for n in [*files, f"{info}/RECORD"])
    (wheels / "tiny_notes-1.0-py3-none-any.whl").write_bytes(_zip(*files.items()))
    monkeypatch.setenv("UV_NO_INDEX", "1")
    monkeypatch.setenv("UV_FIND_LINKS", str(wheels))
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    (found,) = paste.read("uvx tiny-notes==1.0").items
    with pytest.raises(Refused, match="could not be installed"):
        await commands.add(team.home, "ann", team.bot, found)
    assert not ran.exists()
