"""Ask about a task without disturbing it."""

from __future__ import annotations

import argparse

from .context import open_home
from .output import OK, USAGE, CliError, clean, say
from .parse import Commands, add
from .tasks import _guarded as guarded


def register(commands: Commands) -> None:
    ask = add(
        commands,
        "ask",
        "Ask about a task while it works. It never hears of it.",
        'worker ask 3f9a "why did you choose port 4117?"',
        "ask:ask",
    )
    ask.add_argument(
        "words",
        nargs="*",
        metavar="TASK QUESTION",
        help="nothing: who is there. A task: how it stands. With a question: an answer",
    )
    rules = add(
        commands,
        "ask-rules",
        "What questions about agents may cost, and whose words may go where.",
        "worker ask-rules --allow openai anthropic",
        "ask:rules",
    )
    how = rules.add_mutually_exclusive_group()
    how.add_argument(
        "--allow",
        nargs=2,
        metavar=("OF", "TO"),
        help="what agents of one provider said may be read by another",
    )
    how.add_argument("--forbid", nargs=2, metavar=("OF", "TO"), help="take that back")


def ask(args: argparse.Namespace) -> int:
    from ..connect import person
    from ..core import asking

    if person.is_a_run():
        raise CliError("An agent that TheWorker runs asks with its tool `ask`.")
    words: list[str] = args.words
    if len(words) > 2:
        raise CliError("Put the question in quotes.", USAGE)
    home = open_home(args)
    here = person.at_a_terminal()
    asker = asking.Asker(home.owner, "person" if here else "agent", outside=not here)

    def work() -> int:
        if not words:
            said = asking.listing(home, asker)
        elif len(words) == 1:
            said = asking.state(home, asker, words[0])
        else:
            said = asking.ask(home, asker, words[0], words[1])
        say(clean(said))
        return OK

    return guarded(work)


def rules(args: argparse.Namespace) -> int:
    from ..connect import person
    from ..core import asks

    home = open_home(args)

    def work() -> int:
        if args.allow or args.forbid:
            if person.is_a_run() or not person.at_a_terminal():
                raise CliError("Only a person at a terminal can change this.")
            of, to = args.allow or args.forbid
            asks.allow(home, home.owner, of, to, bool(args.allow))
        pairs = asks.pairs(home, home.owner)
        for of, to in pairs:
            say(f"What agents said may go from {of} to {to}.")
        if not pairs:
            say("What agents said may only stay with their own provider.")
        return OK

    return guarded(work)
