"""Bots, connections and sign-ins at the command line, against a stand-in service (HB06, HB15)."""

from __future__ import annotations

import json
import re
import socket
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from tests.connect.standin import Knobs, Standin, sign_in
from tests.connect.support import Call, Caller
from theworker_harness.cli.main import main
from theworker_harness.home import Home
from theworker_harness.types import RunRequest

Run = Callable[..., tuple[int, str]]
KEY = "sk-standin-key-0123456789"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


@pytest.fixture
def service() -> Iterator[Standin]:
    started = Standin().start()
    yield started
    started.stop()


@pytest.fixture
def browser(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """The person's browser: it signs in as "ada" and follows the service back."""
    opened: list[str] = []
    threads: list[threading.Thread] = []

    def visit(url: str) -> None:
        back = sign_in(url, "ada")
        httpx.get(back, trust_env=False, timeout=30)

    def open_(url: str) -> bool:
        opened.append(url)
        threads.append(threading.Thread(target=visit, args=(url,), daemon=True))
        threads[-1].start()
        return True

    monkeypatch.setattr("webbrowser.open", open_)
    yield opened
    for thread in threads:
        thread.join(10)


class Person:
    """Someone at a terminal: what they type, what they are asked and what they ran."""

    def __init__(self) -> None:
        self.replies: list[str] = []
        self.hidden: list[str] = []
        self.asked: list[str] = []
        self.typed: list[str] = []

    def reply(self, prompt: str = "") -> str:
        self.asked.append(prompt)
        return self.replies.pop(0)

    def secret(self, prompt: str = "") -> str:
        self.asked.append(prompt)
        return self.hidden.pop(0)


@pytest.fixture
def person(monkeypatch: pytest.MonkeyPatch) -> Person:
    at_terminal = Person()
    monkeypatch.setattr("builtins.input", at_terminal.reply)
    monkeypatch.setattr("getpass.getpass", at_terminal.secret)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    return at_terminal


@pytest.fixture
def cli(
    home: Home,
    workspace: Path,
    person: Person,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Run:
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("WORKER_HOME", str(home.path))
    monkeypatch.setenv("NO_COLOR", "1")
    port = free_port()
    monkeypatch.setattr("theworker_harness.cli.signin.base_url", lambda: f"http://127.0.0.1:{port}")
    monkeypatch.setattr("theworker_harness.cli.bots.base_url", lambda: f"http://127.0.0.1:{port}")

    def run(*args: str) -> tuple[int, str]:
        person.typed.append(" ".join(args))
        try:
            code = main(list(args))
        except SystemExit as stop:
            code = int(stop.code or 0)
        out, err = capsys.readouterr()
        return code, out + err

    return run


def ok(cli: Run, *args: str) -> str:
    code, out = cli(*args)
    assert code == 0, out
    return out


def test_HB15_add_a_bot_connect_sign_in_and_switch_to_per_person(
    cli: Run, service: Standin, browser: list[str], person: Person
) -> None:
    ok(cli, "bots", "add", "helper", "--instructions", "Be brief.")
    out = ok(cli, "connections", "add", "helper", service.url, "--name", "linear", "--yes")
    assert f"People sign in at: {service.issuer}" in out
    assert "The bot's account" in out

    person.replies = [""]  # open the browser: the default is yes
    out = ok(cli, "signin", "helper/linear")
    assert "The bot 'helper' needs you for linear." in out
    assert "account: The bot's account" in out
    assert "Signed in." in out
    assert "whoami" in out  # the tools are read with the first sign-in
    assert browser

    out = ok(cli, "connections")
    assert "helper/linear" in out
    assert "yes" in out
    assert "the bot's" in ok(cli, "signins")

    person.replies = ["n"]
    code, out = cli("connections", "mode", "linear", "per-person")
    assert code == 3, out
    assert "deleted: the bot's sign-in" in out
    assert "restarted:" in out
    assert "Nothing was changed." in out
    assert "the bot's" in ok(cli, "signins")

    person.replies = ["y"]
    ok(cli, "connections", "mode", "linear", "per-person")
    assert "Nobody is signed in anywhere." in ok(cli, "signins")
    assert service.revoked
    assert "Each person's own account" in ok(cli, "connections", "show", "linear")

    person.replies = [""]
    assert "Your own account" in ok(cli, "signin", "linear")
    assert "yours" in ok(cli, "signins")

    ok(cli, "connections", "tools", "linear", "allow", "add_note")
    assert any(
        line.split()[:2] == ["add_note", "allow"]
        for line in ok(cli, "connections", "tools", "linear").splitlines()
    )
    shown = ok(cli, "signins", "list", "--json")
    ok(cli, "signins", "remove", json.loads(shown)[0]["id"])
    assert "Nobody is signed in anywhere." in ok(cli, "signins")
    ok(cli, "connections", "remove", "linear", "--yes")
    assert "No connections yet" in ok(cli, "connections")


def test_HB06_a_key_is_typed_hidden_and_never_shown_or_passed_as_an_argument(
    cli: Run, home: Home, service: Standin, person: Person
) -> None:
    service.knobs = Knobs(key=KEY)
    everything = [ok(cli, "bots", "add", "helper")]
    everything.append(
        ok(cli, "connections", "add", "helper", service.url, "--name", "tickets", "--auth", "key")
    )
    person.hidden = [KEY]
    everything.append(ok(cli, "signin", "tickets"))
    for args in (
        ("connections", "show", "tickets"),
        ("connections", "list", "--json"),
        ("signins", "list", "--json"),
        ("bots", "show", "helper"),
        ("calls",),
    ):
        everything.append(ok(cli, *args))

    assert any("hidden" in prompt for prompt in person.asked)
    assert KEY not in "".join(everything)
    assert KEY not in " ".join(person.typed)
    for file in home.path.rglob("*"):
        if file.is_file():
            assert KEY.encode() not in file.read_bytes(), file


def test_HB06_no_command_takes_a_secret_as_an_argument() -> None:
    import argparse

    from theworker_harness.cli.main import build_parser

    bare: set[str] = set()  # switches, which have no place for a value

    def options(parser: argparse.ArgumentParser) -> Iterator[str]:
        for action in parser._actions:
            yield from action.option_strings or [action.dest]
            if action.nargs == 0:
                bare.update(action.option_strings)
            if isinstance(action, argparse._SubParsersAction):
                for sub in action.choices.values():
                    yield from options(sub)

    found = set(options(build_parser()))

    assert "--client-id" in found
    assert not {o for o in found if any(w in o for w in ("secret", "token", "password"))} - {
        "--max-tokens",
        "--day-tokens",
        "--token-from-stdin",
    }
    assert "--token-from-stdin" in bare  # says that the token comes as input, and holds none
    assert "--key" not in found


def test_without_a_terminal_a_sign_in_says_what_to_run(
    cli: Run, service: Standin, monkeypatch: pytest.MonkeyPatch
) -> None:
    ok(cli, "bots", "add", "helper")
    ok(cli, "connections", "add", "helper", service.url, "--name", "linear", "--yes")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)

    code, out = cli("signin", "linear")

    assert code == 3, out
    assert "Run this in a terminal: worker signin " in out
    code, out = cli("connections", "mode", "linear", "per-person")
    assert code == 2, out


def test_members_and_wrong_names(cli: Run, home: Home) -> None:
    ok(cli, "bots", "add", "helper")
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('p_sam', 'Sam', '2026-01-01')")

    ok(cli, "bots", "members", "add", "helper", "sam")
    assert "Sam (member)" in ok(cli, "bots", "show", "helper")
    ok(cli, "bots", "members", "remove", "helper", "Sam")
    assert "Sam" not in ok(cli, "bots", "show", "helper")
    ok(cli, "bots", "off", "helper")
    assert "off" in ok(cli, "bots")
    assert cli("bots", "members", "add", "helper", "nobody")[0] == 1
    assert cli("connections", "show", "nothing")[0] == 1
    code, out = cli("bots", "invite", "helper")
    assert code == 1
    assert "shared server" in out


def noting(workspace: Path) -> Caller:
    """An engine that adds a note through the bot's connection, and writes done.txt once it has
    been told the result."""
    runs: list[str] = []

    def act(call: Call, request: RunRequest) -> str | None:
        runs.append(request.prompt)
        if len(runs) == 1:
            return call("notes__add_note", {"text": "shipped"})
        (workspace / "done.txt").write_text("yes", "utf-8")
        return "Noted."

    return Caller(Home.open(), act)


@pytest.fixture
def shared_then_per_person(
    cli: Run,
    service: Standin,
    browser: list[str],
    person: Person,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Caller:
    """The bot's account is signed in, then the setting becomes each person's own."""
    ok(cli, "bots", "add", "helper")
    ok(cli, "connections", "add", "helper", service.url, "--name", "notes", "--yes")
    person.replies = [""]
    ok(cli, "signin", "notes")
    ok(cli, "connections", "mode", "notes", "per-person", "--yes")
    engine = noting(workspace)
    for module in ("tasks", "chat", "signin"):
        name = f"theworker_harness.cli.{module}.load_engines"
        monkeypatch.setattr(name, lambda home: {"fake": engine})
    person.asked.clear()
    return engine


DO = ("do", "note it", "--bot", "helper", "--engine", "fake", "--file-check", "done.txt")


def test_HB15_do_asks_for_the_sign_in_and_the_call_continues(
    cli: Run, shared_then_per_person: Caller, service: Standin, person: Person
) -> None:
    person.replies = ["", "y"]  # open the browser, then run exactly this

    out = ok(cli, *DO)

    assert "The bot 'helper' needs you for notes." in out
    assert "account: Your own account" in out
    assert "will run: add_note {" in out
    assert "shipped" in out
    assert "Proven done." in out
    assert service.notes == [{"account": "ada", "text": "shipped"}]


def test_HB15_without_a_terminal_do_says_what_to_run_and_that_continues_it(
    cli: Run,
    shared_then_per_person: Caller,
    service: Standin,
    person: Person,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)

    code, out = cli(*DO)

    assert code == 3, out
    assert "waiting on you" in out
    command = re.search(r"worker (signin \S+)", out)
    assert command, out
    assert not service.notes
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    person.replies = ["", "y"]
    out = ok(cli, *command[1].split())

    assert "Proven done." in out
    assert service.notes == [{"account": "ada", "text": "shipped"}]


def test_HB15_chat_asks_and_goes_on_with_the_result(
    cli: Run, shared_then_per_person: Caller, service: Standin, person: Person
) -> None:
    person.replies = ["note it", "", "y", "/quit"]

    out = ok(cli, "chat", "--bot", "helper", "--engine", "fake")

    assert "The bot 'helper' needs you for notes." in out
    assert "Noted." in out
    assert service.notes == [{"account": "ada", "text": "shipped"}]
    assert "add_note" in ok(cli, "calls", "list", "--bot", "helper")


@pytest.mark.parametrize(
    ("answer", "code", "said"), [("y", True, "Signed in."), ("n", False, "stays")]
)
def test_HB15_another_account_is_asked_about_before_anything_changes(
    home: Home,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    answer: str,
    code: bool,
    said: str,
) -> None:
    from types import SimpleNamespace

    from theworker_harness.cli import signin as cli_signin
    from theworker_harness.connect import signin as core
    from theworker_harness.connect.model import Done, OtherAccount

    card = SimpleNamespace(
        id="ask_1", kind="sign_in", bot="helper", connection="linear", server="x", issuer=None,
        account=None, account_words="yours", tool=None, asked_by=None, why="Sign in.",
        connection_id="con_1",
    )  # fmt: skip
    done = Done("con_1", None, None, False, OtherAccount("o1", "ada@old.example", "bo@new.example"))
    confirmed: list[tuple[str, bool]] = []
    monkeypatch.setattr(core, "card", lambda *args: card)
    monkeypatch.setattr(
        core, "confirm", lambda home, who, other, yes: confirmed.append((other, yes))
    )
    monkeypatch.setattr(cli_signin, "interactive", lambda: True)
    monkeypatch.setattr(cli_signin, "_in_browser", lambda *args: done)
    monkeypatch.setattr(cli_signin, "_read_tools", lambda *args: None)
    replies = iter(["y", answer])  # open the browser; use the new account
    monkeypatch.setattr("builtins.input", lambda prompt: next(replies))

    assert cli_signin.handle(home, "ask_1") is code

    out = capsys.readouterr().out
    assert "ada@old.example" in out
    assert "bo@new.example" in out
    assert "Nothing has changed yet" in out
    assert said in out
    assert ("Signed in." in out) is code
    assert confirmed == [("o1", answer == "y")]


def test_HB15_an_approval_gives_back_the_account_that_was_shown(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from theworker_harness.cli import signin as cli_signin
    from theworker_harness.connect import broker
    from theworker_harness.connect import signin as core

    card = SimpleNamespace(
        id="call_1", kind="approve", bot="helper", connection="linear", server="x", issuer=None,
        account="ada@example.org", account_words="yours", tool="add", arguments="{}",
        hidden=False, asked_by=None, why="It wants to add.", sign_in_id="signin_7",
    )  # fmt: skip
    sent: list[tuple[object, ...]] = []
    monkeypatch.setattr(core, "card", lambda *args: card)
    monkeypatch.setattr(broker, "decide", lambda *args: sent.append(args[2:]))
    monkeypatch.setattr(cli_signin, "interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")

    assert cli_signin.handle(home, "call_1")

    assert sent == [("call_1", True, "signin_7")]
