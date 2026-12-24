"""Is this the same person's name, across Devanagari and Latin spellings?

PASS only when the names agree up to spelling habits that carry no meaning. FAIL only when they
are plainly different. Everything between is CANNOT_TELL, and the person is asked.
"""

from __future__ import annotations

import re
import unicodedata
from itertools import product

from theworker.contracts import CheckResult

_CONSONANTS = dict(
    zip(
        "कखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसह",
        [
            "k",
            "kh",
            "g",
            "gh",
            "n",
            "ch",
            "chh",
            "j",
            "jh",
            "n",
            "t",
            "th",
            "d",
            "dh",
            "n",
            "t",
            "th",
            "d",
            "dh",
            "n",
            "p",
            "f",
            "b",
            "bh",
            "m",
            "y",
            "r",
            "l",
            "l",
            "v",
            "sh",
            "sh",
            "s",
            "h",
        ],
        strict=True,
    )
)
_VOWELS = dict(
    zip("अआइईउऊऋएऐओऔ", ["a", "a", "i", "i", "u", "u", "ri", "e", "ai", "o", "au"], strict=True)
)
_SIGNS = dict(zip("ािीुूृेैोौ", ["a", "i", "i", "u", "u", "ri", "e", "ai", "o", "au"], strict=True))
_NUKTA, _VIRAMA = "\u093c", "\u094d"
_NASAL = "\u0901\u0902"
_TITLES = frozenset(
    [
        "mr",
        "mrs",
        "ms",
        "miss",
        "dr",
        "shri",
        "sri",
        "smt",
        "shrimati",
        "km",
        "श्री",
        "श्रीमती",
        "सुश्री",
        "डॉ",
        "कु",
    ]
)
# At most this many uncertain vowels are tried both ways in one word.
_MAX_OPTIONAL = 5


def _latin_forms(word: str) -> set[str]:
    """Every likely Latin spelling of one Devanagari word.

    Hindi drops some inherent vowels and the script does not say which: अमरनाथ is Amarnath. Each
    one is tried with and without.
    """
    chars = unicodedata.normalize("NFD", word).replace(_NUKTA, "")
    parts: list[tuple[str, ...]] = []
    optional = 0
    for i, char in enumerate(chars):
        after = chars[i + 1] if i + 1 < len(chars) else ""
        if char in _CONSONANTS:
            parts.append((_CONSONANTS[char],))
            if after in _SIGNS or after == _VIRAMA:
                continue
            if not after:
                # Krishna, Mishra: said aloud after a cluster, silent otherwise.
                if i >= 1 and chars[i - 1] == _VIRAMA:
                    parts.append(("a", ""))
            elif i == 0 or after in _NASAL or optional >= _MAX_OPTIONAL:
                parts.append(("a",))
            else:
                optional += 1
                parts.append(("a", ""))
        elif char in _VOWELS:
            parts.append((_VOWELS[char],))
        elif char in _SIGNS:
            parts.append((_SIGNS[char],))
        elif char in _NASAL:
            parts.append(("n", "m"))
        elif char != _VIRAMA:
            return set()
    return {"".join(choice) for choice in product(*parts)}


def _fold(word: str) -> str:
    """Latin spellings that differ only by habit: Suneeta and Sunita, Kumaar and Kumar."""
    for a, b in (("aa", "a"), ("ee", "i"), ("oo", "u"), ("ph", "f"), ("w", "v")):
        word = word.replace(a, b)
    return word


def _loose(word: str) -> str:
    """Differences that often mean nothing and sometimes mean another person."""
    for a, b in (("chh", "ch"), ("sh", "s"), ("z", "j"), ("q", "k"), ("ck", "k"), ("y", "i")):
        word = word.replace(a, b)
    word = re.sub(r"([bcdgjkpt])h", r"\1", word)
    word = re.sub(r"(.)\1+", r"\1", word)
    return word.rstrip("a") or word


def _script(text: str) -> str:
    return "DEVANAGARI" if any("\u0900" <= c <= "\u097f" for c in text) else "OTHER"


def _forms(word: str) -> set[str]:
    if _script(word) == "DEVANAGARI":
        return _latin_forms(word)
    plain = "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))
    return {_fold(plain)} if plain.isascii() and plain.isalpha() else set()


def _words(name: str) -> list[str]:
    text = unicodedata.normalize("NFC", name).casefold()
    return [w for w in re.split(r"[\s.,'’-]+", text) if w and w not in _TITLES]


def _close(a: set[str], b: set[str]) -> bool:
    """Could be the same word: an initial, a loose spelling, or one letter apart."""
    return any(
        (len(x) == 1 and y.startswith(x))
        or (len(y) == 1 and x.startswith(y))
        or _loose(x) == _loose(y)
        or _one_apart(x, y)
        for x in a
        for y in b
    )


def _one_apart(a: str, b: str) -> bool:
    if len(a) > len(b):
        a, b = b, a
    if len(b) - len(a) > 1 or len(a) < 3:
        return False
    i = next((n for n, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), len(a))
    return a[i:] == b[i + 1 :] if len(a) < len(b) else a[i + 1 :] == b[i + 1 :]


def match(a: str, b: str) -> CheckResult:
    left, right = [_forms(w) for w in _words(a)], [_forms(w) for w in _words(b)]
    if not left or not right or not all(left) or not all(right):
        return CheckResult.CANNOT_TELL
    if len(left) > len(right):
        left, right = right, left
    spare = list(right)
    exact = 0
    pending: list[set[str]] = []
    for word in left:
        found = next((w for w in spare if w & word), None)
        if found is None:
            pending.append(word)
        else:
            spare.remove(found)
            exact += 1
    if not pending and not spare:
        # Across scripts, long and short vowels cannot be told apart. Within one script they can,
        # and कमल is not कमाल.
        same = _script(a) != _script(b) or sorted(_words(a)) == sorted(_words(b))
        return CheckResult.PASS if same else CheckResult.CANNOT_TELL
    joined = {"".join(p) for p in product(*map(_few, left))}
    if joined & {"".join(p) for p in product(*map(_few, right))}:
        return CheckResult.CANNOT_TELL
    for word in pending:
        near = next((w for w in spare if _close(w, word)), None)
        if near is None:
            return CheckResult.FAIL
        spare.remove(near)
    # What is left over is a middle or family name that one paper leaves out.
    return CheckResult.CANNOT_TELL


def _few(forms: set[str]) -> list[str]:
    return sorted(forms)[:4]
