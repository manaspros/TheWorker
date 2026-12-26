"""A copy of the official MCP registry on this computer, so that what a person types stays here.

The copy is made from the official address and from nowhere else. It is a file of its own beside
the database: it holds nothing of the person's, and can be deleted and made again at any time.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from ..home import Home
from ..store.db import now, parse_time
from . import paste
from .model import NotFound, Refused
from .paste import Candidate, Item
from .shown import shown_text

if TYPE_CHECKING:
    import httpx

OFFICIAL = "https://registry.modelcontextprotocol.io"
OLD_AFTER = timedelta(hours=24)
_META = "io.modelcontextprotocol.registry/official"
_PAGE = 100
_MOST_PAGES = 3_000
_PAGE_BYTES = 8_000_000
_ENTRY_CHARS = 60_000
_LONGEST_S = 900.0
_WAITS_S = (1.0, 5.0)  # before a page is asked for again
_FOUND = 20


@dataclass(frozen=True)
class Hit:
    """One entry of the registry, and the ways to use it."""

    id: str  # its full name there, such as com.example/notes
    title: str
    description: str
    website: str | None
    candidates: tuple[Candidate, ...]


@dataclass(frozen=True)
class Found:
    hits: tuple[Hit, ...]
    updated_at: datetime | None  # None: there is no copy yet
    old: bool


@contextmanager
def _open(home: Home) -> Iterator[sqlite3.Connection]:
    path = home.path / "registry.db"
    with closing(sqlite3.connect(path, isolation_level=None, timeout=15)) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(
            "CREATE TABLE IF NOT EXISTS entries (id TEXT PRIMARY KEY, words TEXT, entry TEXT);"
            "CREATE TABLE IF NOT EXISTS about (key TEXT PRIMARY KEY, value TEXT);"
        )
        yield conn


def _about(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM about WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def search(home: Home, words: str) -> Found:
    """Looks in the copy only. Names that start with a word count more than ones that contain it."""
    wanted = re.findall(r"[a-z0-9]+", words.lower())[:8]
    with _open(home) as conn:
        at = _about(conn, "updated_at")
        rows_ = (
            conn.execute(
                "SELECT id, entry FROM entries WHERE "  # noqa: S608
                + " AND ".join("instr(words, ?)" for _ in wanted)
                + " LIMIT 2000",
                wanted,
            ).fetchall()
            if wanted
            else []
        )
    scored = sorted(
        ((_score(json.loads(r["entry"]), wanted), r["id"], r["entry"]) for r in rows_),
        key=lambda s: (-s[0], len(s[1]), s[1]),
    )
    hits = []
    for _, _, text in scored[: _FOUND * 3]:
        hit = _hit(json.loads(text))
        if hit.candidates:
            hits.append(hit)
        if len(hits) == _FOUND:
            break
    updated = parse_time(at) if at else None
    old = updated is None or datetime.now(UTC) - updated > OLD_AFTER
    return Found(tuple(hits), updated, old)


def _score(server: dict[str, Any], wanted: list[str]) -> int:
    owner, _, name = str(server.get("name", "")).lower().partition("/")
    title = str(server.get("title") or "").lower()
    score = 0
    for word in wanted:
        score += 6 * (word in owner.split(".")) + 4 * (word in re.split(r"[^a-z0-9]+", name))
        score += 3 * (word in re.split(r"[^a-z0-9]+", title)) + (word in name)
    return score


def _hit(server: dict[str, Any]) -> Hit:
    return Hit(
        id=str(server["name"]),
        title=shown_text(str(server.get("title") or server["name"]))[:100],
        description=shown_text(str(server.get("description") or ""))[:300],
        website=str(server["websiteUrl"])[:500] if server.get("websiteUrl") else None,
        candidates=tuple(item.candidate for item in paste.from_registry(server, "registry")),
    )


def items(home: Home, id_: str) -> list[Item]:
    with _open(home) as conn:
        row = conn.execute("SELECT entry FROM entries WHERE id = ?", (id_,)).fetchone()
    if row is None:
        raise NotFound("entry in the registry")
    return list(paste.from_registry(json.loads(row["entry"]), "registry"))


async def refresh(home: Home, *, transport: httpx.AsyncBaseTransport | None = None) -> int:
    """Brings the copy up to date and returns how many entries it has. What was read is kept page
    by page, so one that was cut off only takes longer the next time. `transport` is for tests."""
    import httpx

    started = now()
    with _open(home) as conn:
        since, cursor = _about(conn, "updated_at"), _about(conn, "cursor")
        if cursor is None:
            conn.execute("INSERT OR REPLACE INTO about VALUES ('started', ?)", (started,))
        else:
            started = _about(conn, "started") or started
        deadline = time.monotonic() + _LONGEST_S
        try:
            async with httpx.AsyncClient(
                transport=transport, timeout=30, follow_redirects=False, base_url=OFFICIAL
            ) as web:
                for _ in range(_MOST_PAGES):
                    params = {"limit": str(_PAGE), "version": "latest"}
                    if cursor:
                        params["cursor"] = cursor
                    if since:
                        params["updated_since"] = since
                    page = await _page(web, params)
                    cursor = (page.get("metadata") or {}).get("nextCursor")
                    _keep(conn, page.get("servers"), cursor)
                    if not cursor:
                        break
                    if time.monotonic() > deadline:
                        raise Refused("The registry takes too long. Try again later.")
        except (httpx.HTTPError, ValueError) as error:
            raise Refused(
                "The registry could not be read, so the search uses the copy from before."
                if conn.execute("SELECT 1 FROM entries LIMIT 1").fetchone()
                else "The registry could not be read. Look at your network, then try again."
            ) from error
        conn.execute("INSERT OR REPLACE INTO about VALUES ('updated_at', ?)", (started,))
        return int(conn.execute("SELECT count(*) FROM entries").fetchone()[0])


async def _page(web: httpx.AsyncClient, params: dict[str, str]) -> dict[str, Any]:
    """The whole list has hundreds of pages, and now and then one of them does not come."""
    import httpx

    for wait in _WAITS_S:
        try:
            return await _read_page(web, params)
        except httpx.TransportError:
            await asyncio.sleep(wait)
    return await _read_page(web, params)


async def _read_page(web: httpx.AsyncClient, params: dict[str, str]) -> dict[str, Any]:
    data = bytearray()
    async with web.stream("GET", "/v0.1/servers", params=params) as answer:
        if answer.status_code != 200:
            raise ValueError("not a page of the registry")
        async for chunk in answer.aiter_bytes():
            data += chunk
            if len(data) > _PAGE_BYTES:
                raise ValueError("this page is too long")
    page = json.loads(data)
    if not isinstance(page, dict) or not isinstance(page.get("servers"), list):
        raise ValueError("not a page of the registry")
    return page


def _keep(conn: sqlite3.Connection, servers: Any, cursor: str | None) -> None:
    conn.execute("BEGIN IMMEDIATE")
    for entry in servers if isinstance(servers, list) else []:
        server = entry.get("server") if isinstance(entry, dict) else None
        if not isinstance(server, dict) or not isinstance(server.get("name"), str):
            continue
        server = paste.whole(server)
        meta = (entry.get("_meta") or {}).get(_META) or {}
        kept = {
            k: server[k]
            for k in (
                "name",
                "title",
                "description",
                "version",
                "websiteUrl",
                "remotes",
                "packages",
            )
            if k in server
        }
        text = json.dumps(kept)
        if meta.get("status") != "active" or meta.get("isLatest") is False:
            if meta.get("status") == "deleted" or meta.get("status") == "deprecated":
                conn.execute("DELETE FROM entries WHERE id = ?", (server["name"],))
            continue
        if len(text) > _ENTRY_CHARS:
            continue
        words = " ".join(str(kept.get(k) or "") for k in ("name", "title", "description")).lower()
        conn.execute(
            "INSERT OR REPLACE INTO entries(id, words, entry) VALUES (?,?,?)",
            (server["name"], words, text),
        )
    if cursor:
        conn.execute("INSERT OR REPLACE INTO about VALUES ('cursor', ?)", (cursor,))
    else:
        conn.execute("DELETE FROM about WHERE key = 'cursor'")
    conn.execute("COMMIT")
