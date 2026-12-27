"""What was said before: find it again."""

from __future__ import annotations

import argparse
from pathlib import Path

from .context import open_home
from .output import OK, CliError, clean, say
from .parse import Commands, add


def register(commands: Commands) -> None:
    recall = add(
        commands,
        "recall",
        "Find what you and the agents said before, by its words. No model is asked.",
        'worker recall "billing port"',
        "memory:recall",
    )
    recall.add_argument("words", nargs="+", help="rare words find more than common ones")
    recall.add_argument("--here", action="store_true", help="only work on this folder")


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
    found = Records(home.db).search(home.owner, " ".join(args.words), reach)
    say(clean(render(found, you=True)))
    return OK
