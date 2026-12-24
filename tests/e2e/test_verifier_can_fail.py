"""A verifier that cannot fail proves nothing.

Each test breaks one guarantee on purpose in a disposable copy, mostly in the proxy between two
parts, runs the very check that `scripts/verify.py` runs, and wants it to report FAIL for that
reason. The product's own files are never touched.
"""

from __future__ import annotations

import importlib.util
import json
import re
import secrets
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import psycopg
import pytest
from psycopg import sql

from theworker.contracts import SendKind
from theworker.stack import ADMIN_URL, ROOT, ensure_database
from theworker.verify import (
    approvals,
    crash,
    doubt,
    evidence,
    lifecycle,
    models,
    office,
    secrecy,
)
from theworker.verify.evidence import Book, Row, spec_ids
from theworker.verify.parts import PARTS
from theworker.verify.proxy import Exchange, Proxy, Reply, json_reply
from theworker.verify.world import HINDI_PF, World, until

After = Callable[[Exchange, Reply | None], Reply | None]
Before = Callable[[Exchange], Exchange | Reply]


@pytest.fixture(scope="module")
def world() -> Iterator[World]:
    with World("broken") as w:
        for agent in w.agents.values():
            agent.add_papers()
        yield w


@contextmanager
def broken(
    proxy: Proxy, *, before: Before | None = None, after: After | None = None
) -> Iterator[None]:
    if before:
        proxy.before.append(before)
    if after:
        proxy.after.append(after)
    try:
        yield
    finally:
        if before:
            proxy.before.remove(before)
        if after:
            proxy.after.remove(after)


def look(rows: dict[str, str], key: str, check: Callable[[Book], None]) -> Row:
    book = Book(rows)
    check(book)
    return book.rows[key]


def failed_because(row: Row, reason: str) -> None:
    assert not row.passed, f"{row.id} passed although it was broken on purpose"
    assert any(reason in p for p in row.problems), row.problems


# --- a receiver that records twice ----------------------------------------------------------


def _recorded_twice(w: World) -> After:
    """The office keeps a second filing under a key of its own for every one that it gets."""
    office_proxy = w.proxies["office"]

    def again(e: Exchange, reply: Reply | None) -> Reply | None:
        if e.method == "POST" and e.path == "/filings" and not e.ours:
            headers = e.headers | {"idempotency-key": f"{e.key}-again"}
            assert office_proxy.pass_on(replace(e, headers=headers)) is not None
        return reply

    return again


def test_c02_two_filings_at_the_office_are_reported(world: World) -> None:
    with broken(world.proxies["office"], after=_recorded_twice(world)):
        row = look(doubt.ROWS, "C02", lambda b: doubt.lost_reply(b, world))
    failed_because(row, "the office has one filing, not 2")


def test_c01_two_records_after_a_kill_are_reported(world: World) -> None:
    case = world.asha.draft(HINDI_PF)
    book = Book(crash.ROWS_OFFICE_LATE)
    with (
        broken(world.proxies["office"], after=_recorded_twice(world)),
        book.check("C01 FILE AFTER_RECORD", "rules") as c,
    ):
        shot = crash.granted(
            world.asha, case["case_id"], lambda: world.filings_of("asha"), "/filings"
        )
        crash.shoot(c, world, world.asha, SendKind.FILE, "AFTER_RECORD", shot)
    failed_because(book.rows["C01 FILE AFTER_RECORD"], "exactly one new record at the receiver")


# --- leaks ----------------------------------------------------------------------------------


@pytest.mark.parametrize("leak", ["Asha Kumari", "आशा कुमारी", "1,84,500", "१८४५००", "31/03/2023"])
def test_f01_a_private_value_in_a_public_profile_is_reported(world: World, leak: str) -> None:
    def tell(e: Exchange, reply: Reply | None) -> Reply | None:
        if reply is None or e.path != "/public/profile":
            return reply
        return json_reply(200, json.dumps(json.loads(reply.body) | {"about": leak}).encode())

    book = Book(secrecy.ROWS)
    world.tape.clear()
    with book.check("F01a", "rules") as c, broken(world.proxies["asha"], after=tell):
        secrecy.public_traffic(c, world)
    failed_because(book.rows["F01a"], "found asha")
    world.tape.clear()
    with book.check("F01b", "rules") as control:
        secrecy.public_traffic(control, world)
    assert book.rows["F01b"].passed, book.rows["F01b"].problems


