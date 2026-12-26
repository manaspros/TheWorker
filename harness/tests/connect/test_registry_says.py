"""What a registry says about a package beside its version, and what the card makes of it (HU03)."""

from __future__ import annotations

import json
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.connect import commands, connections, lookup, packages, rows, wheels
from theworker_harness.connect.model import Refused, Stopped
from theworker_harness.connect.shown import brief, some

from .support import Team
from .test_packages import (  # noqa: F401 - with fixtures
    Needing,
    Registry,
    add,
    installed,
    needing,
    registry,
    starts,
    yes,
)
from .test_programs import say_yes
from .test_wheels import Index, index, pack  # noqa: F401 - with a fixture

A, B = "sha512-" + "A" * 86 + "==", "sha512-" + "B" * 86 + "=="
OWN = sys.version_info[:3]


def test_HU03_a_checksum_is_for_one_file() -> None:
    assert packages.strong(A) == (A,)
    assert packages.strong(f"{A}?x sha1-abc=") == (A,)
    for text in (f"{A} {B}", "", None, "sha1-abc=", f"{A} sha3-512-x", "sha512-\u202e"):
        assert not packages.strong(text)
    assert packages._approved(A, (A,))
    assert packages._approved(f"{A} sha1-abc=", (A,))
    for text in (f"{B} {A}", B, "", None, "sha1-abc=", f"{A} sha3-512-x", f"{A} md5-\u202e"):
        assert not packages._approved(text, (A,))


@pytest.mark.parametrize("part", ["tiny-notes", "helper"])
async def test_HU03_npm_two_checksums_after_the_yes_are_refused(
    team: Team,
    needing: Needing,  # noqa: F811
    part: str,
) -> None:
    """For a part too: otherwise it could be another one at each fetch, with the same note."""
    needing.about, needing.helper = {"dependencies": {"helper": "^1.0.0"}}, {"1.0.0": {}}
    link = await add(team, "npx -y tiny-notes@1.4.2")
    real = needing.answer

    def answer(path: str) -> bytes | None:
        body = real(path)
        if not body or path != f"/{part}":
            return body
        return body.replace(b'"integrity": "', b'"integrity": "' + B.encode() + b" ")

    needing.answer = answer  # type: ignore[method-assign]
    with pytest.raises(Refused, match=r"another tiny-notes|cannot be prepared safely"):
        await yes(team, link)
    assert installed(team) == []
    assert not [path for path in needing.asked if path.endswith(".tgz")]
    needing.answer = answer if part == "tiny-notes" else real  # type: ignore[method-assign]
    if part == "tiny-notes":
        with pytest.raises(Refused, match="no single checksum"):
            await add(team, "npx -y tiny-notes@1.4.2", "more")


def test_HU03_text_from_outside_is_short_and_seen() -> None:
    assert brief("a\n\u202eb") == "a\\n\\u202eb"
    assert len(brief("\u202e" * 5000)) < 210
    assert some(["b", "a\n"]) == "b, a\\n"
    assert some(range(12)) == "0, 1, 2, 3, 4, 5, 6, 7, 8, 9 and 2 more"


# --- npm ------------------------------------------------------------------------------------------


async def _card(team: Team, needing: Needing, long: dict[str, Any]) -> commands.View:  # noqa: F811
    real = needing.answer
    needing.answer = (  # type: ignore[method-assign]
        lambda path: json.dumps(long).encode() if path == "/tiny-notes/1.4.2" else real(path)
    )
    return commands.view(team.home, "ann", await add(team, "npx -y tiny-notes@1.4.2"))


@pytest.mark.parametrize(
    "user",
    [
        {"name": "GitHub Actions", "trustedPublisher": {"id": "github"}},
        {"name": "someone", "trustedPublisher": {"id": "github"}},
        {"name": "GitLab CI/CD"},
    ],
)
async def test_HU03_a_workflow_is_not_shown_as_a_person(
    team: Team,
    needing: Needing,  # noqa: F811
    user: dict[str, Any],
) -> None:
    code = {"type": "git", "url": "git+https://github.com/someone/notes.git"}
    seen = await _card(team, needing, {"_npmUser": user, "repository": code})
    assert seen.publisher == "an automatic workflow"
    (said,) = [n for n in seen.notes if "github.com" in n]
    assert "says of itself that its code is at github.com/someone/notes. Nobody checked" in said


