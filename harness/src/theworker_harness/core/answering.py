"""Answer a question with a reader, in the process that holds the run of the one who asks.

The tool of an agent only stores its question. The process that holds the run answers it, so the
question ends with the run, also when the tool was called through `worker mcp` in another process.
`worker ask`, `worker ask-server` and the page do the same work themselves.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import replace

from ..context.messages import most_tokens
from ..engines import registry
from ..home import Home
from ..types import Engine, Finished, Reader
from . import asking, asks, caps, copying, reading
from .asking import Asker, Other
from .errors import CoreError, Refused
from .reading import Answer, Purse

Engines = Callable[[], Mapping[str, Engine]]  # those that can be used now; may take a moment
Pays = Callable[[sqlite3.Connection], Purse]

_POLL_S = 0.2
_AROUND = 100  # tokens that a provider puts around the parts of a request
_BUSY = f"{asks.AT_ONCE} other questions are being answered on this computer. Ask again later."
_log = logging.getLogger(__name__)


@asynccontextmanager
async def offered(home: Home, run_id: str, engines: Engines, pays: Pays) -> AsyncIterator[None]:
    """While this is open, the questions of a run are answered. Leaving it stops the reader."""
    with home.db.tx() as tx:
        asks.serve(tx, run_id)
    server = asyncio.create_task(_serve(home, run_id, engines, pays))
    try:
        yield
    finally:
        server.cancel()
        await asyncio.gather(server, return_exceptions=True)
        with suppress(sqlite3.OperationalError), home.db.tx() as tx:
            asks.serve_no_more(tx, run_id)


async def _serve(home: Home, run_id: str, engines: Engines, pays: Pays) -> None:
    jobs: dict[str, asyncio.Task[None]] = {}
    try:
        while True:
            await asyncio.sleep(_POLL_S)
            with suppress(sqlite3.OperationalError):  # busy: look again
                for ask_id in asks.waiting(home.db.read(), run_id):
                    if ask_id not in jobs:
                        jobs[ask_id] = asyncio.create_task(_one(home, ask_id, engines, pays))
    finally:
        for job in jobs.values():
            job.cancel()
        await asyncio.gather(*jobs.values(), return_exceptions=True)


async def _one(home: Home, ask_id: str, engines: Engines, pays: Pays) -> None:
    ask = asks.get(home, ask_id)
    try:
        if ask.task_id is None or ask.run_id is None or ask.about_task is None:
            raise ValueError("a question of a run is about a task")
        asker = asking.asker_of(home, ask.owner, ask.task_id, ask.run_id)
        other = asking.open_task(home, asker, ask.about_task)
    except CoreError as error:
        with home.db.tx() as tx:
            _end(tx, ask_id, Answer("state", "failed", why=str(error)))
        return
    await answer(home, ask_id, asker, other, ask.question, engines, pays)


async def ask_now(
    home: Home, asker: Asker, other: Other, question: str, engines: Engines, pays: Pays
) -> str:
    """For those who are in no run: the person, and agents outside."""
    question = asking.plain(question)
    if not question:
        return asking.stands(other)
    ask_id, known = await asyncio.to_thread(put, home, asker, other, question)
    if not known:
        await answer(home, ask_id, asker, other, question, engines, pays)
    return asking.told(home, other, ask_id)


def put(
    home: Home, asker: Asker, other: Other, question: str, open_at_most: int | None = None
) -> tuple[str, bool]:
    """Store a question, and whether code has answered it already. If not, `answer` comes next."""
    known = asking.from_code(home, asker, other, question)
    with home.db.tx() as tx:
        if open_at_most is not None and asks.open_of(tx, asker.owner) >= open_at_most:
            raise Refused("Wait for the answers to your last questions.")
        ask_id = asking.add(tx, asker, other, question)
        if known is not None:
            asks.end(tx, ask_id, known.way, known.status, known.stored())
    return ask_id, known is not None


async def answer(
    home: Home,
    ask_id: str,
    asker: Asker,
    other: Other,
    question: str,
    engines: Engines,
    pays: Pays,
) -> None:
    """Ends the question, whatever happens. If the record does not say it, a copy may know."""
    result, finished = Answer("state", "failed", why="The run that asked has ended."), None
    copy: copying.Chosen | None = None
    second: str | None = None
    try:
        if other.withheld:
            result = Answer("state", "refused", why=other.withheld)
            return
        request = await asyncio.to_thread(reading.prompt, other.record, question)
        size = most_tokens(reading.SYSTEM + request) + _AROUND
        chosen = await _begin(home, ask_id, asker, other, size, engines, pays)
        if isinstance(chosen, Answer):
            result = chosen
            return
        reader, purse = chosen
        result = replace(result, way="reader")
        finished, result = await reading.read(reader, other.record, request, purse.most)
        if result.status != "failed":
            changed = await asyncio.to_thread(other.record.changed, other.folder)
            result = replace(result, changed=changed)
        elif asker.owner != home.owner:  # its words can name the server's folders
            result = replace(result, why="The reader failed.")
        if result.status == "not_said" and asks.copies_on(home.db.read()):
            found = await _copy(home, asker, other, question, engines)
            if isinstance(found, str):
                result = replace(result, why=f"A copy of it was not asked. {found}")
            else:
                copy = found
    except Exception as error:
        _log.exception("question %s", ask_id)
        result = Answer("reader", "failed", why=f"The reader failed: {type(error).__name__}.")
    finally:
        with home.db.tx() as tx:
            if copy is not None:
                # In one moment, so that whoever waits sees that there is more to come.
                second = asking.add(tx, asker, other, question)
                result = replace(result, copy=second)
            _end(tx, ask_id, result, finished)
            if second is not None and copy is not None and not _starts(tx, second, copy, pays):
                second = None
    if second is not None and copy is not None:
        await _ask_copy(home, second, copy)


async def ask_a_copy(
    home: Home,
    asker: Asker,
    other: Other,
    question: str,
    engines: Engines,
    pays: Pays,
    *,
    first: Callable[[str], None] = lambda _text: None,
) -> str:
    """For the person, who wants no reader first. `first` gets what it may cost, before it does."""
    question = asking.plain(question)
    if not question:
        raise Refused("Write a question.")
    if not asks.copies_on(home.db.read()):
        raise Refused(f"{copying.OFF} To switch them on: {copying.SWITCH_ON}")
    found = await _copy(home, asker, other, question, engines)
    with home.db.tx() as tx:
        ask_id = asking.add(tx, asker, other, question)
        if isinstance(found, str):
            asks.end(tx, ask_id, "copy", "refused", Answer("copy", "refused", why=found).stored())
        elif not _starts(tx, ask_id, found, pays):
            found = ""
    if not isinstance(found, str):
        first(copying.highest(found))
        await _ask_copy(home, ask_id, found)
    return asking.told(home, other, ask_id)


async def _copy(
    home: Home, asker: Asker, other: Other, question: str, engines: Engines
) -> copying.Chosen | str:
    try:
        there = await asyncio.to_thread(engines)
        return await asyncio.to_thread(copying.choose, home, there, asker, other, question)
    except Exception as error:  # the reader's answer is still good
        _log.exception("a copy of %s", other.task.id if other.task else other.about)
        return f"It could not be made: {type(error).__name__}."


def _starts(tx: sqlite3.Connection, ask_id: str, copy: copying.Chosen, pays: Pays) -> bool:
    """Takes the place of the copy, or ends its question with the reason why not."""
    try:
        why = copying.refuses(tx, copy, pays(tx))
    except Exception as error:  # what stands in this transaction already is to stay
        _log.exception("question %s", ask_id)
        failed = Answer("copy", "failed", why=f"It could not start: {type(error).__name__}.")
        asks.end(tx, ask_id, "copy", "failed", failed.stored())
        return False
    if why:
        asks.end(tx, ask_id, "copy", "refused", Answer("copy", "refused", why=why).stored())
        return False
    most = (copy.tokens, copy.microusd)
    asks.begin(tx, ask_id, copy.copy.engine, copy.version, copy.copy.model, way="copy", most=most)
    return True


async def _ask_copy(home: Home, ask_id: str, chosen: copying.Chosen) -> None:
    other = chosen.other
    result, copied = Answer("copy", "failed", why="The run that asked has ended."), None
    try:
        copied, result = await copying.ask(chosen)
        if result.status != "failed":
            changed = await asyncio.to_thread(other.record.changed, other.folder)
            result = replace(result, changed=changed)
    except Exception as error:
        _log.exception("question %s", ask_id)
        result = Answer("copy", "failed", why=f"It failed: {type(error).__name__}.")
    finally:
        with home.db.tx() as tx:
            _end(tx, ask_id, result, copied.finished if copied else None)
            copying.note(tx, chosen, copied)


async def _begin(
    home: Home, ask_id: str, asker: Asker, other: Other, size: int, engines: Engines, pays: Pays
) -> tuple[Reader, Purse] | Answer:
    """The reader, once there is a place for it; or why there is none. `size` is the most tokens
    that the request can have. What allows it is looked at again in the transaction that takes the
    place: others asked, and paid, while this one waited."""
    with home.db.tx() as tx:
        purse = pays(tx)
    if purse.refuses:
        return Answer("state", "refused", why=purse.refuses)
    there = await asyncio.to_thread(engines)
    reader = await asyncio.to_thread(
        reading.choose, home, there, asker.owner, other.providers, other.models, size, purse
    )
    if isinstance(reader, Answer):
        return reader
    deadline = time.monotonic() + asks.WAIT_S
    while True:
        with home.db.tx() as tx:
            purse = pays(tx)
            if purse.refuses:
                return Answer("state", "refused", why=purse.refuses)
            if not reading.may_read(there, asker.owner):
                return Answer("state", "refused", why=reading.USED_UP)
            why = reading.refusal(home, tx, reader, asker.owner, other.providers, size, purse)
            if why is not None:
                return why
            mine = asks.reserved(tx, "a.owner = ?", (asker.owner,))[0]
            wait = purse.later or (
                None if reading.may_read(there, asker.owner, mine) else asks.CROWDED
            )
            if asks.working(tx) >= asks.AT_ONCE:
                wait = _BUSY
            if wait is None:
                asks.begin(tx, ask_id, reader.engine, None, reader.model)
                return reader, purse
        if time.monotonic() > deadline:
            return Answer("state", "refused", why=wait)
        await asyncio.sleep(_POLL_S)


def _end(
    tx: sqlite3.Connection, ask_id: str, answer: Answer, finished: Finished | None = None
) -> None:
    if finished is not None:
        asks.spent(tx, ask_id, finished.usage, finished.cost_microusd)
    asks.end(tx, ask_id, answer.way, answer.status, answer.stored())


def usable(home: Home) -> Engines:
    """For a process that holds no engines: those with a reader that are set up."""

    def there() -> dict[str, Engine]:
        found = registry.load(home)
        return {
            name: engine
            for name, engine in found.items()
            if hasattr(engine, "readers") and engine.probe().available
        }

    return there


def purse_of(asker: Asker, other: Other) -> Pays:
    return outside if asker.outside or other.task is None else the_person


# --- Who pays -------------------------------------------------------------------------------------


def the_person(tx: sqlite3.Connection) -> Purse:
    """A question of the person about a task counts for the day, like a message to a chat."""
    held = caps.held(tx, by_person=True)
    purse = Purse(held, asks.CROWDED if caps.crowded(tx, None) else None)
    return purse.within(caps.left(tx, None))


def outside(tx: sqlite3.Connection) -> Purse:
    left = asks.outside_left(tx)
    if left <= 0:
        why = "No money is left today for questions about, or from, agents outside TheWorker."
        if asks.outside_limit(tx) == 0:
            why = "No money is set for questions about, or from, agents outside TheWorker."
        return Purse(f"{why} The person sets it: worker ask-rules --outside-usd 1")
    held = caps.held(tx, by_person=False)
    purse = Purse(held, asks.CROWDED if caps.crowded(tx, None, by_person=False) else None)
    own = caps.Left(None, left, asks.reserved(tx, "a.outside = 1"))
    return purse.within([own, *caps.left(tx, None, by_person=False)])
