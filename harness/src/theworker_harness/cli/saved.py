"""`worker saved`: jobs that a script does without a model. The rules are in core/saved.py."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .context import open_home
from .output import NEEDS_YOU, OK, USAGE, CliError, clean, one_line, print_json, say, style, table
from .parse import Commands, add
from .signin import interactive, yes
from .tasks import _guarded

NETWORK = "It uses the network and may send something; it will do so each time without asking."

if TYPE_CHECKING:
    from ..home import Home


def register(commands: Commands) -> None:
    group = add(
        commands,
        "saved",
        "Jobs that a script does without a model. See docs/SAVED-WORK.md.",
        "worker saved",
        "saved:listing",
    )
    group.set_defaults(json=False)
    sub: Any = group.add_subparsers(metavar="ACTION", parser_class=type(group))

    def action(name: str, help_: str, example: str, handler: str) -> argparse.ArgumentParser:
        return add(sub, name, help_, f"worker saved {example}", f"saved:{handler}")

    listing_ = action("list", "Every job, its state and why.", "list", "listing")
    listing_.add_argument("--json", action="store_true")
    for name, help_, example, handler in (
        ("show", "The files, the command and what the checks can see.", "show 3f9a", "show"),
        ("yes", "Let exactly these bytes run.", "yes 3f9a", "yes_"),
        ("no", "Do not use what waits.", "no 3f9a", "no"),
        ("run", "Run the saved script now, in the job's folder.", "run 3f9a", "run_"),
    ):
        one = action(name, help_, example, handler)
        one.add_argument("id", help="a job's id from `worker saved`, or a start of it")
        if name == "yes":
            one.add_argument(
                "--digest", help="what `show` printed, 12 characters or more; then nothing is asked"
            )
    off = action("off", "Switch saved work off, for one job or for all.", "off", "off")
    off.add_argument("id", nargs="?")
    on = action("on", "Switch it on again.", "on", "on")
    on.add_argument("id", nargs="?")
    ask = action("ask", "Whether you are asked before a new script runs.", "ask on", "ask")
    ask.add_argument("answer", choices=("on", "off"))


def _run(args: argparse.Namespace, work: Callable[[Home], int]) -> int:
    return _guarded(lambda: work(open_home(args)))


def listing(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from dataclasses import asdict

        from ..core import saved

        found = saved.listing(home)
        if args.json:
            print_json([asdict(e) for e in found])
            return OK
        if not saved.enabled(home):
            say("Saved work is switched off. `worker saved on` switches it on.")
        if not found:
            say("No job came back yet. A job is a schedule, or the same task done more than once.")
            return OK
        table(
            [
                [
                    e.key[:8],
                    one_line(e.title, 40),
                    e.state,
                    "-" if not e.runs else f"{e.runs} runs, about {e.saved_tokens or 0} tokens",
                    one_line(e.reason, 90),
                ]
                for e in found
            ],
            ["ID", "JOB", "STATE", "SAVED (estimate)", "WHY"],
        )
        return OK

    return _run(args, work)


def _card(home: Home, wanted: str) -> dict[str, Any]:
    """Print everything the person says yes to."""
    from ..core import saved

    card = saved.card(home, wanted)
    say(style(clean(card["title"]), "bold"))
    say(f"folder     {card['folder']}")
    if not card["digest"]:
        say("No script is saved for it.")
        return card
    state = "waits for your yes" if card["waiting"] else card["stopped"] or "in use"
    say(f"script     {card['digest'][:12]}, {state}")
    if card["reason"]:
        say(f"why        {card['reason']}")
    say(f"it says    {clean(card['does'])}")
    for command in card["commands"]:
        say(f"command    {clean(command)}")
    say(f"variables  {', '.join(card['env']) or 'none'}")
    if card["inputs"]:
        say(f"inputs     {', '.join(card['inputs'])}")
    for one in card["pinned"]:
        say(f"also runs  {clean(one['name'])} of the folder, {one['sha256'][:12]}")
    for check in card["checks"]:
        say(f"checked    {clean(check)}")
    say("The checks see nothing else that it does. It runs with your own rights.")
    if card["weak"]:
        say("This is a weak check: a script that only makes the file would pass it.")
    for finding in card["findings"]:
        say(f"scan       {clean(finding)}")
    if card["network"]:
        say(NETWORK)
    say("Installed packages, programs on PATH and data files are not covered.")
    for name, text in card["files"].items():
        say(f"\n--- {name} ---")
        say(clean(text))
    for one in card["pinned"]:
        say(f"\n--- {clean(one['name'])} of the folder, sha256 {one['sha256']} ---")
        say(clean(one["text"]))
    return card


def show(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        card = _card(home, args.id)
        if card["waiting"]:
            say(
                f"\nTo let it run: worker saved yes {card['key'][:8]}, or with"
                f" --digest {card['digest'][:12]}"
            )
        return OK

    return _run(args, work)


def yes_(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..core import saved

        saved.need_person()
        if args.digest:
            saved.yes(home, args.id, args.digest)
        else:
            if not interactive():
                raise CliError(
                    "Read it with `worker saved show`, then run this in a terminal, or add"
                    " --digest with what it printed.",
                    USAGE,
                )
            card = _card(home, args.id)
            if not card["waiting"]:
                raise CliError("Nothing waits for your yes.", USAGE)
            if not yes("Let exactly these bytes run from now on?"):
                say("Nothing was changed.")
                return NEEDS_YOU
            saved.yes(home, args.id, card["digest"])
        say("Yes. From the next time on, the script runs first, with no model.")
        return OK

    return _run(args, work)


def no(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..core import saved

        saved.no(home, args.id)
        say("No. It is not run, and the agent does the job as before.")
        return OK

    return _run(args, work)


def off(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..core import saved

        saved.need_person()
        if args.id:
            saved.off(home, args.id)
            say("Off for this job.")
        else:
            saved.switch(home, False)
            say("Saved work is off: nothing is saved and no saved script runs.")
        return OK

    return _run(args, work)


def on(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..core import saved

        saved.need_person()
        if args.id:
            saved.again(home, args.id)
            say("A script may be saved for this job again.")
        else:
            saved.switch(home, True)
            say("Saved work is on.")
        return OK

    return _run(args, work)


def ask(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..connect import person
        from ..core import saved

        if args.answer == "off" and not person.at_a_terminal():
            raise CliError("Only a person at a terminal can switch the question off.", USAGE)
        saved.set_asking(home, args.answer == "on")
        if args.answer == "on":
            say("You are asked before a new script runs.")
        else:
            say("New scripts are used without asking. A notice says so each time.")
            say("What an agent writes then runs unread, with your own rights.")
        return OK

    return _run(args, work)


def run_(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        import asyncio

        from ..core import saved

        ok, said = asyncio.run(saved.run_now(home, args.id))
        say(clean(said))
        return OK if ok else 1

    return _run(args, work)
