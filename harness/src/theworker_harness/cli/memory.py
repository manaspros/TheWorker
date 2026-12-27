"""What was said before: find it again, add a note to it, or forget it."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING

from .context import open_home
from .output import ERROR, OK, USAGE, CliError, clean, say
from .parse import Commands, add

if TYPE_CHECKING:
    from ..core.forget import Done, Plan
    from ..home import Home


def register(commands: Commands) -> None:
    recall = add(
        commands,
        "recall",
        "Find what you and the agents said before, by its words. No model is asked.",
        'worker recall "billing port"',
        "memory:recall",
    )
    recall.add_argument("words", nargs="+", help="rare words find more than common ones")
    recall.add_argument(
        "--also",
        action="append",
        default=[],
        metavar="NAME",
        help="another name that the thing may have had. Give it again for more names",
    )
    recall.add_argument("--here", action="store_true", help="only work on this folder")

    remember = add(
        commands,
        "remember",
        "Write a note about this folder. You and your agents find it with `recall`, by its words.",
        'worker remember "the billing port is 4117"',
        "memory:remember",
    )
    remember.add_argument("text", nargs="+", help="one thing in one note, with its name in it")

    forget = add(
        commands,
        "forget",
        "Delete a task, a chat, a project, a connection, a person or a note, with all that belongs"
        " to it. Shows first what goes and what stays, then asks.",
        "worker forget task 3f9a",
        "memory:forget",
    )
    forget.add_argument("what", choices=("task", "chat", "project", "connection", "person", "note"))
    forget.add_argument(
        "which",
        nargs="?",
        help="the start of an id, the folder of a project (this one if left out), the name of a"
        " connection, or the name of a person (`me` for yourself)",
    )


def recall(args: argparse.Namespace) -> int:
    from ..connect import person
    from ..context.place import Reach, project_of
    from ..context.records import Records, render

    if person.an_agent():
        raise CliError(
            "This shows everything that you said here, so only you can use it. An agent that"
            " TheWorker runs has its tool `recall`, for the folder that it works on."
        )
    home = open_home(args)
    reach = Reach(project_of(home.db, home.owner, Path.cwd())) if args.here else Reach()
    found = Records(home.db).search(home.owner, " ".join(args.words), reach, others=args.also)
    say(clean(render(found, you=True)))
    return OK


def remember(args: argparse.Namespace) -> int:
    from ..connect import person
    from ..core import notes
    from ..core.errors import CoreError

    if person.an_agent():
        raise CliError("A note is what you say yourself, so an agent cannot write one here.")
    home = open_home(args)
    try:
        note = notes.remember(home, home.owner, Path.cwd(), " ".join(args.text))
    except CoreError as error:
        raise CliError(str(error)) from error
    say(f"Written down for this folder, with today's date: {note}")
    say("It is not put into any prompt. You and your agents find it by its words, with `recall`.")
    say(f"To take it back: worker forget note {note}")
    return OK


def forget(args: argparse.Namespace) -> int:
    from ..connect import person
    from ..core import forget as core
    from ..core.errors import CoreError

    if person.is_a_run() or not person.at_a_terminal():
        raise CliError("Only you can do this, at a terminal. An agent or a script cannot.")
    home = open_home(args)
    ident = _which(home, args.what, args.which)
    try:
        plan = core.plan(home, args.what, ident)
        _show(plan)
        if not _yes("This cannot be undone. Type `forget` to delete it: "):
            say("Nothing was deleted.")
            return ERROR
        done = core.forget(home, args.what, ident)
    except CoreError as error:
        raise CliError(str(error)) from error
    _tell(done)
    if copies := home.db.old_copies():
        say()
        say("These copies of all your data are from before an update. They still hold it:")
        for copy in copies:
            say(f"  {copy}")
        if _yes("Type `forget` to delete them too: "):
            core.delete_copies(home)
            say("The copies are deleted.")
        else:
            say("The copies stay.")
    return OK if not (done.left or done.unfinished) else ERROR


def _show(plan: Plan) -> None:
    say(clean(f"Forget the {plan.kind} {plan.name!r}?"))
    say()
    say("This goes:")
    for one in plan.goes:
        say(clean(f"  {one}"))
    say()
    say("This stays, because TheWorker cannot or must not delete it:")
    for one in plan.stays:
        say(clean(f"  {one}"))
    say()


def _tell(done: Done) -> None:
    if done.unfinished:
        say("Not finished yet. Nobody finds it here any more, but this is still to be deleted:")
        for one in done.unfinished:
            say(clean(f"  {one}"))
        say("TheWorker goes on with it by itself while it runs, also after a restart.")
    else:
        say("It is forgotten.")
    if done.left:
        say("Something like it still stands in these places. Look whether it matters:")
        for place in done.left:
            say(clean(f"  {place}"))
    else:
        say("A search through the database, the index and the files of TheWorker found no trace of")
        say("it. That means not found by these searches, and no more.")


def _yes(question: str) -> bool:
    try:
        return input(question).strip().lower() == "forget"
    except EOFError:
        return False


def _which(home: Home, what: str, which: str | None) -> str:
    from ..context.place import project_of
    from .tasks import match, resolve

    if what == "project":
        return project_of(home.db, home.owner, Path(which or ".").expanduser())
    if not which:
        raise CliError(f"Say which {what}, by the start of its id or by its name.", USAGE)
    if what == "task":
        return resolve(home, which)
    conn = home.db.read()
    if what == "chat":
        rows = conn.execute("SELECT id FROM chats WHERE owner = ?", (home.owner,))
        return match(which, [r["id"] for r in rows], what)
    if what == "note":
        rows = conn.execute("SELECT id FROM notes WHERE owner = ?", (home.owner,))
        return match(which, [r["id"] for r in rows], what)
    if what == "person" and which == "me":
        return home.owner
    table = {"connection": "connections", "person": "people"}[what]
    named = conn.execute(f"SELECT id, name FROM {table}").fetchall()  # noqa: S608
    same = [r["id"] for r in named if r["name"].casefold() == which.casefold()]
    if len(same) == 1:
        return str(same[0])
    if same:
        raise CliError(f"{len(same)} {table} have this name. Use an id: {', '.join(same)}", USAGE)
    return match(which, [r["id"] for r in named], what)
