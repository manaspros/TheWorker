"""Core's sentences name `worker` commands. The page has buttons for the same things.

Only a sentence that TheWorker wrote is changed, and each function here names the fields that hold
one. Everything else reaches the page as it is stored: what a person says yes to is exactly what
runs, so a program, its arguments, a command, a path or a digest is never touched, and neither are
the words of an agent, a service or a program. Some of our sentences quote such words. A caller
gives those as `theirs`, and they stay as they are inside the sentence too.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from typing import Any

_ID = r"[\w-]+"
_REWRITES = [
    (re.compile(pattern), said)
    for pattern, said in (
        (
            rf'Run `worker answer {_ID} "your advice"` to let it go on, or `worker cancel {_ID}`\.',
            "Answer with advice to let it go on, or cancel it.",
        ),
        (rf"Run `worker cancel {_ID}`\.", "Cancel it below."),
        (
            rf"Answer to let it ask again, or run `worker cancel {_ID}`\.",
            "Answer to let it ask again, or cancel it.",
        ),
        # Schedules.
        (
            rf"It runs only after `worker approve {_ID}`\.",
            "It runs only after you say yes on the Schedules page.",
        ),
        (
            rf"`worker schedule resume {_ID}` starts it again\.",
            "Resume it on the Schedules page to start it again.",
        ),
        (rf"A change waits for your yes: `worker approve {_ID}`\.", "A change waits for your yes."),
        (rf"`worker approve {_ID}` does\.", "Say yes on the Schedules page to start it."),
        (
            rf"`worker approve {_ID}` or `worker deny {_ID}` it first\.",
            "Say yes or no to it first.",
        ),
        (rf"Finish it, or `worker cancel {_ID}`\.", "Finish it, or cancel it."),
        (rf" ?\(?`worker show {_ID}`\)?", ""),
        (rf" `worker schedule history {_ID}` shows them\.", " Its history shows them."),
        (r"`worker schedule` lists them\.", "The Schedules page lists them."),
        (r"`worker doctor` shows how it is set up", "the Engines page shows how it is set up"),
        (
            rf"Look at what changed, then `worker accept {_ID}`\. Or put the file back and"
            rf" `worker wake {_ID}`\.",
            "Look at what changed, then accept it, or put the file back and press Run now.",
        ),
        # The week's forecast.
        (r" \(`worker schedule suggest`\)", " (see Schedules)"),
        (
            rf": `worker schedule edit {_ID} --if-changed FILES`\.",
            " (edit it on the Schedules page).",
        ),
        (rf" \(`worker models`, `worker show {_ID}`\)", ""),
        (rf": `worker schedule pause {_ID}`\.", ", on the Schedules page."),
        # Names that mean the same.
        (
            rf": `worker names yes {_ID}`\. To see them: `worker names`\.",
            ". See the Search page.",
        ),
        (rf" To take it back: `worker names undo {_ID}`\.", " The Search page can take it back."),
        (r' `worker schedule add "goal" --run CMD` makes a job\.', ""),
        (
            rf"Run `worker limits {_ID} --max-tokens none` to remove the limit and go on\.",
            "Remove the token limit to go on.",
        ),
        (
            rf"Run `worker limits {_ID} --max-tokens N` with a higher N, or none, to go on\.",
            "Raise or remove the token limit to go on.",
        ),
        (
            rf"Run `worker limits {_ID} --max-usd none` to remove the limit and go on\.",
            "Remove the money limit to go on.",
        ),
        (
            rf"Run `worker limits {_ID} --max-usd AMOUNT` with a higher amount, or none,"
            r" to go on\.",
            "Raise or remove the money limit to go on.",
        ),
        (
            rf"To accept the change, run `worker accept {_ID}`\. Or restore the files and run"
            rf" `worker wake {_ID}`\.",
            "Accept the change, or restore the files and press Run now.",
        ),
        (
            rf'If you agree, tell it yourself: `worker answer {_ID} "your words"`',
            "If you agree, tell it yourself, in its own task.",
        ),
        (rf"When that is done, run `worker wake {_ID}`\.", "When that is done, press Run now."),
        (
            r"(See|Run) `worker doctor`( to see what is missing)?\.",
            "The Engines page says what is missing.",
        ),
    )
]
_ANY = re.compile("|".join(f"(?:{pattern.pattern})" for pattern, _ in _REWRITES))
_LIMIT_OF = re.compile(rf"`worker limits ({_ID}) ")


Row = dict[str, Any]
Theirs = Callable[[], Collection[str]]  # asked only if there is something to change

# Events whose data holds a sentence of ours, and where.
_SAYS = {
    "task.waiting": ("text", "reason"),
    "task.closed": ("reason",),
    "reminder": ("text",),
    "recheck": ("why",),
    "notice": ("text",),
}


def _nothing() -> Collection[str]:
    return ()


def for_page(text: str, theirs: Theirs = _nothing) -> str:
    """One sentence of ours, with its commands said as what to do in the page."""
    if not _ANY.search(text):
        return text
    kept = {form for one in theirs() for form in (one, repr(one)[1:-1]) if _ANY.search(form)}
    if not kept:
        return _rewritten(text)
    quoted = "|".join(re.escape(one) for one in sorted(kept, key=len, reverse=True))
    parts = re.split(f"({quoted})", text)  # every second part is a quoted one
    return "".join(part if at % 2 else _rewritten(part) for at, part in enumerate(parts))


def _rewritten(text: str) -> str:
    for pattern, said in _REWRITES:
        text = pattern.sub(said, text)
    return text


def error(text: str) -> str:
    """Why core refused. What to do comes last; what it quotes from the request comes before."""
    for pattern, said in _REWRITES:
        found = list(pattern.finditer(text))
        if found and found[-1].end() == len(text):
            return text[: found[-1].start()] + found[-1].expand(said)
    return text


def who_signs_in(text: str) -> str:
    """The person at this computer is called "You"."""
    return re.sub(r"^You has to sign in", "You have to sign in", text)


def call(row: Row) -> Row:
    """A call that waits for somebody."""
    return row | {"detail": _wait("connection", row["detail"], _nothing)}


def card(row: Row) -> Row:
    return row | {"why": who_signs_in(row["why"])}


def task(row: Row, theirs: Theirs) -> Row:
    row = row | {"waiting_on": _wait(row["waiting_kind"], row["waiting_on"], theirs)}
    if row["wake"] is not None:
        row["wake"] = wake(row["wake"], row["waiting_kind"], theirs)
    return row


def wake(row: Row, waiting_kind: str | None, theirs: Theirs) -> Row:
    if row["kind"] == "proposed":  # the agent's own reason
        return row
    return row | {"reason": _wait(waiting_kind, row["reason"], theirs)}


def _wait(kind: str | None, text: str | None, theirs: Theirs) -> str | None:
    if text is None:
        return None
    return who_signs_in(text) if kind == "connection" else for_page(text, theirs)


def in_folder(folder: str) -> str:
    return f" Folder: {folder}" if folder else ""


def event(type_: str, data: Row, theirs: Theirs, *, folders: bool = False) -> Row:
    """`theirs` for its task or chat. `folders`: whether this page shows paths; a hosted one does
    not."""
    if type_ == "message":
        return message(data, theirs)
    if type_ == "notice" and data.get("about") in ("program", "skill"):
        return data  # it shows exactly what was approved
    if type_ == "notice":
        printed, folder = data.get("theirs", ""), str(data.get("folder", ""))
        data = {key: value for key, value in data.items() if key not in ("theirs", "folder")}
        text = for_page(str(data.get("text", "")), lambda: [*theirs(), printed])
        return data | {"text": text + in_folder(folder if folders else "")}
    for key in _SAYS.get(type_, ()):
        agents = key == "reason" and data.get("kind") == "proposed"
        if key in data and not agents:
            data = data | {key: _wait(data.get("on"), data[key], theirs)}
    return data


def message(row: Row, theirs: Theirs) -> Row:
    """Of a chat or a task. In a task ours never name a command, but one holds what a program
    printed."""
    if row.get("role") != "harness" or "<output>" in str(row.get("text")):
        return row
    return row | {"text": for_page(str(row["text"]), theirs)}


def limit_task(waiting_kind: str | None, waiting_on: str | None) -> str | None:
    """The start of the id of the task whose limit stopped this one, if the message names one."""
    found = _LIMIT_OF.search(waiting_on or "") if waiting_kind == "budget" else None
    return found[1] if found else None
