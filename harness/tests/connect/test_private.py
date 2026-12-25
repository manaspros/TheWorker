"""Other people's pages, other people's servers, and where the secrets are."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import socket
import sys
from pathlib import Path
from typing import Any

import httpcore2
import pytest
from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from theworker_harness.connect import bots, broker, connections, net, signin, vault
from theworker_harness.connect.model import ClientApp, NotFound, Refused
from theworker_harness.connect.net import ALLOW_VAR, Net, PrivateAddress, check_url
from theworker_harness.connect.vault import FILE, KEY_VAR, OLD_KEY_VAR, Vault, VaultError, seal
from theworker_harness.core import tasks, tick
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.home import Home
from theworker_harness.types import RunRequest

from .standin import Standin
from .support import BASE, Call, Caller, Team, adds

PUBLIC = "https://bots.example"


def tokens(home: Home) -> list[str]:
    rows = home.db.read().execute("SELECT id FROM secrets WHERE id LIKE '%/tokens/%'")
    return [r["id"] for r in rows]


# --- HB04: other people's pages -------------------------------------------------------------------


async def test_HB04_anothers_page_and_callback_are_refused(team: Team) -> None:
    await team.connect("per_person")
    await team.say(Caller(team.home, adds("x")), "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    asked = signin.ask(team.home, "ben", team.link)
    for person in ("ann", "cat", team.home.owner):
        for id_ in (card.id, asked, "call_nothing"):
            with pytest.raises(NotFound):
                signin.card(team.home, person, id_)
            with pytest.raises(NotFound):
                await team.begin(person, id_, "ada")

    back = await team.begin("ben", card.id, "bea")
    with pytest.raises(Refused, match="not started by you"):
        await team.finish("cat", back)
    with pytest.raises(Refused, match="another browser session"):
        await signin.finish(team.home, "ben", back, session_id="browser-other")
    with pytest.raises(Refused, match="not started by you"):
        await team.finish("ben", back.replace("state=", "state=x"))
    assert tokens(team.home) == []
    assert team.service.access == {}
    assert signin.mine(team.home, "ben") == signin.mine(team.home, "cat") == []

    await team.finish("ben", back)
    assert len(tokens(team.home)) == 1


async def test_HB04_a_member_cannot_sign_in_the_bots_account(team: Team) -> None:
    await team.connect("shared")
    with pytest.raises(Refused, match="Only an admin"):
        signin.ask(team.home, "ben", team.link)
    back = await team.begin("ann", signin.ask(team.home, "ann", team.link), "team")
    bots.add_member(team.home, team.home.owner, team.bot, "ben", "admin")
    bots.add_member(team.home, team.home.owner, team.bot, "ann", "member")
    with pytest.raises(Refused, match="Only an admin"):
        await team.finish("ann", back)
    assert tokens(team.home) == []


async def test_HB04_a_change_while_the_browser_is_away_stores_nothing(team: Team) -> None:
    await team.connect("per_person")
    back = await team.begin("ben", signin.ask(team.home, "ben", team.link), "bea")
    connections.change(team.home, "ann", team.link, scopes=["read"])
    with pytest.raises(Refused):
        await team.finish("ben", back)
    assert tokens(team.home) == []
    assert signin.mine(team.home, "ben") == []


async def test_HB04_outsiders_see_no_bot(team: Team) -> None:
    await team.connect("shared")
    bots.remove_member(team.home, "ann", team.bot, "cat")
    for look in (
        lambda: bots.get(team.home, "cat", team.bot),
        lambda: connections.get(team.home, "cat", team.link),
        lambda: broker.record(team.home, "cat", team.bot),
        lambda: signin.ask(team.home, "cat", team.link),
    ):
        with pytest.raises(NotFound):
            look()
    assert bots.list_(team.home, "cat") == []


# --- HB05: where requests go ----------------------------------------------------------------------


@pytest.fixture
def reached(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every address that a connection was really opened to."""
    found: list[str] = []
    real = httpcore2.AnyIOBackend.connect_tcp

    async def connect(self: Any, host: str, *args: Any, **options: Any) -> Any:
        found.append(host)
        return await real(self, host, *args, **options)

    monkeypatch.setattr(httpcore2.AnyIOBackend, "connect_tcp", connect)
    return found


