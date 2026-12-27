"""Who manages the accounts of a hosted server is written down, and never follows from the order."""

from __future__ import annotations

from pathlib import Path

import pytest
from cli_support import Run

from theworker_harness.connect import person
from theworker_harness.core import forget
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.web import auth

pytest_plugins = ("cli_fixtures",)


@pytest.fixture
def accounts(home: Home, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    monkeypatch.setattr(auth, "_SCRYPT_N", 2**10)
    for name in (*person._OF_A_RUN, *person._OF_CLAUDE, *person._OF_OTHERS, person._OF_ANY):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("theworker_harness.connect.person.in_a_run", lambda: False)
    return {
        name: auth.signup(home, auth.create_invite(home), name, f"{name}-password-1")
        for name in ("Operator", "Guest", "Friend")
    }


def test_HF12_forgetting_an_account_makes_nobody_else_the_admin(
    home: Home, accounts: dict[str, str]
) -> None:
    assert auth.server_admin(home) == accounts["Operator"]
    for ask in (forget.plan, forget.forget):
        with pytest.raises(Refused, match="worker web --hosted --admin NAME"):
            ask(home, "person", accounts["Operator"])
    assert auth.person_named(home, "Operator") == accounts["Operator"]
    forget.forget(home, "person", accounts["Guest"])
    assert auth.server_admin(home) == accounts["Operator"]


def test_HF12_after_another_account_is_the_admin_the_first_one_can_go(
    cli: Run, home: Home, accounts: dict[str, str]
) -> None:
    code, out = cli("web", "--hosted", "--admin", "friend")
    assert code == 0, out
    assert "Friend manages the accounts of this server now" in out
    assert auth.server_admin(home) == accounts["Friend"]
    forget.forget(home, "person", accounts["Operator"])
    assert auth.server_admin(home) == accounts["Friend"] != accounts["Guest"]
    newest = auth.signup(home, auth.create_invite(home), "Newest", "newest-password-1")
    assert auth.server_admin(home) != newest


def test_an_admin_must_be_able_to_sign_in(
    cli: Run, home: Home, accounts: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    auth.disable(home, accounts["Guest"])
    for name, said in (("Guest", "was disabled"), ("Nobody", "There is no account")):
        code, out = cli("web", "--hosted", "--admin", name)
        assert code != 0
        assert said in out
    monkeypatch.setenv("CLAUDECODE", "1")
    code, out = cli("web", "--hosted", "--admin", "Friend")
    assert code != 0
    assert "Only you can do this" in out
    assert auth.server_admin(home) == accounts["Operator"]


def test_when_the_admin_is_not_known_a_new_account_does_not_become_it(
    home: Home, accounts: dict[str, str], tmp_path: Path
) -> None:
    with home.db.tx() as tx:
        tx.execute("UPDATE people SET server_admin = 0")
    assert auth.server_admin(home) is None
    auth.signup(home, auth.create_invite(home), "Newest", "newest-password-1")
    assert auth.server_admin(home) is None
