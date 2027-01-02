"""The temporary places in which tasks are done again (`measure`), and taking away those that a
cut off process left. One in use holds a lock of its own, so that nobody takes it."""

from __future__ import annotations

import contextlib
import gc
import hashlib
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from ..core import pictures
from ..home import Home
from ..store.locks import held

_LOCK = "in-use"
_YOUNG_S = 60  # one just made may not have its lock yet


def prefix(home: Home) -> str:
    """Of this installation: another one's copies are not ours to take."""
    mark = hashlib.sha256(os.path.normcase(str(home.path)).encode()).hexdigest()[:10]
    return f"worker-measure-{mark}-"


@contextlib.contextmanager
def scratch(home: Home) -> Iterator[Path]:
    place = Path(tempfile.mkdtemp(prefix=prefix(home)))
    try:
        with held(place / _LOCK, 0):
            yield place
    finally:
        # Other threads keep a connection to the database of the copy until its owner is gone.
        gc.collect()
        _remove(place)


def sweep(home: Home) -> None:
    """For the sweep of due work: what no process uses any more."""
    for left in Path(tempfile.gettempdir()).glob(prefix(home) + "*"):
        try:
            if left.stat().st_mtime > time.time() - _YOUNG_S:
                continue
            with held(left / _LOCK, 0):
                pass
        except (TimeoutError, OSError):
            continue
        _remove(left)


def _remove(place: Path) -> None:
    def again(function: Callable[[str], object], path: str, _: BaseException) -> None:
        with contextlib.suppress(OSError):
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            function(path)

    # What a program that is still ending holds is taken away by a later sweep.
    shutil.rmtree(pictures.long(place), onexc=again)
