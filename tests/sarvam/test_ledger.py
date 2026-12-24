from __future__ import annotations

import subprocess
import sys
from decimal import Decimal

import psycopg
import pytest

from theworker.common import db
from theworker.sarvam import ledger as ledger_module
from theworker.sarvam.errors import BudgetExceeded, NotConfigured
from theworker.sarvam.ledger import CAP_INR, Ledger

from .conftest import rows

_RACER = """
import sys
from decimal import Decimal
from theworker.common import db
from theworker.sarvam.errors import BudgetExceeded
from theworker.sarvam.ledger import Ledger

with db.pool(sys.argv[1], max_size=1) as pool:
    ledger = Ledger(pool)
    ledger.total()
    print("ready", flush=True)
    sys.stdin.readline()
    won = 0
    for _ in range(10):
        try:
            ledger.reserve("chat", "sarvam-105b", "RACE", Decimal(10))
            won += 1
        except BudgetExceeded:
            pass
    print(won, flush=True)
"""


def test_i02_a_call_that_would_pass_the_cap_is_refused(pool: db.Pool, ledger: Ledger) -> None:
    ledger.reserve("chat", "sarvam-105b", "TEST", Decimal("197.68"))
    assert ledger.total() == CAP_INR
    with pytest.raises(BudgetExceeded):
        ledger.reserve("chat", "sarvam-105b", "TEST", Decimal("0.000001"))
    assert len(rows(pool)) == 1


def test_i02_processes_that_race_cannot_pass_the_cap_together(ops_url: str, pool: db.Pool) -> None:
    racers = [
        subprocess.Popen(
            [sys.executable, "-c", _RACER, ops_url],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    try:
        for racer in racers:
            assert racer.stdout is not None
            assert racer.stdout.readline().strip() == "ready"
        for racer in racers:
            assert racer.stdin is not None
            racer.stdin.write("go\n")
            racer.stdin.flush()
        won = [int(racer.communicate(timeout=60)[0]) for racer in racers]
    finally:
        for racer in racers:
            racer.kill()
    # 40 tries at Rs 10 with Rs 197.68 left.
    assert sum(won) == 19
    assert Ledger(pool).total() == Decimal("192.32")


def test_i02_a_lower_cap_holds_and_a_higher_one_does_not(pool: db.Pool) -> None:
    assert Ledger(pool, cap=Decimal(5000)).cap == CAP_INR
    with pytest.raises(BudgetExceeded):
        Ledger(pool, cap=Decimal(5)).reserve("chat", "sarvam-105b", "TEST", Decimal(3))


def test_the_probe_money_is_seeded_once(pool: db.Pool) -> None:
    with pool.connection() as conn:
        ledger_module.prepare(conn)
        ledger_module.prepare(conn)
        found = conn.execute("SELECT * FROM ledger WHERE status = 'SEED'").fetchall()
    assert [(r["purpose"], r["cost_inr"]) for r in found] == [
        ("PROBES_BEFORE_LEDGER", Decimal("2.32"))
    ]


def test_an_open_reservation_counts_until_it_is_settled(pool: db.Pool, ledger: Ledger) -> None:
    entry = ledger.reserve("chat", "sarvam-105b", "TEST", Decimal(3))
    assert ledger.total() == Decimal("5.32")
    ledger.settle(entry, Decimal("0.5"), "rid-1", 200)
    assert ledger.total() == Decimal("2.82")
    ledger.settle(entry, Decimal(0), "rid-2", 200)  # a line is closed once
    [row] = rows(pool)
    assert (row["status"], row["request_id"], row["http_status"]) == ("SETTLED", "rid-1", 200)
    assert row["cost_inr"] == Decimal("0.5")


def test_an_unclear_call_keeps_its_worst_case(ledger: Ledger) -> None:
    ledger.unknown(ledger.reserve("chat", "sarvam-105b", "TEST", Decimal(3)), None, None)
    assert ledger.total() == Decimal("5.32")


def test_f01_the_ledger_has_no_room_for_content(pool: db.Pool, ledger: Ledger) -> None:
    for product, model, purpose in [
        ("Asha Kumari", "m", "TEST"),
        ("chat", "आशा", "TEST"),
        ("chat", "m", "my pf please"),
        ("chat", "m", "CALL_9876543210"),
    ]:
        with pytest.raises(psycopg.errors.CheckViolation):
            ledger.reserve(product, model, purpose, Decimal(0))
    entry = ledger.reserve("chat", "sarvam-105b", "TEST", Decimal(0))
    ledger.settle(entry, Decimal(0), "Asha Kumari 184500", 200)
    assert rows(pool)[-1]["request_id"] is None


def test_nothing_is_spent_when_the_ledger_cannot_be_reached() -> None:
    pool = db.pool("postgresql://nobody:x@127.0.0.1:5544/not_there")
    try:
        with pytest.raises(NotConfigured):
            Ledger(pool).reserve("chat", "sarvam-105b", "TEST", Decimal(0))
    finally:
        pool.close()
