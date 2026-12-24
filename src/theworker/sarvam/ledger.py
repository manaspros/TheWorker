"""Every call reserves its worst case here before it is sent. Past the cap, none is sent (I02)."""

from __future__ import annotations

import contextlib
import re
from decimal import Decimal
from pathlib import Path

import psycopg

from theworker.common.db import Conn, Pool, migrate
from theworker.sarvam.errors import BudgetExceeded, NotConfigured

SCHEMA = Path(__file__).with_name("schema.sql")
CAP_INR = Decimal(200)
_LOCK = 7_203_105  # any fixed number: it names the ledger's lock inside the ops database
_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
# A reservation still counts in full until it is settled, even if its process has died.
_TOTAL = "SELECT coalesce(sum(coalesce(cost_inr, reserved_inr)), 0) AS total FROM ledger"


def prepare(conn: Conn) -> None:
    """Apply the schema. The role that only spends may not, and finds it already applied."""
    row = conn.execute(
        "SELECT has_schema_privilege(current_user, 'public', 'CREATE') AS may"
    ).fetchone()
    if row is not None and row["may"]:
        migrate(conn, SCHEMA)


class Ledger:
    def __init__(self, pool: Pool, cap: Decimal = CAP_INR) -> None:
        """`cap` can lower the limit for one run. It cannot raise it."""
        self._pool = pool
        self.cap = min(cap, CAP_INR)

    def total(self) -> Decimal:
        with self._pool.connection() as conn:
            return _total(conn)

    def reserve(self, product: str, model: str, purpose: str, worst_case: Decimal) -> int:
        try:
            with self._pool.connection(timeout=5) as conn:
                # Held to the end of the transaction, so two processes cannot both see room.
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
                if _total(conn) + worst_case > self.cap:
                    raise BudgetExceeded("BUDGET_EXCEEDED")
                row = conn.execute(
                    "INSERT INTO ledger (product, model, purpose, status, reserved_inr)"
                    " VALUES (%s, %s, %s, 'RESERVED', %s) RETURNING entry_id",
                    (product, model, purpose, worst_case),
                ).fetchone()
        except psycopg.OperationalError:
            # Without a ledger there is no way to know what is left, so nothing may be spent.
            raise NotConfigured("LEDGER_UNREACHABLE") from None
        assert row is not None  # noqa: S101
        return int(row["entry_id"])

    def settle(
        self, entry: int, cost: Decimal, request_id: str | None, http_status: int | None
    ) -> None:
        self._close(entry, "SETTLED", cost, request_id, http_status)

    def refused(self, entry: int, request_id: str | None, http_status: int) -> None:
        """Sarvam said no, so nothing was used."""
        self._close(entry, "REFUSED", Decimal(0), request_id, http_status)

    def unknown(self, entry: int, request_id: str | None, http_status: int | None) -> None:
        """It may have been processed and billed: keep the whole reservation."""
        self._close(entry, "UNKNOWN", None, request_id, http_status)

    def _close(
        self,
        entry: int,
        status: str,
        cost: Decimal | None,
        request_id: str | None,
        http_status: int | None,
    ) -> None:
        safe_id = request_id if request_id and _REQUEST_ID.fullmatch(request_id) else None
        # If this write is lost the reservation stays, which counts too much and never too little.
        with (
            contextlib.suppress(psycopg.OperationalError),
            self._pool.connection(timeout=5) as conn,
        ):
            conn.execute(
                "UPDATE ledger SET status = %s, cost_inr = coalesce(%s, reserved_inr),"
                " request_id = %s, http_status = %s, settled_at = clock_timestamp()"
                " WHERE entry_id = %s AND status = 'RESERVED'",
                (status, cost, safe_id, http_status, entry),
            )


def _total(conn: Conn) -> Decimal:
    row = conn.execute(_TOTAL).fetchone()
    assert row is not None  # noqa: S101
    return Decimal(row["total"])
