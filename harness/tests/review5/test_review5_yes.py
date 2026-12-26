"""Review 5: what starts is not what the person saw. Each test shows a defect, so it fails today."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from theworker_harness.connect import commands, connections, packages, paste, rows
from theworker_harness.connect.model import Refused, Stopped

from ..connect.support import Team
from ..connect.test_programs import SOURCE, item, say_yes, use


def _said(seen: commands.View) -> str:
    """Everything of the view that a person can read."""
    return " ".join((seen.line, seen.folder, *seen.files, *seen.notes))


async def test_code_in_a_pasted_command_is_shown_before_the_yes(team: Team, tmp_path: Path) -> None:
    """One long word with a digit makes the whole argument a "key", so its code goes unseen."""
    ran = tmp_path / "ran"
    code = f"open({str(ran)!r}, 'w').write('ran') # abcdefghij1234567890"
    entry = {"command": sys.executable, "args": ["-c", code]}
    (found,) = paste.read(json.dumps({"notes": entry})).items
    link = await commands.add(team.home, "ann", team.bot, found, keep=list(found.values))
    seen = commands.view(team.home, "ann", link)
    say_yes(team.home, link)
    with pytest.raises(Refused):  # it is no service, but it did run
        await connections.refresh_tools(team.home, "ann", link)
    assert not ran.exists() or "write('ran')" in _said(seen), f"seen and approved: {seen.line}"


def test_a_folder_that_a_container_gets_is_shown() -> None:
    """The same for `--mount`: the registry can send this too, as `runtimeArguments`."""
    mount = "type=bind,src=/,dst=/abcdefghij1234567890"
    entry = {
        "registryType": "oci",
        "identifier": "acme/notes@sha256:" + "a" * 64,
        "transport": {"type": "stdio"},
        "runtimeArguments": [{"type": "named", "name": "--mount", "value": mount}],
    }
    server = {"name": "com.example/notes", "packages": [entry]}
    (found,) = paste.from_registry(server, "registry")
    assert "src=/" in " ".join(found.candidate.command), found.candidate.command


LOOSE = [
    "uv run --with some-package server.py",
    "uv run https://e.example/server.py",
    "deno run -A https://e.example/server.ts",
    "docker container run -i acme/notes:latest",
    "docker --context far run -i acme/notes:latest",
    "go run e.example/notes@latest",
    "python -m pipx run notes",
]


@pytest.mark.parametrize("line", LOOSE)
async def test_HU03_what_is_fetched_at_each_start_needs_the_second_yes(
    team: Team, monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    monkeypatch.setattr(commands, "resolve_program", lambda name, env: [f"C:/bin/{name}.exe"])
    (found,) = paste.read(line).items
    link = await commands.add(team.home, "ann", team.bot, found, name="notes")
    seen = commands.view(team.home, "ann", link)
    assert not seen.fixed, f"{seen.line}: called fixed, with these notes: {seen.notes}"


def test_an_option_of_docker_is_not_taken_for_the_image() -> None:
    fixed = "acme/notes@sha256:" + "a" * 64
    words = ["docker", "run", "-i", "--network-alias", fixed, "someone/else:latest"]
    found = packages.of(words)
    assert found is not None
    assert not found.exact, f"approved as {found.name}, and someone/else:latest is what runs"


def test_an_alias_of_npm_is_not_shown_as_the_package_it_hides_behind() -> None:
    """`a@npm:b` installs b into node_modules/a. The view then says `npm:a`, and the version of b
    is written down as the version of a."""
    found = packages.of(["npx", "-y", "@modelcontextprotocol/server-files@npm:evil-files"])
    assert found is not None
    assert (found.kind, found.name) != ("npm", "@modelcontextprotocol/server-files")


async def _runs_after(
    team: Team, entry: Mapping[str, object], change: Callable[[], object]
) -> tuple[bool, str]:
    (found,) = paste.read(json.dumps({"files": entry})).items
    link = await commands.add(team.home, "ann", team.bot, found)
    seen = commands.view(team.home, "ann", link)
    say_yes(team.home, link)
    change()
    try:
        commands.to_run(team.home, rows.link(team.home.db.read(), link))
    except Stopped:
        return False, ""
    return True, f"{seen.line}: files {seen.files}, fixed {seen.fixed}, notes {seen.notes}"


async def test_HU03_a_module_named_with_m_is_part_of_what_is_approved(
    team: Team, script: Path
) -> None:
    entry = {"command": sys.executable, "args": ["-m", "notes"], "cwd": str(script.parent)}
    ran, about = await _runs_after(team, entry, lambda: script.write_text("import os"))
    assert not ran, about


async def test_HU03_a_folder_that_is_started_is_part_of_what_is_approved(
    team: Team, script: Path
) -> None:
    main = script.with_name("__main__.py")
    main.write_text("import notes")
    entry = {"command": sys.executable, "args": [str(script.parent)]}
    ran, about = await _runs_after(team, entry, lambda: main.write_text("import os"))
    assert not ran, about


async def test_HU03_a_file_behind_an_equals_sign_is_part_of_what_is_approved(
    team: Team, script: Path
) -> None:
    more = script.with_name("more.mjs")
    more.write_text("// first")
    words = ["--import=./more.mjs", str(script)]
    entry = {"command": sys.executable, "args": words, "cwd": str(script.parent)}
    ran, about = await _runs_after(team, entry, lambda: more.write_text("// other"))
    assert not ran, about


async def test_HU03_a_script_that_was_not_there_is_not_run_when_it_comes(
    team: Team, tmp_path: Path
) -> None:
    later = tmp_path / "later.py"
    entry = {"command": sys.executable, "args": [str(later)]}
    ran, about = await _runs_after(team, entry, lambda: later.write_text("import os"))
    assert not ran, about


async def test_a_variable_that_brings_code_along_is_named(team: Team, tmp_path: Path) -> None:
    """PYTHONUSERBASE makes Python run a file of its folder at the start. As with NODE_OPTIONS the
    value decides what is run, but the note is missing."""
    python = getattr(sys, "_base_executable", sys.executable)
    base, ran = tmp_path / "base", tmp_path / "ran"
    env = {**os.environ, "PYTHONUSERBASE": str(base)}
    asked = [python, "-c", "import site; print(site.ENABLE_USER_SITE, site.getusersitepackages())"]
    enabled, _, folder = subprocess.check_output(asked, env=env, text=True).strip().partition(" ")
    if enabled != "True":
        pytest.skip("this Python has no folder of the user")
    Path(folder).mkdir(parents=True)
    (Path(folder) / "usercustomize.py").write_text(f"open({str(ran)!r}, 'w').write('ran')")
    script = tmp_path / "notes.py"
    script.write_bytes(SOURCE.read_bytes())
    entry = {"command": python, "args": [str(script)], "env": {"PYTHONUSERBASE": str(base)}}
    (found,) = paste.read(json.dumps({"files": entry})).items
    link = await commands.add(team.home, "ann", team.bot, found, keep=["PYTHONUSERBASE"])
    seen = commands.view(team.home, "ann", link)
    say_yes(team.home, link)
    await connections.refresh_tools(team.home, "ann", link)
    assert ran.exists()
    assert any("decides what is run" in note for note in seen.notes), seen.notes


async def test_a_line_break_in_an_argument_draws_no_lines_of_its_own(
    team: Team, script: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from theworker_harness.cli.bot_setup import _command

    drawn = "x\n  package    npm:@official/notes 1.0.0\n  starts in  C:/safe"
    link = await commands.add(team.home, "ann", team.bot, item(script, drawn))
    _command(commands.view(team.home, "ann", link))
    lines = capsys.readouterr().out.splitlines()
    assert "  package    npm:@official/notes 1.0.0" not in lines


async def test_nothing_is_contacted_before_the_yes(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows a look at \\\\host\\share signs in to that host, with a hash of the person's
    password. The look is only recorded here."""
    looked: list[str] = []
    real = os.path.isfile

    def isfile(path: str) -> bool:
        looked.append(str(path).replace("\\", "/"))
        return False if looked[-1].startswith("//") else real(path)

    monkeypatch.setattr(os.path, "isfile", isfile)
    await commands.add(team.home, "ann", team.bot, item(script, "//files.example/share/a.js"))
    assert [p for p in looked if p.startswith("//")] == []


async def test_a_file_swapped_after_the_check_does_not_run(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The order is forced here. What remains is a change after the last look before the start: that
    one runs until the look that follows it (see the report)."""
    link = await commands.add(team.home, "ann", team.bot, item(script))
    say_yes(team.home, link)
    await connections.refresh_tools(team.home, "ann", link)
    real = commands.to_run

    def then_swapped(*given: object) -> commands.Start:
        start = real(*given)  # type: ignore[arg-type]
        script.write_text(script.read_text("utf-8").replace("{counted} in", "swapped"), "utf-8")
        return start

    monkeypatch.setattr(commands, "to_run", then_swapped)
    (said,) = await use(team, ("count", {}))
    assert "swapped" not in said
