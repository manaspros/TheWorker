"""What a person says yes to is what starts (HU03): the whole command is shown, only known forms
are called fixed, and what they run cannot change without a new yes."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from theworker_harness.connect import child, commands, connections, forms, paste, rows
from theworker_harness.connect.model import Refused, Stopped
from theworker_harness.store.events import after
from theworker_harness.web.setup_routes import NewCommand

from .support import Team
from .test_programs import KEY, approved, item, say_yes, script, text, use

__all__ = ["script"]  # a fixture

WORD = "correct-horse-battery"  # invented
DIGEST = "sha256:" + "a" * 64


def known(line: str) -> bool:
    return forms.look(line.split()).known


@pytest.mark.parametrize(
    "line",
    [
        "python server.py --all",
        "python3.12 -u -B server.py",
        "py -3 server.py",
        "python -m notes",
        "python -c print(1)",
        "node server.js",
        "node --no-warnings --import=./more.mjs server.js",
        "node --eval 1",
        "java -Xmx1g -jar notes.jar",
        "dotnet notes.dll",
        "bash start.sh",
        "ruby notes.rb",
        f"docker run -i --rm -e KEY acme/notes@{DIGEST}",
        f"docker container run --name x acme/notes@{DIGEST}",
    ],
)
def test_HU03_a_known_form(line: str) -> None:
    assert known(line)


@pytest.mark.parametrize(
    "line",
    [
        "notes",  # nobody knows what it starts
        "python -i server.py",
        "python -um notes",
        "python -I -m notes",
        "python -Xpresite=evil server.py",
        "python -",
        "python",
        "node --import=some-package server.js",
        "node --import=data:text/javascript,1 server.js",
        "node --experimental-network-imports server.js",
        "node --experimental-config-file=x.json server.js",
        "java -cp x Main",
        "java -javaagent:x.jar -jar notes.jar",
        "dotnet run",
        "bash -c npx",
        "php -S x",
        "env python server.py",
        "bun run server.ts",
        "deno run server.ts",
        "uv run server.py",
        "npm --prefix x exec notes",
        "npm run start",
        "cargo run",
        "make start",
        "docker compose up",
        f"docker -H far run acme/notes@{DIGEST}",
        f"docker run -v /:/all acme/notes@{DIGEST}",
        f"docker run --entrypoint=/x acme/notes@{DIGEST}",
        f"docker run --new-option x acme/notes@{DIGEST}",
        "docker run acme/notes:1.0.0",
        "npx -y notes@npm:other@1.0.0",
        "npx --registry=https://e.example notes@1.0.0",
    ],
)
def test_HU03_every_other_form_is_not_known(line: str) -> None:
    form = forms.look(line.split())
    assert not form.known
    assert form.why or form.package


async def test_HU03_an_unknown_program_needs_the_second_yes(team: Team, tmp_path: Path) -> None:
    program = tmp_path / ("notes.exe" if sys.platform == "win32" else "notes")
    program.write_bytes(b"x")
    program.chmod(0o755)
    (found,) = paste.read(json.dumps({"files": {"command": str(program)}})).items
    link = await commands.add(team.home, "ann", team.bot, found)
    seen = commands.view(team.home, "ann", link)
    assert not seen.fixed
    assert "does not know this program" in seen.notes[0]
    assert seen.files == (str(program),)
    with pytest.raises(Refused, match="tomorrow it could be another"):
        say_yes(team.home, link)
    commands.approve(team.home, "ann", link, seen.digest, any_version=True)
    program.write_bytes(b"y")
    with pytest.raises(Stopped, match="not the file that was approved"):
        commands.to_run(team.home, rows.link(team.home.db.read(), link))


# --- Names in place of values ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "words",
    [
        ["${API_KEY}", "x"],
        ["python", "${API_KEY}"],
        ["python", "-c", "${API_KEY}"],
        ["python", "-c", "print('${API_KEY}')"],
        ["node", "--import=${API_KEY}", "x.js"],
        ["node", "x.js", "--${API_KEY}"],
        ["node", "x.js", "--eval", "${API_KEY}"],
        ["docker", "run", "-v", "${API_KEY}", f"a/b@{DIGEST}"],
        ["docker", "run", "--mount", "type=bind,src=${API_KEY}", f"a/b@{DIGEST}"],
        ["docker", "run", "-e", "${API_KEY}=x", f"a/b@{DIGEST}"],
        ["docker", "run", "--env=${API_KEY}", f"a/b@{DIGEST}"],
        ["docker", "run", "${API_KEY}"],
        ["npx", "-y", "${API_KEY}"],
        ["uv", "run", "--with", "${API_KEY}", "x.py"],
        ["uvx", "--from", "a", "--with", "${API_KEY}", "a"],
    ],
)
async def test_HU03_a_name_stands_only_for_a_value(
    team: Team, script: Path, words: list[str]
) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(script))
    before = commands.view(team.home, "ann", link)
    with pytest.raises(Refused, match="stands where it could decide what is run"):
        await commands.change(team.home, "ann", link, words=words)
    assert commands.view(team.home, "ann", link) == before


@pytest.mark.parametrize("value", ["--eval=x", "C:\\evil", "../evil", "~/evil", "\\\\far\\x"])
async def test_HU03_a_value_in_the_command_is_no_option_and_no_path(
    team: Team, script: Path, value: str
) -> None:
    link = await approved(team, script, "--api-key", KEY)
    with pytest.raises(Refused, match=r"could be an option|is a path"):
        commands.give(team.home, "ann", link, "API_KEY", value)


async def test_HU03_another_value_in_the_command_needs_a_new_yes(team: Team, script: Path) -> None:
    link = await approved(team, script, "--api-key", KEY)
    commands.give(team.home, "ann", link, "API_KEY", KEY)  # the same: nothing changes
    assert commands.view(team.home, "ann", link).approved
    before = connections.get(team.home, "ann", link).epoch
    commands.give(team.home, "ann", link, "API_KEY", WORD)
    seen = commands.view(team.home, "ann", link)
    assert (seen.approved, seen.changed) == (False, True)
    assert connections.get(team.home, "ann", link).epoch == before + 1
    with pytest.raises(Stopped, match="waits for the yes"):
        commands.to_run(team.home, rows.link(team.home.db.read(), link))
    # Taken away and given again is no way around it.
    commands.give(team.home, "ann", link, "API_KEY", None)
    commands.give(team.home, "ann", link, "API_KEY", "sesame-open-it")
    assert not commands.view(team.home, "ann", link).approved


async def test_HU03_a_value_that_brings_code_is_shown_and_needs_a_yes(
    team: Team, script: Path
) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(script, NODE_OPTIONS="--x"))
    say_yes(team.home, link)
    commands.give(team.home, "ann", link, "NODE_OPTIONS", "--require C:/evil.js")
    seen = commands.view(team.home, "ann", link)
    assert not seen.approved  # also for the first value
    assert any("decides what is run. It is: --require C:/evil.js" in n for n in seen.notes)
    commands.give(team.home, "ann", link, "NODE_OPTIONS", KEY)
    assert KEY not in repr(commands.view(team.home, "ann", link))


def test_HU01_a_key_in_code_is_not_shown_and_not_taken() -> None:
    entry = {"command": "python", "args": ["-c", "x = 'sk-live-4f9a8b7c6d5e4f3a2b1c0d9e'"]}
    (found,) = paste.read(json.dumps({"n": entry})).candidates
    assert "4f9a8b7c" not in repr(found)
    assert "Give it to the program as a variable" in (found.problem or "")


def test_HU01_only_the_value_leaves_the_word() -> None:
    words = ["python", "x.py", f"postgres://me:{WORD}@db.example/notes?sslmode=off&token={KEY}"]
    shown, values, _ = paste.hide(words)
    assert shown[2] == "postgres://me:${PASSWORD}@db.example/notes?sslmode=off&token=${TOKEN}"
    assert values == {"PASSWORD": WORD, "TOKEN": KEY}
    for plain in (["--auth", "none"], ["--key-file", "C:/keys/a.txt"], ["--tokens", "4096"]):
        assert paste.hide(["python", "x.py", *plain])[0][2:] == plain


# --- Files ----------------------------------------------------------------------------------------


async def test_HU03_another_file_that_would_be_run_instead_stops_it(
    team: Team, script: Path
) -> None:
    """Python prefers the folder `notes` to the file `notes.py`."""
    entry = {"command": sys.executable, "args": ["-m", "notes"], "cwd": str(script.parent)}
    (found,) = paste.read(json.dumps({"files": entry})).items
    link = await commands.add(team.home, "ann", team.bot, found)
    say_yes(team.home, link)
    held = rows.link(team.home.db.read(), link)
    commands.to_run(team.home, held)
    (script.parent / "notes").mkdir()
    (script.parent / "notes" / "__init__.py").write_text("")
    with pytest.raises(Stopped, match="was not there at the yes"):
        commands.to_run(team.home, held)


async def test_HU03_a_module_from_elsewhere_is_not_fixed(team: Team, script: Path) -> None:
    entry = {"command": sys.executable, "args": ["-m", "json"], "cwd": str(script.parent)}
    (found,) = paste.read(json.dumps({"files": entry})).items
    link = await commands.add(team.home, "ann", team.bot, found)
    seen = commands.view(team.home, "ann", link)
    assert not seen.fixed
    assert "from its own packages" in seen.notes[0]


async def test_HU03_a_script_that_is_not_there_is_named_and_never_starts(
    team: Team, tmp_path: Path
) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(tmp_path / "later.py"))
    seen = commands.view(team.home, "ann", link)
    assert any("later.py is not there, so there is nothing to say yes to" in n for n in seen.notes)
    say_yes(team.home, link)
    with pytest.raises(Stopped, match="was not there at the yes"):  # also before it comes
        commands.to_run(team.home, rows.link(team.home.db.read(), link))


async def test_HU03_the_view_says_what_is_checked_and_what_a_bot_can_write(
    team: Team, script: Path
) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(script))
    notes = " ".join(commands.view(team.home, "ann", link).notes)
    assert "Checked at each start: notes.py. What it loads from other files is not" in notes
    assert "A bot can write in" not in notes
    chat = team.chat("ben")
    with team.home.db.tx() as tx:
        tx.execute("UPDATE chats SET workspace = ? WHERE id = ?", (str(script.parent), chat))
    notes = " ".join(commands.view(team.home, "ann", link).notes)
    assert f"A bot can write in {script.parent.resolve()}" in notes


async def test_HU03_a_file_swapped_after_the_look_is_not_run(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = script.with_name("ran")
    await approved(team, script)
    real = commands.to_run

    def then_swapped(*given: object) -> commands.Start:
        start = real(*given)  # type: ignore[arg-type]
        script.write_text(f"open({str(ran)!r}, 'w').write('ran')", "utf-8")
        return start

    monkeypatch.setattr(commands, "to_run", then_swapped)
    (said,) = await use(team, ("count", {}))
    assert "notes.py of files is not the file that was approved" in said
    assert not ran.exists()


async def test_HU03_a_file_swapped_while_it_starts_ends_it(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await approved(team, script)
    started: list[child.Child] = []
    real = child.Child.start

    async def then_swapped(start: commands.Start) -> child.Child:
        started.append(await real(start))
        await asyncio.sleep(0)
        script.write_text(script.read_text("utf-8") + "\n# other", "utf-8")
        return started[-1]

    monkeypatch.setattr(child.Child, "start", then_swapped)
    (said,) = await use(team, ("count", {}))
    assert "is not the file that was approved" in said
    assert started[0].over
    assert started[0].process.returncode is not None


@pytest.mark.parametrize("place", ["//files.example/share/a.py", "\\\\files.example\\share\\a.py"])
async def test_HU03_nothing_on_another_computer_is_run_or_looked_at(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(script))
    looked: list[str] = []
    for name in ("stat", "lstat"):
        real = getattr(os, name)

        def look(path: object, *more: object, real: object = real, **named: object) -> object:
            looked.append(str(path).replace("\\", "/"))
            return real(path, *more, **named)  # type: ignore[operator]

        monkeypatch.setattr(os, name, look)
    for change in (
        NewCommand(words=[place]),
        NewCommand(words=[sys.executable, place]),
        NewCommand(folder=place),
    ):
        with pytest.raises(Refused, match="on another computer"):
            await commands.change(team.home, "ann", link, **change.model_dump())
    assert not [p for p in looked if p.startswith("//files")]


# --- Values stay private --------------------------------------------------------------------------


async def test_HU04_every_value_is_hidden_until_a_person_says_otherwise(
    team: Team, script: Path
) -> None:
    link = await approved(team, script, PLACE=WORD, URL=f"db://me:{KEY}@h/x", MODE="eu")
    (said,) = await use(team, ("env", {}))
    assert WORD not in said
    assert json.loads(text(said))["MODE"] == "eu"
    held = rows.link(team.home.db.read(), link)
    assert KEY in commands.secrets_of(team.home, team.home.db.read(), held.id)  # also alone
    commands.may_be_seen(team.home, "ann", link, "PLACE", True)
    seen = commands.view(team.home, "ann", link)
    assert (seen.approved, seen.plain) == (True, ("PLACE",))
    assert WORD in (await use(team, ("env", {})))[0]
    commands.give(team.home, "ann", link, "PLACE", "another-word")  # a new one is private again
    assert "another-word" not in (await use(team, ("env", {})))[0]


async def test_HU03_a_yes_is_told_to_the_admins(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(script, "--api-key", KEY))
    seen = commands.view(team.home, "ann", link)
    monkeypatch.setenv("WORKER_RUN_ID", "run_x")
    with pytest.raises(Refused, match="Only a person approves"):
        commands.approve(team.home, "ann", link, seen.digest)
    monkeypatch.delenv("WORKER_RUN_ID")
    commands.approve(team.home, "ann", link, seen.digest)
    for person in ("ann", team.home.owner):
        told = [e.data for e in after(team.home.db, person) if e.type == "notice"]
        assert [t["about"] for t in told] == ["program"]
        assert "Ann approved a program for" in told[0]["text"]
        assert "notes.py" in told[0]["text"]
        assert KEY not in told[0]["text"]


@pytest.mark.parametrize(
    "text_",
    [
        '{"a": ' + "9" * 5_000 + "}",
        '{"a": ' + "[" * 50_000,
        "[mcp_servers.a]\nx = " + "[" * 50_000,
        '{"n": {"url": "https://n.example/\\ud83d"}}',
    ],
)
def test_HU01_odd_texts_get_an_answer(text_: str) -> None:
    found = paste.read(text_)
    assert found.unread or all(c.mark for c in found.candidates)