def names(monkeypatch: pytest.MonkeyPatch, **given: list[str]) -> list[str]:
    """Answers of the system's resolver, one per question; the last one stays."""
    asked: list[str] = []
    real = socket.getaddrinfo

    def look_up(host: Any, port: Any, *args: Any, **options: Any) -> Any:
        answers = given.get(str(host).replace(".example", ""))
        if answers is None:
            return real(host, port, *args, **options)
        asked.append(host)
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (answer, port))]

    monkeypatch.setattr(socket, "getaddrinfo", look_up)
    return asked


@pytest.fixture
def hosted(team: Team, monkeypatch: pytest.MonkeyPatch) -> Team:
    """A server for many people. Its operator allows the stand-in's address and no other."""
    monkeypatch.setenv(ALLOW_VAR, "127.0.0.1/32")
    signin.configure(team.home, hosted=True, public_url=PUBLIC)
    return team


@pytest.mark.parametrize(
    "url",
    [
        "http://notes.example/mcp",
        "https://10.0.0.5/mcp",
        "https://[::1]/mcp",
        "https://[::ffff:192.168.1.1]/mcp",
        "https://169.254.169.254/latest",
        "https://2130706433/mcp",
        "https://0x7f.1/mcp",
        "https://127.1/mcp",
        "https://localhost/mcp",
        "https://100.64.0.1/mcp",
        "https://user:pass@notes.example/mcp",
        "file:///etc/passwd",
    ],
)
def test_HB05_private_and_odd_addresses_are_refused_hosted(url: str) -> None:
    with pytest.raises(Refused):
        check_url(url, hosted=True)


async def test_HB05_a_name_with_a_private_address(
    hosted: Team, monkeypatch: pytest.MonkeyPatch, reached: list[str]
) -> None:
    names(monkeypatch, notes=["10.0.0.5"])
    with pytest.raises(Refused, match="private address"):
        await connections.look(
            hosted.home, "ann", hosted.bot, "https://notes.example/mcp", base_url=PUBLIC
        )
    assert reached == []


async def test_HB05_a_name_that_changes_its_address(
    monkeypatch: pytest.MonkeyPatch, reached: list[str], service: Standin
) -> None:
    """The address that was checked is the one connected to, and each connection is checked."""
    monkeypatch.setenv(ALLOW_VAR, "127.0.0.1/32")
    asked = names(monkeypatch, notes=["127.0.0.1", "127.0.0.2"])
    wire = Net(f"http://notes.example:{service.port}/mcp", hosted=True)
    where = f"http://notes.example:{service.port}/_state"
    async with wire.client() as http:
        assert (await http.get(where, headers={"Connection": "close"})).status_code == 200
        assert (len(asked), reached) == (1, ["127.0.0.1"])
        with pytest.raises(PrivateAddress):
            await http.get(where)
    assert reached == ["127.0.0.1"]


@pytest.mark.parametrize("lie", ["metadata_at", "login_at"])
@pytest.mark.parametrize("target", ["http://127.0.0.2:{port}/x", "https://inside.example/x"])
async def test_HB05_discovery_that_points_inside(
    hosted: Team, monkeypatch: pytest.MonkeyPatch, reached: list[str], lie: str, target: str
) -> None:
    names(monkeypatch, inside=["192.168.0.10"])
    setattr(hosted.service.knobs, lie, target.format(port=hosted.service.port))
    try:
        found = await connections.look(
            hosted.home, "ann", hosted.bot, hosted.service.url, base_url=PUBLIC
        )
    except Refused:
        found = None
    assert found is None or found.issuer is None
    assert set(reached) == {"127.0.0.1"}


async def test_HB05_a_wrong_issuer_is_refused(team: Team) -> None:
    link = connections.add(team.home, "ann", team.bot, "notes", team.service.url)
    team.service.knobs.wrong_issuer = True
    with pytest.raises(Refused, match="could not start"):
        await signin.start(
            team.home,
            "ann",
            signin.ask(team.home, "ann", link),
            session_id="s",
            base_url=BASE,
        )
    assert team.service.asked == []


async def test_HB05_a_token_goes_to_its_own_server_only(team: Team) -> None:
    await team.connect("shared")
    team.allow("add_note")
    await team.sign_in("ann", "team")
    other = Standin().start()
    try:
        team.service.knobs.redirect_mcp = other.url
        assert "This call was not made" in await team.ask("ben", "add_note", {"text": "x"})
        team.service.knobs.redirect_mcp = None
        team.service.knobs.metadata_at = f"{other.base}/x"
        assert "\nteam\n" in await team.ask("ben")
    finally:
        other.stop()
    assert other.seen == []
    assert all(
        header == "" for path, header in team.service.seen if path.startswith("/.well-known")
    )
    for request in [*team.service.asked, *team.service.token_requests]:
        assert request["resource"] == team.service.url


