"""Put back what a run changed, and do it again (docs/UNDO.md). Only a person."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from .context import open_home
from .output import ERROR, OK, USAGE, CliError, clean, say, style
from .parse import Commands, add

if TYPE_CHECKING:
    from ..core.undo import Kind, Plan

_WORDS = {"back": "comes back", "goes": "is removed", "changes": "changes"}
_LISTED = 200


def register(commands: Commands) -> None:
    for name, help_ in (
        ("undo", "Put back the files that a run changed."),
        ("redo", "Do again what the last undo put back."),
    ):
        one = add(commands, name, help_, f"worker {name}", f"undo:{name}")
        one.add_argument(
            "id", nargs="?", help="a task, run or chat id; without it, the last run in this folder"
        )
        one.add_argument(
            "--dir", type=Path, default=Path("."), help="the folder (default: this one)"
        )
        one.add_argument("--diff", action="store_true", help="show what changes in each file")
        one.add_argument(
            "--also-changed",
            action="store_true",
            help="also the files that were changed since the run",
        )
        one.add_argument("--yes", action="store_true", help="do not ask")


def undo(args: argparse.Namespace) -> int:
    return _run(args, "undo")


def redo(args: argparse.Namespace) -> int:
    return _run(args, "redo")


def _run(args: argparse.Namespace, kind: Kind) -> int:
    from ..connect import person
    from ..core import undo as core
    from ..core.errors import CoreError

    if person.is_a_run():
        raise CliError("A process of a run or a job cannot do this. Only a person can undo.")
    home = open_home(args)
    for said in core.recover(home):
        say(style(said, "yellow"))
    try:
        made = core.plan(home, ident=args.id, folder=args.dir.expanduser().resolve(), kind=kind)
        _show(made, args.diff, args.also_changed)
        if not args.yes:
            if not person.at_a_terminal():
                raise CliError("Nothing was changed. Say --yes to do it.", USAGE)
            say()
            sys.stdout.write("Do this? [y/N] ")
            sys.stdout.flush()
            if sys.stdin.readline().strip().lower() not in ("y", "yes"):
                say("Nothing was changed.")
                return ERROR
        result = core.apply(home, home.owner, made, also_changed=args.also_changed)
    except CoreError as error:
        raise CliError(str(error)) from error
    say(f"{result.changed} files {'put back' if kind == 'undo' else 'changed again'}.")
    if result.left:
        say(f"Left alone, as they were changed since: {len(result.left)}")
    say(f"`worker {'redo' if kind == 'undo' else 'undo'}` reverses this.")
    return OK


def _show(made: Plan, diffs: bool, also_changed: bool) -> None:
    from ..core import undo as core

    say(f"In {made.folder}:")
    for change in made.changes[:_LISTED]:
        line = f"  {_WORDS[change.action]:11} {clean(change.name)}"
        if change.conflict:
            taken = also_changed and change.forced
            note = change.conflict if taken else f"left alone: {change.conflict}"
            line = f"{line}  {style(f'({note})', 'yellow')}"
        say(line)
        if diffs:
            for row in clean(core.diff(made, change.name)).splitlines():
                say(f"      {row}")
    if len(made.changes) > _LISTED:
        say(f"  ... and {len(made.changes) - _LISTED} more files")
    left = len(made.changes) - len(made.chosen(also_changed))
    if left and not also_changed:
        say(f"{left} changed since the run and stay as they are. --also-changed takes them too.")
    for note in made.notes:
        say(clean(note))
    say("Not covered: what git ignores, as build output, and files that may hold keys, as .env.")
