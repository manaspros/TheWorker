"""Text kept outside the conversation. Its ID is its hash, so it cannot change unnoticed."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..store.db import Db, canonical, now
from ..types import ToolError
from . import clean
from .look import look_tools

_SHORT = 16
# What these return is in the workspace's files. Any other text, such as an answer from a connected
# service or a note, belongs to the chat or task that got it.
_FROM_FILES = (*(tool.name for tool in look_tools()), "find")


@dataclass(frozen=True)
class Blob:
    id: str
    text: str
    created_at: str


def short(blob_id: str) -> str:
    return blob_id[:_SHORT]


class Blobs:
    def __init__(self, db: Db) -> None:
        self._db = db

    def put(self, owner: str, scope: str, tool: str, args: Mapping[str, Any], text: str) -> str:
        text = clean.text(text)
        blob_id = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()
        text = text.encode("utf-8", "replace").decode()
        with self._db.tx() as tx:
            tx.execute("INSERT OR IGNORE INTO blobs VALUES (?,?,?)", (blob_id, text, now()))
            tx.execute(
                "INSERT OR IGNORE INTO blob_refs(blob_id, owner, scope, tool, args, created_at)"
                " VALUES (?,?,?,?,?,?)",
                (blob_id, owner, scope, tool, canonical(clean.value(args)), now()),
            )
        return blob_id

    def get(self, owner: str, scope: str, blob_id: str) -> Blob:
        """Accepts the short form. Finds the owner's texts from files, and those of this scope."""
        wanted = blob_id.lower()
        if not re.fullmatch(r"[0-9a-f]{12,64}", wanted):
            raise ToolError(f"{blob_id!r} is not the ID of a stored text.")
        rows = (
            self._db.read()
            .execute(
                "SELECT DISTINCT b.id, b.text, b.created_at FROM blobs b"
                " JOIN blob_refs r ON r.blob_id = b.id"
                " WHERE r.owner = ? AND b.id >= ? AND b.id < ?"
                " AND (r.scope = ? OR r.tool IN (SELECT value FROM json_each(?))) LIMIT 2",
                (owner, wanted, wanted + "g", scope, json.dumps(_FROM_FILES)),
            )
            .fetchall()
        )
        if len(rows) != 1:
            raise ToolError(f"There is no stored text {blob_id!r}.")
        return Blob(rows[0]["id"], rows[0]["text"], rows[0]["created_at"])

    def made_by(self, owner: str, scope: str, tool: str, limit: int = 20) -> list[Blob]:
        """The newest texts stored by one tool, oldest first."""
        rows = (
            self._db.read()
            .execute(
                "SELECT b.id, b.text, r.created_at FROM blobs b JOIN blob_refs r"
                " ON r.blob_id = b.id WHERE r.owner = ? AND r.scope = ? AND r.tool = ?"
                " ORDER BY r.created_at DESC LIMIT ?",
                (owner, scope, tool, limit),
            )
            .fetchall()
        )
        return [Blob(r["id"], r["text"], r["created_at"]) for r in reversed(rows)]
