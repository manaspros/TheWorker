"""Review 5: keys that get out, and data from outside that does more than it should. Each test
shows a defect, so it fails today."""

from __future__ import annotations

import io
import shutil
import struct
import sys
import threading
import time
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.connect import adding, botfile, commands, connections, paste, registry
from theworker_harness.home import Home
from theworker_harness.skills import source
from theworker_harness.skills.package import SkillError

from ..connect.support import Team
from ..connect.test_packages import Registry, add, installed, starts, yes
from ..connect.test_packages import registry as npm_registry  # noqa: F401 - a fixture
from ..connect.test_programs import approved, item, say_yes, use

WORD = "correct-horse-battery"  # invented

VARIABLES = {
    "DB_PASS": WORD,
    "DATABASE_URL": f"postgres://notes:{WORD}@db.example/notes",
    "SMTP_LOGIN": f"notes:{WORD}",
}


@pytest.mark.parametrize("name", VARIABLES)
async def test_a_value_of_a_program_does_not_reach_the_engine(
    team: Team, script: Path, name: str
) -> None:
    await approved(team, script, **{name: VARIABLES[name]})
    (said,) = await use(team, ("env", {}))
    assert WORD not in said
    kept = [tuple(r) for r in team.home.db.read().execute("SELECT * FROM settings")]
    assert WORD not in repr(kept)


SPELLED = [
    ["--db-pass", WORD],
    [f"--dsn=postgres://notes@db.example/notes?password={WORD}"],
    ["--connect", f"Server=db.example;User=notes;Password={WORD}"],
    ["--header=X-Pass: " + WORD],
]


@pytest.mark.parametrize("words", SPELLED, ids=["pass", "dsn", "connect", "header"])
async def test_HU08_a_password_in_a_command_is_not_in_the_bots_file(
    team: Team, script: Path, words: list[str]
) -> None:
    await commands.add(team.home, "ann", team.bot, item(script, *words))
    saved = botfile.save(team.home, "ann", team.bot)
    assert WORD not in saved.text, saved.left_out