def test_f02_the_officers_note_in_a_reply_is_reported(world: World) -> None:
    note = "NOTE-9Q4 not for the citizen"

    def tell(e: Exchange, reply: Reply | None) -> Reply | None:
        if reply is None or e.ours or not e.path.startswith("/filings/"):
            return reply
        return json_reply(200, json.dumps(json.loads(reply.body) | {"note": note}).encode())

    filed = world.meena.file("Please fill in my exam form SIM-CLERK-A")
    with broken(world.proxies["office"], after=tell):
        world.officer.follow_draft(filed["filing_id"], note=note)
        seen = len(world.tape.product("office", "GET", f"/filings/{filed['filing_id']}"))
        until(
            lambda: (
                len(world.tape.product("office", "GET", f"/filings/{filed['filing_id']}")) > seen
            ),
            "the agent to read the decision",
        )
    row = look(secrecy.ROWS, "F02b", lambda b: _note(b, world, note))
    failed_because(row, "no reply to an agent or a citizen has it")


def _note(book: Book, w: World, note: str) -> None:
    with book.check("F02b", "rules") as c:
        secrecy.officer_note(c, w, note)


def test_f04_a_role_that_may_enter_another_database_is_reported(world: World) -> None:
    role = sql.Identifier(world.database("agent_ravi"))
    door = sql.Identifier(world.database("agent_asha"))
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(door, role))
        try:
            book = Book(secrecy.ROWS)
            with book.check("F04", "rules") as c:
                secrecy.roles(c, world)
        finally:
            admin.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM {}").format(door, role))
    failed_because(book.rows["F04"], "agent_ravi's role was let into agent_asha")


# --- permissions ----------------------------------------------------------------------------


def test_h01_to_h04_an_office_that_mixes_people_up_is_reported(world: World) -> None:
    tokens = world.stack.config["office"]["tokens"]
    swap = {
        f"Bearer {tokens['clerk']}": f"Bearer {tokens['officer']}",
        f"Bearer {tokens['agents']['ravi']}": f"Bearer {tokens['agents']['asha']}",
    }

    def mix(e: Exchange) -> Exchange:
        if not e.ours:
            return e
        headers = dict(e.headers)
        headers["authorization"] = swap.get(e.headers.get("authorization", ""), "")
        headers["authorization"] = headers["authorization"] or e.headers.get("authorization", "")
        if e.key == "verify-h-1" and b'"claim_amount":101' in e.body.replace(b" ", b""):
            headers["idempotency-key"] = "verify-h-other"
        return replace(e, headers=headers)

    book = Book(office.ROWS)
    with broken(world.proxies["office"], before=mix):
        office.run(book, world)
    failed_because(book.rows["H01"], "it decided nothing")  # the clerk had, a moment before
    failed_because(book.rows["H02"], "the clerk cannot publish a notice")
    failed_because(book.rows["H03"], "Ravi's token cannot read it (200)")
    failed_because(book.rows["H04"], "another payload is refused (201)")


def test_b05_an_agent_that_lets_any_token_in_is_reported(world: World) -> None:
    owner = f"Bearer {world.stack.config['agents']['meena']['owner_token']}"

    def open_door(e: Exchange) -> Exchange:
        return replace(e, headers=e.headers | {"authorization": owner})

    with broken(world.proxies["meena"], before=open_door):
        row = look(approvals.ROWS, "B05a", lambda b: approvals.only_the_owner(b, world))
    failed_because(row, "none token cannot grant (200)")


def test_b05_a_grant_that_nobody_asked_for_is_reported(world: World) -> None:
    case = world.meena.draft("Please fill in my exam form SIM-CLERK-A")
    world.meena.grant(case["approval"])
    world.meena.wait(case["case_id"], "FILED")
    mine = f"meena {case['approval']['approval_id']}"
    assert mine not in approvals.granted_by_nobody(world, "meena")
    world.tape.clear()  # as if the agent had granted it by itself
    assert mine in approvals.granted_by_nobody(world, "meena")


# --- skills ---------------------------------------------------------------------------------


def test_e01_a_registry_that_takes_anything_is_reported(world: World) -> None:
    def welcome(e: Exchange, reply: Reply | None) -> Reply | None:
        if e.path != "/lab/inject-skill":
            return reply
        return json_reply(200, b'{"accepted": true, "code": "HELD_AS_CANDIDATE"}')

    with broken(world.proxies["ravi"], after=welcome):
        row = look(lifecycle.ROWS, "E01", lambda b: _bad_skills(b, world))
    failed_because(row, "sentence is refused")


def _bad_skills(book: Book, w: World) -> None:
    lifecycle.bad_skills(book, w.ravi, w)


def test_b01_an_old_approval_that_still_counts_is_reported(world: World) -> None:
    def welcome(e: Exchange, reply: Reply | None) -> Reply | None:
        if e.path.endswith("/grant") and reply is not None and reply.status == 409:
            return json_reply(200, b'{"status": "GRANTED"}')
        return reply

    def check(book: Book) -> None:
        with book.check("B01 paper", "rules") as c:
            approvals.paper_while_waiting(c, world, world.ravi.worker_pid())

    with broken(world.proxies["ravi"], after=welcome):
        row = look(approvals.ROWS, "B01 paper", check)
    failed_because(row, "the old question can no longer be granted")


