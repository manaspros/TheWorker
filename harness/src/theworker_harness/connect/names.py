"""The name an engine sees for a connection's tool."""

from __future__ import annotations

import hashlib
import re

_LONGEST = 64 - len("mcp__worker__")  # Claude Code puts that in front, and allows 64 in all


def engine_name(connection: str, tool: str) -> str:
    """`<connection>__<tool>`. A name that engines would not take is changed, and marked with a
    hash so that two are hardly ever the same. For those a service makes so: `connections.given`."""
    whole = f"{connection}__{tool}"
    plain = re.sub(r"[^A-Za-z0-9_-]", "_", whole)
    if plain == whole and len(whole) <= _LONGEST:
        return whole
    mark = hashlib.sha256(whole.encode()).hexdigest()[:8]
    return f"{plain[: _LONGEST - 9]}_{mark}"
