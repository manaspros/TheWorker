"""What the readers of the two forms share."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..context.record import Record
from ..store.db import parse_time


class CannotRead(Exception):
    """The text is safe to show."""

    def __init__(self, whose: str, version: str | None = None) -> None:
        which = f" ({version[:40]})" if version else ""
        super().__init__(f"I cannot read this version of {whose}'s session files{which}.")


@dataclass(frozen=True)
class Found:
    record: Record
    folders: set[str]  # where it worked
    version: str | None


def whole_lines(path: Path) -> Iterator[bytes]:
    """The session may be writing now, so the last line counts only if it has its end."""
    with path.open("rb") as file:
        for line in file:
            if line.endswith(b"\n") and line.strip():
                yield line


def parsed(line: bytes) -> dict[str, Any] | None:
    try:
        found = json.loads(line)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def when(record: dict[str, Any]) -> datetime | None:
    try:
        return parse_time(record["timestamp"])
    except (KeyError, TypeError, ValueError):
        return None


def words(content: object) -> str:
    """The text of a list of parts, or of a plain text. Pictures and files are left out."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = [p.get("text") for p in content if isinstance(p, dict)]
    return "\n".join(p for p in parts if isinstance(p, str))
