"""A bot as a file: no secret in it, and opening it runs nothing (HU08)."""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.connect import (
    botfile,
    bots,
    commands,
    connections,
    packages,
    signin,
    trying,
)
from theworker_harness.connect.model import Refused
from theworker_harness.skills import for_bots, registry

from .support import Team
from .test_programs import KEY, item, say_yes, script

__all__ = ["script"]  # a fixture
SKILL = "---\nname: {}\ndescription: Keeps notes tidy.\n---\nBe short.\n"

ENGINES = ("claude", "codex")


async def full(team: Team, script: Path, tmp_path: Path) -> None:
    """A bot with one of everything, and a secret in every place that can have one."""
    await team.connect()
    await team.sign_in("ann", "team")
    team.allow("add_note")
    keyed = connections.add(
        team.home,
        "ann",
        team.bot,
        "keyed",
        "https://k.example/mcp?api_key={key}",
        auth="key",
        key_in="address",
    )
    signin.give_key(team.home, "ann", signin.ask(team.home, "ann", keyed), KEY)
    connections.add(
        team.home, "ann", team.bot, "careless", f"https://c.example/mcp?t={KEY}", auth="none"
    )
    found = item(script, "--token", KEY, NOTES_KEY=KEY)
    link = await commands.add(team.home, "ann", team.bot, found, keep=list(found.values))
    say_yes(team.home, link)
    await trying.check(team.home, "ann", link)
    bots.update(team.home, "ann", team.bot, instructions=f"Be brief. Use sk-ant-api03-{KEY * 3}.")
    folder = tmp_path / "tidy-notes"
    folder.mkdir()
    (folder / "SKILL.md").write_text(SKILL.format("tidy-notes"), "utf-8")
    digest = registry.add(team.home, folder)
    registry.approve(team.home, digest, activate=False)
    for_bots.offer(team.home, "ann", team.bot, digest)
    for_bots.decide(team.home, "ann", team.bot, "tidy-notes", digest, True)


async def test_HU08_the_file_has_no_secret(team: Team, script: Path, tmp_path: Path) -> None:
    await full(team, script, tmp_path)
    saved = botfile.save(team.home, "ann", team.bot)
    whole = saved.text + repr(saved.left_out)
    assert KEY not in whole
    for private in ("team@service.example", "Ann", "Ben", team.link, team.bot):
        assert private not in whole
    made = json.loads(saved.text)
    services = {s["name"]: s for s in made["services"]}
    assert set(services) == {"notes", "keyed", "careless", "files"}
    assert services["keyed"]["url"] == "https://k.example/mcp?api_key={key}"
    assert (services["careless"]["auth"], services["careless"]["key_in"]) == ("key", "address")
    assert services["files"]["command"][-1] == "${TOKEN}"
    assert services["notes"]["tools"]["add_note"] == "allow"
    assert any("instructions looks like a key" in s for s in saved.left_out)
    assert saved.name == "helper.bot.json"


