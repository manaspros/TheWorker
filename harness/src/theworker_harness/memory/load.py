"""Which memory is used, and how one that somebody else wrote is called.

In config.toml:

[memory]
use = "words"           # or "package.module:Name", or "C:/folder/file.py:Name"
half_life_days = 90     # older texts count less: in this time half of what age can take. 0: off
least = 0.75            # what a text counts at least, however old it is, from 0 to 1
neighbours = false      # for `words`: words that stand side by side in the question count more so
[memory.options]        # for a memory of somebody else, as it wants them

A memory of somebody else is a part of this program and has the rights of the person. It is no
sandbox. What is done here is that it cannot stop the work: it runs in one thread of its own, and
who asks it waits for a limited time. A thread cannot be ended, so while a call hangs, everybody
else is told so at once, and no second thread is started.
"""

from __future__ import annotations

import gc
import hashlib
import importlib
import importlib.util
import json
import logging
import math
import operator
import queue
import sqlite3
import sys
import threading
import time
import tomllib
from collections.abc import Callable, Iterable
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Any

from ..store.locks import held
from .port import Answer, Match, Memory
from .words import Words

_log = logging.getLogger(__name__)
WORDS = "words"
ANSWER_S = 10.0  # for one call
LOAD_S = 60.0  # to start: it may have a model to read
_MOST = 10_000  # matches that are looked at
_BACK = "To go back to the one that comes with TheWorker: worker memory use words"


class NotAnswered(RuntimeError):
    """The memory cannot be asked. The text is for the person, or for an agent that tells them."""

    failed: BaseException | None = None
    """What the memory raised. Its words may repeat a text or a key, so it is no cause that a log
    would show. Only the check says it, which gives a memory made-up texts."""


class Hangs(NotAnswered):
    """It was asked and did not come back in time."""


class Changed(NotAnswered):
    """It was not asked, or its answer does not count, as another one is used by now."""


# --- What the person chose ------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    use: str = WORDS
    half_life_days: float = 90
    least: float = 0.75
    neighbours: bool = False
    options: dict[str, Any] = field(default_factory=dict)


_read: dict[Path, tuple[bytes, Settings]] = {}


def settings(home: Path) -> Settings:
    """Read again for each search, so that a change counts at once. It is parsed only when it is
    another text."""
    path = home / "config.toml"
    try:
        raw = _bytes(path)
    except FileNotFoundError:
        return Settings()
    except OSError as error:
        raise NotAnswered(f"{path} could not be read: {error.strerror or error}") from None
    known = _read.get(path)
    if known is None or known[0] != raw:
        known = _read[path] = (raw, _parse(path, raw))
    return known[1]


def _bytes(path: Path) -> bytes:
    """Windows refuses a file for the moment in which another program puts a new one there."""
    for _ in range(5):
        try:
            return path.read_bytes()
        except PermissionError:
            time.sleep(0.05)
    return path.read_bytes()


def _parse(path: Path, raw: bytes) -> Settings:
    try:
        found = tomllib.loads(raw.decode("utf-8-sig")).get("memory", {})
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise NotAnswered(f"{path} could not be read: {error}") from None

    def wrong(what: str) -> NotAnswered:
        return NotAnswered(f"{path}: under [memory], {what}")

    if not isinstance(found, dict):
        raise wrong("there have to be settings.")
    if unknown := found.keys() - Settings.__dataclass_fields__.keys():
        raise wrong(
            f"{sorted(unknown)[0]} is no setting. An option of a memory of somebody else"
            " belongs under [memory.options]."
        )
    options = found.get("options", {})
    if not isinstance(options, dict):
        raise wrong("options have to be a table of their own: [memory.options].")
    chosen = {"neighbours": options["neighbours"]} if "neighbours" in options else {}
    chosen |= found
    use, half_life = chosen.get("use", WORDS), chosen.get("half_life_days", Settings.half_life_days)
    least, neighbours = (
        chosen.get("least", Settings.least),
        chosen.get("neighbours", Settings.neighbours),
    )
    if not isinstance(use, str) or not use:
        raise wrong('use has to be "words" or a memory such as "package.module:Name".')
    if not _number(half_life) or not 0 <= half_life <= sys.float_info.max:
        raise wrong("half_life_days has to be a number of days, or 0 for off.")
    if not _number(least) or not 0 <= least <= 1:
        raise wrong("least has to be a number from 0 to 1.")
    if use == WORDS and not isinstance(neighbours, bool):
        raise wrong("neighbours has to be true or false.")
    return Settings(use, half_life, least, bool(neighbours), options)


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


