"""Private copies of the stack with only the office, beside whatever else is running."""

from __future__ import annotations

import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator

import httpx
import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from theworker import stack as stacks
from theworker.stack import Stack


def wait_for(condition: Callable[[], bool], seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.2)


def answers(url: str) -> bool:
    try:
        return httpx.get(url + "/public/info", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


def databases(prefix: str) -> list[str]:
    with psycopg.connect(stacks.ADMIN_URL) as conn:
        rows = conn.execute(
            "SELECT datname FROM pg_database WHERE starts_with(datname, %s)", (prefix,)
        ).fetchall()
    return sorted(r[0] for r in rows)


@pytest.fixture
def prefix() -> Iterator[str]:
    name = f"t{secrets.token_hex(4)}"
    try:
        yield name
    finally:
        copy = Stack(prefix=name, parts=["office"])
        copy.drop()


def test_a_private_copy_starts_restarts_and_cleans_up(prefix: str) -> None:
    with Stack(prefix=prefix, parts=["office"]) as copy:
        url = copy.url("office")
        assert answers(url)
        assert len(databases(prefix)) == 5  # office, three agents, its own ledger
        config = json.loads(copy.local_file.read_text("utf-8"))
        officer = {"Authorization": f"Bearer {config['office']['tokens']['officer']}"}
        assert httpx.get(url + "/desk/queue", headers=officer).status_code == 200

        first = copy.pid("office")
        copy.kill("office")
        wait_for(lambda: copy.restarts("office") == 1 and answers(url))
        assert copy.pid("office") != first
        assert (copy.var / "log" / "office.log").stat().st_size > 0
    assert not answers(url)
    assert databases(prefix) == []
    assert not copy.local_file.exists()


def test_f04_one_role_cannot_connect_to_another_parts_database(prefix: str) -> None:
    copy = Stack(prefix=prefix, parts=["office"])
    copy.setup()
    urls = copy.config["databases"]
    for mine, url in urls.items():
        with psycopg.connect(url):
            pass
        for theirs, other in urls.items():
            if mine == theirs:
                continue
            crossed = make_conninfo(url, dbname=conninfo_to_dict(other)["dbname"])
            with pytest.raises(psycopg.OperationalError, match="permission denied"):
                psycopg.connect(crossed)


def test_setup_keeps_keys_and_tokens(prefix: str) -> None:
    first, second = (Stack(prefix=prefix, parts=["office"]) for _ in range(2))
    first.setup()
    second.setup()
    assert first.config["secrets"] == second.config["secrets"]


def test_a_copy_that_spends_shares_the_ledger_and_never_drops_it(
    prefix: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    dropped: list[str] = []
    monkeypatch.setattr(stacks, "drop_database", lambda _, name: dropped.append(name))
    copy = Stack(prefix=prefix, parts=["office"], brain="sarvam")
    copy._configure()
    assert conninfo_to_dict(copy.config["ops_database_url"])["dbname"] == "ops"
    copy.drop()
    assert dropped == [f"{prefix}_office", *(f"{prefix}_agent_{c}" for c in stacks.CITIZENS)]


def test_a_database_somebody_else_made_is_left_alone(prefix: str) -> None:
    name = f"{prefix}_office"
    with psycopg.connect(stacks.ADMIN_URL, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}".encode())
    try:
        with pytest.raises(stacks.StackError, match="not created by this stack"):
            Stack(prefix=prefix, parts=["office"]).setup()
        stacks.drop_database(stacks.ADMIN_URL, name)
        assert databases(prefix) == [name]
    finally:
        with psycopg.connect(stacks.ADMIN_URL, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {name}".encode())


def test_a_taken_port_is_refused(prefix: str) -> None:
    with Stack(prefix=prefix, parts=["office"]) as copy:
        port = int(copy.url("office").rsplit(":", 1)[1])
        second = Stack(prefix=prefix + "b", parts=["office"], ports={"office": port})
        with pytest.raises(stacks.StackError, match="already in use"):
            second.start()


RUN = """
import sys
from theworker import stack
copy = stack.Stack(prefix=sys.argv[1], parts=["office"], keep=True)
stack.up(copy) if sys.argv[2] == "up" else stack.down(copy.var)
"""


@pytest.mark.parametrize("how", ["down", "killed"])
def test_down_and_a_killed_supervisor_both_end_the_whole_tree(prefix: str, how: str) -> None:
    if how == "killed" and sys.platform != "win32":
        pytest.skip("job objects are what make this true, and they are a Windows thing")
    copy = Stack(prefix=prefix, parts=["office"])
    run = [sys.executable, "-c", RUN, prefix]
    supervisor = subprocess.Popen(
        [*run, "up"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        assert supervisor.stdout is not None
        output: list[str] = []
        while line := supervisor.stdout.readline():
            output.append(line)
            if "tokens and keys" in line:
                break
        assert any("ready" in line for line in output), output
        config = json.loads(copy.local_file.read_text("utf-8"))
        url = config["office"]["url"]
        assert answers(url)
        if how == "down":
            subprocess.run([*run, "down"], check=True, timeout=60)
            assert supervisor.wait(30) == 0
        else:
            # The venv's python.exe starts the real interpreter as its child.
            beat = int((copy.var / "stack.pid").read_text("utf-8"))
            os.kill(beat, signal.SIGTERM)
            supervisor.wait(30)
        wait_for(lambda: not answers(url), 30)
    finally:
        supervisor.kill()


def test_i02_a_part_that_spends_cannot_rewrite_what_it_spent(prefix: str) -> None:
    copy = Stack(prefix=prefix, parts=["office"])
    copy.setup()
    with psycopg.connect(copy.config["ops_database_url"], autocommit=True) as conn:
        conn.execute(
            "INSERT INTO ledger (product, model, purpose, status, reserved_inr)"
            " VALUES ('chat', 'm', 'TEST', 'RESERVED', 3)"
        )
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
            conn.execute("UPDATE ledger SET reserved_inr = 0 WHERE status = 'RESERVED'")
        # Closing an open line below what was held is how every call is settled.
        conn.execute("UPDATE ledger SET status = 'SETTLED', cost_inr = 1 WHERE status = 'RESERVED'")
        for attempt in (
            "UPDATE ledger SET cost_inr = 0 WHERE status = 'SETTLED'",
            "UPDATE ledger SET status = 'RESERVED', cost_inr = NULL WHERE status = 'SETTLED'",
            "UPDATE ledger SET cost_inr = 0 WHERE status = 'SEED'",
        ):
            with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
                conn.execute(attempt.encode())
        for attempt in ("DELETE FROM ledger", "TRUNCATE ledger", "DROP TABLE ledger"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(attempt.encode())


def test_a_taken_web_port_names_who_holds_it() -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        with pytest.raises(stacks.StackError) as refused:
            stacks._require_free("web", port)
    assert f"port {port} for web is already in use" in str(refused.value)
    assert "--web-port" in str(refused.value)
    if sys.platform == "win32":
        assert f"(pid {os.getpid()})" in str(refused.value)


def test_web_port_is_a_command_line_option(monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    seen: list[str] = []
    monkeypatch.setattr(stacks, "up", lambda copy: seen.append(str(copy._requested_ports)))
    assert stacks.main(["up", "--prefix", prefix, "--web-port", "3201"]) == 0
    assert seen == ["{'web': 3201}"]
