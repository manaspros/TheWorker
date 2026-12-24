"""Random ids spelled with the letters a to p, so that no id can contain digits."""

from __future__ import annotations

import hashlib
import secrets

_LETTERS = "abcdefghijklmnop"


def _spell(raw: bytes) -> str:
    return "".join(_LETTERS[b >> 4] + _LETTERS[b & 15] for b in raw)


def new(prefix: str) -> str:
    """`new("sk")` -> `sk_` and 16 letters."""
    return f"{prefix}_{_spell(secrets.token_bytes(8))}"


def handle_for(public_key: str) -> str:
    return f"agent-{_spell(hashlib.sha256(public_key.encode()).digest()[:4])}"