# --- Somebody else's memory -----------------------------------------------------------------------


def maker(use: str, folder: Path, options: dict[str, Any]) -> Callable[[], Memory]:
    """What makes the memory, when it is called. Nothing of it runs before that."""

    def make() -> Memory:
        if not folder.is_dir():  # one that was deleted is not made again, with nothing in it
            raise FileNotFoundError(folder)
        if use == WORDS:  # only to check it. In use it stands in the database of the harness
            return _Alone(folder, options)
        made: Memory = _class(use)(folder, options)
        return made

    return make


class _Alone(Words):
    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        self._own = sqlite3.connect(folder / "words.db", isolation_level=None)
        self._own.execute("PRAGMA secure_delete=ON")
        super().__init__(self._own, neighbours=options.get("neighbours", Settings.neighbours))

    def close(self) -> None:
        self._own.close()


def _class(use: str) -> Any:
    place, _, name = use.rpartition(":")
    if not name.isidentifier() or len(place) < 2:
        raise ValueError('it has to be named as "package.module:Name" or "C:/folder/file.py:Name"')
    if not place.endswith(".py"):
        return getattr(importlib.import_module(place), name)
    path = Path(place)
    if not path.is_absolute():
        raise ValueError("the file has to be named with its whole path")
    module = f"worker_memory_{hashlib.sha256(str(path).encode()).hexdigest()[:12]}"
    spec = importlib.util.spec_from_file_location(module, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} is no Python file")
    loaded = sys.modules[module] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return getattr(loaded, name)


@dataclass(frozen=True)
class Said:
    """What a memory says about itself."""

    name: str
    version: str
    sends_out: str
    uses_names: bool
    options: str = ""  # the `fingerprint` of those that it was started with


def fingerprint(options: dict[str, Any]) -> str:
    """Says whether options are still the same, and not what they are: a key may be one of them."""
    return hashlib.sha256(json.dumps(options, sort_keys=True, default=repr).encode()).hexdigest()


class _Job[T]:
    def __init__(self, do: Callable[[Memory], T]) -> None:
        self.do = do
        self.done = threading.Event()
        self.given_up = False
        self.result: T | None = None
        self.error: BaseException | None = None