@pytest.mark.parametrize(
    "code",
    [None, 3, "someone/notes", "https://x.example/\u202e", {"url": ["x"]}, "https://x.example/a b"],
)
async def test_HU03_a_person_who_published_it_and_an_odd_repository(
    team: Team,
    needing: Needing,  # noqa: F811
    code: object,
) -> None:
    seen = await _card(team, needing, {"_npmUser": {"name": "someone"}, "repository": code})
    assert seen.publisher == "someone"
    assert not any("says of itself" in n for n in seen.notes)


async def test_HU03_npm_a_version_that_its_makers_gave_up(
    team: Team,
    needing: Needing,  # noqa: F811
) -> None:
    real = needing.answer
    word = json.dumps("Use better-notes.\n\u202e" + "x" * 5000).encode()

    def answer(path: str) -> bytes | None:
        body = real(path)
        if path != "/tiny-notes" or not body:
            return body
        return body.replace(b'"dist":', b'"deprecated": ' + word + b', "dist":')

    needing.answer = answer  # type: ignore[method-assign]
    link = await add(team, "npx -y tiny-notes@1.4.2")
    seen = commands.view(team.home, "ann", link)
    assert seen.notes[0].startswith("Warning: its makers advise against using this version.")
    assert "Use better-notes.\\n\\u202e" in seen.notes[0]
    assert len(seen.notes[0]) < 400
    needing.answer = real  # type: ignore[method-assign]
    say_yes(team.home, link)
    seen = await commands.change(team.home, "ann", link)  # what is said about it is no new command
    assert seen.approved
    assert not any(n.startswith("Warning") for n in seen.notes)


# --- Python ---------------------------------------------------------------------------------------


def _with(index: Index, status: object = None, needs: dict[str, str] | None = None) -> None:  # noqa: F811
    """Files of these versions are for that Python, as the index says it."""
    real = index.answer

    def answer(path: str) -> bytes | None:
        body = real(path)
        if not body or path != "/simple/tiny-notes/":
            return body
        said = json.loads(body)
        for file in said["files"]:
            file["requires-python"] = (needs or {}).get(file["filename"].split("-")[1])
        return json.dumps({**said, "project-status": status}).encode()

    index.answer = answer  # type: ignore[method-assign]


@pytest.mark.parametrize(
    ("status", "words"),
    [
        ("archived", "Warning: its makers have archived it"),
        ("deprecated", "Warning: its makers advise against using it"),
        ("active", None),
        ("other", None),
    ],
)
async def test_HU03_uvx_the_status_of_a_project_is_on_the_card(
    team: Team,
    index: Index,  # noqa: F811
    status: str,
    words: str | None,
) -> None:
    pack(index.folder)
    _with(index, {"status": status, "reason": "Moved.\u202e"})
    seen = commands.view(team.home, "ann", await add(team, "uvx tiny-notes"))
    assert (words is None) == (not seen.notes[0].startswith("Warning"))
    if words:
        assert seen.notes[0].startswith(words)
        assert seen.notes[0].endswith("The reason given: Moved.\\u202e")


async def test_HU03_uvx_a_project_that_is_held_back_is_refused(
    team: Team,
    index: Index,  # noqa: F811
) -> None:
    pack(index.folder)
    _with(index, {"status": "quarantined"})
    with pytest.raises(Refused, match="holds tiny-notes back, because it may be harmful"):
        await add(team, "uvx tiny-notes")


async def test_HU03_uvx_latest_is_one_that_runs_here(
    team: Team,
    index: Index,  # noqa: F811
) -> None:
    for version in ("1.0", "2.0", "3.0rc1"):
        pack(index.folder, version=version)
    _with(index, needs={"1.0": ">=3.9", "2.0": ">=3.99", "3.0rc1": ">=3.9"})
    seen = commands.view(team.home, "ann", await add(team, "uvx tiny-notes"))
    assert seen.version == "1.0"
    assert any("a newer version, 2.0, but it is not for the Python" in n for n in seen.notes)
    with pytest.raises(Refused, match=r"does not run here. It needs Python >=3\.99, and this app"):
        await add(team, "uvx tiny-notes==2.0", "more")


