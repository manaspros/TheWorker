"""What most commands need: the data folder and the engines."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from .output import CliError

if TYPE_CHECKING:
    from ..home import Home
    from ..types import Engine


def open_home(args: argparse.Namespace) -> Home:
    from ..home import Home

    try:
        return Home.open(args.home)
    except (OSError, RuntimeError) as error:
        raise CliError(f"Cannot open the data folder: {error}") from error


def load_engines(home: Home) -> dict[str, Engine]:
    from ..core.controls import EngineControls
    from ..engines import registry

    try:
        return registry.load(home, controls=EngineControls(home))
    except registry.ConfigError as error:
        raise CliError(str(error)) from error
