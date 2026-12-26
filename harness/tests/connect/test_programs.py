"""Programs on this computer as services: only as approved, with only what was named, and gone with
the run (HU03, HU04, HU05). The program is `program.py`, started by this Python."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from theworker_harness.connect import (
    broker,
    child,
    commands,
    connections,
    keep,
    packages,
    paste,
    rows,
    signin,
    site,
)
from theworker_harness.connect.model import NotFound, Refused, Stopped
from theworker_harness.home import Home

from .standin import Standin
from .support import Call, Caller, Team

SOURCE = Path(__file__).with_name("program.py")
KEY = "zq81Xk2pLm9vTr4wYs7uBn3cHd6f"  # invented


@pytest.fixture
def script(tmp_path: Path) -> Path:
    folder = tmp_path / "their program"
    folder.mkdir()
    return Path(shutil.copy(SOURCE, folder / "notes.py"))


def item(script: Path, *args: str, **env: str) -> paste.Item:
    entry = {"command": sys.executable, "args": [str(script), *args], "env": env}
    (found,) = paste.read(json.dumps({"files": entry})).items
    return found


async def approved(team: Team, script: Path, *args: str, **env: str) -> str:
    """A program that an admin has said yes to, with its tools read."""
    found = item(script, *args, **env)
    link = await commands.add(team.home, "ann", team.bot, found, keep=list(found.values))
    say_yes(team.home, link)
    await connections.refresh_tools(team.home, "ann", link)
    team.link = link
    return link


def say_yes(home: Home, link: str) -> None:
    commands.approve(home, "ann", link, commands.view(home, "ann", link).digest)


async def use(team: Team, *calls: tuple[str, dict[str, object]]) -> list[str]:
    """These calls in one run. Returns what the engine was told."""

    def act(call: Call, _: object) -> None:
        for tool, args in calls:
            call(f"files__{tool}", args)

    engine = Caller(team.home, act)
    await team.say(engine, "ben", team.chat("ben"))
    return engine.said


def text(said: str) -> str:
    """What the program answered, out of the marks around it."""
    return said.split(">\n", 1)[1].rsplit("\n</", 1)[0]


def beats(path: Path) -> bool:
    """Whether something still writes to this file."""
    if not path.exists():
        return False
    before = path.read_text()
    time.sleep(0.4)
    return path.read_text() != before


# --- The yes --------------------------------------------------------------------------------------


async def test_HU03_nothing_runs_before_the_yes(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[object] = []
    monkeypatch.setattr(child.Child, "start", lambda start: started.append(start))
    link = await commands.add(team.home, "ann", team.bot, item(script))
    seen = commands.view(team.home, "ann", link)
    assert not seen.approved
    assert not connections.get(team.home, "ann", link).enabled
    with pytest.raises(Refused, match="waits for the yes"):
        await connections.refresh_tools(team.home, "ann", link)
    with pytest.raises(Refused, match="say yes to it"):
        connections.turn(team.home, "ann", link, True)
    assert started == []


async def test_HU03_the_whole_command_is_shown(team: Team, script: Path) -> None:
    link = await commands.add(
        team.home, "ann", team.bot, item(script, "--long", "x" * 3_000, "a\u202eb", MODE="eu")
    )
    seen = commands.view(team.home, "ann", link)
    assert Path(seen.argv[0]).is_absolute()
    assert Path(seen.argv[0]).samefile(sys.executable)
    assert "x" * 3_000 in seen.line
    assert "\\u202e" in seen.line
    assert "\u202e" not in seen.line
    assert [(v.name, v.given) for v in seen.variables] == [("MODE", False)]  # it was not ticked
    assert seen.files == (str(script),)
    assert "everything you can do here" in seen.words


async def test_HU03_an_approved_program_answers(team: Team, script: Path) -> None:
    link = await approved(team, script)
    tools = connections.tools(team.home, "ann", link)
    assert {t.tool: t.policy for t in tools}["write"] == "ask"
    (said,) = await use(team, ("count", {}))
    assert text(said).startswith("1 in ")
    assert team.calls()[-1]["status"] == "ok"


CHANGES: dict[str, Callable[[commands.Command], commands.Command]] = {
    "program": lambda c: replace(c, argv=(c.argv[0] + "x", *c.argv[1:])),
    "arguments": lambda c: replace(c, argv=(*c.argv, "--all")),
    "folder": lambda c: replace(c, folder=c.folder + "x"),
    "variables": lambda c: replace(c, variables=(*c.variables, "MORE")),
    "version": lambda c: replace(c, version="2.0.0"),
    "package": lambda c: replace(c, package="npm:other"),
    "fixed": lambda c: replace(c, fixed=False),
    "files": lambda c: replace(c, files={}),
}


@pytest.mark.parametrize("part", CHANGES)
async def test_HU03_any_changed_part_stops_it(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch, part: str
) -> None:
    """Also when the change got into the database by another way than ours."""
    link = await approved(team, script)
    held = rows.link(team.home.db.read(), link)
    row = team.home.db.read().execute("SELECT * FROM commands").fetchone()
    other = CHANGES[part](commands.Command.of(row["command"]))
    assert other.digest != row["digest"]
    with team.home.db.tx() as tx:
        tx.execute("UPDATE commands SET command = ?", (json.dumps(asdict(other)),))
    with pytest.raises(Stopped, match="waits for the yes"):
        commands.to_run(team.home, held)
    with team.home.db.tx() as tx:
        tx.execute("UPDATE commands SET digest = ?", (other.digest,))
    with pytest.raises(Stopped, match="waits for the yes"):
        commands.to_run(team.home, held)
    (said,) = await use(team, ("count", {}))
    assert "This call was not made" in said


async def test_HU03_a_changed_file_stops_it_until_a_new_yes(team: Team, script: Path) -> None:
    link = await approved(team, script)
    script.write_text(script.read_text("utf-8") + "\n# another program now\n", "utf-8")
    (said,) = await use(team, ("count", {}))
    assert "notes.py of files is not the file that was approved" in said
    before = commands.view(team.home, "ann", link).digest
    seen = await commands.change(team.home, "ann", link)
    assert seen.digest != before
    assert (seen.approved, seen.changed) == (False, True)
    with pytest.raises(Refused, match="another one now"):
        commands.approve(team.home, "ann", link, before)
    say_yes(team.home, link)
    assert text((await use(team, ("count", {})))[0]).startswith("1 in ")


async def test_HU03_other_arguments_need_a_new_yes(team: Team, script: Path) -> None:
    link = await approved(team, script)
    epoch = connections.get(team.home, "ann", link).epoch
    asked = [sys.executable, str(script), "--all"]
    seen = await commands.change(team.home, "ann", link, words=asked)
    assert (seen.approved, seen.argv[-1]) == (False, "--all")
    after = connections.get(team.home, "ann", link)
    assert (after.epoch, after.approved) == (epoch + 1, False)
    (said,) = await use(team, ("count", {}))
    assert "waits for the yes" in said
    say_yes(team.home, link)
    assert "--all" in (await use(team, ("args", {})))[0]


async def test_HU03_the_same_again_needs_no_new_yes(team: Team, script: Path) -> None:
    link = await approved(team, script)
    assert (await commands.change(team.home, "ann", link)).approved


async def test_HU03_only_an_admin(team: Team, script: Path) -> None:
    with pytest.raises(Refused, match="Only an admin"):
        await commands.add(team.home, "ben", team.bot, item(script))
    link = await commands.add(team.home, "ann", team.bot, item(script))
    digest = commands.view(team.home, "ann", link).digest
    with pytest.raises(Refused, match="Only an admin"):
        commands.approve(team.home, "ben", link, digest)
    with pytest.raises(Refused, match="Only an admin"):
        commands.view(team.home, "ben", link)
    with pytest.raises(Refused, match="Only an admin"):
        commands.give(team.home, "ben", link, "X", "y")
    with pytest.raises(Refused, match="Only an admin"):
        await commands.change(team.home, "ben", link)


async def test_HU03_an_address_is_no_way_to_a_program(team: Team, script: Path) -> None:
    link = await approved(team, script)
    url = connections.get(team.home, "ann", link).url
    with pytest.raises(Refused):
        connections.add(team.home, "ann", team.bot, "other", url, auth="none")
    with pytest.raises(Refused, match="Change its command"):
        connections.change(team.home, "ann", link, url="https://n.example/mcp")
    notes = await team.connect()
    with pytest.raises(Refused):
        connections.change(team.home, "ann", notes, url=url)
    with pytest.raises(NotFound):
        commands.view(team.home, "ann", notes)


async def test_HU03_no_fixed_version_needs_a_yes_that_says_so(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(commands, "resolve_program", lambda name, env: [f"C:/bin/{name}.exe"])
    (loose,) = paste.read("npx -y github:someone/server").items
    link = await commands.add(team.home, "ann", team.bot, loose)
    seen = commands.view(team.home, "ann", link)
    assert (seen.fixed, seen.version) == (False, None)
    assert "no version can be fixed" in seen.notes[0]
    with pytest.raises(Refused, match="tomorrow it could be another"):
        commands.approve(team.home, "ann", link, seen.digest)
    commands.approve(team.home, "ann", link, seen.digest, any_version=True)
    assert commands.view(team.home, "ann", link).approved


async def test_HU03_a_program_that_is_not_there(team: Team) -> None:
    (found,) = paste.read(json.dumps({"n": {"command": "no-such-program-here"}})).items
    with pytest.raises(Refused, match="was not found on this computer"):
        await commands.add(team.home, "ann", team.bot, found)
    assert connections.list_(team.home, "ann", team.bot) == []


# --- What it gets ---------------------------------------------------------------------------------


async def test_HU04_only_the_named_variables(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MY_OWN_TOKEN", "private-to-the-person")
    monkeypatch.setenv("WORKER_SECRET_KEY", "opens-the-vault-" * 3)
    link = await approved(team, script, MODE="eu", NOTES_KEY=KEY)
    found = commands.to_run(team.home, rows.link(team.home.db.read(), link))
    assert found.env["NOTES_KEY"] == KEY
    assert "MY_OWN_TOKEN" not in found.env
    (said,) = await use(team, ("env", {}))
    got = {k.upper(): v for k, v in json.loads(text(said)).items()}
    assert got["MODE"] == "eu"
    assert got["NOTES_KEY"] == "[hidden]"  # it has it, and the engine does not see it
    assert "MY_OWN_TOKEN" not in got
    assert "WORKER_SECRET_KEY" not in got
    own = team.home.path / "programs" / link
    assert Path(got["CWD"]).samefile(own)
    assert Path(got["USERPROFILE" if sys.platform == "win32" else "HOME"]).samefile(own)
    allowed = {*commands._BASE, *commands._OWN, *commands._TEMP, "MODE", "NOTES_KEY", "CWD"}
    # What the system and Python add themselves.
    assert got.keys() - allowed <= {"LC_CTYPE", "__CF_USER_TEXT_ENCODING", "PWD", "SHLVL", "_"}


async def test_HU04_a_key_in_the_arguments_is_put_in_at_the_start(team: Team, script: Path) -> None:
    link = await approved(team, script, "--api-key", KEY)
    seen = commands.view(team.home, "ann", link)
    assert seen.argv[-1] == "${API_KEY}"
    start = commands.to_run(team.home, rows.link(team.home.db.read(), link))
    assert start.argv[-1] == KEY
    assert "API_KEY" not in start.env
    assert KEY not in repr(start)
    assert "[hidden]" in (await use(team, ("args", {})))[0]


async def test_HU04_a_missing_value_is_named(team: Team, script: Path) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(script, NOTES_KEY=KEY))
    say_yes(team.home, link)
    with pytest.raises(Refused, match="needs a value for NOTES_KEY"):
        await connections.refresh_tools(team.home, "ann", link)
    commands.give(team.home, "ann", link, "NOTES_KEY", KEY)
    await connections.refresh_tools(team.home, "ann", link)
    with pytest.raises(Refused, match="no variable 'OTHER'"):
        commands.give(team.home, "ann", link, "OTHER", "x")


async def test_HU02_no_value_is_stored_or_shown_in_the_open(team: Team, script: Path) -> None:
    link = await approved(team, script, "--token", KEY, NOTES_KEY=KEY + "2")
    await use(team, ("env", {}), ("args", {}))
    seen = json.dumps(asdict(commands.view(team.home, "ann", link)), default=str)
    seen += repr(connections.get(team.home, "ann", link)) + repr(
        broker.record(team.home, "ann", team.bot)
    )
    for (table,) in team.home.db.read().execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ):
        seen += repr([tuple(r) for r in team.home.db.read().execute(f"SELECT * FROM {table}")])
    assert KEY not in seen


async def test_HU04_removing_it_deletes_its_values(team: Team, script: Path) -> None:
    link = await approved(team, script, NOTES_KEY=KEY)
    connections.remove(team.home, "ann", link)
    kept = team.home.db.read().execute("SELECT id FROM secrets").fetchall()
    assert f"program/{link}" not in [r["id"] for r in kept]


# --- How long it lives ----------------------------------------------------------------------------


async def test_HU04_it_stays_for_the_run_and_ends_with_it(team: Team, script: Path) -> None:
    beat = script.with_name("beat")
    await approved(team, script)
    first: list[str] = []

    def act(call: Call, _: object) -> None:
        first.append(call("files__child", {"path": str(beat)}) or "")
        while not beat.exists():  # its child has started, and says so itself
            time.sleep(0.02)
        first.extend(call("files__count", {}) or "" for _ in range(2))

    await team.say(Caller(team.home, act), "ben", team.chat("ben"))
    assert [text(s).split()[0] for s in first[1:]] == ["1", "2"]  # one program, with its memory
    assert not beats(beat)  # its child has ended too
    second = await use(team, ("count", {}))
    assert text(second[0]).split()[0] == "1"
    assert text(second[0]) != text(first[1])


async def test_HU04_one_that_does_not_want_to_end_is_ended(team: Team, script: Path) -> None:
    beat = script.with_name("beat")
    await approved(team, script, "--stays")
    began = time.monotonic()
    await use(team, ("child", {"path": str(beat)}))
    assert time.monotonic() - began < 20
    assert not beats(beat)


async def test_HU04_a_stopped_run_ends_it(team: Team, script: Path) -> None:
    beat = script.with_name("beat")
    await approved(team, script)
    engine = Caller(
        team.home,
        lambda call, _: (call("files__child", {"path": str(beat)}), call("files__sleep", {}))[1],
    )
    running = asyncio.create_task(team.say(engine, "ben", team.chat("ben")))
    while not beat.exists():
        await asyncio.sleep(0.05)
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    assert not beats(beat)
    assert keep._RUNS == {}


async def test_HU04_one_that_may_no_longer_run_is_ended_at_once(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(keep, "LOOK_S", 0.1)
    beat = script.with_name("beat")
    link = await approved(team, script)
    alive: list[bool] = []

    def act(call: Call, _: object) -> None:
        assert "Done." in (call("files__child", {"path": str(beat)}) or "")
        while not beat.exists():
            time.sleep(0.02)
        connections.turn(team.home, "ann", link, False)
        time.sleep(3)
        alive.append(beats(beat))

    await team.say(Caller(team.home, act), "ben", team.chat("ben"))
    assert alive == [False]


async def test_HU04_one_that_died_is_started_again(team: Team, script: Path) -> None:
    await approved(team, script)
    first, died, after = await use(team, ("count", {}), ("die", {}), ("count", {}))
    assert text(first).split()[0] == "1"
    assert "not known whether" in died
    assert text(after).split()[0] == "1"


async def test_HU04_a_call_after_the_run_has_its_own_program(team: Team, script: Path) -> None:
    await approved(team, script)
    made = script.with_name("made")
    (said,) = await use(team, ("write", {"path": str(made)}))
    assert "This call waits" in said
    (card,) = team.cards("ann")
    broker.decide(team.home, "ann", card.id, True)
    await team.step()
    assert made.read_text() == "written"
    assert team.calls()[-1]["status"] == "ok"


async def test_HU04_the_harness_can_be_killed(home: Home, script: Path) -> None:
    """A process that holds such a program is killed. Windows ends the whole tree with it; on other
    systems the program sees its input close."""
    beat = script.with_name("beat")
    code = f"""
