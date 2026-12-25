"""What a service or an engine can make the harness do: sizes and times. And what children get."""

from __future__ import annotations

import ast
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest
from starlette.requests import Request
from starlette.responses import Response

import theworker_harness
from theworker_harness.connect import broker, connections, vault, wire
from theworker_harness.connect.net import Net
from theworker_harness.connect.vault import KEY_VAR, OLD_KEY_VAR, Vault
from theworker_harness.engines.process import clean_env, without_secret_keys
from theworker_harness.engines.redact import HIDDEN, Redactor
from theworker_harness.home import Home
from theworker_harness.skills import index

from .standin import Standin
from .support import Caller, Team

KEY = "sk-ant-api03-" + "Zy9Xw8Vu7Ts6Rq5Po4Nm3" * 4
PEM = "-----BEGIN PRIVATE KEY-----\n" + "MIIEowIBAAKCAQEA7abc\n" * 150 + "-----END PRIVATE KEY-----"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0" + "a" * 900 + ".dozjgNryP4J3jVmNHl0w5N"

# Each made one of the patterns look at the same characters again and again, or could.
HOSTILE = [
    "sk-",
    "sk-aaaaaaaaaaaaaaaaaaaa-",
    "-eyJaaaaaaaaa",
    ".eyJaaaaaaaaa",
    "-----BEGIN PRIVATE KEY-----",
    '-----BEGIN PRIVATE KEY-----"-----END PRIVATE KEY-----',
    "-----BEGIN ",
    "PRIVATE KEY",
    "bearer ",
    "bearer-aaaaaaaaaaaaaaaaaaaa",
    "github_pat_",
    " ",
    "a",
]