async def test_HB05_a_local_server_may_be_private_but_a_public_one_may_not_point_there(
    monkeypatch: pytest.MonkeyPatch, reached: list[str], service: Standin
) -> None:
    names(monkeypatch, notes=["93.184.216.34"])
    async with Net("https://notes.example/mcp", hosted=False).client() as http:
        with pytest.raises(PrivateAddress):
            await http.get(f"{service.base}/_state")
    assert reached == []
    async with Net(service.url, hosted=False).client() as http:
        assert (await http.get(f"{service.base}/_state")).status_code == 200


def test_a_home_with_passwords_is_hosted_even_if_nobody_said_so(team: Team) -> None:
    assert not net.is_hosted(team.home)
    with team.home.db.tx() as tx:
        tx.execute("UPDATE people SET password_hash = 'x' WHERE id = 'ben'")
    assert net.is_hosted(team.home)


# --- HB06: where secrets are ----------------------------------------------------------------------


async def test_HB06_no_secret_leaves_the_vault(
    team: Team, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """OAuth with a registered app, a key, refreshes, a server that echoes its headers, and a
    real `worker mcp` process between the engine and the harness."""
    caplog.set_level(logging.DEBUG)
    master = "the-master-key-of-this-test-0123456789"
    monkeypatch.setenv(KEY_VAR, master)
    home, service = team.home, team.service
    found = await connections.look(home, "ann", team.bot, service.url, base_url=BASE)
    app = ClientApp(*service.add_client([found.redirect_uri or ""]))
    await team.connect("shared", client=app)
    service.knobs.token_s = 0.2
    await team.sign_in("ann", "team")
    service.knobs.token_s = 3600
    keyed = Standin(knobs=type(service.knobs)(key="standin-key-abcdefgh12345678")).start()
    link = connections.add(home, "ann", team.bot, "keyed", keyed.url, auth="key")
    signin.give_key(home, "ann", signin.ask(home, "ann", link), keyed.knobs.key or "")
    await connections.refresh_tools(home, "ann", link)
    await asyncio.sleep(0.3)

    told: list[str] = []
    given: list[RunRequest] = []

    async def through_mcp(request: RunRequest) -> None:
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "theworker_harness.cli.main", "mcp"],
            env={**request.tool_env, "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")},
        )
        async with Client(stdio_client(server)) as client:
            listed = await client.list_tools()
            told.append(repr(listed))
            for name in ("notes__headers", "keyed__headers", "notes__whoami"):
                told.append(repr(await client.call_tool(name, {})))

    def act(call: Call, request: RunRequest) -> str:
        given.append(request)
        asyncio.run(through_mcp(request))
        return "\n".join(told)

    tasks.create(home, home.owner, "Look", team.workspace, bot_id=team.bot)
    await team.tick(Caller(home, act))
    keyed.stop()
    ended = home.db.read().execute("SELECT status, summary FROM runs").fetchone()
    assert ended["status"] == "ok", ended["summary"]
    assert len(told) == 4
    assert told[1].count("[hidden]") == 1
    assert "Bearer" in told[1]
    assert "team" in told[3]
    assert service.refreshes == 1

    dump = tmp_path / "dump.py"
    dump.write_text(
        "import json,os,sys,pathlib\n"
        "pathlib.Path(sys.argv[1]).write_text(json.dumps([sys.argv, dict(os.environ)]))\n"
    )
    out = tmp_path / "engine.json"
    spec = CommandSpec(argv=(sys.executable, str(dump), str(out)))
    tasks.create(home, home.owner, "Dump", team.workspace, bot_id=team.bot)
    await tick.tick(home, {"dump": CommandEngine("dump", spec)})
    assert KEY_VAR not in json.loads(out.read_text())[1]

    secrets_ = {*service.issued, keyed.knobs.key or "", master}
    assert len(secrets_) >= 7
    shown = [
        *map(repr, connections.list_(home, "ann", team.bot)),
        *map(repr, connections.tools(home, "ann", team.link)),
        repr(signin.mine(home, "ann")),
        repr(broker.record(home, "ann", team.bot)),
        repr(app),
    ]
    places = {
        "what engines were given": repr(given) + out.read_text(),
        "what engines were told": "\n".join(told),
        "logs": caplog.text,
        "the page's data": "\n".join(shown),
    }
    for path in home.path.rglob("*"):
        if path.is_file():
            places[str(path)] = path.read_bytes().decode("latin-1")
    assert any(name.endswith(".db") or ".db" in name for name in places)
    for name, text in places.items():
        for secret in secrets_:
            assert secret not in text, f"a secret is in {name}"
    # The same search does find a value that is there, so it is not blind.
    assert any("team@service.example" in text for text in places.values())


