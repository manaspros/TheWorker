"""Core's waiting messages name `worker` commands. The page has buttons for the same things."""

from __future__ import annotations

import re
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
        # The person at this computer is called "You".
        (r' `worker schedule add "goal" --run CMD` makes a job\.', ""),
        (r"\bYou has to sign in", "You have to sign in"),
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
        (rf"When that is done, run `worker wake {_ID}`\.", "When that is done, press Run now."),
        (
            r"See `worker doctor`( to see what is missing)?\.",
            "The Engines page says what is missing.",
        ),
    )
]
_LIMIT_OF = re.compile(rf"`worker limits ({_ID}) ")


def for_page(value: Any) -> Any:
    """The same data with every such command said as what to do in the page."""
    if isinstance(value, str):
        for pattern, said in _REWRITES:
            value = pattern.sub(said, value)
        return value
    if isinstance(value, dict):
        return {key: for_page(item) for key, item in value.items()}
    if isinstance(value, list):
        return [for_page(item) for item in value]
    return value


def limit_task(waiting_on: str | None) -> str | None:
    """The start of the id of the task whose limit stopped this one, if the message names one."""
    found = _LIMIT_OF.search(waiting_on or "")
    return found[1] if found else None
