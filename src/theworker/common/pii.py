"""Refuse what must never be stored: Aadhaar-shaped numbers and one-time passwords."""

from __future__ import annotations

import re
import unicodedata

_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_GAP = r"[\s.,:;/|_\-]{0,3}"
_AADHAAR_WORD = re.compile(r"aadha+r|आधार", re.I)
_GROUPED = re.compile(rf"(?<!\d)[2-9]\d{{3}}{_GAP}\d{{4}}{_GAP}\d{{4}}(?!\d)")
_ONE_BY_ONE = re.compile(r"(?<!\d)[2-9](?:[\s.,:;/|_\-]{1,3}\d){11}(?!\d)")
# Only beside the word Aadhaar: elsewhere, an amount next to a date would match.
_ANY_TWELVE = re.compile(rf"(?<!\d)[2-9](?:{_GAP}\d){{11}}(?!\d)")
_OTP_WORD = r"(?:\botp\b|one[- ]time pass(?:word|code)|ओटीपी|ओ\.टी\.पी)"
_CODE = rf"\d(?:{_GAP}\d){{3,7}}"
_OTP = re.compile(rf"{_OTP_WORD}\D{{0,40}}{_CODE}(?!\d)|(?<!\d){_CODE}\D{{0,20}}{_OTP_WORD}", re.I)


def _fold(text: str) -> str:
    """One spelling for every digit and dash, and nothing invisible in between."""
    out: list[str] = []
    for c in text:
        kind = unicodedata.category(c)
        if kind == "Cf":
            continue
        out.append("-" if kind == "Pd" else str(unicodedata.digit(c)) if c.isdigit() else c)
    return "".join(out)


def verhoeff_ok(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def scan(text: str) -> list[str]:
    """Codes for what was found. Never returns the matched value."""
    folded = _fold(text)
    found: list[str] = []
    named = _AADHAAR_WORD.search(folded) is not None
    shaped = (*_GROUPED.finditer(folded), *_ONE_BY_ONE.finditer(folded))
    if (named and _ANY_TWELVE.search(folded)) or any(
        verhoeff_ok(re.sub(r"\D", "", match.group())) for match in shaped
    ):
        found.append("AADHAAR_LIKE")
    if _OTP.search(folded):
        found.append("OTP_LIKE")
    return found
