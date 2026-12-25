"""Why a provider would not answer, from what its CLI says.

`down`: no connection, or the server fails. `limited`: a rate or plan limit that ends by itself.
`money`: no credit, or a spending cap. `key`: the key or sign-in is refused.

Only for the error of a run that failed, never for what a model wrote. The texts are those of
https://code.claude.com/docs/en/errors and of `codex-rs/protocol/src/error.rs` (December 2026).
A text that is not known gives None, and the run is then an ordinary failure.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Literal

Why = Literal["down", "limited", "money", "key"]

# The first that matches counts. A spending limit is money, though it is also a limit.
_WORDS: tuple[tuple[Why, str], ...] = (
    (
        "money",
        r"credit balance|out of credits|no credit left|spend(ing)? (cap|limit)|quota exceeded"
        r"|insufficient_quota|usage credits (required|ran out)|(shared|group's) budget",
    ),
    (
        "limited",
        r"(usage|session|weekly|rate) limit|hit your [\w ]{1,30}limit|rate_limit"
        r"|limiting requests|too many requests",
    ),
    (
        "key",
        r"invalid api key|incorrect api key|not logged in|run /login|login expired"
        r"|sign(ed)? in (to another|again)|oauth token|unauthorized"
        r"|authentication (required|cred)|authentication_error|api key was refused",
    ),
    (
        "down",
        r"overloaded|at capacity|capacity is unavailable|high (load|demand)|unable to connect"
        r"|could not connect|can't reach|no internet|connection (refused|failed|dropped|error)"
        r"|stream disconnected|no response from api|internal server error|error sending request"
        r"|service unavailable|bad gateway|server response",
    ),
)
_SAID = [(why, re.compile(words, re.IGNORECASE)) for why, words in _WORDS]
_STATUS = re.compile(r"(?:status|error|http|rejected)\W{0,3}(?:code\W{0,2})?([45]\d\d)\b", re.I)
_UNITS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86_400}
_AT = re.compile(
    r"try again at (?:(\w{3}) (\d{1,2})(?:st|nd|rd|th), (\d{4}) )?(\d{1,2}:\d\d [AP]M)", re.I
)
_IN = re.compile(r"try again in ((?:\d+(?:\.\d+)?\s*(?:ms|[smhd])[a-z]*[ ,]*)+)", re.I)


def by_status(status: object) -> Why | None:
    if status in (401, 403):
        return "key"
    if status == 402:
        return "money"
    if status == 429:
        return "limited"
    if status == 408 or (isinstance(status, int) and 500 <= status <= 599):
        return "down"
    return None


def by_words(text: str) -> Why | None:
    if "content_filter" in text:
        return None  # the server did answer, and will again in the same way
    for why, words in _SAID:
        if words.search(text.replace("\u2019", "'")):
            return why
    found = _STATUS.search(text)
    return by_status(int(found[1])) if found else None


def retry_time(text: str, now: datetime) -> datetime | None:
    """The time in "try again at 3:05 PM", which is this computer's, or in "try again in 20s"."""
    try:
        if found := _AT.search(text):
            month, day, year, clock = found.groups()
            here = now.astimezone()
            date = f"{month} {day} {year}" if month else f"{here:%b %d %Y}"
            return datetime.strptime(f"{date} {clock}", "%b %d %Y %I:%M %p").astimezone()
        if found := _IN.search(text):
            parts = re.findall(r"([\d.]+)\s*(ms|[smhd])", found[1].lower())
            return now + timedelta(seconds=sum(float(n) * _UNITS[unit] for n, unit in parts))
    except (ValueError, OverflowError):
        pass
    return None
