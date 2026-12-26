"""Where code mode may run. Asked at every way in, not only where it is switched on."""

from __future__ import annotations

import sys
from pathlib import Path

from ..connect import site
from ..home import Home
from . import worker

HOSTED = (
    "Code mode does not run on a hosted server: a program that got out of its interpreter would"
    " reach the data and sign-ins of everybody there. The bot uses its tools directly."
)


def unusable() -> str | None:
    """Why this installation cannot start the interpreter, as far as its files show."""
    # By its name: a packed app's own executable would start the app and not the worker.
    python = Path(sys.executable or "")
    named = python.name.lower().startswith(("python", "pypy"))
    if getattr(sys, "frozen", False) or not named or not python.is_file():
        return (
            "Code mode cannot run here: it needs a Python interpreter to start its worker, and"
            " this installation has none that it can use."
        )
    if not Path(worker.__file__).is_file():
        return (
            "Code mode cannot run here: the script of its worker is not part of this installation."
        )
    if not worker.binary().is_file():
        return "Code mode cannot run here: the program `monty` is not installed next to Python."
    return None


def why_not(home: Home) -> str | None:
    return HOSTED if site.is_hosted(home) else unusable()