async def test_HU08_opening_it_runs_nothing(
    team: Team, script: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await full(team, script, tmp_path)
    text = botfile.save(team.home, "ann", team.bot).text

    def never(*_: object, **__: object) -> None:
        pytest.fail("something was started or contacted")

    with monkeypatch.context() as patched:
        patched.setattr(asyncio, "create_subprocess_exec", never)
        patched.setattr(subprocess, "Popen", never)
        patched.setattr(socket.socket, "connect", never)
        patched.setattr(packages, "install", never)
        opened = botfile.open_(team.home, "ann", text, engines=ENGINES)
    assert opened.left_out == ()
    assert opened.name == "Helper (2)"
    bot = bots.get(team.home, "ann", opened.bot_id)
    assert not bot.enabled
    assert [m.person for m in bots.members(team.home, "ann", bot.id)] == ["ann"]
    links = {c.name: c for c in connections.list_(team.home, "ann", bot.id)}
    assert len(links) == 4
    assert not any(c.enabled for c in links.values())
    assert not any(c.signed_in for c in links.values() if c.auth != "none")
    assert not links["files"].approved
    (skill,) = for_bots.list_(team.home, "ann", bot.id)
    assert skill.state == "waits"


async def test_HU08_everything_is_approved_again(team: Team, script: Path, tmp_path: Path) -> None:
    await full(team, script, tmp_path)
    opened = botfile.open_(
        team.home, "ann", botfile.save(team.home, "ann", team.bot).text, engines=ENGINES
    )
    links = {c.name: c.id for c in connections.list_(team.home, "ann", opened.bot_id)}
    files = links["files"]
    seen = commands.view(team.home, "ann", files)
    assert (seen.ready, seen.approved, seen.fixed) == (False, False, False)
    with pytest.raises(Refused, match="prepared on this computer first"):
        commands.approve(team.home, "ann", files, seen.digest, any_version=True)
    ready = await commands.change(team.home, "ann", files)
    assert ready.ready
    assert ready.files
    commands.approve(team.home, "ann", files, ready.digest)
    for name in ("TOKEN", "NOTES_KEY"):
        commands.give(team.home, "ann", files, name, KEY)
    assert (await trying.check(team.home, "ann", files)).passed
    tools = {t.tool: t for t in connections.tools(team.home, "ann", files)}
    assert {t.policy for t in tools.values()} == {"off"}
    assert (tools["count"].wanted, tools["write"].wanted) == ("allow", "ask")
    connections.set_policy(team.home, "ann", files, "count", "allow", pin=tools["count"].pin)
    after = {t.tool: t for t in connections.tools(team.home, "ann", files)}
    assert (after["count"].wanted, after["write"].wanted) == (None, "ask")


async def test_HU08_a_program_with_a_key_in_its_code_is_left_out(
    team: Team, script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Such a command is not taken today. One from before that rule may still be stored."""
    await commands.add(team.home, "ann", team.bot, item(script))
    key = "sk-live-4f9a8b7c6d5e4f3a2b1c0d9e"  # invented
    old = (("python", "-c", f"key = '{key}'"), (), None)
    monkeypatch.setattr(commands, "as_asked", lambda *_: old)
    saved = botfile.save(team.home, "ann", team.bot)
    assert key not in saved.text
    assert any("looks like a key" in s for s in saved.left_out)


async def test_HU05_a_server_leaves_the_programs_out(
    team: Team, script: Path, tmp_path: Path
) -> None:
    await full(team, script, tmp_path)
    text = botfile.save(team.home, "ann", team.bot).text
    signin.configure(team.home, hosted=True, public_url="https://worker.example")
    made = json.loads(text)
    made["services"] = [s for s in made["services"] if s["name"] != "notes"]  # http, on this PC
    opened = botfile.open_(team.home, "ann", json.dumps(made), engines=ENGINES)
    assert [c.name for c in connections.list_(team.home, "ann", opened.bot_id)] == [
        "careless",
        "keyed",
    ]
    assert any("not possible on a server" in s for s in opened.left_out)


def bad(**change: Any) -> str:
    return json.dumps({"theworker_bot": 1, "name": "x", **change})


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("no json", "it is no JSON"),
        ("[" * 100_000, "it is no JSON"),
        ("[]", "not a bot's file"),
        ('{"mcpServers": {}}', "not a bot's file"),
        (bad(theworker_bot=2), "another version"),
        (bad(members=["ann"]), "broken at members"),
        (bad(services=[{"kind": "remote", "name": "x", "url": 5}]), "broken at services.0"),
        (bad(skills=[{"name": "x", "digest": "../x"}]), "broken at skills.0.digest"),
        (bad(name="x" * 80), "at most 60 characters"),
        (" " * 1_000_001, "too large"),
    ],
)
def test_HU08_a_broken_file_gives_a_reason_and_no_bot(team: Team, text: str, why: str) -> None:
    before = len(bots.list_(team.home, "ann"))
    with pytest.raises(Refused, match=why):
        botfile.open_(team.home, "ann", text, engines=ENGINES)
    assert len(bots.list_(team.home, "ann")) == before


def test_HU08_a_file_cannot_bring_a_value_or_an_approval(team: Team) -> None:
    services = [
        {"kind": "program", "name": "p", "command": ["node", "x.js"], "approved": True},
    ]
    with pytest.raises(Refused, match="broken at services"):
        botfile.open_(team.home, "ann", bad(services=services), engines=ENGINES)
    services = [
        {"kind": "remote", "name": "k", "url": f"https://k.example/?token={KEY}",
         "auth": "none", "mode": "shared"},
        {"kind": "remote", "name": "Bad Name", "url": "https://k.example/mcp",
         "auth": "none", "mode": "shared"},
        {"kind": "program", "name": "w", "command": ["node"], "variables": ["WORKER_SECRET_KEY"]},
    ]  # fmt: skip
    opened = botfile.open_(team.home, "ann", bad(services=services), engines=ENGINES)
    assert connections.list_(team.home, "ann", opened.bot_id) == []
    assert len(opened.left_out) == 3
    assert KEY not in repr(opened)


def test_HU08_only_an_admin_saves(team: Team) -> None:
    with pytest.raises(Refused, match="Only an admin"):
        botfile.save(team.home, "ben", team.bot)
