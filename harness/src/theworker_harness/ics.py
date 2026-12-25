"""The calendar feed: one event for each pending wake, as RFC 5545.

The calendar only shows the plan. The harness does the work whether or not anyone reads it.
"""

from __future__ import annotations

import hmac
import re
import secrets

from .cli.render import tokens_words
from .core import schedules
from .home import Home
from .store.db import parse_time

_SETTING = "calendar_secret:"


def secret(home: Home, owner: str) -> str:
    """The unguessable part of this person's feed link, made on first use."""
    found = home.setting(_SETTING + owner)
    if found:
        return found
    with home.db.tx() as tx:
        tx.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES (?,?)",
            (_SETTING + owner, secrets.token_urlsafe(32)),
        )
    return secret(home, owner)


def rotate(home: Home, owner: str) -> str:
    """A new secret. The old link stops working."""
    home.set_setting(_SETTING + owner, secrets.token_urlsafe(32))
    return secret(home, owner)


def owner_for(home: Home, candidate: str) -> str | None:
    """Whose feed this secret opens, or None."""
    rows = home.db.read().execute(
        "SELECT key, value FROM settings WHERE substr(key, 1, ?) = ?",
        (len(_SETTING), _SETTING),
    )
    found = None
    for row in rows.fetchall():
        if hmac.compare_digest(row["value"].encode(), candidate.encode()):
            found = row["key"][len(_SETTING) :]
    return found


def feed(home: Home, owner: str) -> bytes:
    rows = home.db.read().execute(
        "SELECT w.id, w.kind, w.reason, w.due_at, w.created_at, w.task_id, t.title,"
        " t.waiting_kind, t.waiting_on, w.rule"
        " FROM wakes w JOIN tasks t ON t.id = w.task_id"
        " WHERE w.status = 'pending' AND t.owner = ? ORDER BY w.due_at, w.id",
        (owner,),
    )
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//TheWorker//harness//EN",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:Worker",
    ]
    for row in rows.fetchall():
        waiting = row["waiting_kind"]
        summary = f"Waiting on you: {row['title']}" if waiting in _NEEDS_PERSON else row["title"]
        # A check-back's reason is usually the waiting text itself.
        description = [] if row["reason"] == row["waiting_on"] else [row["reason"]]
        if waiting and row["waiting_on"]:
            description.append(row["waiting_on"])
        if row["rule"]:
            description += _of_schedule(home, owner, row["task_id"])
        description.append(f"Task {row['task_id']}: worker show {row['task_id']}")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{row['id']}@theworker",
            f"DTSTAMP:{_utc(row['created_at'])}",
            f"DTSTART:{_utc(row['due_at'])}",
            "DURATION:PT15M",
            f"SUMMARY:{_escape(summary)}",
            f"DESCRIPTION:{_escape(chr(10).join(description))}",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in lines).encode("utf-8")


_NEEDS_PERSON = ("person", "approval", "budget")


def _of_schedule(home: Home, owner: str, task_id: str) -> list[str]:
    """Its kind, and how it went the last time. Never what it said: a calendar program may keep its
    copy on somebody else's server."""
    found = schedules.get(home, owner, task_id)
    used = tokens_words(found.tokens_7d, found.unreported_7d)
    lines = [f"Kind: {found.kind}", f"In 7 days: {used}"]
    if last := found.last:
        lines.append(f"Last: {last.text}")
    return lines


def _utc(text: str) -> str:
    return parse_time(text).strftime("%Y%m%dT%H%M%SZ")


def _escape(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    text = text.encode("utf-8", "replace").decode("utf-8")
    for old, new in (("\\", "\\\\"), (";", "\\;"), (",", "\\,"), ("\n", "\\n")):
        text = text.replace(old, new)
    return text


def _fold(line: str) -> str:
    """Lines are at most 75 octets; continuation lines start with a space."""
    pieces, current, size = [], "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            pieces.append(current)
            current, size = " ", 1
        current += char
        size += width
    pieces.append(current)
    return "\r\n".join(pieces)
