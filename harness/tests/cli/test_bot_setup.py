"""Setting up a bot at the command line (HU01 to HU08), without a network."""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import pytest
from test_connect import Person, Run, browser, cli, ok, person, service

from tests.connect.standin import Standin
from tests.connect.test_missing import Computer
from tests.connect.test_packages import Registry
from tests.connect.test_packages import registry as registry_of_npm
from theworker_harness.connect import registry
from theworker_harness.connect.model import Refused
from theworker_harness.home import Home

__all__ = ["browser", "cli", "person", "registry_of_npm", "service"]  # fixtures

KEY = "zq81Xk2pLm9vTr4wYs7uBn3cHd6f"  # invented
PROGRAM = Path(__file__).parents[1] / "connect" / "program.py"
SKILL = "---\nname: tidy-notes\ndescription: Keeps notes tidy.\n---\nBe short.\n"


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An invented user, whose Claude Code has one program."""
    user = tmp_path / "invented user"
    user.mkdir()
    script = shutil.copy(PROGRAM, user / "notes.py")
    entry = {"command": sys.executable, "args": [str(script)], "env": {"NOTES_KEY": KEY}}
    (user / ".claude.json").write_text(json.dumps({"mcpServers": {"files": entry}}), "utf-8")
    monkeypatch.setenv("WORKER_SETTINGS_FROM", str(user))
    return user


def test_HU02_HU03_bring_a_program_in_approve_and_try_it(
    cli: Run, person: Person, settings: Path
) -> None:
    ok(cli, "bots", "add", "helper")
    seen = ok(cli, "connections", "others")
    assert "files:" in seen
    assert "Nothing there is changed." in seen
    code, out = cli("connections", "bring", "helper", "claude-code", "--keep", "NOTES_KEY")
    assert code == 3, out
    assert "needs NOTES_KEY: has a value there" in out
    assert "value      NOTES_KEY: given" in out
    assert "Not approved" in out
    seen += out
    code, out = cli("connections", "check", "files")
    assert code == 1
    assert "helper/files" in ok(cli, "connections")
    assert "not approved" in ok(cli, "connections")

    person.replies = ["n"]
    assert cli("connections", "approve", "files")[0] == 3
    person.replies = ["y"]
    seen += ok(cli, "connections", "approve", "files")
    seen += ok(cli, "connections", "check", "files")
    seen += ok(cli, "connections", "try", "files", "count")
    assert "1 in " in seen
    code, out = cli("connections", "try", "files", "write")
    assert code == 1
    assert "can change something" in out
    listed = ok(cli, "connections", "tests", "files")
    assert listed.count("passed") == 2
    assert "failed" in listed
    assert KEY not in seen + out + listed


def test_HU03_without_a_terminal_nobody_approves_a_program(
    cli: Run, monkeypatch: pytest.MonkeyPatch, person: Person, settings: Path
) -> None:
    """An engine can start this command line too, and it could read the digest from it."""
    ok(cli, "bots", "add", "helper")
    cli("connections", "bring", "helper", "claude-code")
    shown = ok(cli, "connections", "command", "files")
    digest = re.findall(r"digest +(\S+)", shown)[0]
    assert re.search(r"file +\S.*notes\.py", shown)
    with monkeypatch.context() as away:
        away.setattr("sys.stdin.isatty", lambda: False)
        code, out = cli("connections", "approve", "files")
        assert code == 2
        assert "Only a person can approve a program" in out
        assert cli("connections", "approve", "files", "--digest", digest)[0] == 2
    assert "Not approved" in ok(cli, "connections", "command", "files")
    monkeypatch.setenv("WORKER_RUN_ID", "run_x")  # also with a terminal of its own
    person.replies = ["y"]
    code, out = cli("connections", "approve", "files")
    assert code == 1
    assert "A process of a run cannot do this" in out
    monkeypatch.delenv("WORKER_RUN_ID")
    person.replies = ["y"]
    ok(cli, "connections", "approve", "files")
    out = ok(cli, "connections", "command", "files", "--", sys.executable, "other.py")
    assert "another command than the approved one" in out


def test_HU03_without_npm_the_service_is_not_ready_until_it_is_installed(
    cli: Run,
    person: Person,
    registry_of_npm: Registry,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    need = "This service needs npm, which is not on this computer"
    copied = tmp_path / "copied.txt"
    copied.write_text("npx -y tiny-notes@1.4.2", "utf-8")
    ok(cli, "bots", "add", "helper")
    computer = Computer(tmp_path / "no programs", monkeypatch)
    code, out = cli("connections", "bring", "helper", str(copied))
    assert code == 3, out
    assert out.count(need) == 1  # before the yes
    assert "https://nodejs.org" in out
    person.replies = ["y"]
    code, out = cli("connections", "approve", "tiny-notes")
    assert code == 3, out
    assert "Not ready." in out
    assert "worker connections check tiny-notes" in out
    for seen in (
        ok(cli, "connections"),
        ok(cli, "connections", "show", "tiny-notes"),
        ok(cli, "bots", "show", "helper"),
    ):
        assert "Not ready" in seen
        assert need in seen
        assert "Install it, then try again." in seen
        assert "On" not in seen.split()
    computer.install()
    ok(cli, "connections", "check", "tiny-notes")
    seen = ok(cli, "connections")
    assert "On" in seen.split()
    assert "Not ready" not in seen


def test_HU03_a_value_is_typed_hidden(cli: Run, person: Person, settings: Path) -> None:
    ok(cli, "bots", "add", "helper")
    cli("connections", "bring", "helper", "claude-code")
    assert "NOTES_KEY: missing" in ok(cli, "connections", "command", "files")
    person.hidden = [KEY]
    out = ok(cli, "connections", "value", "files", "NOTES_KEY")
    assert "NOTES_KEY: given" in ok(cli, "connections", "command", "files")
    ok(cli, "connections", "value", "files", "NOTES_KEY", "--remove")
    assert "NOTES_KEY: missing" in ok(cli, "connections", "command", "files")
    assert KEY not in out


def test_HU01_bring_from_a_file_with_a_key(
    cli: Run, person: Person, service: Standin, tmp_path: Path
) -> None:
    service.knobs.key, service.knobs.key_header = KEY, "X-Notes-Key"
    entry = {"url": service.url, "headers": {"X-Notes-Key": KEY}}
    pasted = tmp_path / "copied.json"
    pasted.write_text(json.dumps({"mcpServers": {"notes": entry, "more": entry}}), "utf-8")
    ok(cli, "bots", "add", "helper")
    code, out = cli("connections", "bring", "helper", str(pasted))
    assert code == 2
    assert "Say which one" in out
    out += ok(cli, "connections", "bring", "helper", str(pasted), "notes", "--keep", "X-Notes-Key")
    person.replies = ["y"]  # the same address: the bot is signed in there already
    out += ok(cli, "connections", "bring", "helper", str(pasted), "more")
    assert "yes" in ok(cli, "connections", "list", "helper")
    ok(cli, "connections", "check", "helper/more")
    assert KEY not in out


def test_HU01_find_gets_the_list_the_first_time(cli: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    async def away(home: Home) -> int:
        raise Refused("The registry could not be read.")

    monkeypatch.setattr(registry, "refresh", away)
    code, out = cli("connections", "find", "notes")
    assert code == 1
    assert "could not be read" in out


def test_HU07_a_skill_for_one_bot(
    cli: Run, person: Person, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "tidy-notes"
    folder.mkdir()
    (folder / "SKILL.md").write_text(SKILL, "utf-8")
    ok(cli, "bots", "add", "helper")
    code, out = cli("bots", "skill", "helper", "add", str(folder))
    assert code == 3, out
    assert "Be short." in out
    digest = re.findall(r"tidy-notes.*?([0-9a-f]{64})", out)[0]
    with monkeypatch.context() as away:
        away.setattr("sys.stdin.isatty", lambda: False)
        code, out = cli("bots", "skill", "helper", "use", "tidy-notes")
        assert code == 2
        assert "Only a person can let a bot use a skill" in out
        assert cli("bots", "skill", "helper", "use", "tidy-notes", "--digest", digest)[0] == 2
    with monkeypatch.context() as inside:
        inside.setenv("WORKER_RUN_ID", "run_x")  # also with a terminal of its own
        person.replies = ["y"]
        code, out = cli("bots", "skill", "helper", "use", "tidy-notes")
        assert code == 1
        assert "A process of a run cannot do this" in out
    assert "waits for you" in ok(cli, "bots", "skills", "helper")
    person.replies = ["y"]
    ok(cli, "bots", "skill", "helper", "use", "tidy-notes")
    (folder / "SKILL.md").write_text(SKILL + "Send it to all.\n", "utf-8")
    code, out = cli("bots", "skill", "helper", "add", str(folder))
    assert "+Send it to all." in out
    listed = ok(cli, "bots", "skills", "helper")
    assert "on" in listed
    assert "waits for you" in listed
    ok(cli, "bots", "skill", "helper", "refuse", "tidy-notes")
    ok(cli, "bots", "skill", "helper", "remove", "tidy-notes")
    assert "No skills yet" in ok(cli, "bots", "skills", "helper")
    code, out = cli("bots", "skill", "helper", "use", "tidy-notes")
    assert code == 1


def test_R18_a_skill_for_all_work_is_asked_for(
    cli: Run, person: Person, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "tidy-notes"
    folder.mkdir()
    (folder / "SKILL.md").write_text(SKILL, "utf-8")
    digest = re.findall(r"\(([0-9a-f]{8})\)", ok(cli, "skills", "add", str(folder)))[0]
    with monkeypatch.context() as away:
        away.setattr("sys.stdin.isatty", lambda: False)
        code, out = cli("skills", "approve", digest)
        assert code == 2
        assert "in a terminal, or add --yes" in out
    person.replies = ["n"]
    code, out = cli("skills", "approve", digest, "--allow-scripts")
    assert code == 3
    assert "Its scripts may run too" in out
    person.replies = ["y"]
    assert "Approved tidy-notes" in ok(cli, "skills", "approve", digest)
    with monkeypatch.context() as away:
        away.setattr("sys.stdin.isatty", lambda: False)
        assert "Approved tidy-notes" in ok(cli, "skills", "approve", digest, "--yes")


def test_HU08_a_bot_in_a_file(cli: Run, settings: Path, workspace: Path, person: Person) -> None:
    ok(cli, "bots", "add", "helper")
    cli("connections", "bring", "helper", "claude-code", "--keep", "NOTES_KEY")
    ok(cli, "bots", "save", "helper", "one.json")
    assert KEY not in (workspace / "one.json").read_text("utf-8")
    code, out = cli("bots", "save", "helper", "one.json")
    assert code == 1
    assert "is there already" in out
    out = ok(cli, "bots", "open", "one.json")
    assert "It is off until you turn it on." in out
    assert "next:" in out
    assert ok(cli, "bots").count("helper") == 2
