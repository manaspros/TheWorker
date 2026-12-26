"""`worker models`: what each model did here, and trying a cheaper one first. The rules are in core:
model_counts.py, choices.py and suggestions.py."""

from __future__ import annotations

import argparse
import sys
from dataclasses import asdict
from datetime import timedelta
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .context import load_engines, open_home
from .output import NEEDS_YOU, OK, USAGE, CliError, clean, print_json, say, style, table
from .parse import Commands, add
from .tasks import _guarded, _json_ready

if TYPE_CHECKING:
    from ..core.choices import Choice, Limit, Terms
    from ..core.drops import Seen
    from ..core.model_counts import Line
    from ..core.replays import Count, Later
    from ..home import Home

_SHORT = 6
_RECENT = timedelta(days=30)


def register(commands: Commands) -> None:
    top = add(
        commands,
        "models",
        "What each model did here, and trying a cheaper one first.",
        "worker models",
        "models:list_",
    )
    top.add_argument("--json", action="store_true")
    actions = top.add_subparsers(metavar="ACTION", parser_class=type(top))

    def action(name: str, help_: str, example: str, handler: str) -> Any:
        return add(actions, name, help_, example, f"models:{handler}")

    first = action(
        "first",
        "Let a cheaper model try first. The one you use now goes on when the checks fail.",
        "worker models first claude/haiku --class code --max-usd 1",
        "first",
    )
    first.add_argument("model", metavar="ENGINE/MODEL")
    first.add_argument("--class", dest="task_class", default="general", metavar="NAME")
    first.add_argument("--dir", type=Path, default=Path("."), help="the folder of the work")
    limit = first.add_mutually_exclusive_group()
    limit.add_argument("--max-usd", type=float, help="stop when it has lost this much")
    limit.add_argument("--max-tokens", type=int, help="the same in tokens of failed tries")
    limit.add_argument("--max-tries", type=int, help="the same in failed tries")
    first.add_argument("--yes", action="store_true", help="do not ask again")
    yes = action("yes", "Accept a suggestion.", "worker models yes 3f9a", "accept")
    yes.add_argument("id")
    yes.add_argument("--yes", action="store_true", help="do not ask again")
    no = action("no", "Decline a suggestion.", "worker models no 3f9a", "decline")
    no.add_argument("id")
    stop = action("stop", "Go back to the usual model.", "worker models stop 3f9a", "stop")
    stop.add_argument("id")
    adding = action(
        "add",
        "Name a model that may be suggested. Nothing starts because of it.",
        "worker models add claude/haiku --price 1 0.1 5",
        "add_model",
    )
    adding.add_argument("model", metavar="ENGINE/MODEL")
    adding.add_argument(
        "--price",
        nargs=3,
        type=float,
        metavar=("IN", "CACHED", "OUT"),
        help="US dollars per million tokens. Without it, what its runs cost here is used",
    )
    forget = action(
        "forget", "Take a model from that list.", "worker models forget claude/haiku", "forget"
    )
    forget.add_argument("model", metavar="ENGINE/MODEL")


def _named(text: str) -> tuple[str, str]:
    engine, _, model = text.partition("/")
    if not engine or not model:
        raise CliError("Name the engine and the model, for example claude/haiku.", USAGE)
    return engine, model


def ready(home: Home) -> list[str]:
    """The engines that can run now."""
    return [name for name, e in load_engines(home).items() if e.probe().available]


def _limit(args: argparse.Namespace) -> Limit | None:
    from ..core.choices import Limit

    for unit, given in (
        ("money", args.max_usd),
        ("tokens", args.max_tokens),
        ("tries", args.max_tries),
    ):
        if given is None:
            continue
        value = round(given * 1e6) if unit == "money" and 0 < given < 1e9 else given
        if not isinstance(value, int) or value <= 0:
            raise CliError("What it may lose must be more than 0.", USAGE)
        return Limit(unit, value)  # type: ignore[arg-type]
    return None