@pytest.mark.parametrize("unit", HOSTILE)
def test_hiding_keys_takes_time_in_line_with_the_length(unit: str) -> None:
    text = unit * (400_000 // len(unit))
    started = time.perf_counter()
    Redactor().text(text)
    assert time.perf_counter() - started < 2  # `sk-` took 13 s for an eighth of this


@pytest.mark.parametrize("secret", [KEY, PEM, JWT, f"Bearer {KEY[13:]}"])
@pytest.mark.parametrize("shrinks", [False, True])
def test_a_cut_leaves_no_half_of_a_key(secret: str, shrinks: bool) -> None:
    """Wherever the key lies. With `shrinks` the text before it is keys as well, so that what is
    left after hiding them is short, and the far edge of what was looked at comes into view."""
    long = KEY + KEY[13:] * 9  # hidden, it is so short that a page of them leaves room
    secrets_ = (secret.removeprefix("Bearer "), long)
    pieces = [s[i : i + 12] for s in secrets_ for i in range(8, len(s) - 12, 12)]
    filler = f"{long} " if shrinks else "plain words "
    size, margin, rest = 1_000, 16_384, "more words " * 9_000
    for place in (size, margin, size + margin):
        for into in (0, 5, 22, 36, len(secret) // 2, len(secret) - 30, len(secret) - 3):
            # The edge goes through the key here.
            count, odd = divmod(place - into, len(filler))
            around = "." * odd + " " + filler * count
            for text in (
                f"{around} {secret} {rest}",
                f"{rest} {secret} {filler * count}{'.' * odd}",
            ):
                first, last, left = Redactor().ends(text, size)
                assert left > 0
                assert not [p for p in pieces if p in first + last]


def test_one_word_longer_than_any_key_is_not_shown_in_part() -> None:
    first, last, _ = Redactor().ends(f"start {'eyJ' + 'a' * 60_000} end", 1_000)
    assert (first.strip(), last.strip()) == ("start", "end")


def test_a_short_answer_is_not_cut() -> None:
    assert Redactor().ends(f"a {KEY} b", 100) == (f"a {HIDDEN} b", "", 0)


def test_ends_of_plain_text_are_exact() -> None:
    text = "".join(f"{n:08d}\n" for n in range(20_000))
    first, last, left = Redactor().ends(text, 900)
    assert (first, last, left) == (text[:900], text[-900:], len(text) - 1_800)


def test_an_argument_with_a_hidden_name_keeps_its_place() -> None:
    names = {f"sk-aaaaaaaaaaaaaaaaaaaa{n}": n for n in range(3)}
    assert Redactor().value({**names, f"{HIDDEN} (2)": "own"}) == {
        HIDDEN: 0,
        f"{HIDDEN} (2)": 1,
        f"{HIDDEN} (3)": 2,
        f"{HIDDEN} (2) (2)": "own",
    }


# --- Tools ----------------------------------------------------------------------------------------


def listed(service: Standin, make: Callable[[], list[dict[str, Any]]]) -> None:
    service._tools = make  # type: ignore[method-assign]


def tool(name: str, size: int = 10) -> dict[str, Any]:
    schema = {"type": "object", "properties": {}}
    hints = {"readOnlyHint": True}
    return {"name": name, "description": "d" * size, "inputSchema": schema, "annotations": hints}


async def test_an_engine_gets_a_bounded_list_and_each_connection_a_share(team: Team) -> None:
    listed(team.service, lambda: [tool(f"big_{n:03}", 3_900) for n in range(400)])
    await team.connect("shared", name="big")
    big = team.link
    listed(team.service, lambda: [tool(f"small_{n}") for n in range(20)])
    await team.connect("shared", name="small")
    engine = Caller(team.home, lambda *_: None)
    await team.say(engine, "ben", team.chat("ben"))
    names = engine.offered[0]
    assert len([n for n in names if n.startswith("small__")]) == 20
    assert 20 < len(names) <= connections._MOST_TOOLS
    kept, left = connections.given(team.home.db.read(), [big, team.link])
    assert len(kept) == len(names)
    assert sum(len(t["words"]) + t["size"] for _, t in kept) <= connections._MOST_CHARS
    assert left[big] == 420 - len(names)
    (warning,) = connections.get(team.home, "ann", big).warnings
    assert f"{left[big]} tools of big are not given to the bot" in warning
    assert connections.get(team.home, "ben", big).warnings == ()


async def test_an_engine_gets_a_bounded_number_of_small_tools(team: Team) -> None:
    listed(team.service, lambda: [tool(f"t{n}") for n in range(300)])
    await team.connect("shared")
    kept, left = connections.given(team.home.db.read(), [team.link])
    assert (len(kept), left[team.link]) == (128, 172)
    first = team.link
    await team.connect("shared", name="second")
    for order in ([first, team.link], [team.link, first]):
        _, left = connections.given(team.home.db.read(), order)
        assert left == {first: 236, team.link: 236}  # 64 each, whichever is named before


async def test_a_tool_list_is_bounded_in_all(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wire, "_MOST_IN_ALL", 10_000)
    listed(team.service, lambda: [tool(f"t{n}", 900) for n in range(50)])
    await team.connect("shared")
    assert len(connections.tools(team.home, "ann", team.link)) == 10


async def test_HB13_a_tool_that_was_gone_when_it_was_called_comes_back_off(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    whole = team.service._tools
    listed(team.service, lambda: [t for t in whole() if t["name"] != "whoami"])
    assert "has no tool whoami any more" in await team.ask("ben")
    listed(team.service, whole)
    assert await connections.refresh_tools(team.home, "ann", team.link) == ["whoami"]
    found = {t.tool: t.policy for t in connections.tools(team.home, "ann", team.link)}
    assert (found["whoami"], found["headers"]) == ("off", "allow")
    team.allow("whoami")
    assert "\nteam\n" in await team.ask("ben")


async def test_a_new_address_starts_a_new_list(team: Team) -> None:
    await team.connect("shared")
    connections.change(team.home, "ann", team.link, url=f"{team.service.url}?v=2")
    assert connections.tools(team.home, "ann", team.link) == []
    team.service.knobs.open_list = True
    assert await connections.refresh_tools(team.home, "ann", team.link) == []


# --- Answers --------------------------------------------------------------------------------------


async def test_a_packed_answer_was_not_asked_for(service: Standin) -> None:
    asked: list[str] = []

    async def packed(request: Request) -> Response:
        asked.append(request.headers["accept-encoding"])
        return Response(b"x", headers={"content-encoding": "br"})

    service.mcp = packed  # type: ignore[method-assign]
    server = Standin()
    server.mcp = packed  # type: ignore[method-assign]
    server.start()
    try:
        async with Net(server.url, hosted=False).client() as client:
            with pytest.raises(httpx2.ReadError, match="packed"):
                await client.post(server.url, json={})
    finally:
        server.stop(wait=False)
    assert asked == ["identity"]


async def test_a_long_answer_is_cut_and_clean(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    (token,) = team.service.access
    room = broker.RESULT_CHARS // 2
    text = "x " * ((room - 20) // 2) + token + " y" * 40_000 + f" {KEY} " + "z " * 100
    answer = team.service._answer

    def long(id_: Any, result: dict[str, Any]) -> Response:
        if "content" in result:
            result = {"content": [{"type": "text", "text": text}]}
        return answer(id_, result)

    team.service._answer = long  # type: ignore[method-assign]
    said = await team.ask("ben")
    assert "characters left out: ask for less" in said
    assert len(said) < broker.RESULT_CHARS + 500
    assert token[:16] not in said
    assert KEY[:16] not in said
    assert said.count(HIDDEN) == 2


def test_nobody_waits_for_the_file_of_the_key(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    """To make it private takes two programs on Windows, so it may not hold the database."""
    monkeypatch.delenv(KEY_VAR, raising=False)
    real, free = vault._only_owner, []

    def private(path: Path) -> None:
        other = sqlite3.connect(home.path / "worker.db", timeout=0, isolation_level=None)
        other.execute("BEGIN IMMEDIATE")  # fails at once if someone is writing
        other.execute("ROLLBACK")
        other.close()
        free.append(path.name)
        real(path)

    monkeypatch.setattr(vault, "_only_owner", private)
    mine = Vault(home)
    left = mine.file.with_name(f"{mine.file.name}.dead.new")
    left.write_text("x")
    os.utime(left, (0, 0))
    mine.ready()
    with home.db.tx() as tx:
        mine.put(tx, "a", "secret")
    before = mine.file.read_text()
    assert mine.rotate() == 1
    assert len(free) == 3
    assert mine.file.read_text() != before
    assert mine.get(home.db.read(), "a") == "secret"
    assert [f.name for f in home.path.glob("connect.key*")] == ["connect.key"]


# --- Children -------------------------------------------------------------------------------------


def test_HB06_no_child_gets_the_key_of_the_vault(monkeypatch: pytest.MonkeyPatch) -> None:
    given = {KEY_VAR: "a" * 40, OLD_KEY_VAR: "b" * 40}
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    assert not given.keys() & without_secret_keys().keys()
    assert not given.keys() & clean_env(("WORKER_*", KEY_VAR), given).keys()
    seen: list[dict[str, str]] = []

    class Done:
        returncode, stdout, stderr = 0, b"", b""

    def run(*_: Any, env: dict[str, str], **__: Any) -> Done:
        seen.append(env)
        return Done()

    monkeypatch.setattr(subprocess, "run", run)
    index._git(None, "--version")
    assert not given.keys() & seen[0].keys()


def test_HB06_every_child_process_is_told_its_environment() -> None:
    """Without `env` it would inherit all of ours. `quiet.py` starts the harness itself, which needs
    the key."""
    root = Path(theworker_harness.__file__).parent
    starts = {"run", "Popen", "call", "check_call", "check_output", "create_subprocess_exec"}
    wrong, seen = [], 0
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            of = ast.unparse(node.func.value)
            if node.func.attr in starts and of in ("subprocess", "asyncio"):
                if of == "asyncio" and node.func.attr == "run":
                    continue
                seen += 1
                if not any(k.arg == "env" for k in node.keywords):
                    wrong.append(path.relative_to(root).as_posix())
    assert seen >= 7
    assert wrong == ["autostart/quiet.py"]


def test_the_core_does_not_load_the_mcp_client() -> None:
    """It takes seconds, and every tick and most commands would pay for it."""
    code = (
        "import sys, theworker_harness.core.tick, theworker_harness.connect.signin\n"
        "heavy = {'mcp', 'mcp_types', 'httpx2', 'httpcore2'}\n"
        "print(sorted(heavy & {name.partition('.')[0] for name in sys.modules}))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


def test_a_tick_with_a_sign_in_and_nothing_to_call_does_not_load_it(home: Home) -> None:
    """The sweep looks at every sign-in, and must not need the client for that."""
    code = (
        "import asyncio, sys\n"
        "from theworker_harness.connect import bots, connections, rows\n"
        "from theworker_harness.core import tick\n"
        "from pathlib import Path\nfrom theworker_harness.home import Home\n"
        "home = Home.open(Path(sys.argv[1]))\n"
        "bot = bots.create(home, home.owner, 'Bot')\n"
        "made = connections.add(home, home.owner, bot, 'notes', 'http://127.0.0.1:9/mcp')\n"
        "with home.db.tx() as tx:\n"
        "    held = rows.link(tx, made)\n"
        "    who = held.principal(home.owner)\n"
        "    rows.record_sign_in(tx, held, who, home.owner, scopes=(), account=None)\n"
        "asyncio.run(tick.tick(home, {}))\n"
        "print('mcp' in sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(home.path)], capture_output=True, text=True
    )
    assert (done.returncode, done.stdout.strip()) == (0, "False"), done.stderr[-1500:]
