"""Python packages after the yes: no file of one lies outside its folder, whatever it names (HU03).
The real uv installs from a folder or from a stand-in of an index on this computer."""

from __future__ import annotations

import hashlib
import json
import shutil
import stat
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from theworker_harness.connect import commands, connections, lookup, packages, wheels
from theworker_harness.connect.model import Refused, Stopped

from .support import Team
from .test_packages import Registry, add, installed, starts, yes
from .test_programs import SOURCE, say_yes

INFO = "{0}-{1}.dist-info"


def files_of(name: str, version: str, points: str, needs: str = "") -> dict[str, str]:
    info = INFO.format(name, version)
    dashed = name.replace("_", "-")
    about = f"Metadata-Version: 2.1\nName: {dashed}\nVersion: {version}\n"
    return {
        f"{name}.py": SOURCE.read_text("utf-8"),
        f"{info}/METADATA": about + (f"Requires-Dist: {needs}\n" if needs else ""),
        f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/entry_points.txt": points,
        f"{info}/RECORD": "",
    }


GOOD = "[console_scripts]\ntiny-notes = tiny_notes:main\n"


def pack(
    folder: Path,
    *more: tuple[str | zipfile.ZipInfo, str],
    name: str = "tiny_notes",
    version: str = "1.0",
    points: str = GOOD,
    needs: str = "",
) -> Path:
    path = folder / f"{name}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        for file, body in (*files_of(name, version, points, needs).items(), *more):
            archive.writestr(file, body)
    return path


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    if shutil.which("uv") is None:
        pytest.skip("needs uv")
    made = tmp_path / "wheels"
    made.mkdir()
    monkeypatch.setenv("UV_NO_INDEX", "1")
    monkeypatch.setenv("UV_FIND_LINKS", str(made))
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    return made


UP = "../" * 6
NAMES = {
    "up": f"{UP}escaped = tiny_notes:main",
    "one up": "../escaped = tiny_notes:main",
    "up, as Windows writes it": "..\\..\\escaped = tiny_notes:main",
    "a drive": "C:escaped = tiny_notes:main",
    "a full path": "/escaped = tiny_notes:main",
    "a window": f"[gui_scripts]\n{UP}escaped = tiny_notes:main",
    "spaces around": f"[ console_scripts ]\n {UP}escaped = tiny_notes:main",
    "two groups in one": f"[a][console_scripts]\n{UP}escaped = tiny_notes:main",
    "code as its target": "escaped = tiny_notes:main;import os",
}


@pytest.mark.parametrize("part", ["itself", "what it needs"])
@pytest.mark.parametrize("kind", NAMES)
async def test_HU03_a_name_of_a_program_is_no_path(
    team: Team, folder: Path, tmp_path: Path, kind: str, part: str
) -> None:
    if part == "itself":
        pack(folder, points=f"{GOOD}{NAMES[kind]}\n")
    else:
        pack(folder, needs="helper")
        pack(folder, name="helper", points=f"[console_scripts]\n{NAMES[kind]}\n")
    link = await add(team, "uvx tiny-notes==1.0")
    say_yes(team.home, link)
    with pytest.raises(Refused, match=r"was not installed, because .* (program|programs)"):
        await commands.prepare(team.home, "ann", link)
    assert not [p for p in tmp_path.rglob("*escaped*") if "uv-cache" not in p.parts]
    assert installed(team) == []
    with pytest.raises(Stopped, match="is not fetched yet"):
        starts(team, link)


def linked() -> zipfile.ZipInfo:
    info = zipfile.ZipInfo("tiny_notes_link")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return info


CROOKED: dict[str, Callable[[], tuple[str | zipfile.ZipInfo, str]]] = {
    "a file above": lambda: ("../escaped.py", "x"),
    "a script above": lambda: ("tiny_notes-1.0.data/scripts/../../../escaped", "x"),
    "a full path": lambda: ("/escaped.py", "x"),
    "a drive": lambda: ("C:/escaped.py", "x"),
    "a stream of a file": lambda: ("tiny_notes.py:escaped", "x"),
    "a link": lambda: (linked(), "../../escaped"),
    "two lists of programs": lambda: ("tiny_notes-1.0.dist-info/entry_points.txt", GOOD),
}


@pytest.mark.parametrize("kind", CROOKED)
@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_HU03_a_crooked_archive_is_refused(tmp_path: Path, kind: str) -> None:
    source = pack(tmp_path, CROOKED[kind]())
    with pytest.raises(Refused, match="was not installed, because"):
        wheels._write_anew(source, tmp_path / "clean.whl")


