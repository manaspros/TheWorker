"""The `worker` command. Only argparse here; each command imports what it needs."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import (
    ask,
    bots,
    chat,
    demo,
    init,
    memory,
    models,
    saved,
    schedule,
    serve,
    signin,
    skills,
    system,
    tasks,
    undo,
    usage,
)
from .output import ERROR, USAGE, CliError, complain, setup
from .parse import Parser

EXIT_CODES = """exit codes:
  0  proven done, or the command worked
  1  error
  2  wrong usage
  3  waiting on you
  4  not done yet; it will continue by itself
"""


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(
        prog="worker",
        description="Give work to an agent. It keeps going until code has proven it is done.\n"
        "With no command, `worker` opens a chat in this folder.",
        epilog='example:\n  worker do "make the tests pass" --check "pytest -q" --write\n\n'
        + EXIT_CODES,
    )
    parser.add_argument("--home", type=Path, help="data folder (default: WORKER_HOME or the usual)")
    parser.add_argument("--version", action="store_true", help="print the version")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", parser_class=Parser)
    for group in (
        init,
        tasks,
        undo,
        ask,
        memory,
        schedule,
        saved,
        models,
        chat,
        serve,
        system,
        skills,
        bots,
        signin,
        demo,
        usage,
    ):
        group.register(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    setup()
    parser = build_parser()
    argv = sys.argv[1:] if argv is None else argv
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args([*argv, "chat"])
    if args.version:
        from importlib.metadata import version

        print(f"worker {version('theworker-harness')}")
        return 0
    if args.home:
        # Engines, `worker mcp` and other children must use the same folder.
        os.environ["WORKER_HOME"] = str(args.home.expanduser().resolve())
    try:
        from importlib import import_module

        module, _, function = args.handler.partition(":")
        run = getattr(import_module(f".{module}", __package__), function)
        return int(run(args))
    except CliError as error:
        complain(str(error))
        return error.code
    except KeyboardInterrupt:
        complain("\nStopped. Tasks already created are kept and will continue.")
        return 130
    except BrokenPipeError:
        return ERROR
    except Exception as error:
        if os.environ.get("WORKER_DEBUG"):
            raise
        from ..core.when import WhenError

        if isinstance(error, WhenError):
            complain(str(error))
            return USAGE
        complain(f"Something went wrong: {error or type(error).__name__}")
        complain("Run `worker doctor`, or set WORKER_DEBUG=1 to see the details.")
        return ERROR


if __name__ == "__main__":
    sys.exit(main())
