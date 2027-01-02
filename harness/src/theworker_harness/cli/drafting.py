"""`worker do --draft`: show the drafted card, take the yes, try the checks."""

from __future__ import annotations

import argparse
import json
import shlex
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .output import USAGE, CliError, say, style

if TYPE_CHECKING:
    from ..core.goals import Card
    from ..home import Home
    from ..types import Contract

_NOT_WITH = (
    ("check", "--check"),
    ("file_check", "--file-check"),
    ("http_check", "--http-check"),
    ("receipt", "--receipt"),
    ("receipt_key", "--receipt-key"),
    ("receipt_field", "--receipt-field"),
    ("protect", "--protect"),
    ("run", "--run"),
    ("every", "--every"),
    ("at", "--at"),
    ("unless_checks_pass", "--unless-checks-pass"),
)


def refuse_first(args: argparse.Namespace) -> None:
    """Before anything costs: who asks, and with what."""
    from ..core import tasks

    tasks.need_person()
    if given := next((flag for name, flag in _NOT_WITH if getattr(args, name, None)), None):
        raise CliError(f"{given} does not go with --draft: the checks are drafted.", USAGE)


def contract(
    home: Home,
    engines: dict[str, Any],
    args: argparse.Namespace,
    workspace: Path,
    goal: str,
    engine: str,
    bot: Any,
) -> Contract | None:
    """The frozen checks after the person's yes. None: no task is to be made, and it was said."""
    import asyncio

    from ..core import contracts, goals, reward
    from ..types import PersonCheck
    from .tasks import by_program

    if engine == "auto":
        ready = [name for name, e in engines.items() if e.probe().available]
        engine = reward.choose(home, args.task_class or "general", ready).engine
    model = args.model or (bot.model if bot and engine == bot.engine else None)
    money = None if args.max_usd is None else round(args.max_usd * 1_000_000)
    say(f"Drafting checks with {engine}. It is asked to read only.")
    try:
        card = asyncio.run(
            goals.draft(
                home,
                home.owner,
                engines,
                goal,
                workspace,
                engine,
                model=model,
                max_microusd=money,
            )
        )
    except goals.NoWorkCheck as error:
        plain = f"worker do {json.dumps(args.goal, ensure_ascii=False)}"
        raise CliError(f"{error}\nThe plain way, where you say if it is done: {plain}") from error

    show(card, workspace)
    if by_program() or not _can_ask():
        say("Nothing was run and no task was made. Run this at a terminal to say yes.")
        return None
    if not _yes():
        say("Nothing was run and no task was made.")
        return None

    work, keep = card.work, card.keep
    eyes = [PersonCheck(question=f"Look yourself: {' / '.join(card.eyes)}")] if card.eyes else []
    # Recorded now: these are the files that the person said yes to.
    frozen = contracts.record(workspace, [*work, *keep, *eyes], card.protect)
    say("Running the checks before any work.")
    results = asyncio.run(contracts.run_now(workspace, [*work, *keep]))
    stop = []
    for at, (check, result) in enumerate(zip([*work, *keep], results, strict=True)):
        if at < len(work) and result.status == "pass":
            stop.append(f"This check passes already, so it cannot show the work: {words(check)}")
        elif at < len(work) and result.status == "error":
            stop.append(f"This check could not run: {words(check)}: {_line(result.detail)}")
        elif at >= len(work) and result.status != "pass":
            said = _line(result.detail)
            stop.append(f"This check fails, and it must pass: {words(check)}: {said}")
    if tampered := contracts.changed(workspace, frozen):
        stop.append(_line(tampered.detail))
    if stop:
        for line in stop:
            say(style(line, "yellow"))
        say("No engine was started and no task was made.")
        return None
    return frozen


def show(card: Card, workspace: Path) -> None:
    say()
    say(style("Drafted checks. They can be wrong or too weak: read them.", "bold"))
    say("Must fail now, and pass when the work is done:")
    for check in card.work:
        say(f"  - {words(check)}")
    if card.keep:
        say("Must pass now, and still pass after:")
        for check in card.keep:
            say(f"  - {words(check)}")
    if card.protect:
        say("These files must not change:")
        for pattern in card.protect:
            say(f"  - {pattern}")
    if card.eyes:
        say("Only you can judge:")
        for question in card.eyes:
            say(f"  - {question}")
    say(f"The commands run in {workspace}, with your rights, only after your yes.")


def words(check: Any) -> str:
    """Everything that will run or be looked for, whole and with nothing hidden."""
    if check.kind == "command":
        return f"the command `{shlex.join(check.argv)}` exits with 0"
    looked = json.dumps(check.contains, ensure_ascii=False)
    text = f" and contains {looked}" if check.contains else ""
    # Text may hold line breaks, which json shows as \n; other hidden signs were refused.
    return f"the file {check.path} exists{text}"


def _line(text: str) -> str:
    from .output import one_line

    return one_line(text, 300)


def _can_ask() -> bool:
    from .signin import interactive

    return interactive()


def _yes() -> bool:
    from .signin import yes

    return yes("Run these checks and start the task?")