def test_HU03_a_broken_archive_is_refused_with_a_reason(tmp_path: Path) -> None:
    source = pack(tmp_path)
    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("x.py", "x" * 5000)
    raw = bytearray(source.read_bytes())
    raw[36:44] = b"\xff" * 8
    for body in (bytes(raw), b"no archive"):
        source.write_bytes(body)
        with pytest.raises(Refused, match="its archive is broken"):
            wheels._write_anew(source, tmp_path / "clean.whl")


def test_HU03_an_honest_archive_stays_what_it_is(tmp_path: Path) -> None:
    points = "[console_scripts]\ntiny-notes = tiny_notes:main\nTiny.2 = tiny_notes:main [x]\n"
    points += "[some.plugins]\napplication/json = tiny_notes\n"
    source = pack(tmp_path, points=points)
    wheels._write_anew(source, tmp_path / "clean.whl")
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(tmp_path / "clean.whl") as new:
        assert old.namelist() == new.namelist()
        for name in old.namelist():
            before, after = old.read(name).decode(), new.read(name).decode()
            assert after.split() == before.split()


@pytest.mark.parametrize(
    ("file", "fits"),
    [
        ("a-1-py3-none-any.whl", True),
        ("a-1-py2.py3-none-any.whl", True),
        ("a-1-py311-none-any.whl", True),
        ("a-1-cp38-abi3-any.whl", True),
        ("a-1-cp312-cp312-any.whl", True),
        ("a-1-cp313-cp313-any.whl", False),
        ("a-1-cp311-cp311-any.whl", False),
        ("a-1-cp312-cp312t-any.whl", False),
        ("a-1-cp313-abi3-any.whl", False),
        ("a-1-pp310-pypy310_pp73-any.whl", False),
        ("a-1-py3-none-otheros_9_x86_64.whl", False),
        ("../a-1-py3-none-any.whl", False),
    ],
)
def test_HU03_which_files_may_fit_here(file: str, fits: bool) -> None:
    assert lookup.may_fit(file, 12) is fits


# --- From an index --------------------------------------------------------------------------------


class Index(Registry):
    """The simple index as JSON, which uv and this app read."""

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = folder
        self.lies: dict[str, str] = {}

    def answer(self, path: str) -> bytes | None:
        kind, name = path.strip("/").split("/")[:2]
        if kind == "files":
            file = self.folder / name.removesuffix(".metadata")
            return self.about(file) if name.endswith(".metadata") else file.read_bytes()
        found = []
        for file in sorted(self.folder.glob("*.whl")):
            if file.name.split("-")[0].replace("_", "-") != name:
                continue
            digest = self.lies.get(file.name) or hashlib.sha256(file.read_bytes()).hexdigest()
            entry = {"filename": file.name, "url": f"{self.url}/files/{file.name}"}
            about = {"core-metadata": {"sha256": hashlib.sha256(self.about(file)).hexdigest()}}
            found.append({**entry, **about, "hashes": {"sha256": digest}, "yanked": False})
        if not found:
            return None
        return json.dumps({"meta": {"api-version": "1.1"}, "name": name, "files": found}).encode()

    def about(self, file: Path) -> bytes:
        with zipfile.ZipFile(file) as archive:
            return archive.read(next(n for n in archive.namelist() if n.endswith("/METADATA")))


@pytest.fixture
def index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Index]:
    if shutil.which("uv") is None:
        pytest.skip("needs uv")
    folder = tmp_path / "published"
    folder.mkdir()
    made = Index(folder)
    made.kind = "application/vnd.pypi.simple.v1+json"
    monkeypatch.setenv("UV_DEFAULT_INDEX", f"{made.url}/simple/")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    yield made
    made.server.shutdown()


async def test_HU03_uvx_from_an_index_with_what_it_needs(team: Team, index: Index) -> None:
    pack(index.folder, needs="helper>=1")
    pack(index.folder, name="helper", version="1.0", points="")
    pack(index.folder, name="helper", version="2.0", points="")
    pack(index.folder, version="2.0rc1")
    link = await add(team, "uvx tiny-notes")
    seen = commands.view(team.home, "ann", link)
    assert (seen.version, seen.fetched) == ("1.0", False)
    # The list, and what it says about itself. Nothing of the package.
    assert index.asked == [
        "/simple/tiny-notes/",
        "/files/tiny_notes-1.0-py3-none-any.whl.metadata",
    ]
    seen = await yes(team, link)
    assert [part.split()[:2] for part in seen.parts] == [["helper", "2.0"], ["tiny-notes", "1.0"]]
    await connections.refresh_tools(team.home, "ann", link)
    assert connections.tools(team.home, "ann", link)
    starts(team, link)  # it wrote nothing beside its files


