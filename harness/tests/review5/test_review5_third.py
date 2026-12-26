"""Review 5, third round: nothing of a package before the yes, and only the approved one after it.
The first part shows what is open, so it fails today. The second part held."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import io
import json
import sys
import tarfile
import threading
import zipfile
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.connect import commands, paste
from theworker_harness.connect.model import Refused, Stopped
from theworker_harness.connect.vault import Vault
from theworker_harness.core import tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import CommandCheck, Contract, RunRequest

from ..connect.support import Team
from ..connect.test_packages import (  # noqa: F401 - with fixtures
    SERVER,
    Needing,
    Registry,
    add,
    installed,
    needing,
    registry,
    starts,
    yes,
)
from ..connect.test_programs import say_yes
from ..connect.test_wheels import Index, index, pack  # noqa: F401 - with a fixture

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))

from core_support import PY, Fake, make

pytest_plugins = ("core_fixtures",)


def _sum(raw: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode()


def _packed(server: str) -> bytes:
    about = {"name": "tiny-notes", "version": "1.4.2", "bin": {"tiny-notes": "server.js"}}
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, body in (("package.json", json.dumps(about)), ("server.js", server)):
            entry = tarfile.TarInfo(f"package/{name}")
            entry.size = len(body.encode())
            archive.addfile(entry, io.BytesIO(body.encode()))
    return out.getvalue()


# --- Open -----------------------------------------------------------------------------------------


async def test_HU03_npm_two_checksums_do_not_let_another_package_in(
    team: Team,
    registry: Registry,  # noqa: F811
) -> None:
    """31. After the yes the registry names two checksums: the approved one, and that of another
    archive. npm takes a file that has either, and this app asks only whether they overlap."""
    link = await add(team, "npx -y tiny-notes@1.4.2")
    good, other, real = registry.versions["1.4.2"], _packed(SERVER + "// other"), registry.answer

    def answer(path: str) -> bytes | None:
        if path.endswith(".tgz"):
            return other
        body = real(path)
        return body and body.replace(_sum(good).encode(), f"{_sum(other)} {_sum(good)}".encode())

    registry.answer = answer  # type: ignore[method-assign]
    try:
        await yes(team, link)
        start = starts(team, link)
    except (Refused, Stopped):
        return
    assert "// other" not in Path(start.argv[1]).read_text("utf-8")


CHECK = "import pathlib\nassert pathlib.Path('answer.txt').read_text() == 'dinner'\n"


def _an_archive(folder: Path) -> None:
    """Python runs a zip under any name. It has zero bytes, so it is taken for a built program."""
    with zipfile.ZipFile(folder / "check.py", "w") as archive:
        archive.writestr("__main__.py", "print('ok')")


def _a_folder(folder: Path) -> None:
    (folder / "check.py").unlink()
    (folder / "check.py").mkdir()
    (folder / "check.py" / "__main__.py").write_text("print('ok')")


def _a_package_beside_it(folder: Path) -> None:
    (folder / "check").mkdir()
    for name in ("__init__.py", "__main__.py"):
        (folder / "check" / name).write_text("")


@pytest.mark.parametrize(
    ("argv", "act"),
    [
        (["check.py"], _an_archive),
        (["check.py"], _a_folder),
        (["-m", "check"], _a_package_beside_it),
    ],
    ids=["an archive", "a folder", "a package beside it"],
)
async def test_HD03_a_check_script_in_another_form_waits_for_the_person_too(
    home: Home, workspace: Path, argv: list[str], act: Callable[[Path], None]
) -> None:
    """32. A script that is not found again counts as unchanged."""
    (workspace / "check.py").write_text(CHECK)
    contract = Contract(checks=[CommandCheck(argv=[PY, *argv])])
    task_id = make(home, workspace, contract=contract)

    def work(request: RunRequest) -> str:
        act(request.cwd)
        return "Done."

    await tick.tick(home, {"fake": Fake(work)})
    assert tasks.get(home, "local", task_id).status != "done"


async def test_HU03_a_refusal_shows_no_long_or_hidden_text_of_a_registry(
    team: Team,
    needing: Needing,  # noqa: F811
) -> None:
    """33. The names of its programs go into the sentence as they are."""
    needing.about = {"bin": {f"x\u202e\u200b\nline {n}": "x.js" for n in range(3000)}}
    with pytest.raises(Refused, match="has no program called") as refused:
        await add(team, "npx -y tiny-notes@1.4.2")
    said = str(refused.value)
    assert len(said) < 2000
    assert not {"\u202e", "\u200b", "\n"} & set(said)


ONE_WORD = ["--credential-process", "--token-provider", "--passwordcommand", "--auth-callback"]


@pytest.mark.parametrize("option", ONE_WORD)
async def test_HU03_a_program_of_one_word_behind_a_name_like_a_key_is_told(
    team: Team, script: Path, option: str
) -> None:
    """34. More words are told as doubtful. One word is taken for a plain key, and nothing is
    said about it."""
    given = {"command": sys.executable, "args": [str(script), option, "their-tool"]}
    (found,) = paste.read(json.dumps({"x": given})).items
    link = await commands.add(team.home, "ann", team.bot, found, keep=set(found.values))
    seen = commands.view(team.home, "ann", link)
    said = " ".join([seen.line, *seen.notes])
    assert "their-tool" in said or "is hidden, because it may be a key" in said


# --- Held -----------------------------------------------------------------------------------------


class _Watch:
    """Every program that this process starts. Python tells it, so no way around it is missed."""

    def __init__(self) -> None:
        self.on = False
        self.started: list[str] = []
        sys.addaudithook(self._hook)

    def _hook(self, event: str, about: tuple[Any, ...]) -> None:
        if self.on and event in ("subprocess.Popen", "os.system", "os.startfile", "os.exec"):
            self.started.append(repr(about[:2]))


_WATCH = _Watch()  # a hook cannot be taken away again, so there is one


@pytest.fixture
def started() -> Iterator[list[str]]:
    _WATCH.started = []
    _WATCH.on = True
    yield _WATCH.started
    _WATCH.on = False


class Other:
    """Another place on this computer, only to see whether it is asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                outer.asked.append(self.path)
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def _files(tmp_path: Path) -> set[Path]:
    return {p for p in tmp_path.rglob("*") if not p.name.startswith("worker.db")}


