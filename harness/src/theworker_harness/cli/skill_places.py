"""`worker skills` with other people: places, publishing, taking back, updates, and whether a skill
helps (docs/SKILLS.md)."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .output import NEEDS_YOU, OK, USAGE, CliError, print_json, say, table
from .parse import add

if TYPE_CHECKING:
    from ..home import Home
    from ..skills.measure import Plan, Result


def register(sub: Any) -> None:
    def command(name: str, help_: str, example: str, handler: str) -> argparse.ArgumentParser:
        return add(sub, name, help_, example, f"skill_places:{handler}")

    places = command("places", "Where you get skills from.", "worker skills places", "places_")
    places.add_argument("todo", nargs="?", default="list", choices=["list", "add", "remove"])
    places.add_argument("where", nargs="?", help="a folder, git repository or https address")
    places.add_argument("--trust", help="the publisher's key mark, the first time you use them")
    places.add_argument("--as", dest="own", help="your own place: the name you publish as")
    taking = command(
        "unpublish",
        "Take a published version back.",
        'worker skills unpublish tax --to me --reason "wrong"',
        "unpublish",
    )
    taking.add_argument("ref")
    taking.add_argument("--to", required=True, help="a place, or a folder or git repository")
    taking.add_argument("--reason", required=True)
    taking.add_argument("--as", dest="publisher")
    looking = command("updates", "What is newer or revoked.", "worker skills updates", "updates_")
    looking.add_argument(
        "--daily", choices=["on", "off"], help="look once a day by itself; it only tells"
    )
    bringing = command("update", "Get a new version.", "worker skills update tax", "update")
    bringing.add_argument("name")
    measuring = command(
        "measure",
        "Does a skill help? Tasks are done again.",
        "worker skills measure tax --task task_1a2b",
        "measure",
    )
    measuring.add_argument("name")
    measuring.add_argument("--task", action="append", default=[], help="a proven task")
    measuring.add_argument("--times", type=int, default=3, help="pairs of runs for each task")
    measuring.add_argument("--model", action="append", default=[], help="ENGINE or ENGINE:MODEL")
    measuring.add_argument("--max-tokens", type=int, help="stop at this many tokens")
    measuring.add_argument("--json", action="store_true", help="the last result")
    leaving = command(
        "leave-out",
        "Do not offer a skill to a model.",
        "worker skills leave-out tax --model claude",
        "leave_out",
    )
    leaving.add_argument("ref")
    leaving.add_argument("--model", required=True)
    leaving.add_argument("--back", action="store_true", help="offer it again")


def _run(args: argparse.Namespace, work: Callable[[Home], int], *, reads: bool = False) -> int:
    from .skills import _run as run

    return run(args, work, reads=reads)


def _shown(text: str) -> str:
    from ..connect.shown import brief

    return brief(text, 100)


def places_(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import places, sign

        if args.todo == "list":
            found = places.all_(home)
            if not found:
                say("No places yet. Add one: worker skills places add ADDRESS --trust KEYMARK")
                return OK
            table(
                [
                    [
                        places.ident(p),
                        p.publisher,
                        "yours" if p.mine else "",
                        _shown(places.shown_address(p.location)),
                    ]
                    for p in found
                ],
                ["ID", "PUBLISHER", "", "PLACE"],
            )
            return OK
        if not args.where:
            raise CliError("Name the place.", USAGE)
        if args.todo == "remove":
            say(f"Removed {places.remove(home, args.where).publisher}. Its key stays pinned.")
            return OK
        try:
            place = places.add(home, args.where, trust=args.trust, own=args.own)
        except sign.UnknownPublisher as error:
            raise CliError(f"{error} Use --trust {error.fingerprint}") from error
        say(f"Added {place.publisher}.")
        return OK

    return _run(args, work, reads=args.todo == "list")


def location_of(home: Home, said: str) -> tuple[str, str | None]:
    """A place by its name, or what was typed. With it, the name of your own place."""
    from ..skills import places

    try:
        place = places.find(home, said)
    except places.NoPlace:
        # A bare word is a name that was meant. Publishing to it would make a folder of that name.
        if not (said == "." or any(c in said for c in "/\\:") or Path(said).is_dir()):
            raise places.NoPlace(
                f"There is no place {said!r}. Give its address, or ./{said} for a folder here."
            ) from None
        return said, None
    return place.location, place.publisher if place.mine else None


def publisher_of(given: str | None, own: str | None) -> str:
    if name := given or own:
        return name
    raise CliError("Say your publisher name with --as.", USAGE)


def unpublish(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import publishing

        location, own = location_of(home, args.to)
        who = publisher_of(args.publisher, own)
        serial = publishing.unpublish(home, args.ref, location, args.reason, who)
        say(f"Taken back (serial {serial}). Whoever reads the place stops using it.")
        say(
            "The files are still in the place, and in its history if it is git, for anybody who"
            " can read it. A key that was in them is out: replace the key."
        )
        return OK

    return _run(args, work)


def updates_(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import updates

        if args.daily:
            updates.set_daily(home, args.daily == "on")
            say(f"Looking once a day is {args.daily}. It only tells.")
            return OK
        found = updates.look(home)
        for problem in found.problems:
            say(f"Not read: {_shown(problem)}")
        for digest in found.revoked:
            say(f"Revoked just now: {digest[:8]}. It is not used any more.")
        for u in found.updates:
            how = "waits for your yes" if u.waiting else f"worker skills update {u.name}"
            say(f"{u.name} {_shown(u.version)} ({u.digest[:8]}) from {_shown(u.publisher)}: {how}")
        if not found.updates:
            say("Nothing newer.")
        return OK

    return _run(args, work)


def update(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..connect.shown import shown_line
        from ..skills import updates

        found, differences = updates.bring(home, args.name)
        say(f"{found.name} {_shown(found.version)} ({found.digest[:8]}) is here, not approved.")
        say("The version in use stays until you approve this one.")
        for change in differences:
            say(f"\n{change.kind}: {_shown(change.path)}")
            for line in change.lines:
                say("  " + shown_line(line))
            if change.cut:
                say("  ... only the first lines that differ are shown here.")
                say(f"  The whole new text: worker skills show {found.digest[:8]}")
        say(f"\nRead it: worker skills show {found.digest[:8]}")
        say(f"Then:    worker skills approve {found.digest[:8]}")
        return OK

    return _run(args, work)


def measure(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..connect.person import at_a_terminal
        from ..skills import measure as measuring
        from ..skills import registry
        from .signin import interactive, yes

        if not args.task:
            found = measuring.result(home, registry.resolve(home, args.name))
            if found is None:
                say("It was never measured. Name proven tasks with --task.")
            elif args.json:
                print_json(measuring.plain(found))
            else:
                print_result(found)
            return OK
        if not (interactive() and at_a_terminal()):
            raise CliError("This starts models: run it yourself in a terminal.", USAGE)
        made = measuring.plan(
            home,
            args.name,
            args.task,
            times=args.times,
            models=args.model,
            limit=args.max_tokens,
        )
        print_plan(made)
        if not yes("Start?"):
            say("Nothing was done again.")
            return NEEDS_YOU
        measuring.start(home, made, say=say)
        found = measuring.result(home, made.digest)
        if found is not None:
            print_result(found)
        return OK

    return _run(args, work, reads=not args.task)


def print_plan(made: Plan) -> None:
    say(f"{made.name} {made.version} ({made.digest[:8]}): {made.runs} runs, with and without it.")
    for work in made.tasks:
        say(f"  {work.task}  {_shown(work.title)}  (copy of {_source(work.start)})")
    say(f"Models: {', '.join(made.models)}")
    guess = " (a guess: no earlier run says)" if made.assumed else " (from earlier runs)"
    say(f"About {made.estimate:,} tokens{guess}. It stops at {made.limit:,}.")
    say("A copy is not a wall: a check or an agent that names a full path reaches it.")


def _source(start: str) -> str:
    return {
        "picture": "the folder as it was before the task's first run",
        "commit": "the commit it started from",
        "folder": "the folder as it is now",
    }[start]


def print_result(found: Result) -> None:
    say(f"{found.state}: {found.done} of {found.planned} runs. {found.why}".strip())
    if len(found.all) > 1:
        say(f"{len(found.all)} measurements of these bytes are added up below:")
        for one in found.all:
            say(f"  {one.made_at[:16]}  {one.state}, {one.done} of {one.planned} runs")
    rows = []
    for m in found.models:
        rows.append(
            [
                m.model,
                m.word,
                str(m.pairs),
                f"{m.with_skill.proven}/{m.pairs}",
                f"{m.without.proven}/{m.pairs}",
                f"{m.with_skill.tokens:,}/{m.without.tokens:,}",
                f"{m.with_skill.seconds}/{m.without.seconds}",
                str(m.loaded),
            ]
        )
    if rows:
        table(
            rows,
            ["MODEL", "WORD", "PAIRS", "WITH", "WITHOUT", "TOKENS w/wo", "SECONDS w/wo", "READ"],
        )
    for m in found.models:
        if m.word == "hurts" and not m.left_out:
            say(f"It hurt with {m.model}. To stop offering it there:")
            say(f"  worker skills leave-out NAME --model {m.model}")
        if m.pairs and not m.loaded:
            say(f"With {m.model} no run read the skill, so this says little about its text.")


def leave_out(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import measure as measuring

        measuring.leave_out(home, args.ref, args.model, leave=not args.back)
        say(
            f"It is offered to {args.model} again."
            if args.back
            else f"It is not offered to {args.model} any more."
        )
        return OK

    return _run(args, work)
