"""Text for a person to judge: nothing in it may hide or reorder what it says."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable

# Letters, marks and signs by their category, but fonts show nothing for them, or a blank: fillers
# and joiners, variation selectors, and the empty Braille pattern.
_BLANK = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0"
    "\U00016fe4\U0001d159\U000e0100-\U000e01ef]"
)


def shown_text(text: str) -> str:
    """Line breaks stay. What cannot be seen is written out."""
    return "".join(c if c == "\n" or not _invisible(c) else _escaped(c) for c in text)


def shown_line(text: str) -> str:
    """As one line, so that a text cannot draw lines of its own."""
    return shown_text(text).replace("\n", "\\n")


def brief(text: object, most: int = 200) -> str:
    """What somebody else wrote, such as a registry or an installer, inside a sentence of ours."""
    line = shown_line(str(text)[: most + 1])
    return line if len(line) <= most else line[:most] + "..."


def some(names: Iterable[object], most: int = 10) -> str:
    """The same for a list of names."""
    known = [str(name) for name in names]
    said = ", ".join(brief(name, 60) for name in known[:most])
    return said + (f" and {len(known) - most} more" if len(known) > most else "")


def _invisible(char: str) -> bool:
    kind = unicodedata.category(char)
    if kind[0] == "C" or kind in ("Zl", "Zp") or (kind == "Zs" and char != " "):
        return True
    return _BLANK.match(char) is not None


def _escaped(char: str) -> str:
    return json.dumps(char)[1:-1]