async def test_HU03_uvx_another_file_than_announced_is_not_installed(
    team: Team, index: Index
) -> None:
    helper = pack(index.folder, name="helper", points="")
    pack(index.folder, needs="helper")
    link = await add(team, "uvx tiny-notes==1.0")
    index.lies[helper.name] = "0" * 64
    with pytest.raises(Refused, match="is not what was announced"):
        await yes(team, link)
    pack(index.folder, ("more.py", ""), needs="helper")  # the same version, and other bytes
    del index.lies[helper.name]
    with pytest.raises(Refused, match="than the one you said yes to"):
        await commands.prepare(team.home, "ann", link)
    assert installed(team) == []


async def test_HU03_uvx_a_part_from_elsewhere_is_refused_before_the_yes(
    team: Team, index: Index
) -> None:
    pack(index.folder, needs="helper @ git+https://git.example/helper")
    with pytest.raises(Refused, match="does not come from a registry"):
        await add(team, "uvx tiny-notes==1.0")


# --- What the registries say ----------------------------------------------------------------------


def test_HU03_versions_of_python_packages_are_in_order() -> None:
    order = ["1.0.dev1", "1.0a1", "1.0b2", "1.0rc1", "1.0", "1.0.post1", "1.1", "1.10", "1!0.1"]
    keys = [lookup._order(v) for v in order]
    assert keys == sorted(keys)  # type: ignore[type-var]
    assert lookup._order("1.0") == lookup._order("1.0.0")
    assert lookup._order("nothing") is None


@pytest.mark.parametrize(
    ("wanted", "found"),
    [
        ("1", "1.10.0"),
        ("1.2", "1.2.9"),
        ("^1.2.3", "1.10.0"),
        ("~1.2.3", "1.2.9"),
        ("^0.2.1", "0.2.5"),
        ("^3", None),
        (">=1 <2", None),
        ("*", None),
    ],
)
def test_HU03_short_forms_of_npm_versions(wanted: str, found: str | None) -> None:
    versions = ["0.2.1", "0.2.5", "0.3.0", "1.2.3", "1.2.9", "1.10.0", "1.11.0-beta.1", "2.0.0"]
    assert lookup._newest(wanted, dict.fromkeys(versions)) == found


def test_HU03_a_registry_needs_https() -> None:
    lookup.need_safe("https://registry.example/x")
    lookup.need_safe("http://127.0.0.1:4873/x")
    for url in ("http://registry.example/x", "http://127.0.0.1.example/x", "file:///etc/x"):
        with pytest.raises(Refused, match="no https"):
            lookup.need_safe(url)


def test_HU03_a_sign_in_goes_only_to_its_registry() -> None:
    settings = {
        "//npm.acme.example/:_authToken": "one",
        "//npm.acme.example/tools/:_authToken": "two",
        "//other.example/:_authToken": "three",
    }

    def sent(base: str) -> str | None:
        return lookup._npm_sign_in(settings, base).get("Authorization")

    assert sent("https://npm.acme.example") == "Bearer one"
    assert sent("https://npm.acme.example/tools") == "Bearer two"
    assert sent("https://registry.npmjs.org") is None
    assert sent("https://npm.acme.example.evil.example") is None


async def test_HU03_a_long_or_odd_answer_of_a_registry(
    team: Team, index: Index, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack(index.folder)
    real = index.answer
    for said, why in (
        (b"<html>", "form that this app reads"),
        (b"[]", "cannot be understood"),
        (b'{"files": [{}]}', "cannot be understood"),
        (b"[" * 200_000, "cannot be understood|form that this app reads"),
    ):
        index.answer = lambda _, said=said: said  # type: ignore[method-assign,misc]
        with pytest.raises(Refused, match=why):
            await add(team, "uvx tiny-notes==1.0")
    index.answer = real  # type: ignore[method-assign]
    monkeypatch.setattr(lookup, "MOST_BYTES", 10)
    with pytest.raises(Refused, match="too long"):
        await add(team, "uvx tiny-notes==1.0")


def test_HU03_a_changed_file_of_a_package_changes_the_whole(tmp_path: Path) -> None:
    (tmp_path / "deep").mkdir()
    (tmp_path / "deep" / "a.txt").write_text("a")
    first = packages.digest_of_all(tmp_path)
    assert packages.digest_of_all(tmp_path) == first
    (tmp_path / "deep" / "a.txt").rename(tmp_path / "deep" / "b.txt")
    second = packages.digest_of_all(tmp_path)
    (tmp_path / "deep" / "__pycache__").mkdir()
    (tmp_path / "deep" / "__pycache__" / "x.pyc").write_bytes(b"")
    assert len({first, second, packages.digest_of_all(tmp_path)}) == 3
