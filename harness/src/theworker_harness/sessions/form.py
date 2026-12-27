"""What the readers of the two forms share."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..context.record import Record
from ..store.db import parse_time

_VERSION = re.compile(r"[\w.+-]{1,40}")
_HALF = re.compile(rb"\\u[dD][89a-fA-F]")  # of a character, which alone cannot be written down
# What a file in an unexpected form can bring about. These files are not ours.
BROKEN = (
    ArithmeticError,
    AttributeError,
    LookupError,
    OSError,
    RecursionError,
    TypeError,
    ValueError,
)


class CannotRead(Exception):
    """The text is safe to show."""

    def __init__(self, whose: str, version: str | None = None) -> None:
        known = version is not None and _VERSION.fullmatch(version)  # it comes out of the file
        which = f" ({version})" if known else ""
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
        if _HALF.search(line):
            whole = json.dumps(found, ensure_ascii=False).encode("utf-8", "replace")
            found = json.loads(whole)
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


def when(record: dict[str, Any]) -> datetime | None:
    try:
        return parse_time(record["timestamp"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def words(content: object) -> str:
    """The text of a list of parts, or of a plain text. Pictures and files are left out."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = [p.get("text") for p in content if isinstance(p, dict)]
    return "\n".join(p for p in parts if isinstance(p, str))
