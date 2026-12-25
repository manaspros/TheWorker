"""Makes room in a conversation that has reached its limit, without asking the model.

Only the bulk of old, large search and read results goes. Each is replaced, in its place, by the
lines that later steps used and by the ID of the stored full text. Everything else stays word for
word: what people wrote, answers, calls, writes and their results, errors, notes, skills, small
results and the newest steps.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .ledger import Cut, Session
from .look import look_tools
from .messages import Message, ToolCall, ToolResult, message_tokens, tokens
from .search import COMMON

REMOVABLE = frozenset({*(tool.name for tool in look_tools()), "recall"})
LARGE_CHARS = 2_000  # a smaller result always stays
ENOUGH = 1 / 3
_FULL = 0.9  # of the window: what comes next may no longer fit, so any room is worth it
_LINES = 8
_CHARS = 1_200
_RARE = 3  # a word on more lines than this does not tell which one was used
_POINTING = 20  # a search with more matches than this points at nothing

# Finds the lines a file has now, or None if it is gone.
Now = Callable[[str], Sequence[str] | None]
# Stores a full text and returns its ID, or None where the model could not ask for it.
Store = Callable[[ToolCall, str], str | None]


@dataclass(frozen=True)
class _Line:
    path: str
    number: int  # 0 for a line that is not from a file
    text: str


def make_room(
    session: Session, limit: int, store: Store, now: Now, window: int | None = None
) -> Cut | None:
    """Rebuild the view once if it has reached `limit` and enough of it can go.

    Enough is a third of what is there, so that the next rebuild is far away: each one makes the
    provider read the rest of the conversation again at the full price. When what must stay has
    outgrown the limit, the conversation is therefore allowed to grow beyond it, up to the model's
    `window`. The newest quarter stays whole, unless that would leave the conversation more than
    half full.
    """
    size = session.size()
    if size < limit:
        return None
    full = window is not None and size >= window * _FULL
    enough = 0 if full else size * ENOUGH
    # Without this most calls beyond the limit would plan a rebuild only to drop it again.
    bulk = sum(tokens(session.view[i].results[j].text) for i, j in _old_bulk(session, 0))
    if session.ratio * bulk < enough:
        return None
    best: dict[tuple[int, int], str] = {}
    saved = 0.0
    for share in (4, 0):
        best = _shortened(session, limit // share if share else 0, now)
        saved = session.ratio * sum(
            tokens(session.view[i].results[j].text) - tokens(text + _REST) - 20
            for (i, j), text in best.items()
        )
        if size - saved <= limit / 2:
            break
    if saved <= 0 or saved < enough:
        return None
    texts = {}
    for (i, j), text in best.items():
        call, result = _call_of(session.view, i, j), session.view[i].results[j]
        blob = store(call, result.text)
        again = f"The full text as it was: recall, id {blob}." if blob else "Look again for them."
        texts[i, j] = f"{text}\n({_REST} {again})"
    return session.rewrite(texts)


_REST = "Its other lines were left out here to make room."


def _shortened(session: Session, newest: int, now: Now) -> dict[tuple[int, int], str]:
    """New texts for the large results that are older than the `newest` tokens."""
    view, later = session.view, _Later(session.view)
    return {
        (i, j): _excerpt(_call_of(view, i, j), view[i].results[j], later.than(i, j), now)
        for i, j in _old_bulk(session, newest)
    }


def _old_bulk(session: Session, newest: int) -> list[tuple[int, int]]:
    view = session.view
    found = []
    behind = 0.0
    for i in range(len(view) - 1, -1, -1):
        behind += session.ratio * message_tokens(view[i])
        # The model has not seen the results at the end yet.
        if behind <= newest or i == len(view) - 1:
            continue
        for j, result in enumerate(view[i].results):
            large = len(result.text) > LARGE_CHARS and result.ok
            if large and _call_of(view, i, j).name in REMOVABLE:
                found.append((i, j))
    return found


def _call_of(view: Sequence[Message], i: int, j: int) -> ToolCall:
    return next(c for c in view[i - 1].calls if c.id == view[i].results[j].call_id)


@dataclass(frozen=True)
class _Use:
    said: set[str]  # words of the agent: its answers and what it put into calls
    asked: set[str]  # words of the person
    hits: set[tuple[str, int]]  # lines that a search pointed at
    quoted: set[str]  # whole lines the agent wrote again, as in an edit


class _Later:
    """What was said and done from the question behind a result to the end."""

    def __init__(self, view: Sequence[Message]) -> None:
        self._view = view
        self._said = [
            [m.text, *(text for call in m.calls for text in _texts(call.input))]
            if m.role == "agent"
            else []
            for m in view
        ]
        self._words = [_words(said) for said in self._said]
        self._hits: list[tuple[int, int, set[tuple[str, int]]]] = []
        for i, message in enumerate(view):
            for j, result in enumerate(message.results):
                if _call_of(view, i, j).name == "search_text":
                    found = {(at.path, at.number) for at in _parse(result.text) if at.number}
                    if len(found) <= _POINTING:
                        self._hits.append((i, j, found))

    def than(self, i: int, j: int) -> _Use:
        asked = next((n for n in range(i, -1, -1) if self._view[n].role == "person"), 0)
        return _Use(
            set().union(*self._words[asked:]),
            _words(m.text for m in self._view[asked:] if m.role == "person"),
            set().union(*(h for n, k, h in self._hits if n >= asked and (n, k) != (i, j))),
            {line.strip() for said in self._said[asked:] for t in said for line in t.split("\n")},
        )


def _excerpt(call: ToolCall, result: ToolResult, later: _Use, now: Now) -> str:
    lines = _parse(result.text)
    on = [_words([line.text]) for line in lines]
    count = Counter(word for words in on for word in words)
    weight: dict[int, int] = {}
    for at, line in enumerate(lines):
        rare = {word for word in on[at] if count[word] <= _RARE}
        score = 2 * len(rare & later.said) + len(rare & later.asked)
        score += 3 * ((line.path, line.number) in later.hits)
        score += 3 * (len(line.text.strip()) > 8 and line.text.strip() in later.quoted)
        if score:
            weight[at] = score
    kept: set[int] = set()
    room = _CHARS
    for at in sorted(weight, key=lambda at: (-weight[at], at))[:_LINES]:
        more = {at, *_around(lines, at)} - kept
        needs = sum(len(lines[n].text) + 8 for n in more)
        if needs <= room:
            room -= needs
            kept |= more
    shown = _show([lines[n] for n in sorted(kept)], named=call.name == "read_file")
    what = _what(call, result)
    changed = sorted(p for p in {line.path for line in lines} if p and _changed(p, lines, now))
    if changed:
        named = ", ".join(changed[:3]) + (f" and {len(changed) - 3} more" if changed[3:] else "")
        what += f" Changed since then: {named}. Look again before you rely on it."
    return f"({what}{' Lines used later:' if shown else ''})" + "".join(f"\n{s}" for s in shown)


def _what(call: ToolCall, result: ToolResult) -> str:
    first = result.text.split("\n", 1)[0]
    if call.name == "read_file" and _HEAD.match(first):
        return f"This showed {first.split('. Continue')[0]}."
    if call.name == "search_text":
        return "This showed the lines that matched."
    return f"This showed {len(result.text):,} characters."


def _around(lines: Sequence[_Line], at: int) -> Iterable[int]:
    """The lines a line is nested in that name something, such as the function it belongs to."""
    depth = _depth(lines[at].text)
    for n in range(at - 1, -1, -1):
        if depth == 0 or lines[n].path != lines[at].path:
            return
        if lines[n].text.strip() and _depth(lines[n].text) < depth:
            depth = _depth(lines[n].text)
            if not _STEERS.match(lines[n].text):
                yield n


_STEERS = re.compile(r"\s*(?:}\s*)?(?:for|if|elif|else|while|with|try|except|switch|case)\b")


def _depth(text: str) -> int:
    return len(text) - len(text.lstrip())


def _show(lines: Sequence[_Line], *, named: bool) -> list[str]:
    out, path = [], ""
    for line in lines:
        if line.path != path and not named:
            path = line.path
            out.append(path)
        out.append(f"{line.number}\t{line.text}" if line.number else line.text)
    return out


def _changed(path: str, lines: Sequence[_Line], now: Now) -> bool:
    there = now(path)
    if there is None:
        return True
    return any(
        line.number > len(there) or line.text.strip("…") not in there[line.number - 1]
        for line in lines
        if line.path == path
    )


_HEAD = re.compile(r"(.+), lines \d+-\d+ of \d+(?:\. Continue with start=\d+)?$")
_NUMBERED = re.compile(r"(\d+)\t(.*)")


def _parse(text: str) -> list[_Line]:
    """Lines as `search_text` and `read_file` print them. Other text gives lines without numbers."""
    given = text.split("\n")
    lines: list[_Line] = []
    path = ""
    for at, line in enumerate(given):
        if path and (numbered := _NUMBERED.match(line)):
            lines.append(_Line(path, int(numbered[1]), numbered[2]))
        elif head := _HEAD.match(line):
            path = head[1]
        elif at + 1 < len(given) and _NUMBERED.match(given[at + 1]):
            path = line
        elif line.strip():
            lines.append(_Line("", 0, line))
    return lines


def _words(texts: Iterable[str]) -> set[str]:
    """Names, numbers and other words that can tell one line from another."""
    found = {word.casefold() for text in texts for word in _WORD.findall(text)}
    return {w for w in found if (len(w) > 2 and w not in COMMON) or any(map(str.isdigit, w))}


# Marks (as in Hindi) are not \w, so a word is what stands between spaces and punctuation.
_WORD = re.compile(r"[^\s!-,./:-@\[-^`{-~“”‘’।]+")


def _texts(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for part in value.values():
            yield from _texts(part)
    elif isinstance(value, Sequence):
        for part in value:
            yield from _texts(part)
