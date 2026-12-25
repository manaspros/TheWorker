"""The pieces every command group builds its arguments from."""

from __future__ import annotations

import argparse

type Commands = argparse._SubParsersAction[Parser]


class Parser(argparse.ArgumentParser):
    def __init__(self, *args: object, **kwargs: object) -> None:
        kwargs.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]


def add(
    commands: Commands,
    name: str,
    help_: str,
    example: str,
    handler: str,
) -> Parser:
    """A subcommand with its help line, an example, and the function that runs it."""
    parser = commands.add_parser(
        name, help=help_, description=help_, epilog=f"example:\n  {example}"
    )
    parser.set_defaults(handler=handler)
    return parser
