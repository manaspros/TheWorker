"""A hosted person sees only their own usage (HQ08)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from theworker_harness.home import Home
from theworker_harness.store.db import new_id, stamp


def test_HQ08_a_hosted_person_sees_only_their_own_usage(
    home: Home, person: Callable[[str], TestClient]
) -> None:
    clients = {name: person(name) for name in ("asha", "ben")}
    for name, tokens in (("asha", 111), ("ben", 222)):
        row = home.db.read().execute("SELECT id FROM people WHERE name = ?", (name,))
        owner, chat_id, at = str(row.fetchone()["id"]), new_id("chat"), stamp(datetime.now(UTC))
        with home.db.tx() as tx:
            tx.execute(
                "INSERT INTO chats(id, owner, title, engine, workspace, created_at, updated_at)"
                " VALUES (?,?,?,'native','.',?,?)",
                (chat_id, owner, f"{name}'s talk", at, at),
            )
            tx.execute(
                "INSERT INTO runs(id, chat_id, engine, status, usage, started_at)"
                " VALUES (?,?,'native','ok',?,?)",
                (new_id("run"), chat_id, f'{{"input_tokens": {tokens}}}', at),
            )
    for name, tokens in (("asha", 111), ("ben", 222)):
        found = clients[name].get("/api/usage?by=task").json()
        assert found["total"]["tokens"] == tokens
        assert [r["name"].split(" (")[0] for r in found["rows"]] == [f"chat: {name}'s talk"]
    assert clients["asha"].get("/api/usage?by=folder").status_code == 403