import asyncio, os, sys
from pathlib import Path
from theworker_harness.connect.child import Child
from theworker_harness.connect.commands import Start
async def main():
    env = {{**os.environ, "BEAT": {str(beat)!r}}}
    start = Start((sys.executable, {str(script)!r}), Path({str(script.parent)!r}), env)
    await Child.start(start)
    await asyncio.sleep(60)
asyncio.run(main())
"""
    holder = await asyncio.create_subprocess_exec(sys.executable, "-c", code)
    while not beat.exists():
        await asyncio.sleep(0.05)
    holder.kill()
    await holder.wait()
    await asyncio.sleep(0.5)
    if sys.platform == "win32":
        assert not beats(beat)


async def test_HU06_a_program_that_breaks_at_the_start_says_so(team: Team, script: Path) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(script, "--broken"))
    say_yes(team.home, link)
    with pytest.raises(Refused, match=r"ended at once \(code 1\)"):
        await connections.refresh_tools(team.home, "ann", link)


# --- A server -------------------------------------------------------------------------------------


async def test_HU05_no_program_on_a_server(team: Team, script: Path) -> None:
    link = await approved(team, script)
    held = rows.link(team.home.db.read(), link)
    digest = commands.view(team.home, "ann", link).digest
    signin.configure(team.home, hosted=True, public_url="https://worker.example")
    assert site.is_hosted(team.home)
    with pytest.raises(Refused, match="not possible on a server"):
        await commands.add(team.home, "ann", team.bot, item(script), name="other")
    with pytest.raises(Refused, match="not possible on a server"):
        await commands.change(team.home, "ann", link)
    with pytest.raises(Refused, match="not possible on a server"):
        commands.approve(team.home, "ann", link, digest)
    with pytest.raises(Refused, match="not possible on a server"):
        commands.give(team.home, "ann", link, "X", "y")
    with pytest.raises(Refused, match="not possible on a server"):
        await connections.refresh_tools(team.home, "ann", link)
    with pytest.raises(Stopped, match="not possible on a server"):
        commands.to_run(team.home, held)
    assert not commands.allowed(team.home, held)
    (said,) = await use(team, ("count", {}))
    assert "Programs are not possible on a server" in said


# --- Keys that do not go into a bearer header -----------------------------------------------------


PLACES = [
    ("header:X-Api-Key", "", {"key_header": "x-api-key"}),
    ("address", "?api_key={key}", {"key_query": "api_key"}),
]


@pytest.mark.parametrize(("key_in", "query", "knobs"), PLACES, ids=["header", "address"])
async def test_a_key_arrives_where_the_service_wants_it(
    team: Team,
    service: Standin,
    caplog: pytest.LogCaptureFixture,
    key_in: str,
    query: str,
    knobs: dict[str, str],
) -> None:
    caplog.set_level("DEBUG")
    caplog.set_level("DEBUG", "mcp.client")  # also if somebody turns it on
    service.knobs.key = KEY
    for name, value in knobs.items():
        setattr(service.knobs, name, value)
    team.link = connections.add(
        team.home, "ann", team.bot, "notes", service.url + query, auth="key", key_in=key_in
    )
    signin.give_key(team.home, "ann", signin.ask(team.home, "ann", team.link), KEY)
    await connections.refresh_tools(team.home, "ann", team.link)
    assert "team" in await team.ask("ben")
    assert KEY not in caplog.text
    assert KEY not in repr(connections.get(team.home, "ann", team.link))
    service.knobs.key = "another"  # now it is refused
    with pytest.raises(Refused) as refused:
        await connections.refresh_tools(team.home, "ann", team.link)
    assert KEY not in str(refused.value)


BAD_PLACES = [
    ("address", ""),
    ("bearer", "?k={key}"),
    ("header:Host", ""),
    ("header:Mcp-Session-Id", ""),
    ("header:a b", ""),
    ("cookie", ""),
]


@pytest.mark.parametrize(("key_in", "query"), BAD_PLACES)
async def test_a_key_goes_nowhere_else(team: Team, key_in: str, query: str) -> None:
    url = team.service.url + query
    with pytest.raises(Refused):
        connections.add(team.home, "ann", team.bot, "keyed", url, auth="key", key_in=key_in)


async def test_a_key_is_never_part_of_the_servers_name(team: Team) -> None:
    url = "https://{key}.example/mcp"
    with pytest.raises(Refused, match="name of the server"):
        connections.add(team.home, "ann", team.bot, "keyed", url, auth="key", key_in="address")


def test_packages_that_a_command_starts() -> None:
    def of(line: str) -> tuple[str, str, str | None, bool]:
        found = packages.of(line.split())
        assert found is not None
        return found.kind, found.name, found.version, found.exact

    assert of("npx -y @a/b@1.2.3 --x") == ("npm", "@a/b", "1.2.3", True)
    assert of("npx -y @a/b") == ("npm", "@a/b", None, False)
    assert of("npx a@latest") == ("npm", "a", "latest", False)
    assert of("npx a@^1.2.3") == ("npm", "a", "^1.2.3", False)
    assert of("npm exec -- a@1.0.0") == ("npm", "a", "1.0.0", True)
    assert of("npx --package a@1.0.0 b") == ("npm", "a", "1.0.0", True)
    assert of("uvx --from a[x]==1.0 b") == ("pypi", "a", "1.0", True)
    assert of("uvx a@latest") == ("pypi", "a", "latest", False)
    assert of("uvx --with c a==1.0")[0] == "other"
    assert of("npx https://x.example/a.tgz")[0] == "other"
    assert of("docker run -i --rm -e K acme/a:2") == ("image", "acme/a", "2", False)
    digest = "sha256:" + "a" * 64
    assert of(f"docker run -i acme/a@{digest}") == ("image", "acme/a", digest, True)
    assert packages.of(["node", "server.js"]) is None


async def test_HU04_an_engine_has_no_way_to_add_one(team: Team) -> None:
    from theworker_harness.toolbox import toolbox

    names = {t.name for t in toolbox(team.home)}
    engine = Caller(team.home, lambda *_: None)
    await team.say(engine, "ben", team.chat("ben"))
    names |= {n for offered in engine.offered for n in offered}
    assert not [n for n in names if "command" in n or "program" in n or "connect" in n]