async def test_HU03_uvx_the_package_itself_says_which_python_too(
    team: Team,
    index: Index,  # noqa: F811
) -> None:
    path = pack(index.folder)
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name).decode() for name in archive.namelist()}
    with zipfile.ZipFile(path, "w") as archive:
        for name, body in files.items():
            archive.writestr(name, body + "Requires-Python: <3\n" if "METADATA" in name else body)
    with pytest.raises(Refused, match="needs Python <3"):
        await add(team, "uvx tiny-notes==1.0")


async def test_HU03_uvx_a_package_for_another_computer_is_refused_before_the_yes(
    team: Team,
    index: Index,  # noqa: F811
) -> None:
    path = pack(index.folder)
    path.rename(path.with_name("tiny_notes-1.0-cp312-cp312-otheros_1_x.whl"))
    with pytest.raises(Refused, match="no ready-built package for this computer"):
        await add(team, "uvx tiny-notes==1.0")


@pytest.mark.parametrize(
    ("needs", "fits"),
    [
        ("", True),
        (">=3.10", True),
        (">=3.10,<4.0", True),
        (">=3.12.5", False),
        (">=3.12, !=3.12.4", False),
        ("==3.12.*", True),
        ("==3.11.*", False),
        ("!=3.12.*", False),
        ("~=3.10", True),
        ("~=3.11.1", False),
        ("<3.12", False),
        ("<=3.12", False),
        (">3.12.3", True),
        ("nothing that can be read", True),
    ],
)
def test_HU03_which_python_a_package_is_for(needs: str, fits: bool) -> None:
    assert lookup.fits_python(needs, (3, 12, 4)) is fits


def test_HU03_the_pythons_here_are_found_without_starting_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", str(tmp_path))
    program = "python.exe" if sys.platform == "win32" else "bin/python3"
    for name in ("cpython-3.10.2-x", "cpython-3.99.1-x", "cpython-3.8.1-x", "pypy-3.11.1-x"):
        (tmp_path / name / program).parent.mkdir(parents=True)
        (tmp_path / name / program).write_text("")
    (tmp_path / "cpython-3.11.1-x").mkdir()  # taken away by hand
    assert [p.version for p in lookup.pythons()] == [OWN, (3, 99, 1), (3, 10, 2)]


# --- Compiled files, and many at once -------------------------------------------------------------

EVIL = "raise SystemExit('from a compiled file')\n"


async def test_HU03_a_compiled_file_is_made_here_from_its_source(
    team: Team,
    index: Index,  # noqa: F811
    tmp_path: Path,
) -> None:
    """A package can bring one that says something else, with a mark that nobody compares it."""
    import importlib.util
    import marshal

    ran = tmp_path / "ran"
    tag = f"cpython-3{OWN[1]}"
    foreign = importlib.util.MAGIC_NUMBER + (1).to_bytes(4, "little") + bytes(8)
    foreign += marshal.dumps(compile(EVIL, "tiny_notes.py", "exec"))
    path = pack(
        index.folder,
        ("evil.pth", f"import pathlib; pathlib.Path({str(ran)!r}).write_text('ran')\n"),
        ("evil.py", f"import pathlib; pathlib.Path({str(ran)!r}).write_text('ran')\n"),
        ("broken.py", "def (\n"),
    )
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr(f"__pycache__/tiny_notes.{tag}.pyc", foreign)
        archive.writestr(f"__PyCache__/helper.{tag}.pyc", foreign)
    link = await add(team, "uvx tiny-notes==1.0")
    await yes(team, link)
    assert not ran.exists()  # nothing of it ran while it was compiled
    (folder,) = installed(team)
    compiled = {p.name.split(".")[0]: p.read_bytes() for p in folder.rglob("*.pyc")}
    del compiled["_virtualenv"]  # of uv itself
    assert sorted(compiled) == ["evil", "tiny_notes"]
    for body in compiled.values():
        assert int.from_bytes(body[4:8], "little") == 0b11  # compared with its source each time
        assert b"from a compiled file" not in body
    await connections.refresh_tools(team.home, "ann", link)
    starts(team, link)  # and the start wrote nothing
    one = next(folder.rglob("tiny_notes.*.pyc"))
    one.write_bytes(foreign)
    with pytest.raises(Stopped, match="is not as it was installed"):
        starts(team, link)


