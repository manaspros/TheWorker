"""What only a person decides: which programs run here, and which skills the bots follow."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterable
from typing import Literal

from ..engines.process import in_a_run
from ..home import LOCAL_OWNER
from ..store.events import emit

_OF_A_RUN = ("WORKER_RUN_ID", "WORKER_RUN_TOKEN")  # what a process of a run has from us


def is_a_run() -> bool:
    """A hurdle and no wall: a variable can be removed, and a process that another program starts
    is not in the run's job."""
    return any(os.environ.get(name) for name in _OF_A_RUN) or in_a_run()


def tell(
    tx: sqlite3.Connection, people: Iterable[str], about: Literal["program", "skill"], text: str
) -> None:
    """So that a yes that nobody of them gave does not stay unseen."""
    for person in dict.fromkeys((LOCAL_OWNER, *people)):
        emit(tx, person, "notice", {"about": about, "text": text})
