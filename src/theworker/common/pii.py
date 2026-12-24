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
_TWELVE = re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)")
_OTP_WORD = r"(?:\botp\b|one[- ]time pass(?:word|code)|ओटीपी|ओ\.टी\.पी)"
_OTP = re.compile(
    rf"{_OTP_WORD}\D{{0,40}}\d{{4,8}}(?!\d)|(?<!\d)\d{{4,8}}\D{{0,20}}{_OTP_WORD}", re.I
)
_AADHAAR_WORD = re.compile(r"aadha+r|आधार", re.I)


def _digits(text: str) -> str:
    """Fold Devanagari and full-width digits to ASCII so they cannot slip past."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)


def verhoeff_ok(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def scan(text: str) -> list[str]:
    """Codes for what was found. Never returns the matched value."""
    folded = _digits(text)
    found: list[str] = []
    for match in _TWELVE.finditer(folded):
        number = re.sub(r"\D", "", match.group())
        if verhoeff_ok(number) or _AADHAAR_WORD.search(folded):
            found.append("AADHAAR_LIKE")
            break
    if _OTP.search(folded):
        found.append("OTP_LIKE")
    return found