async def test_HB06_a_secret_in_a_refusal_is_hidden_from_the_page(team: Team) -> None:
    await team.connect("shared")
    connections.change(
        team.home,
        "ann",
        team.link,
        issuer=team.service.issuer,
        client=ClientApp("app-unknown", "a-very-secret-client-secret"),
    )
    back = f"{BASE}/oauth/x/callback?code=c&state=s"
    with pytest.raises(Refused) as refusal:
        await team.finish("ann", back)
    assert "a-very-secret" not in str(refusal.value)


# --- The vault ------------------------------------------------------------------------------------


def put(home: Home, id_: str, text: str) -> None:
    with home.db.tx() as tx:
        Vault(home).put(tx, id_, text)


def test_a_value_opens_only_in_its_own_row(home: Home) -> None:
    put(home, "a", "one")
    put(home, "b", "two")
    with home.db.tx() as tx:
        row = tx.execute("SELECT * FROM secrets WHERE id = 'a'").fetchone()
        tx.execute(
            "UPDATE secrets SET nonce = ?, data = ? WHERE id = 'b'", (row["nonce"], row["data"])
        )
    assert Vault(home).get(home.db.read(), "a") == "one"
    with pytest.raises(VaultError, match="changed or damaged"):
        Vault(home).get(home.db.read(), "b")


def test_the_key_file_is_the_owners_alone(home: Home) -> None:
    put(home, "a", "one")
    path = home.path / FILE
    if sys.platform == "win32":
        import subprocess

        rights = subprocess.run(["icacls", path], capture_output=True, text=True).stdout
        assert len(re.findall(r":\(", rights)) == 1, rights
    else:
        assert path.stat().st_mode & 0o777 == 0o600


def test_rotation_with_the_file(home: Home) -> None:
    put(home, "a", "one")
    with home.db.tx() as tx:
        seal(tx, "b", "sealed")
    before = (home.path / FILE).read_text()
    assert Vault(home).rotate() == 2
    after = (home.path / FILE).read_text()
    assert before.strip() not in after
    conn = home.db.read()
    assert (Vault(home).get(conn, "a"), Vault(home).get(conn, "b")) == ("one", "sealed")
    with home.db.tx() as tx:
        seal(tx, "c", "after")
    assert Vault(home).get(home.db.read(), "c") == "after"


def test_a_rotation_that_dies_half_way_loses_nothing(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(home, "a", "one")

    def dies(*_: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(Vault, "_offer_seal", dies)
    with pytest.raises(KeyboardInterrupt):
        Vault(home).rotate()
    monkeypatch.undo()
    assert Vault(home).get(home.db.read(), "a") == "one"
    Vault(home).rotate()
    assert Vault(home).get(home.db.read(), "a") == "one"


def test_rotation_with_the_variable(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(KEY_VAR, "short")
    with pytest.raises(VaultError, match="at least 32"):
        put(home, "a", "one")
    monkeypatch.setenv(KEY_VAR, "o" * 40)
    put(home, "a", "one")
    monkeypatch.setenv(KEY_VAR, "n" * 40)
    with pytest.raises(VaultError, match="another key"):
        Vault(home).get(home.db.read(), "a")
    monkeypatch.setenv(OLD_KEY_VAR, "o" * 40)
    assert Vault(home).rotate() == 1
    monkeypatch.delenv(OLD_KEY_VAR)
    assert Vault(home).get(home.db.read(), "a") == "one"
    assert not (home.path / FILE).exists()


def test_a_lost_key_is_said_and_not_replaced(home: Home) -> None:
    put(home, "a", "one")
    (home.path / FILE).unlink()
    with pytest.raises(VaultError, match="is missing"):
        put(home, "b", "two")
    assert not (home.path / FILE).exists()


def test_the_mcp_process_can_store_but_not_read(home: Home) -> None:
    with pytest.raises(VaultError, match="No connection"), home.db.tx() as tx:
        seal(tx, "a", "text")
    put(home, "x", "y")
    with home.db.tx() as tx:
        vault.seal(tx, "a", "text")
    (home.path / FILE).unlink()
    with pytest.raises(VaultError):
        Vault(home).get(home.db.read(), "a")