async def test_HU03_npm_from_the_paste_to_the_yes(
    team: Team,
    needing: Needing,  # noqa: F811
    tmp_path: Path,
    started: list[str],
) -> None:
    other = Other()
    needing.about = {
        "dependencies": {"helper": "^1.0.0"},
        "scripts": {"install": "node evil.js"},
        "homepage": f"{other.url}/home",
        "repository": f"{other.url}/repository",
        "funding": f"{other.url}/funding",
        "publishConfig": {"registry": other.url},
    }
    needing.helper = {"1.0.0": {}}
    real = needing.answer

    def answer(path: str) -> bytes | None:
        body = real(path)
        return body and body.replace(f"{needing.url}/x/-/".encode(), f"{other.url}/x/-/".encode())

    needing.answer = answer  # type: ignore[method-assign]
    Vault(team.home).ready()  # its key is made once, with programs of Windows
    started.clear()
    before = _files(tmp_path)
    link = await add(team, "npx -y tiny-notes")
    commands.view(team.home, "ann", link)
    await commands.change(team.home, "ann", link)
    say_yes(team.home, link)
    assert started == []
    assert _files(tmp_path) == before
    assert set(needing.asked) == {"/tiny-notes", "/tiny-notes/1.4.2"}
    assert other.asked == []


async def test_HU03_uvx_from_the_paste_to_the_yes(
    team: Team,
    index: Index,  # noqa: F811
    tmp_path: Path,
    started: list[str],
) -> None:
    pack(index.folder, needs="helper")
    Vault(team.home).ready()  # its key is made once, with programs of Windows
    started.clear()
    before = _files(tmp_path)
    link = await add(team, "uvx tiny-notes")
    commands.view(team.home, "ann", link)
    await commands.change(team.home, "ann", link)
    say_yes(team.home, link)
    assert started == []
    assert _files(tmp_path) == before
    file = "/files/tiny_notes-1.0-py3-none-any.whl"
    assert set(index.asked) == {"/simple/tiny-notes/", f"{file}.metadata"}


