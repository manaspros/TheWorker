"""A computer without npm, Node.js or uv: said before the yes, in one word everywhere, and after the
installation it goes on without a restart (HU03). The real npm and uv, from stand-ins."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from theworker_harness.autostart import paths
from theworker_harness.connect import commands, connections, packages, rows, trying
from theworker_harness.connect.commands import View
from theworker_harness.connect.model import MissingProgram, State, Stopped

from .support import Team
from .test_packages import Registry, add, installed, registry, yes
from .test_programs import KEY, approved, say_yes, script, use
from .test_wheels import folder, pack

__all__ = ["folder", "registry", "script"]  # fixtures

NPM = "This service needs npm, which is not on this computer"
UV = "This service needs uv, which is not on this computer"


class Computer:
    """This one, as if its programs were installed later than this app was started."""

    def __init__(self, empty: Path, patch: pytest.MonkeyPatch) -> None:
        self._before = os.environ["PATH"].split(os.pathsep)
        self._later: list[str] = []
        empty.mkdir()
        patch.setenv("PATH", str(empty))
        patch.setattr(paths, "_registered", lambda: self._later)
        patch.setattr(paths, "_usual", list)

    def install(self) -> None:
        """As an installer does: this process keeps the PATH that it was started with."""
        self._later = self._before


@pytest.fixture
def bare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Computer:
    return Computer(tmp_path / "no programs", monkeypatch)


def state(team: Team, link: str) -> State:
    return connections.get(team.home, "ann", link).state


def warned(seen: View) -> list[str]:
    return [note for note in seen.notes if note.startswith("Warning: ")]


@pytest.mark.parametrize("kind", ["npm", "uv"])
async def test_HU03_what_is_missing_is_said_before_the_yes_and_can_come_later(
    team: Team, registry: Registry, folder: Path, bare: Computer, kind: str
) -> None:
    pack(folder)
    line, need, place = {
        "npm": ("npx -y tiny-notes@1.4.2", NPM, "https://nodejs.org"),
        "uv": ("uvx tiny-notes==1.0", UV, "https://docs.astral.sh/uv"),
    }[kind]
    link = await add(team, line)
    seen = commands.view(team.home, "ann", link)
    (note,) = warned(seen)
    assert need in note
    assert place in note
    assert "Nothing of it runs until then, also after your yes." in note
    assert (seen.approved, state(team, link).word) == (False, "Look at it")

    say_yes(team.home, link)  # who installs it later may say yes now
    with pytest.raises(MissingProgram, match=need):
        await commands.prepare(team.home, "ann", link)
    now_is = state(team, link)
    assert (now_is.code, now_is.word) == ("not_ready", "Not ready")
    assert need in str(now_is.why)
    assert now_is.next == "Install it, then try again."
    assert commands.view(team.home, "ann", link).fetched is False
    failed = await trying.check(team.home, "ann", link)
    assert (failed.passed, failed.reason) == (False, "missing_program")
    assert (failed.said, failed.next) == (now_is.why, now_is.next)
    assert installed(team) == []

    bare.install()
    assert not warned(commands.view(team.home, "ann", link))
    assert "not fetched yet" in str(state(team, link).why)
    assert (await commands.prepare(team.home, "ann", link)).fetched  # "Try again"
    assert state(team, link) == State.of("on")
    assert (await trying.check(team.home, "ann", link)).passed


async def test_HU03_the_look_starts_nothing(
    team: Team, registry: Registry, bare: Computer, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = await add(team, "npx -y tiny-notes@1.4.2")

    async def started(*_: object, **__: object) -> None:
        raise AssertionError("a program was started")

    monkeypatch.setattr("theworker_harness.engines.process.ChildProcess.start", started)
    bare.install()
    assert not warned(commands.view(team.home, "ann", link))
    say_yes(team.home, link)
    assert state(team, link).code == "not_ready"


async def test_HU03_the_bot_is_told_the_same(
    team: Team, registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It worked before, so the bot knows its tools. Then what runs it goes away."""
    link = await add(team, "npx -y tiny-notes@1.4.2")
    await yes(team, link)
    await connections.refresh_tools(team.home, "ann", link)
    assert state(team, link).word == "On"
    monkeypatch.setattr(packages, "can_start", lambda _: False)
    computer = Computer(tmp_path / "no programs", monkeypatch)
    now_is = state(team, link)
    assert now_is.word == "Not ready"
    assert NPM in str(now_is.why)
    (said,) = await use(team, ("version", {}))
    assert f"files: Not ready. {now_is.why} An admin of the bot has to look at it." in said
    # A Node.js in another place is enough, once the package was fetched for it.
    computer.install()
    assert "has to be fetched again" in str(state(team, link).why)
    assert commands.view(team.home, "ann", link).fetched is False


async def test_HU03_a_node_in_another_place_is_taken_with_the_next_try(
    team: Team, registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = await add(team, "npx -y tiny-notes@1.4.2")
    real = packages.program
    node = Path(shutil.copy(real("node")[0], tmp_path / Path(real("node")[0]).name))
    with monkeypatch.context() as other:
        other.setattr(packages, "program", lambda n: [str(node)] if n == "node" else real(n))
        await yes(team, link)
    assert state(team, link).word == "On"
    node.unlink()
    assert state(team, link).word == "Not ready"
    with pytest.raises(Stopped, match="has to be fetched again"):
        commands.to_run(team.home, rows.link(team.home.db.read(), link))
    assert (await commands.prepare(team.home, "ann", link)).approved
    assert state(team, link).word == "On"
    assert (await trying.check(team.home, "ann", link)).passed
    assert len(installed(team)) == 1


async def test_HU03_a_python_that_is_gone_is_named(
    team: Team, folder: Path, tmp_path: Path
) -> None:
    pack(folder)
    link = await add(team, "uvx tiny-notes==1.0")
    gone = tmp_path / "cpython-3.12.1-here" / "python.exe"
    with team.home.db.tx() as tx:
        tx.execute("UPDATE commands SET command = json_set(command, '$.python', ?)", (str(gone),))
    assert (
        "needs Python 3.12, which is no longer where it was"
        in warned(commands.view(team.home, "ann", link))[0]
    )
    say_yes(team.home, link)
    now_is = state(team, link)
    assert (now_is.word, str(now_is.next).split(":")[0]) == (
        "Not ready",
        "Look at the command again",
    )
    assert (await commands.change(team.home, "ann", link)).approved  # it chose one that is here
    assert (await commands.prepare(team.home, "ann", link)).fetched
    assert state(team, link).word == "On"


async def test_HU03_without_its_value_or_its_script_it_is_not_on(team: Team, script: Path) -> None:
    link = await approved(team, script, NOTES_KEY=KEY)
    assert state(team, link).word == "On"
    commands.give(team.home, "ann", link, "NOTES_KEY", None)
    now_is = state(team, link)
    assert (now_is.word, now_is.next) == ("Not ready", "Fill it in, then try again.")
    assert "needs a value for NOTES_KEY" in str(now_is.why)
    commands.give(team.home, "ann", link, "NOTES_KEY", KEY)
    assert state(team, link).word == "On"
    script.unlink()
    assert state(team, link).word == "Not ready"


async def test_HU03_off_stays_off_and_a_service_with_an_address_is_on(team: Team) -> None:
    await team.connect()
    assert state(team, team.link) == State.of("on")
    connections.turn(team.home, "ann", team.link, False)
    assert state(team, team.link) == State.of("off")