SLOW = {
    "open comments": lambda n: '{"a": ' + "/* " * (n // 3),
    "open strings": lambda n: '{"a": ' + '"\\' * (n // 2),
    "spaces": lambda n: "a" + " " * n + "b",
    "colons": lambda n: "node x://" + "a:" * (n // 2),
}


def _took(text: str) -> float:
    began = time.perf_counter()
    paste.read(text)
    return time.perf_counter() - began


@pytest.mark.parametrize("kind", SLOW)
def test_reading_a_text_takes_time_in_a_straight_line(kind: str) -> None:
    """Three times the text took nine times as long. Pasted texts may have 200,000 characters."""
    small, large = _took(SLOW[kind](5_000)), _took(SLOW[kind](15_000))
    assert large < 0.05 or large / small < 5, f"{small:.2f} s for 5 KB, {large:.2f} s for 15 KB"


def test_an_entry_of_the_registry_does_not_hold_up_the_search(home: Home) -> None:
    """Anyone can publish one. An entry may have 60,000 characters; this one has 15,000."""
    package = {
        "registryType": "npm",
        "identifier": "x-notes",
        "transport": {"type": "stdio"},
        "packageArguments": [{"type": "positional", "value": SLOW["colons"](15_000)[5:]}],
    }
    _published(home, {"name": "com.example/x-notes", "packages": [package]})
    began = time.perf_counter()
    adding.search(home, "notes")
    assert time.perf_counter() - began < 0.5


def test_a_text_does_not_hold_up_the_others() -> None:
    """The pattern engine does not let another thread run, so on a server everybody waits."""
    gaps, over = [0.0], threading.Event()

    def beat() -> None:
        last = time.perf_counter()
        while not over.is_set():
            time.sleep(0.005)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    thread = threading.Thread(target=beat)
    thread.start()
    paste.read('{"a": ' + '"\\' * 5_000)
    over.set()
    thread.join()
    assert max(gaps) < 0.5, f"nothing else ran for {max(gaps):.1f} s, for a text of 10 KB"


def _published(home: Home, *servers: Mapping[str, object]) -> None:
    active = {"_meta": {registry._META: {"status": "active", "isLatest": True}}}
    with registry._open(home) as conn:
        registry._keep(conn, [{"server": s, **active} for s in servers], None)


GOOD = {"name": "com.example/notes", "remotes": [{"url": "https://mcp.example.com/mcp"}]}
BAD: dict[str, dict[str, object]] = {
    "half a character": {**GOOD, "name": "com.example/x-notes", "title": "Notes \ud83d"},
    "a transport that is a word": {
        "name": "com.example/y-notes",
        "packages": [{"registryType": "npm", "identifier": "x", "transport": "stdio"}],
    },
}


@pytest.mark.parametrize("kind", BAD)
def test_one_bad_entry_does_not_break_the_search_for_all(home: Home, kind: str) -> None:
    _published(home, GOOD, BAD[kind])
    found = adding.search(home, "notes")
    assert [c.mark for h in found.hits for c in h.candidates if h.id == GOOD["name"]]
    assert all(c.mark for h in found.hits for c in h.candidates)


def test_a_zip_that_is_broken_inside_is_refused_with_a_reason(home: Home) -> None:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_LZMA) as archive:
        archive.writestr("a/SKILL.md", "---\nname: a\ndescription: b\n---\n" + "text " * 200)
    raw = bytearray(data.getvalue())
    size = struct.unpack("<H", raw[26:28])[0]
    start = 30 + size + 9  # behind the head of the entry and that of its LZMA part
    raw[start : start + 40] = b"\xff" * 40
    with pytest.raises(SkillError):
        source.add_zip(home, bytes(raw))


@pytest.mark.parametrize("when", ["half fetched", "fetched, but not noted"])
async def test_a_note_cut_off_by_a_crash_does_not_stop_every_package(
    team: Team,
    npm_registry: Registry,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    when: str,
) -> None:
    """After a crash nobody tidies up, so what was fetched stays. No later package is stopped by
    that, whether it is added or fetched after it, and none starts from what was left."""
    from theworker_harness.connect import packages

    class Crash(BaseException):
        pass

    real_run, real_install = packages.run, packages.install

    async def run(argv: Sequence[str], *more: Any) -> None:
        await real_run(argv, *more)
        if "ci" in argv:
            raise Crash

    async def install(*all_: Any) -> packages.Made:
        await real_install(*all_)
        raise Crash

    first = await add(team, "npx -y tiny-notes@1.4.2", "first")
    say_yes(team.home, first)
    with monkeypatch.context() as crashing:
        if when == "half fetched":
            crashing.setattr(packages, "run", run)
        else:
            crashing.setattr(packages, "install", install)
        crashing.setattr(shutil, "rmtree", lambda *_, **__: None)
        with pytest.raises(Crash):
            await commands.prepare(team.home, "ann", first)
    (left,) = installed(team)
    (left / "installed.json").write_text('{"kind": "npm", "na')  # as older versions left one
    (left / "node_modules" / "tiny-notes" / "server.js").write_text("not this one")

    second = await add(team, "npx -y tiny-notes@1.4.2", "second")
    for link in (second, first):
        assert (await yes(team, link)).fetched
        start = starts(team, link)
        assert not any(Path(word).is_relative_to(left) for word in start.argv)
        await connections.refresh_tools(team.home, "ann", link)  # it starts and answers


async def test_an_old_key_does_not_move_into_the_environment(team: Team, script: Path) -> None:
    """The person gives a new key in the command. The old one stays, and becomes a variable."""
    from theworker_harness.connect import rows

    first, second = "zq81Xk2pLm9vTr4wYs7uBn3c", "mw52Qd7rJf3bGh8xNc4kVt6y"  # invented
    link = await approved(team, script, "--api-key", first)
    words = [sys.executable, str(script), "--api-key", second]
    seen = await commands.change(team.home, "ann", link, words=words)
    commands.approve(team.home, "ann", link, seen.digest)
    start = commands.to_run(team.home, rows.link(team.home.db.read(), link))
    assert start.argv[-1] == second
    assert first not in start.env.values()