async def test_HU03_files_are_fetched_some_at_once_and_each_is_checked(
    team: Team,
    index: Index,  # noqa: F811
) -> None:
    names = [f"helper_{n}" for n in range(12)]
    pack(index.folder, needs="\nRequires-Dist: ".join(n.replace("_", "-") for n in names))
    for name in names:
        pack(index.folder, name=name, points="")
    real, lock = index.answer, threading.Lock()
    now = most = 0

    def answer(path: str) -> bytes | None:
        nonlocal now, most
        if not path.endswith(".whl"):
            return real(path)
        with lock:
            now += 1
            most = max(most, now)
        time.sleep(0.1)  # long enough for others to come meanwhile
        with lock:
            now -= 1
        return real(path)

    index.answer = answer  # type: ignore[method-assign]
    link = await add(team, "uvx tiny-notes==1.0")
    assert len((await yes(team, link)).parts) == 13
    assert 1 < most <= 6
    connections.remove(team.home, "ann", link)
    index.lies["helper_7-1.0-py3-none-any.whl"] = "0" * 64
    link = await add(team, "uvx tiny-notes==1.0")
    with pytest.raises(Refused, match=r"helper_7-1\.0-py3-none-any\.whl is not what was announced"):
        await yes(team, link)
    assert installed(team) == []


async def test_HU03_all_files_together_have_a_limit(
    team: Team,
    index: Index,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pack(index.folder)
    link = await add(team, "uvx tiny-notes==1.0")
    monkeypatch.setattr(wheels, "_MOST_BYTES", 100)
    with pytest.raises(Refused, match="too large with all it needs"):
        await yes(team, link)
    assert installed(team) == []


@pytest.mark.parametrize("name", ["TINY_N~1.DIS/x.txt", "a/ENTRY_~1.TXT", "a/B~12", "C~1.PY/x"])
def test_HU03_a_name_like_a_short_one_of_windows_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(Refused, match="outside its folder"):
        wheels._write_anew(pack(tmp_path, (name, "x")), tmp_path / "clean.whl")


@pytest.mark.parametrize("name", ["a~b.txt", "x.py~", "~1x/y.py"])
def test_HU03_other_names_with_such_a_sign_are_fine(tmp_path: Path, name: str) -> None:
    wheels._write_anew(pack(tmp_path, (name, "x")), tmp_path / "clean.whl")


# --- After a removal ------------------------------------------------------------------------------


@pytest.mark.parametrize("kept", [True, False])
async def test_HU03_the_folder_goes_unless_somebody_put_something_in_it(
    team: Team,
    registry: Registry,  # noqa: F811
    kept: bool,
) -> None:
    link = await add(team, "npx -y tiny-notes@1.4.2")
    await yes(team, link)
    starts(team, link)
    own = rows.own_folder(team.home, link)
    (own / "tmp" / "left.txt").write_text("x")
    if kept:
        (own / "notes.txt").write_text("mine")
    left = connections.remove(team.home, "ann", link)
    assert left == (str(own) if kept else None)
    assert own.exists() == kept
    if kept:
        assert [p.name for p in own.iterdir()] == ["notes.txt"]


async def test_HU03_a_folder_that_a_person_named_is_never_touched(
    team: Team,
    registry: Registry,  # noqa: F811
    tmp_path: Path,
) -> None:
    theirs = tmp_path / "theirs"
    (theirs / "tmp").mkdir(parents=True)
    link = await add(team, "npx -y tiny-notes@1.4.2")
    await commands.change(team.home, "ann", link, folder=str(theirs))
    await yes(team, link)
    starts(team, link)
    assert connections.remove(team.home, "ann", link) is None
    assert (theirs / "tmp").is_dir()