class Guarded:
    """One memory in its one thread. `call` returns in time, whatever the memory does.

    `lock` is held, shared with other programs, for as long as anything of the memory may still run,
    also after nobody waits for it any more. Who gets it alone can delete the folder for good."""

    def __init__(
        self, use: str, make: Callable[[], Memory], folder: str = "", lock: Path | None = None
    ) -> None:
        self.use, self.folder = use, folder  # as in `records.Used`
        self._make, self._lock = make, lock
        self._turn = threading.Lock()  # for `_ended`, and what is put into `_jobs`
        self._ended = False
        self._jobs: queue.SimpleQueue[_Job[Any] | None] = queue.SimpleQueue()
        self._running: _Job[Any] | None = None
        self._late: _Job[Any] | None = None  # it did not come back in time, and still runs
        self._said: Said | None = None
        # As a daemon, so that a call that hangs does not keep this program from ending.
        self._thread = threading.Thread(target=self._work, name=f"memory {use}", daemon=True)
        self._thread.start()

    def said(self) -> Said:
        """Loads it the first time."""
        if self._said is None:
            self._said = self.call(_said, LOAD_S)
        return self._said

    def call[T](self, do: Callable[[Memory], T], seconds: float | None = None) -> T:
        """`do` runs in the thread of the memory, with it. Only one at a time."""
        job = _Job(do)
        with self._turn:
            if self._ended:
                raise self.changed()
            if self._late is not None and not self._late.done.is_set():
                raise Hangs(f"The memory {self.use} still hangs in an earlier call. {_BACK}")
            self._jobs.put(job)
        seconds = ANSWER_S if seconds is None else seconds
        if not job.done.wait(seconds):
            job.given_up = True
            self._late = self._running
            raise Hangs(f"The memory {self.use} did not answer within {seconds:g} seconds. {_BACK}")
        if isinstance(job.error, Changed):
            raise self.changed()
        if job.error is not None:
            kind = type(job.error).__name__
            _log.warning("the memory %s failed with %s", self.use, kind)
            error = NotAnswered(
                f"The memory {self.use} did not answer, it failed with {kind}. {_BACK}"
            )
            error.failed = job.error
            raise error
        return job.result  # type: ignore[return-value]

    def changed(self) -> Changed:
        return Changed(f"The memory {self.use} was changed at this moment. Ask again.")

    def end(self, seconds: float = 0) -> None:
        """After the call that runs now. Then it has nothing open any more. Who still waits for a
        turn is told at once that it was changed."""
        with self._turn:
            self._ended = True
            while not self._jobs.empty():  # only its own thread takes something out beside us
                with suppress(queue.Empty):
                    if job := self._jobs.get_nowait():
                        job.error = self.changed()
                        job.done.set()
            self._jobs.put(None)
        self._thread.join(seconds)

    def _work(self) -> None:
        memory: Memory | None = None
        with ExitStack() as open_:
            while (job := self._jobs.get()) is not None:
                self._running = job
                if not job.given_up:
                    try:
                        if memory is None:
                            memory = self._start(open_)
                        job.result = job.do(memory)
                    except BaseException as error:  # also when it wants to end this program
                        job.error = error
                job.done.set()
            self._let_go(memory)
            del memory
            self._running = self._late = job = None  # an error in one of them holds the memory
            gc.collect()  # what it has open may stand in a circle

    def _start(self, open_: ExitStack) -> Memory:
        with ExitStack() as trying:
            if self._lock:
                try:
                    trying.enter_context(held(self._lock, 1, shared=True))
                except TimeoutError:  # its folder is being deleted
                    raise self.changed() from None
            memory = self._make()
            open_.push(trying.pop_all())
        return memory

    def _let_go(self, memory: Memory | None) -> None:
        try:
            if callable(close := getattr(memory, "close", None)):
                close()
        except BaseException as error:
            _log.warning("the memory %s failed with %s", self.use, type(error).__name__)


def _said(memory: Memory) -> Said:
    def text(name: str, default: str) -> str:
        return " ".join(str(getattr(memory, name, default)).split())[:300]

    return Said(
        text("name", type(memory).__name__),
        text("version", "1"),
        text("sends_out", ""),
        bool(getattr(memory, "uses_names", False)),
    )


def plain(answer: Answer) -> Answer:
    """What a memory returned, as plain values. In its own thread, as even reading it can hang.
    What is no number is left out. Which numbers and words may be shown is not decided here."""
    matches = []
    for one in islice(answer.matches, _MOST):
        try:
            match = Match(operator.index(one.id), float(one.relevance), str(one.found_as))
        except (AttributeError, TypeError, ValueError, OverflowError):
            continue
        if 0 < match.id < 2**63 and 0 < match.relevance < math.inf:
            matches.append(match)
    knows = answer.knows_name
    return Answer(
        matches,
        _strings(answer.too_common),
        _strings(answer.missing),
        None if answer.looked_for is None else _strings(answer.looked_for),
        knows if isinstance(knows, bool) else None,
    )


def _strings(found: Iterable[object]) -> list[str]:
    return [one for one in islice(found, 200) if isinstance(one, str)]


# --- The one that runs here -----------------------------------------------------------------------

_open: dict[Path, tuple[tuple[Path, str, str], Guarded]] = {}
_lock = threading.Lock()


def lock_of(home: Path, folder: str) -> Path:
    """Of the data of one memory: see `Guarded`."""
    return home / "locks" / f"memory-{folder}"


def guarded(home: Path, use: str, folder: Path, options: dict[str, Any]) -> Guarded:
    """One for each home, for as long as the same memory with the same options is wanted."""
    wanted = (folder, use, repr(options))
    with _lock:
        known = _open.get(home)
        if known and known[0] == wanted:
            return known[1]
        if known:
            known[1].end()
        lock = lock_of(home, folder.name)
        made = Guarded(use, maker(use, folder, options), folder.name, lock)
        _open[home] = (wanted, made)
        return made


def close(home: Path, seconds: float = 0, *, but: str = "") -> None:
    """`but`: the folder of the one that stays."""
    with _lock:
        known = _open.get(home)
        if known and known[1].folder != but:
            del _open[home]
        else:
            known = None
    if known:
        known[1].end(seconds)