def first(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import choices

        home = open_home(args)
        usable, (engine, model) = ready(home), _named(args.model)
        seen = choices.terms(
            home, home.owner, engine, model, args.task_class, args.dir, usable, _limit(args)
        )
        if not _agreed(seen, args.yes):
            return NEEDS_YOU
        made = choices.begin(home, home.owner, seen, usable)
        say(f"{clean(args.model)} tries first from now on.")
        say(f"To go back: worker models stop {made.removeprefix('choice_')[:_SHORT]}")
        return OK

    return _guarded(work)


def _agreed(seen: Terms, given: bool) -> bool:
    from ..core import choices

    for line in choices.in_words(seen):
        say(clean(line))
    if given:
        return True
    if not sys.stdin.isatty():
        say("Nothing was changed. Read the above, then run this in a terminal, or add --yes.")
        return False
    if input("Do this? [y/N] ").strip().lower() == "y":
        return True
    say("Nothing was changed.")
    return False


def accept(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import choices

        home = open_home(args)
        found = choices.find(home.db.read(), home.owner, args.id)
        say(clean(found.why))
        if not _agreed(found.terms, args.yes):
            return NEEDS_YOU
        choices.decide(home, home.owner, found.id, True, ready(home))
        say(f"{clean(found.terms.first.label)} tries first from now on.")
        say(f"To go back: worker models stop {found.short[:_SHORT]}")
        return OK

    return _guarded(work)


def decline(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import choices

        home = open_home(args)
        found = choices.find(home.db.read(), home.owner, args.id)
        choices.decide(home, home.owner, found.id, False, ())
        say("Nothing changes. You are asked again only for another version of these models.")
        return OK

    return _guarded(work)


def stop(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import choices

        home = open_home(args)
        found = choices.find(home.db.read(), home.owner, args.id)
        choices.stop(home, home.owner, found.id)
        say(f"{clean(found.terms.usual.label)} does this work again. The counts stay.")
        return OK

    return _guarded(work)


def add_model(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import models

        home = open_home(args)
        engine, model = _named(args.model)
        price = models.Price(*args.price) if args.price else None
        if price and not all(0 <= part < 1e6 for part in args.price):
            raise CliError("A price is a number of dollars, 0 or more.", USAGE)
        models.add(home, engine, model, price)
        say(f"{clean(args.model)} may be suggested from now on. It does not start by itself.")
        if price is None:
            say("Its price is not known, so that takes some runs with it that you start by name.")
        return OK

    return _guarded(work)


def forget(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import models

        if not models.forget(open_home(args), *_named(args.model)):
            raise CliError(f"{clean(args.model)} is not in the list.")
        say(f"{clean(args.model)} is not suggested any more.")
        return OK

    return _guarded(work)


def usd(micro: int | None) -> str:
    if micro is None:
        return "unknown"
    return f"${micro / 1e6:.2f}" if micro >= 10_000 or not micro else f"${micro / 1e6:.4f}"


def list_(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import choices, clock, drops, model_counts, models, replays, suggestions

        home = open_home(args)
        if models.listed(home):
            suggestions.look(home, home.owner, ready(home))
        conn = home.db.read()
        found = model_counts.lines(home, home.owner)
        made = choices.all_(conn, home.owner)
        running = [(c, choices.account(conn, home, c)) for c in made if c.status == "yes"]
        seen = drops.look(home, home.owner)
        could, later = replays.numbers(home, home.owner)
        if args.json:
            print_json(
                {
                    "could_be_replayed": _json_ready(asdict(could)),
                    "later": [_json_ready(asdict(x)) for x in later],
                    "drops": [_json_ready(asdict(d)) for d in seen],
                    "lines": [_line(x) for x in found],
                    "choices": [_choice(c) for c in made],
                    "accounts": {c.id: _json_ready(asdict(a)) for c, a in running},
                }
            )
            return OK
        _say_lines(found)
        _say_drops(seen)
        for choice, account in running:
            _say_choice(choice, "tries first", choices.how_it_goes(choice, account), "stop")
        for choice in made:
            if choice.status == "suggested":
                _say_choice(choice, "could try first", [choice.why], "yes", "no")
        ended = next((c for c in made if c.status == "stopped"), None)
        if ended and ended.ended_at and clock.now() - ended.ended_at < _RECENT:
            _say_choice(ended, "does not try first any more", [ended.why])
        _say_later(could, later, *replays.trials(home, home.owner))
        return OK

    return _guarded(work)


def _say_drops(seen: list[Seen]) -> None:
    from ..core import drops

    for one in seen:
        if one.dropped:
            say(clean(drops.in_words(one)))
    if few := [one for one in seen if one.dropped is None]:
        names = ", ".join(dict.fromkeys(clean(one.label) for one in few))
        say("Whether a model got worse is looked at once a week, against the time before. With")
        say(f"under 10 first tries in four weeks nobody can tell: {names}.")
        say()


def _say_later(could: Count, later: list[Later], began: int, saved: float | None) -> None:
    if not could.ended:
        return
    say(style("Could be replayed", "bold"))
    say(f"  yes: {could.possible} of {could.ended} ended tasks, if somebody built it")
    for why, number in could.left_out.items():
        say(f"  no: {number}, because {why}")
    say("  Not built. Each is worth building at its number:")
    for one in later:
        say(f"  {one.now} of {one.wanted}  {one.what}")
    if began:
        minus = "minus " if saved is not None and saved < 0 else ""
        sum_ = "is not known" if saved is None else f"is {minus}{usd(abs(round(saved)))}"
        say(f"  {began} times a cheaper model tried first. What all of it saved {sum_}.")


def _choice(choice: Choice) -> dict[str, Any]:
    ready_: dict[str, Any] = _json_ready(asdict(choice))
    return ready_


def _say_choice(choice: Choice, does: str, words: list[str], *actions: str) -> None:
    found = choice.terms
    head = f"{found.first.label} {does}, before {found.usual.label}"
    say(f"{style(clean(head), 'bold')}  {clean(found.task_class)}, {clean(str(found.folder))}")
    for line in words:
        say(f"  {clean(line)}")
    for name in actions:
        say(f"  worker models {name} {choice.short[:_SHORT]}")
    say()


def _line(line: Line) -> dict[str, Any]:
    more = {"label": line.label, "enough": line.enough, "per_proven": line.per_proven}
    ready: dict[str, Any] = _json_ready(asdict(line) | more)
    return ready


def _say_lines(found: list[Line]) -> None:
    from ..core.model_counts import ENOUGH

    if not found:
        say("Nothing is counted yet. A model is counted when a check, or you, judged its first")
        say("try at a task. Give work a kind to count it apart: worker do ... --class code")
        return
    for (kind, folder), group in groupby(found, key=lambda x: (x.task_class, x.folder)):
        lines = list(group)
        say(f"{style(f'Kind of work: {clean(kind)}', 'bold')}  {clean(str(folder))}")
        table(
            [
                [
                    clean(x.label),
                    f"{x.proven} of {x.tried}",
                    f"{x.after_proven} of {x.after_tried}" if x.after_tried else "none",
                    usd(x.per_proven),
                    usd(x.spent_on_failed),
                ]
                for x in lines
            ],
            ["MODEL", "PROVEN AT FIRST TRY", "AFTER ANOTHER FAILED", "A PROVEN TASK", "ON FAILED"],
        )
        for x in lines:
            if x.unknown:
                say(f"  {clean(x.label)}: {x.unknown} of its first tries did not say their cost.")
            if x.named:
                say(f"  {clean(x.label)}: {x.named} of {x.tried} you gave it by name.")
            if not x.said:
                say(f"  {clean(x.label)}: this is what was asked for. It did not say who answered.")
        if any(not x.enough for x in lines):
            say(f"  Under {ENOUGH} first tries nothing can be concluded: not enough yet.")
        say()
