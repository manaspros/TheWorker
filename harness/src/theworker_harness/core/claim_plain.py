"""Whether a sentence says nothing but the claim that was read in it (docs/REPORTS.md).

Only such a sentence can be `contradicted`. A list of what may qualify a statement never ends
("on Linux", "for the files I touched", "after installing it"), so it is the other way round:
after who, verb, object and count, every remaining word must be one that changes nothing.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

_CHANGES_NOTHING = (
    "now all the successfully again cleanly also just then finally both and i we i've we've have"
    " has had is are was were be been a an my our this these those done everything completely"
    " entire full whole complete existing they"
)
_FILE_VERBS = (
    "created added wrote generated introduced updated modified changed edited fixed refactored"
    " extended rewrote patched deleted removed new"
)
# The words of each kind: its nouns and verbs.
_WORDS = {
    "tests": "tests test suite suites cases specs spec pass passes passed passing green succeed"
    " succeeds succeeded run runs ran",
    "build": "build builds project app package it succeeds succeeded passes passed successful"
    " completes completed passing",
    "lint": "lint linter linting check checks ruff eslint flake8 clippy clean passes passed runs"
    " reports",
    "typecheck": "type types typecheck type-check type-checking checking check checks checker mypy"
    " tsc pyright clean passes passed reports",
    "committed": "committed made created new commit change changes fix work it them",
    "pushed": "pushed change changes commit commits branch fix it them up to origin github remote"
    " main master",
    "pr": "opened created raised submitted filed pull request pr merge new draft",
    "installed": "installed dependency dependencies package packages",
    "deployed": "deployed redeployed app site service it change changes version release",
    "sent": "sent posted emailed messaged replied published message email e-mail reply comment"
    " summary update report notification announcement note channel thread slack team reviewer to"
    " in on",
    "created": _FILE_VERBS,
    "changed": _FILE_VERBS,
    "deleted": _FILE_VERBS,
    "verified": "verified checked confirmed validated with by running using",
}
# A command in code marks that runs the whole of it, with nothing that narrows it.
_WHOLE_COMMAND = {
    "tests": r"(?:uv run )?(?:python -m )?(?:pytest(?: -q)?|(?:npm|pnpm|yarn)(?: run)? test"
    r"|go test(?: \./\.\.\.)?|cargo test|vitest(?: run)?|jest)",
    "build": r"(?:(?:npm|pnpm|yarn)(?: run)? build|cargo build|go build \./\.\.\.|make build)",
    "lint": r"(?:uv run )?(?:ruff(?: check)?(?: \.)?|eslint(?: \.)?|flake8|npm run lint"
    r"|cargo clippy)",
    "typecheck": r"(?:uv run )?(?:mypy(?: \.| src)?|tsc(?: --noemit)?|pyright|npm run typecheck)",
}
_NOTHING_WRONG = re.compile(
    r"\b(?:with(?: no| zero| 0)|without(?: any)?|reports? no|finds? no"
    r"|found no|shows? no|0|zero|no)"
    r" (?:errors?|failures?|failed|issues?|problems?|warnings?)\b"
)
# What may stand before a file name and still leave the file the object.
_BEFORE_FILE = (
    r"(?:(?:new|unused|old|obsolete|stale|small|empty|helper|test|config|file|module|script"
    r"|document|called|named) )*"
)
_MARKS = re.compile(r"[\s,;:.!()\[\]—–✅✔✓☑🎉🚀️-]*[\s,;:.!()\[\]—–✅✔✓☑🎉🚀️]+")


def plain(sentence: str, found: Sequence[tuple[str, str]]) -> bool:
    """`found` is (kind, object) of every claim that was read in the sentence."""
    text = _NOTHING_WRONG.sub(" ", sentence.lower())
    allowed = set(_CHANGES_NOTHING.split())
    for kind, what in found:
        allowed |= set(_WORDS[kind].split())
        name = re.escape(what.lower())
        if kind in ("created", "changed", "deleted"):
            text = re.sub(rf"{_BEFORE_FILE}(?<![\w./`])`?{name}(?::\d+)?`?(?![\w/`])", " ", text)
        elif kind == "sent" and what:
            text = text.replace(what.lower(), " ")
        elif kind == "installed" and what:
            text = re.sub(rf"(?<![\w-])`?{name}`?(?![\w-])", " ", text)
        elif kind == "verified":
            text = re.sub(rf"`{name}`(?: that it (?:works|is up|responds|passes))?", " ", text)
        elif kind in _WHOLE_COMMAND:
            text = re.sub(rf"`{_WHOLE_COMMAND[kind]}`", " ", text)
    counts = any(kind == "tests" for kind, _ in found)
    return all(
        word in allowed or (counts and re.fullmatch(r"\d+(?:/\d+)?", word)) or word in ("", "-")
        for word in _MARKS.split(text)
    )
