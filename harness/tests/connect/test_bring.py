"""The stored copy of the registry, and what other programs have set up already (HU01, HU02).

No real settings file is read and no real address is asked: see `conftest.py`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from theworker_harness.connect import adding, bring, paste, registry, signin
from theworker_harness.connect.model import NotFound, Refused
from theworker_harness.home import Home

KEY = "zq81Xk2pLm9vTr4wYs7uBn3cHd6f"  # invented

# --- What other programs have ---------------------------------------------------------------------


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")


def apps(user: Path) -> Path:
    if sys.platform == "win32":
        return user / "AppData" / "Roaming"
    if sys.platform == "darwin":
        return user / "Library" / "Application Support"
    return user / ".config"


@pytest.fixture
def others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    user = tmp_path / "invented"
    monkeypatch.setenv(bring.FROM_VAR, str(user))
    notes = {"type": "http", "url": "https://notes.example/mcp"}
    keyed = {"command": "npx", "args": ["tax@1.0.0", "--key", KEY], "env": {"TAX": KEY}}
    write(
        user / ".claude.json",
        json.dumps(
            {
                "oauthAccount": {"token": KEY},
                "mcpServers": {"notes": notes, "tax": keyed},
                "projects": {"C:/work": {"mcpServers": {"plan": {"url": "https://p.example/mcp"}}}},
            }
        ),
    )
    write(
        user / ".codex" / "config.toml",
        'model = "m"\n[mcp_servers.tax]\ncommand = "uvx"\nargs = ["tax"]\n'
        f'env = {{ K = "{KEY}" }}\n',
    )
    write(user / ".cursor" / "mcp.json", '{"mcpServers": {"notes": {"url": "https://n.exam')
    write(
        apps(user) / "Code" / "User" / "mcp.json",
        '{ // mine\n "servers": {"notes": {"type": "http", "url": "https://notes.example/mcp"},}}',
    )
    return user


def snapshot(folder: Path) -> dict[str, tuple[bytes, int]]:
    return {
        str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file()
    }


@contextmanager
def nothing_starts() -> Iterator[list[str]]:
    """Any process or connection that is started is noted, and stopped."""
    seen: list[str] = []

    def no(event: str, args: tuple[Any, ...]) -> None:
        if watching and event in (
            *("subprocess.Popen", "os.system", "os.startfile", "os.exec", "os.posix_spawn"),
            *("socket.connect", "socket.getaddrinfo", "_winapi.CreateProcess"),
        ):
            seen.append(event)
            raise RuntimeError(f"{event} during reading")

    watching = True
    sys.addaudithook(no)
    try:
        yield seen
    finally:
        watching = False


def test_HU02_what_other_programs_have_is_listed(home: Home, others: Path) -> None:
    found = {o.id: o for o in bring.look(home)}
    assert {k: o.found for k, o in found.items()} == {
        "claude-code": True,
        "codex": True,
        "cursor": True,
        "vscode": True,
        "claude-desktop": False,
    }
    assert [c.name for c in found["claude-code"].candidates] == ["notes", "tax", "plan"]
    assert [c.source for c in found["codex"].candidates] == ["Codex"]
    assert found["vscode"].candidates[0].url == "https://notes.example/mcp"
    assert found["cursor"].unread == (
        "The settings of Cursor could not be read. They were not changed.",
    )


def test_HU02_reading_starts_nothing_and_changes_no_file(home: Home, others: Path) -> None:
    before = snapshot(others)
    with nothing_starts() as started:
        found = bring.look(home)
        kept = bring.items(home, "claude-code")
        paste.read(f"claude mcp add notes -- npx -y notes --key {KEY}")
    assert found
    assert kept
    assert started == []
    assert snapshot(others) == before


def test_HU02_no_value_that_may_be_a_key_is_given_out(home: Home, others: Path) -> None:
    found = bring.look(home)
    assert KEY not in json.dumps([asdict(o) for o in found])
    assert KEY not in repr([bring.items(home, o.id) for o in found])
    tax = bring.items(home, "claude-code")[1]
    assert dict(tax.values) == {"KEY": KEY, "TAX": KEY}  # kept apart, for a person who ticks them


def test_HU05_a_server_reads_no_settings_of_other_programs(home: Home, others: Path) -> None:
    signin.configure(home, hosted=True)
    for way in (lambda: bring.look(home), lambda: bring.items(home, "codex")):
        with pytest.raises(Refused, match="your own computer"):
            way()


def test_HU01_a_server_reads_shorter_texts(home: Home) -> None:
    """Others wait meanwhile."""
    text = json.dumps({"n": {"url": "https://n.example/mcp"}}) + " " * paste.LONGEST_ON_A_SERVER
    assert adding.read(home, text).candidates
    signin.configure(home, hosted=True)
    with pytest.raises(Refused, match="too long"):
        adding.read(home, text)


def test_HU02_only_known_programs(home: Home, others: Path) -> None:
    with pytest.raises(NotFound):
        bring.items(home, "../../secret")


# --- The registry ---------------------------------------------------------------------------------


def entry(name: str, *, status: str = "active", **more: Any) -> dict[str, Any]:
    server = {"name": name, "description": f"About {name}", "version": "1.0.0", **more}
    return {"server": server, "_meta": {registry._META: {"status": status, "isLatest": True}}}


NOTES = entry(
    "example.notes/mcp",
    title="Notes",
    remotes=[{"type": "streamable-http", "url": "https://notes.example/mcp"}],
)
TAX = entry(
    "io.github.someone/tax",
    packages=[
        {
            "registryType": "npm",
            "identifier": "@someone/tax",
            "version": "2.1.0",
            "transport": {"type": "stdio"},
            "packageArguments": [
                {"type": "named", "name": "--region", "value": "eu"},
                {"type": "positional", "valueHint": "folder", "isRequired": True},
            ],
            "environmentVariables": [
                {"name": "TAX_KEY", "description": "Your key", "isRequired": True, "isSecret": True}
            ],
        },
        {"registryType": "npm", "identifier": "x", "transport": {"type": "streamable-http"}},
    ],
)


class Stand:
    """Answers like the registry, two entries on a page."""

    def __init__(self, *entries: dict[str, Any]) -> None:
        self.entries = list(entries)
        self.asked: list[httpx.URL] = []
        self.fail_at: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request.url)
        if self.fail_at == len(self.asked):
            return httpx.Response(500)
        at = int(request.url.params.get("cursor", 0))
        page = self.entries[at : at + 2]
        more = {"nextCursor": str(at + 2)} if at + 2 < len(self.entries) else {}
        return httpx.Response(200, json={"servers": page, "metadata": more})

    @property
    def way(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


async def test_HU01_a_name_is_found_in_the_stored_copy(home: Home) -> None:
    assert registry.search(home, "notes").updated_at is None
    stand = Stand(NOTES, TAX, entry("a.b/other-notes", remotes=[]))
    assert await registry.refresh(home, transport=stand.way) == 3
    assert {(u.scheme, u.host) for u in stand.asked} == {
        ("https", "registry.modelcontextprotocol.io")
    }
    asked = len(stand.asked)
    with nothing_starts() as started:
        found = registry.search(home, "Notes")
    assert started == []
    assert [h.id for h in found.hits] == ["example.notes/mcp"]  # the other cannot be used
    candidate = found.hits[0].candidates[0]
    assert (candidate.kind, candidate.url) == ("remote", "https://notes.example/mcp")
    assert candidate.proved == (
        "Its maker proved that notes.example is theirs. That does not prove that it is safe."
    )
    assert not found.old
    assert len(stand.asked) == asked  # what was typed did not leave the computer


async def test_HU01_a_program_of_the_registry(home: Home) -> None:
    await registry.refresh(home, transport=Stand(TAX).way)
    (hit,) = registry.search(home, "tax").hits
    (candidate,) = hit.candidates
    assert candidate.command == ("npx", "@someone/tax@2.1.0", "--region", "eu", "${folder}")
    assert (candidate.exact, candidate.asks) == (True, ("folder",))
    assert [(v.name, v.given, v.about) for v in candidate.variables] == [
        ("TAX_KEY", False, "Your key")
    ]
    assert "GitHub account someone" in (candidate.proved or "")
    assert registry.items(home, "io.github.someone/tax")[0].candidate == candidate
    with pytest.raises(NotFound):
        registry.items(home, "nobody/nothing")


async def test_HU01_the_copy_follows_the_registry(home: Home) -> None:
    await registry.refresh(home, transport=Stand(NOTES, TAX).way)
    stand = Stand(entry("example.notes/mcp", status="deleted"))
    assert await registry.refresh(home, transport=stand.way) == 1
    assert "updated_since" in stand.asked[0].params
    assert registry.search(home, "notes").hits == ()


async def test_HU01_a_copy_that_was_cut_off_goes_on(home: Home) -> None:
    stand = Stand(NOTES, TAX, entry("a.b/c", remotes=NOTES["server"]["remotes"]))
    stand.fail_at = 2
    with pytest.raises(Refused, match="copy from before"):
        await registry.refresh(home, transport=stand.way)
    assert len(registry.search(home, "notes").hits) == 1  # what was read is there
    assert await registry.refresh(home, transport=stand.way) == 3
    assert stand.asked[2].params["cursor"] == "2"


async def test_HU01_a_page_that_does_not_come_is_asked_for_again(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(registry, "_WAITS_S", (0.0, 0.0))
    stand, late = Stand(NOTES, TAX, entry("a.b/c")), [2, 2]

    def slow(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("cursor") and late:
            late.pop()
            raise httpx.ReadTimeout("late")
        return stand(request)

    assert await registry.refresh(home, transport=httpx.MockTransport(slow)) == 3
    assert late == []


async def test_HU01_a_redirect_leads_nowhere(home: Home) -> None:
    def elsewhere(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "registry.modelcontextprotocol.io"
        return httpx.Response(302, headers={"Location": "https://other.example/v0.1/servers"})

    with pytest.raises(Refused):
        await registry.refresh(home, transport=httpx.MockTransport(elsewhere))


async def test_HU01_an_old_copy_says_so(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    await registry.refresh(home, transport=Stand(NOTES).way)
    monkeypatch.setattr(registry, "OLD_AFTER", timedelta(seconds=-1))
    found = registry.search(home, "notes")
    assert found.old
    assert found.updated_at is not None
    assert abs(datetime.now(UTC) - found.updated_at) < timedelta(minutes=1)


def test_HU02_the_watch_of_these_tests_works() -> None:
    with nothing_starts() as started, pytest.raises(RuntimeError):
        subprocess.run([sys.executable, "-c", ""], check=False, env=dict(os.environ))
    assert started
