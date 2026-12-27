"""What only a person decides: which programs run here, and which skills the bots follow."""

from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Iterable
from typing import Literal

from ..engines.process import in_a_run
from ..home import LOCAL_OWNER
from ..store.events import emit

_OF_A_RUN = ("WORKER_RUN_ID", "WORKER_RUN_TOKEN")  # what a process of a run has from us

_OF_AN_AGENT = ("CLAUDECODE", "AI_AGENT")  # what Claude Code and others give their commands


def is_a_run() -> bool:
    """A hurdle and no wall: a variable can be removed, and a process that another program starts
    is not in the run's job."""
    return any(os.environ.get(name) for name in _OF_A_RUN) or in_a_run()


def at_a_terminal() -> bool:
    """Whether a person typed this. A program that an agent starts has no terminal, or the
    variables of that agent. A hurdle and no wall too."""
    return _terminal() and not any(os.environ.get(name) for name in _OF_AN_AGENT)


def an_agent() -> bool:
    """Whether an agent started this, ours or another one, as far as its variables say so."""
    return is_a_run() or agent_of() != "another program" or bool(os.environ.get("AI_AGENT"))


def agent_of() -> str:
    """Whose agent started this program, if its variables say so: the provider that reads what the
    program prints."""
    if os.environ.get("CLAUDECODE"):
        return "anthropic"
    if any(name.startswith("CODEX_") and name != "CODEX_HOME" for name in os.environ):
        return "openai"
    return "another program"


def _terminal() -> bool:
    return all(s is not None and s.isatty() for s in (sys.stdin, sys.stdout))


def tell(
    tx: sqlite3.Connection, people: Iterable[str], about: Literal["program", "skill"], text: str
) -> None:
    """So that a yes that nobody of them gave does not stay unseen."""
    for person in dict.fromkeys((LOCAL_OWNER, *people)):
        emit(tx, person, "notice", {"about": about, "text": text})