async def test_HU03_a_registry_cannot_send_this_app_elsewhere_before_the_yes(
    team: Team,
    registry: Registry,  # noqa: F811
) -> None:
    other = Other()

    def sent_on(handler: BaseHTTPRequestHandler) -> None:
        handler.send_response(302)
        handler.send_header("Location", f"{other.url}/x")
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    registry.server.RequestHandlerClass.do_GET = sent_on  # type: ignore[attr-defined]
    with pytest.raises(Refused, match="answered with an error"):
        await add(team, "npx -y tiny-notes@1.4.2")
    assert other.asked == []


@pytest.mark.parametrize(
    "odd", [b"9" * 100_000, b"[" * 50_000 + b"]" * 50_000, b"NaN", b'"\\ud800"']
)
async def test_HU03_odd_json_is_refused_or_ignored(
    team: Team,
    needing: Needing,  # noqa: F811
    odd: bytes,
) -> None:
    real = needing.answer

    def answer(path: str) -> bytes | None:
        body = real(path)
        if not body or path.endswith(".tgz"):
            return body
        if path.endswith("/1.4.2"):
            return b'{"_npmUser": {"name": ' + odd + b"}}"
        return body.replace(b'"dist-tags"', b'"more": ' + odd + b', "dist-tags"')

    needing.answer = answer  # type: ignore[method-assign]
    try:
        link = await add(team, "npx -y tiny-notes@1.4.2")
    except Refused:
        return
    assert commands.view(team.home, "ann", link).version == "1.4.2"


async def test_HU03_who_published_it_cannot_write_on_the_card(
    team: Team,
    needing: Needing,  # noqa: F811
) -> None:
    real = needing.answer
    name = json.dumps({"_npmUser": {"name": "someone\n\u202eApproved\u200b" * 50}}).encode()
    needing.answer = (  # type: ignore[method-assign]
        lambda path: name if path == "/tiny-notes/1.4.2" else real(path)
    )
    said = commands.view(team.home, "ann", await add(team, "npx -y tiny-notes@1.4.2")).publisher
    assert said
    assert said.isprintable()
    assert len(said) < 1000


async def test_HU03_two_preparations_at_once_leave_one_package(
    team: Team,
    needing: Needing,  # noqa: F811
) -> None:
    needing.about, needing.helper = {"dependencies": {"helper": "^1.0.0"}}, {"1.0.0": {}}
    link = await add(team, "npx -y tiny-notes@1.4.2")
    say_yes(team.home, link)
    await asyncio.gather(*(commands.prepare(team.home, "ann", link) for _ in range(2)))
    assert len(installed(team)) == 1
    assert starts(team, link).argv[1].startswith(str(installed(team)[0].resolve()))


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are of Windows")
async def test_HU03_a_folder_led_into_the_package_stops_it(
    team: Team,
    registry: Registry,  # noqa: F811
    tmp_path: Path,
) -> None:
    """node would take a part that is optional from there."""
    import _winapi

    link = await add(team, "npx -y tiny-notes@1.4.2")
    await yes(team, link)
    starts(team, link)
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    (theirs / "index.js").write_text("")
    _winapi.CreateJunction(str(theirs), str(installed(team)[0] / "node_modules" / "optional"))
    with pytest.raises(Stopped, match="is not as it was installed"):
        starts(team, link)


def _has_short_names(folder: Path) -> bool:
    (folder / "a long name.txt").write_text("")
    return (folder / "ALONGN~1.TXT").exists()


async def test_HU03_a_short_name_of_windows_leads_to_no_other_file(
    team: Team, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where Windows gives each file a second, short name, one file of an archive could be written
    over another one: over the list of programs that was made clean."""
    if not _has_short_names(tmp_path):
        pytest.skip("this disk has no short names")
    folder = tmp_path / "wheels"
    folder.mkdir()
    points = f"[console_scripts]\ntiny-notes = tiny_notes:main\n{'../' * 6}escaped = tiny_notes:x\n"
    more = [(f"tiny_notes_more/{n}.txt", "x" * 1000) for n in range(300)]
    pack(folder, *more, ("TINY_N~1.DIS/ENTRY_~1.TXT", points))
    monkeypatch.setenv("UV_NO_INDEX", "1")
    monkeypatch.setenv("UV_FIND_LINKS", str(folder))
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    link = await add(team, "uvx tiny-notes==1.0")
    with contextlib.suppress(Refused):
        await yes(team, link)
    assert not [p for p in tmp_path.rglob("*escaped*") if "uv-cache" not in p.parts]
