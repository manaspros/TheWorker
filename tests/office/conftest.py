"""Fixtures: one throwaway database for the session, emptied for every test."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from office.harness import Office, serve
from theworker.common import db

ADMIN = "postgresql://postgres:local-dev-only@127.0.0.1:5544/postgres"
SCHEMA = Path(__file__).resolve().parents[2] / "src" / "theworker" / "office" / "schema.sql"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    name = f"test_office_{secrets.token_hex(6)}"
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}".encode())
    url = ADMIN.rsplit("/", 1)[0] + f"/{name}"
    try:
        with psycopg.connect(url, row_factory=dict_row) as conn:
            db.migrate(conn, SCHEMA)
        yield url
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)".encode())


@pytest.fixture
def office(database_url: str) -> Iterator[Office]:
    with psycopg.connect(database_url) as conn:
        conn.execute("TRUNCATE filings, sends, drafts, decisions, notices, fault CASCADE")
        conn.execute("UPDATE editions SET edition = '2026-A'")
        conn.execute("UPDATE lab_clock SET offset_seconds = 0")
    with serve(database_url, lab=True) as running:
        yield running
