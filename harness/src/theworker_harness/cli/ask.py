"""Ask about a task or a session without disturbing it."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import TYPE_CHECKING

from .context import open_home
from .output import OK, USAGE, CliError, clean, say
from .parse import Commands, add
from .tasks import _guarded as guarded

if TYPE_CHECKING:
    from ..core.asking import Asker
    from ..home import Home

_HOW = """This gives an agent of yours one tool, `ask`: how tasks and your other sessions of the
same folder stand, and answers from their records. TheWorker does not change your settings. Add it
yourself, with one of:

  claude mcp add worker-ask -- worker ask-server
  codex mcp add worker-ask -- worker ask-server

Agents use it more readily with a sentence in your own instructions (CLAUDE.md or AGENTS.md):

  To learn what another agent did or decided, use the tool `ask`. Do not send it a message.

How things stand is always free. Answers that a model reads cost money, and none is set until you
do it: worker ask-rules --outside-usd 1"""

_COSTS = (
    "One costs at most $0.06 if the provider still has the conversation. If it turns out that the"
    " provider has not, it costs much more: with Claude Opus and a conversation of 100,000 tokens"
    " about $1.80."
)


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
    ask.add_argument(
        "--sessions",
        action="store_true",
        help="list your own Claude Code and Codex sessions of this folder or repository",
    )
    ask.add_argument("--session", metavar="ID", help="ask about one of these, not about a task")
    ask.add_argument(
        "--exact",
        action="store_true",
        help="ask a copy of the agent at once, without a reader first. It says before what that"
        " can cost at the most (see ask-rules --copies)",
    )
    ask.add_argument("--agent", metavar="ID", help="an agent that this session started")
    add(
        commands,
        "ask-server",
        "One tool for your own agent sessions: ask about others. Shows how to add it.",
        "worker ask-server",
        "ask:server",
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
    how.add_argument(
        "--outside-usd",
        type=float,
        metavar="N",
        help="for one day: questions about, or from, agents that TheWorker did not start",
    )
    how.add_argument(
        "--copies",
        choices=("on", "off"),
        help="whether a copy of an agent may answer what its record does not say. Off at first."
        f" `on` needs --copies-usd. {_COSTS}",
    )
    rules.add_argument(
        "--copies-usd",
        type=float,
        metavar="N",
        help="with --copies on: what copies may cost in one day. One whose highest cost is more"
        " than what is left of it is not made",
    )


def _asker(home: Home, *, person_here: bool) -> Asker:
    from ..connect import person
    from ..core.asking import Asker

    return Asker(
        home.owner,
        "person" if person_here else "agent",
        provider=person.agent_of(),
        outside=not person_here,
        folder=Path.cwd(),
        session=os.environ.get("CLAUDE_CODE_SESSION_ID") or None,
    )


def ask(args: argparse.Namespace) -> int:
    from ..connect import person
    from ..core import answering, asking, outside
    from ..sessions.places import Sessions

    if person.is_a_run():
        raise CliError("An agent that TheWorker runs asks with its tool `ask`.")
    words: list[str] = args.words
    if args.agent and not args.session:
        raise CliError("Name the session too, with --session.", USAGE)
    if args.exact and (args.session or len(words) != 2):
        raise CliError("--exact needs a task and a question.", USAGE)
    if args.exact and not person.at_a_terminal():
        raise CliError("Only a person at a terminal can ask a copy at once.")
    if len(words) > (1 if args.session else 2) or (args.sessions and (words or args.session)):
        raise CliError("Put the question in quotes.", USAGE)
    home = open_home(args)
    asker = _asker(home, person_here=person.at_a_terminal())

    def work() -> int:
        if args.sessions:
            said = outside.listing(home, asker, Sessions.of_this_user())
        elif not words and not args.session:
            said = asking.listing(home, asker)
        else:
            if args.session:
                there = Sessions.of_this_user()
                other = outside.open_session(home, asker, there, args.session, args.agent)
            else:
                other = asking.open_task(home, asker, words[0])
            import asyncio

            question = "".join(words if args.session else words[1:])
            pays = answering.purse_of(asker, other)
            given = (home, asker, other, question, answering.usable(home), pays)
            if args.exact:
                said = asyncio.run(answering.ask_a_copy(*given, first=say))
            else:
                said = asyncio.run(answering.ask_now(*given))
        say(clean(said))
        return OK

    return guarded(work)


def server(args: argparse.Namespace) -> int:
    from ..connect import person

    if person.is_a_run():
        raise CliError("An agent that TheWorker runs has its own tool `ask`.")
    if person.at_a_terminal():
        say(_HOW)
        return OK
    from .. import ask_server

    home = open_home(args)
    return ask_server.serve(home, _asker(home, person_here=False))


def _copies(args: argparse.Namespace) -> int | None:
    """What copies may cost in one day, in microdollars. 0: switch them off. None: leave them."""
    from ..core.copying import SWITCH_ON

    named: float | None = args.copies_usd
    if args.copies != "on":
        if named is not None:
            raise CliError(f"--copies-usd goes with --copies on: {SWITCH_ON}", USAGE)
        return 0 if args.copies else None
    if named is None or not 0.01 <= named <= 10_000:
        why = f"Name what copies may cost in one day, in dollars, for example: {SWITCH_ON}"
        raise CliError(f"{why}\n{_COSTS}", USAGE)
    return round(named * 1_000_000)


def rules(args: argparse.Namespace) -> int:
    from ..connect import person
    from ..core import asks

    copies = _copies(args)
    home = open_home(args)

    def work() -> int:
        if args.allow or args.forbid or args.copies or args.outside_usd is not None:
            if person.is_a_run() or not person.at_a_terminal():
                raise CliError("Only a person at a terminal can change this.")
            if args.outside_usd is not None:
                asks.set_outside(home, home.owner, round(args.outside_usd * 1_000_000))
            elif copies is not None:
                asks.set_copies(home, home.owner, copies)
            else:
                of, to = args.allow or args.forbid
                asks.allow(home, home.owner, of, to, bool(args.allow))
        pairs = asks.pairs(home, home.owner)
        for of, to in pairs:
            say(f"What agents said may go from {of} to {to}.")
        if not pairs:
            say("What agents said may only stay with their own provider.")
        limit = asks.outside_limit(home.db.read())
        left = asks.outside_left(home.db.read())
        if limit:
            say(
                "Questions about, or from, agents outside TheWorker may cost"
                f" ${limit / 1_000_000:.2f} a day. ${left / 1_000_000:.2f} is left today."
            )
        else:
            say("Questions about, or from, agents outside TheWorker may cost nothing.")
        limit, left = asks.copies_limit(home.db.read()), asks.copies_left(home.db.read())
        if limit:
            say(
                "A copy of an agent may answer what its record does not say. Copies may cost"
                f" ${limit / 1_000_000:.2f} a day, and ${left / 1_000_000:.2f} is left today."
                f" {_COSTS} None is made whose highest cost is more than what is left."
            )
        else:
            say("Copies of agents are off. An answer comes from the record, or there is none.")
        return OK

    return guarded(work)
