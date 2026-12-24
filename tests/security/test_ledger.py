"""I02: the spending cap, against a part that holds the ledger's password."""

from __future__ import annotations

import secrets
from collections.abc import Iterator

import psycopg
import pytest

from theworker.stack import Stack


@pytest.fixture
def copy() -> Iterator[Stack]:
    made = Stack(prefix=f"t{secrets.token_hex(4)}", parts=["office"])
    try:
        made.setup()
        yield made
    finally:
        made.drop()


def test_i02_a_part_that_spends_cannot_erase_what_it_spent(copy: Stack) -> None:
    with psycopg.connect(copy.config["ops_database_url"]) as conn:
        found = conn.execute(
            "SELECT schemaname, tablename FROM pg_tables WHERE tablename LIKE '%ledger%'"
        ).fetchone()
        assert found is not None
        table = f"{found[0]}.{found[1]}"
        allowed = conn.execute(
            "SELECT has_table_privilege(current_user, %s, 'DELETE')", (table,)
        ).fetchone()
    assert allowed == (False,)