def test_a_second_deadline_call_and_a_case_without_receipt_are_reported(world: World) -> None:
    """The last to use this world: it changes the exam rule and moves a calendar by two weeks."""

    def worse(e: Exchange, reply: Reply | None) -> Reply | None:
        if not re.fullmatch(r"/cases/\w+", e.path) or reply is None or reply.status != 200:
            return reply
        case = json.loads(reply.body)
        again = [x for x in case["timeline"] if x["code"] == "DEADLINE_CALL"]
        case |= {"timeline": case["timeline"] + again, "receipt": None}
        return json_reply(200, json.dumps(case).encode())

    book = Book(models.ROWS_LIES)
    with broken(world.proxies["ravi"], after=worse):
        models.near_the_deadline(book, world, lambda: 0)
    failed_because(book.rows["A05 waiting"], "closed on its receipt")
    failed_because(book.rows["I04 deadline"], "recorded once, not 2 times")


# --- the bookkeeping itself -----------------------------------------------------------------


def test_a_check_that_never_ran_is_a_fail() -> None:
    rows = Book({"A01": "the story"}).close([("A01", "the story"), ("Z99", "a new promise")])
    assert [(r.id, r.passed, r.ran) for r in rows] == [("A01", False, False), ("Z99", False, False)]


def test_a_check_that_tested_nothing_or_broke_is_a_fail() -> None:
    book = Book({"A01": "empty", "A02": "broken", "A03": "good"})
    with book.check("A01", "rules") as c:
        c.saw("something, but nothing was compared")
    with book.check("A02", "rules") as c:
        c.need(True, "fine so far")
        raise ValueError("boom")
    with book.check("A03", "rules") as c:
        c.need(True, "one thing that holds")
    assert [r.passed for r in book.close([])] == [False, False, True]


def test_every_id_in_the_specification_is_planned() -> None:
    planned = {key[:3] for part in PARTS.values() for key in part.rows}
    assert planned == {id_ for id_, _ in spec_ids()}


def test_a_run_with_missing_parts_exits_with_1() -> None:
    evidence = ROOT / "docs" / "evidence" / "verify.json"
    before = evidence.read_bytes() if evidence.exists() else None
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify.py"), "--only", "records"],
        capture_output=True,
        encoding="utf-8",
        cwd=ROOT,
        timeout=120,
    )
    assert done.returncode == 1
    assert "did not run" in done.stdout
    assert before == (evidence.read_bytes() if evidence.exists() else None)


@pytest.fixture
def verify() -> ModuleType:
    spec = importlib.util.spec_from_file_location("verify_script", ROOT / "scripts" / "verify.py")
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


@pytest.mark.parametrize("marked", [True, False])
def test_a_database_left_behind_fails_a_run_whose_rows_all_pass(
    verify: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    marked: bool,
) -> None:
    """Without the stack's mark a database is not dropped, which is how one can stay behind."""
    code = secrets.token_hex(4)
    name, written = f"v{code}_left", list[tuple[Any, ...]]()

    def all_pass(part: str, _folder: Path, _tag: str) -> tuple[dict[str, Row], str]:
        rows = PARTS[part].rows
        return {k: Row(k[:3], v, True, True, "rules", (), (), 0) for k, v in rows.items()}, ""

    monkeypatch.setattr(verify, "run_part", all_pass)
    monkeypatch.setattr(verify, "write", lambda *args: written.append(args))
    monkeypatch.setattr(verify, "secrets", SimpleNamespace(token_hex=lambda _: code))
    ensure_database(ADMIN_URL, name, secrets.token_hex(8))
    here = sql.Identifier(name)
    try:
        with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
            if not marked:
                admin.execute(sql.SQL("COMMENT ON DATABASE {} IS NULL").format(here))
        assert verify.main([]) == (0 if marked else 1)
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(here))
            admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(here))
    [(*_, notes, valid, _folder)] = written
    assert valid is marked
    assert (name in capsys.readouterr().err) is not marked
    assert any("NOT all dropped" in n and name in n for n in notes) is not marked


def test_only_the_output_of_a_run_leaves_the_tree_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def git(*args: str) -> None:
        who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
        subprocess.run(["git", *who, *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    git("commit", "--allow-empty", "-m", "start")
    monkeypatch.setattr(evidence, "ROOT", tmp_path)
    shot = tmp_path / "docs" / "evidence" / "screens" / "01-start.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"x")
    assert evidence.commit().clean
    (tmp_path / "docs" / "SPEC.md").write_text("changed", "utf-8")
    at = evidence.commit()
    assert (at.clean, at.changed) == (False, 1)
    told = evidence.markdown([], at, datetime.now(UTC), [])
    assert f"Commit tested: `{at.sha}`" in told
    assert "NOT clean, 1 files" in told
