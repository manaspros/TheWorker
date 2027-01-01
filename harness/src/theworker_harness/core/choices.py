"""Try a cheaper model first, and let the usual one go on when the checks fail.

A person decides this, for one kind of work in one folder. Their yes covers an engine, an address
and a model by name, and anything that changes there ends it: then they are asked again. A process
of a run or a job cannot say yes.

It takes part only where code can judge and nothing leaves the folder: the task names no engine and
no model, and has only command and file checks. Work of a bot, work with full access, and engines
that are not held to the folder are left out.

One task in five goes to the usual model first, drawn by code from the task's id. Without that the
usual model would only get what was too hard for the cheaper one, and could not be compared.

The trial ends by itself when it has lost what the person allowed. Going back to what they had
before needs no yes, and they are told. One cheaper first try runs at a time, so that the limit is
passed by at most one run.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import defaultdict
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal

from ..home import Home
from ..store.db import canonical, new_id, parse_time
from ..store.events import emit
from ..types import CommandCheck, FileCheck
from . import cheaper, clock, life, models, notices, reward, tasks
from .cheaper import Tally, Verdict
from .errors import NotFound, Refused
from .life import Task
from .model_counts import Try, folder_of, place, tries
from .models import Known, Picked

# For the model that goes on, by whether the folder is clean.
NOTE = {
    True: "Another model tried first; its work was put aside, and the folder is clean.",
    False: "Another model tried first; work from before is still in the folder.",
}
_LATEST = 40  # tries that say what the usual model costs
_log = logging.getLogger(__name__)

Unit = Literal["money", "tokens", "tries"]
Status = Literal["suggested", "yes", "no", "stopped"]


@dataclass(frozen=True)
class Limit:
    """What a trial may lose."""

    unit: Unit
    value: int  # money in micro-dollars


@dataclass(frozen=True)
class Terms:
    """Exactly what a yes covers."""

    task_class: str
    folder: Path
    first: Known
    usual: Known
    limit: Limit


@dataclass(frozen=True)
class Choice:
    id: str
    owner: str
    terms: Terms
    first_version: str | None
    usual_version: str | None
    drawn_every: int
    status: Status
    why: str
    created_at: datetime
    decided_at: datetime | None
    ended_at: datetime | None

    @property
    def short(self) -> str:
        return self.id.removeprefix("choice_")


def _from_row(r: sqlite3.Row) -> Choice:
    terms = Terms(
        r["task_class"],
        Path(r["folder"]),
        Known(**json.loads(r["first"])),
        Known(**json.loads(r["usual"])),
        Limit(r["limit_unit"], r["limit_value"]),
    )
    return Choice(
        r["id"],
        r["owner"],
        terms,
        r["first_version"],
        r["usual_version"],
        r["drawn_every"],
        r["status"],
        r["why"],
        parse_time(r["created_at"]),
        parse_time(r["decided_at"]) if r["decided_at"] else None,
        parse_time(r["ended_at"]) if r["ended_at"] else None,
    )


def all_(conn: sqlite3.Connection, owner: str) -> list[Choice]:
    """Newest first."""
    rows = conn.execute("SELECT * FROM model_choices WHERE owner = ? ORDER BY rowid DESC", (owner,))
    return [_from_row(r) for r in rows]


def find(conn: sqlite3.Connection, owner: str, text: str) -> Choice:
    """By its id or the beginning of it, as `worker models` shows it."""
    wanted = text.removeprefix("choice_")
    found = [c for c in all_(conn, owner) if wanted and c.short.startswith(wanted)]
    if len(found) != 1:
        raise NotFound("model choice")
    return found[0]


def get(conn: sqlite3.Connection, owner: str, choice_id: str) -> Choice:
    row = conn.execute(
        "SELECT * FROM model_choices WHERE id = ? AND owner = ?", (choice_id, owner)
    ).fetchone()
    if row is None:
        raise NotFound("model choice")
    return _from_row(row)


def open_(
    conn: sqlite3.Connection, owner: str, task_class: str, folder: Path, status: Status
) -> Choice | None:
    for found in all_(conn, owner):
        if (
            found.status == status
            and found.terms.task_class == task_class
            and place(found.terms.folder) == place(folder)
        ):
            return found
    return None


# --- What a yes covers ----------------------------------------------------------------------------


def terms(
    home: Home,
    owner: str,
    engine: str,
    name: str | None,
    task_class: str,
    folder: Path,
    usable: Sequence[str],
    limit: Limit | None = None,
) -> Terms:
    """What a person would say yes to. `usable` are the engines that can run now. Without `limit`
    it may lose what the usual model costs for a few tasks, if that is known."""
    if owner != home.owner:
        raise Refused("Models are chosen on your own computer, not on a server.")
    if not models.readable(home):
        raise Refused(f"{home.config_file} cannot be read. Repair it first.")
    task_class = tasks.class_name(task_class)
    folder = folder.expanduser()
    if not folder.is_dir():
        raise Refused(f"The folder {folder} does not exist.")
    folder = folder.resolve()
    if name is None or engine not in usable:
        raise Refused(
            f"{models.arm(engine, name)} cannot run here. Name an engine that can and one of its"
            " models, for example claude/haiku."
        )
    first, usual = models.known(home, engine, name), _usual(home, task_class, usable)
    if first.kind == "native" and first.id is None:
        raise Refused(f"There is no model {name!r} in {home.config_file}.")
    if _one_and_the_same(home.db.read(), first, usual):
        raise Refused(f"{first.label} is what does this work now.")
    for model in (first, usual):
        if why := _not_held(home, model):
            raise Refused(f"{model.label} {why}, so it takes no part in this.")
    if limit is None:
        cost = usual_cost(home.db.read(), home, owner, task_class, folder, usual)
        if cost is None or not models.tells_cost(home, first):
            raise Refused(
                "Say how much it may lose. What the usual model costs for such a task is not known"
                " yet, or the other one does not say its cost."
            )
        limit = Limit("money", max(1, round(cheaper.TASKS_AT_RISK * cost)))
    if limit.value <= 0:
        raise Refused("What it may lose must be more than 0.")
    if limit.unit == "money" and not models.tells_cost(home, first):
        raise Refused(
            f"The cost of {first.label} is not known, so a limit in money cannot be kept. Give one"
            " in tokens or tries."
        )
    return Terms(task_class, folder, first, usual, limit)


def _one_and_the_same(conn: sqlite3.Connection, a: Known, b: Known) -> bool:
    """Whether two names lead to one model."""
    if (a.engine, a.address) != (b.engine, b.address):
        return False
    said = [said_before(conn, model) or model.name for model in (a, b)]
    return said[0] == said[1] or (None not in said and models.same(said[0], said[1]))


def _usual(home: Home, task_class: str, usable: Sequence[str]) -> Known:
    """The model that does this kind of work now."""
    if not usable:
        raise Refused("No engine can run here.")
    return models.known(home, reward.choose(home, task_class, usable).engine)


def _not_held(home: Home, model: Known) -> str | None:
    """Why an engine is not held to the folder and the checks of a task."""
    if model.kind == "command":
        return "is a command, and nothing limits what a command does"
    if model.kind == "native" and models.may_run_commands(home):
        return "may run any command here"
    return None


def barred(task: Task) -> str | None:
    """Why this task always goes to the usual model."""
    if task.engine != "auto" or task.model is not None:
        return "it names its engine or model"
    if task.bot_id is not None:
        return "it belongs to a bot, with that bot's connections"
    if task.access == "full":
        return "it has full access"
    if not all(isinstance(c, CommandCheck | FileCheck) for c in task.contract.checks):
        return "a command or a file does not decide alone whether it is done"
    if task.limits.max_attempts < 2:
        return "it has only one attempt"
    return None


def in_words(found: Terms) -> list[str]:
    """Everything the yes covers, and what it can cost."""
    first, usual = found.first, found.usual
    return [
        f"For work of the kind {found.task_class!r} in {found.folder}: {first.label} tries first."
        f" When its checks fail, {usual.label} goes on.",
        f"{first.label} answers through {models.where(first)}. It can read this whole folder.",
        f"One task in {cheaper.DRAWN_EVERY} still starts with {usual.label}, so that both are"
        " counted." + (_AT_FIRST if _waits_for_costs(found) else ""),
        f"It stops by itself when it has lost {amount(found.limit)}. The run that passes this limit"
        " is still paid.",
    ]


_AT_FIRST = (
    f" At the start it is every second task, until the cost of {cheaper.PRICED} of them is known:"
    " only then can be said what is lost."
)


def _waits_for_costs(found: Terms) -> bool:
    """Whether the usual model will say what it costs, and the limit needs it."""
    return found.limit.unit == "money" and found.usual.kind in ("claude", "native")


def amount(limit: Limit) -> str:
    if limit.unit == "money":
        return _dollars(limit.value)
    return f"{limit.value:,} {limit.unit if limit.value != 1 else limit.unit[:-1]}"


def how_it_goes(choice: Choice, now: Account) -> list[str]:
    """The account of a trial, in words. They are counts of this trial and no promise."""
    first, usual, limit = choice.terms.first.label, choice.terms.usual.label, now.limit
    tally = now.tally
    said = [
        f"{first} was proven at {tally.proven} of {now.tried} first tries."
        if now.tried
        else f"No first try of {first} has been judged yet."
    ]
    if limit.unit == "money":
        if now.lost > 0:
            text = f"Lost so far: {_dollars(now.lost)} of the {amount(limit)} that you allowed."
        elif now.lost < 0:
            text = f"Not spent on {usual} so far: about {_dollars(-now.lost)}."
        else:
            text = f"Nothing lost so far, of the {amount(limit)} that you allowed."
        if tally.usual is None and _waits_for_costs(choice.terms):
            text += (
                f" Until the cost of {cheaper.PRICED} tasks that {usual} began in this trial is"
                " known, it gets every second task, and all that failed tries cost counts as lost."
            )
        elif tally.usual is None:
            text += (
                f" {usual} does not say what it costs, so all that failed tries cost counts as"
                " lost."
            )
        said.append(text)
    else:
        lost = amount(Limit(limit.unit, round(now.lost)))
        said.append(f"Used in failed tries: {lost} of the {amount(limit)} that you allowed.")
    if now.assumed:
        said.append(
            f"{now.assumed} of its runs did not say what they used. Each counts as a whole task."
        )
    if now.rescues:
        cost = "unknown" if now.rescue_cost is None else _dollars(now.rescue_cost)
        said.append(f"{usual} went on after {now.rescues} of them. Cost of one: {cost}.")
    if limit.unit != "money" or (tally.usual is None and not _waits_for_costs(choice.terms)):
        said.append("Whether it saves money cannot be said, because not every cost is known.")
    elif now.verdict is None and now.unpriced:
        said.append(
            f"Whether it saves cannot be said: what {now.unpriced} of the tasks cost is not known,"
            " so no average is known."
        )
    elif now.verdict is None:
        said.append(
            f"Whether it saves: not enough yet. That takes {cheaper.ENOUGH} first tries of {first}"
            f" ({now.compared[0]} so far) and {cheaper.PRICED} of {usual} that were drawn"
            f" ({now.compared[1]} so far), after the tasks of the start."
        )
    elif now.verdict.saves:
        said.append(
            f"It saves: these {now.verdict.tasks} tasks after the start cost"
            f" {now.verdict.share:.0%} less than the drawn ones, with the work of {usual} after a"
            " failure."
        )
    else:
        said.append(
            f"After {now.verdict.tasks} tasks since the start no saving of {cheaper.MARGIN:.0%} or"
            " more is shown."
        )
    return said


def _dollars(micro: float) -> str:
    return f"${micro / 1e6:.2f}" if micro >= 10_000 or micro < 1 else f"${micro / 1e6:.4f}"


# --- The person decides ---------------------------------------------------------------------------


def begin(home: Home, owner: str, seen: Terms, usable: Sequence[str]) -> str:
    """The person's yes to exactly `seen`."""
    models.need_person(home, owner)
    _check_same(home, owner, seen, usable)
    with home.db.tx() as tx:
        if running := open_(tx, owner, seen.task_class, seen.folder, "yes"):
            raise Refused(
                f"{running.terms.first.label} already tries first there. Stop that before you"
                " begin another."
            )
        if waits := open_(tx, owner, seen.task_class, seen.folder, "suggested"):
            tx.execute("DELETE FROM model_choices WHERE id = ?", (waits.id,))
        return add(tx, home, owner, seen, "yes", "You chose it.")


def _check_same(home: Home, owner: str, seen: Terms, usable: Sequence[str]) -> None:
    first = seen.first
    now = terms(
        home, owner, first.engine, first.name, seen.task_class, seen.folder, usable, seen.limit
    )
    if now != seen:
        raise Refused("Something changed since this was shown. Look at it again.")


def add(
    tx: sqlite3.Connection, home: Home, owner: str, made: Terms, status: Status, why: str
) -> str:
    choice_id, at = new_id("choice"), clock.stamp()
    decided = (owner, at) if status == "yes" else (None, None)
    tx.execute(
        "INSERT INTO model_choices(id, owner, task_class, folder, first, usual, first_version,"
        " usual_version, limit_unit, limit_value, drawn_every, status, why, created_at, decided_by,"
        " decided_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            choice_id,
            owner,
            made.task_class,
            str(made.folder),
            canonical(asdict(made.first)),
            canonical(asdict(made.usual)),
            said_before(tx, made.first),
            said_before(tx, made.usual),
            made.limit.unit,
            made.limit.value,
            cheaper.DRAWN_EVERY,
            status,
            why,
            at,
            *decided,
        ),
    )
    return choice_id


def said_before(conn: sqlite3.Connection, model: Known) -> str | None:
    """Its version, if it ever answered here or the config names it."""
    found = models.version(conn, model)
    return found if model.id or found != model.name else None


def decide(home: Home, owner: str, choice_id: str, yes: bool, usable: Sequence[str]) -> None:
    """Yes or no to a suggestion. A no holds for these versions of the two models."""
    models.need_person(home, owner)
    found = get(home.db.read(), owner, choice_id)
    if found.status != "suggested":
        raise Refused("This is decided already.")
    if yes:
        _check_same(home, owner, found.terms, usable)
    with home.db.tx() as tx:
        changed = tx.execute(
            "UPDATE model_choices SET status = ?, decided_by = ?, decided_at = ?"
            " WHERE id = ? AND status = 'suggested'",
            ("yes" if yes else "no", owner, clock.stamp(), choice_id),
        )
        if changed.rowcount != 1:
            raise Refused("This is decided already.")


def stop(home: Home, owner: str, choice_id: str) -> None:
    """Back to the usual model. What was counted stays."""
    models.need_person(home, owner)
    with home.db.tx() as tx:
        found = get(tx, owner, choice_id)
        if found.status != "yes":
            raise Refused("This is not running.")
        _end(tx, found, "You stopped it.", tell=False)


def _end(tx: sqlite3.Connection, choice: Choice, why: str, *, tell: bool = True) -> None:
    tx.execute(
        "UPDATE model_choices SET status = 'stopped', why = ?, ended_at = ? WHERE id = ?",
        (why, clock.stamp(), choice.id),
    )
    if tell:
        found = choice.terms
        text = (
            f"{found.first.label} does not try first any more for work of the kind"
            f" {found.task_class!r} in {found.folder}. {why} {found.usual.label} does this work"
            " again."
        )
        notices.tell(tx, choice.owner, "model", text)


# --- The clockwork asks ---------------------------------------------------------------------------


def pick(
    tx: sqlite3.Connection,
    home: Home,
    task: Task,
    usable: Sequence[str],
    can: Callable[[str, str | None], bool],
) -> Picked | None:
    """What this run starts because of a choice, or None for what it would start without one. `can`
    says whether an engine with a model may start now. A fault in here never stops a task."""
    try:
        with _whole(tx):
            return _picks(tx, home, task, usable, can)
    except Exception:
        _log.exception("could not look at the choice of models")
        return None


@contextmanager
def _whole(tx: sqlite3.Connection) -> Iterator[None]:
    """All of it or nothing, inside a transaction that goes on."""
    tx.execute("SAVEPOINT model_choice")
    try:
        yield
    except BaseException:
        tx.execute("ROLLBACK TO model_choice")
        raise
    finally:
        tx.execute("RELEASE model_choice")


def _picks(
    tx: sqlite3.Connection,
    home: Home,
    task: Task,
    usable: Sequence[str],
    can: Callable[[str, str | None], bool],
) -> Picked | None:
    if task.engine != "auto" or task.model is not None:
        return None
    before = tx.execute(
        f"SELECT r.id, m.pick, m.choice_id, {models.CUT_OFF.format(r='r')} AS cut FROM runs r"  # noqa: S608
        " LEFT JOIN run_models m ON m.run_id = r.id WHERE r.task_id = ? ORDER BY r.rowid",
        (task.id,),
    ).fetchall()
    # After a saved script the folder holds its work, so the task is no fair one for a trial.
    query = "SELECT 1 FROM runs WHERE task_id = ? AND engine = 'saved'"
    if tx.execute(query, (task.id,)).fetchone():
        return None
    ran = [r for r in before if not r["cut"]]
    if begun := next((r for r in ran if r["pick"] == "first"), None):
        choice = get(tx, task.owner, begun["choice_id"])
        failed = begun["id"] if ran[-1] is begun else None
        return _start_usual(tx, home, task, choice, can, "after", failed)
    if ran:
        return None  # it began without this choice, or the draw gave it to the usual model
    folder = folder_of(tx, home, str(task.workspace), task.parent_id)
    found = open_(tx, task.owner, task.task_class, folder, "yes")
    if found is None or barred(task) or not models.readable(home):
        return None
    if changed := _changed(tx, home, found, usable):
        _end(tx, found, changed)
        return None
    trial = account(tx, home, found)
    at_first = trial.tally.usual is None and _waits_for_costs(found.terms)
    every = cheaper.DRAWN_AT_FIRST if at_first else found.drawn_every
    if drawn(task.id, every):
        return _start_usual(tx, home, task, found, can, "drawn", None, every)
    first = found.terms.first
    if not can(first.engine, first.name) or _cannot_keep_its_limit(tx, home, task, first):
        return None
    if trial.running:
        return None
    if why := trial.over:
        _end(tx, found, why)
        return None
    why = f"You let {first.label} try first on {task.task_class!r} work here."
    return _picked(tx, task, Picked(first.engine, first.name, first.name, "first", found.id), why)


def drawn(task_id: str, every: int) -> bool:
    """Whether the usual model goes first. The id decides, so asking again changes nothing."""
    return int(sha256(f"first:{task_id}".encode()).hexdigest(), 16) % every == 0


def _start_usual(
    tx: sqlite3.Connection,
    home: Home,
    task: Task,
    choice: Choice,
    can: Callable[[str, str | None], bool],
    why: Literal["drawn", "after"],
    failed_run: str | None,
    every: int = cheaper.DRAWN_EVERY,
) -> Picked | None:
    engine = choice.terms.usual.engine
    if not can(engine, None):
        return None
    asked = models.known(home, engine).name
    words = {
        "drawn": f"One task in {every} starts with the usual model, so that both are counted.",
        "after": f"{choice.terms.first.label} tried first, and its checks did not pass.",
    }
    return _picked(tx, task, Picked(engine, None, asked, why, choice.id, failed_run), words[why])


def _picked(tx: sqlite3.Connection, task: Task, made: Picked, why: str) -> Picked:
    data = {"engine": made.engine, "model": made.asked, "why": why, "pick": made.pick}
    emit(tx, task.owner, "engine_chosen", data, task_id=task.id)
    return made


def _changed(
    tx: sqlite3.Connection, home: Home, choice: Choice, usable: Sequence[str]
) -> str | None:
    """Why the yes does not cover what would start now."""
    was = choice.terms
    ask = "Your yes was for what it was before."
    if models.known(home, was.first.engine, was.first.name) != was.first:
        return f"The model or the address behind {was.first.label} changed. {ask}"
    if models.known(home, was.usual.engine) != was.usual:
        return f"{was.usual.engine} would use another model now. {ask}"
    for model, version in ((was.first, choice.first_version), (was.usual, choice.usual_version)):
        now = said_before(tx, model)
        if version is not None and now is not None and now != version:
            return f"{model.label} is another version now: {now}, and before {version}. {ask}"
    if any(_not_held(home, model) for model in (was.first, was.usual)):
        return f"The built-in engine may run commands now. {ask}"
    if was.usual.engine in usable and _usual(home, was.task_class, usable) != was.usual:
        return f"Another engine does this work now. {ask}"
    return None


def _cannot_keep_its_limit(conn: sqlite3.Connection, home: Home, task: Task, first: Known) -> bool:
    """A task with a limit in money goes to no model of unknown cost."""
    if models.tells_cost(home, first):
        return False
    above: Task | None = task
    while above is not None:
        if above.limits.max_microusd is not None:
            return True
        above = life.load(conn, above.parent_id) if above.parent_id else None
    return False


def after_run(tx: sqlite3.Connection, home: Home, picked: Picked) -> None:
    """A cheaper first try has ended and is counted. Stop at once if it has lost enough, so that
    the person hears it now and not with the next task. A fault in here never loses the run."""
    try:
        with _whole(tx):
            _counted(tx, home, picked)
    except Exception:
        _log.exception("could not add up what a model lost")


def _counted(tx: sqlite3.Connection, home: Home, picked: Picked) -> None:
    row = tx.execute("SELECT * FROM model_choices WHERE id = ?", (picked.choice_id,)).fetchone()
    choice = _from_row(row)
    if choice.status != "yes":
        return
    tx.execute(
        "UPDATE model_choices SET first_version = coalesce(first_version, ?),"
        " usual_version = coalesce(usual_version, ?) WHERE id = ?",
        (
            said_before(tx, choice.terms.first),
            said_before(tx, choice.terms.usual),
            choice.id,
        ),
    )
    if why := account(tx, home, choice).over:
        _end(tx, choice, why)


# --- The account ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Account:
    limit: Limit
    tally: Tally  # of all that first tries used, in the unit of the limit
    tried: int  # first tries that were judged
    running: int
    assumed: int  # runs that did not say what they used, counted as one whole task
    unknown: int  # of these, runs that ended by themselves
    drawn: int  # tasks that the draw gave to the usual model
    rescues: int  # tasks that the usual model went on with
    rescue_cost: int | None  # what one of them took on average, in micro-dollars
    verdict: Verdict | None
    unpriced: int  # tasks of the trial, or drawn ones, of unknown cost: with one, no verdict
    compared: tuple[int, int]  # tasks after the start, that the cheaper and the usual one began

    @property
    def lost(self) -> float:
        return cheaper.lost(self.tally)

    @property
    def over(self) -> str | None:
        """Why no further first try may start."""
        if self.unknown and self.limit.unit != "tries":
            return "A run did not say what it used, so the limit on the loss cannot be kept."
        if self.lost >= self.limit.value:
            return f"It has lost the {amount(self.limit)} that you allowed."
        return None


def usual_tries(
    conn: sqlite3.Connection, home: Home, owner: str, task_class: str, folder: Path, usual: Known
) -> list[Try]:
    """Its latest first tries, as it is now, at such tasks that a cheaper model could have begun."""
    here = [t for t in tries(conn, home, owner, task_class) if place(t.folder) == place(folder)]
    return _comparable(conn, here, usual, said_before(conn, usual))


def _comparable(
    conn: sqlite3.Connection, found: Sequence[Try], usual: Known, version: str | None
) -> list[Try]:
    """What the usual model costs is taken from these. Work that takes no part in this, such as
    tasks that name their model, may be larger or smaller, and would make up a gain or a loss."""
    latest: list[Try] = []
    for t in reversed(found):
        if len(latest) == _LATEST:
            break
        if (
            t.counts
            and not (t.named or t.apart)
            and _is(t, usual, version)
            and barred(life.load(conn, t.task_id)) is None
        ):
            latest.append(t)
    return latest[::-1]


def usual_cost(
    conn: sqlite3.Connection, home: Home, owner: str, task_class: str, folder: Path, usual: Known
) -> float | None:
    """What its first tries at such tasks cost on average, once there are enough of known cost. It
    only proposes a limit: what a trial has lost is counted from its own tasks."""
    found = usual_tries(conn, home, owner, task_class, folder, usual)
    costs = [t.cost for t in found if t.cost is not None]
    return sum(costs) / len(costs) if len(costs) >= cheaper.PRICED_BEFORE else None


def account(conn: sqlite3.Connection, home: Home, choice: Choice) -> Account:
    found, limit = choice.terms, choice.terms.limit
    here = [
        t
        for t in tries(conn, home, choice.owner, found.task_class)
        if place(t.folder) == place(found.folder)
    ]
    # Only the draw says what the tasks of this trial cost. Older ones may have been larger, and
    # each proven try would then seem to save too much.
    drawn = [t for t in here if t.choice_id == choice.id and t.pick == "drawn"]
    forgotten = _forgotten(conn, choice)
    priced = [t for t in drawn if (part := _part(choice, t)).judged and part.used is not None]
    drawn_parts = [_part(choice, t) for t in drawn] + forgotten["drawn"]
    usual = [p.used for p in drawn_parts if p.judged and p.used is not None]
    usual_mean = sum(usual) / len(usual) if len(usual) >= cheaper.PRICED else 0
    mine = [t for t in here if t.choice_id == choice.id and t.pick == "first"]
    ended = [_part(choice, t) for t in mine if not t.running] + forgotten["first"]
    known = [p.used for p in ended if p.used is not None]
    # Nobody knows what a run used whose process was killed. It counts as a whole task, because a
    # cheaper model hardly uses more.
    guess = max(usual_mean, *known, limit.value / cheaper.TASKS_AT_RISK)
    if limit.unit == "tries":
        guess = 1
    spent = on_failed = 0.0
    proven = 0
    for part in ended:
        cost = guess if part.used is None else part.used
        spent += cost
        if part.proven:
            proven += 1
        else:
            on_failed += cost
    credit = usual if limit.unit == "money" else []  # tokens and tries are not saved, only money
    silent = [p for p in ended if p.used is None]
    rescued = _rescues(here, mine)
    known_at = sorted(t.judged for t in priced if t.judged)
    began, unpriced = _began(
        here,
        choice,
        known_at[cheaper.PRICED - 1] if len(known_at) >= cheaper.PRICED else None,
        usual_mean if limit.unit == "money" else 0,
    )
    return Account(
        limit=limit,
        tally=Tally(len(ended), proven, spent, on_failed, len(credit), sum(credit)),
        tried=sum(p.judged for p in ended),
        running=sum(t.running for t in mine),
        assumed=len(silent),
        unknown=sum(not p.cut_off for p in silent),
        drawn=len({t.task_id for t in drawn}) + sum(p.judged for p in forgotten["drawn"]),
        rescues=len(rescued),
        rescue_cost=_average(rescued),
        verdict=None if unpriced else cheaper.verdict(*began),
        unpriced=unpriced,
        compared=(len(began[0]), len(began[1])),
    )


@dataclass(frozen=True)
class _Part:
    """What one ended try adds to the loss, with nothing about its task."""

    used: int | None  # in the unit of the limit; None: unknown
    judged: bool  # its checks were run, and the model that was meant answered
    proven: bool
    cut_off: bool


def _part(choice: Choice, one: Try) -> _Part:
    model, version = (
        (choice.terms.first, choice.first_version)
        if one.pick == "first"
        else (choice.terms.usual, choice.usual_version)
    )
    judged = one.counts and _is(one, model, version)
    used = _used(one, choice.terms.limit.unit)
    return _Part(used, judged, judged and one.passed is True, one.cut_off)


def _forgotten(conn: sqlite3.Connection, choice: Choice) -> dict[str, list[_Part]]:
    parts: dict[str, list[_Part]] = {"first": [], "drawn": []}
    for r in conn.execute("SELECT * FROM forgotten_tries WHERE choice_id = ?", (choice.id,)):
        part = _Part(r["used"], bool(r["judged"]), bool(r["proven"]), bool(r["cut_off"]))
        parts[r["pick"]].append(part)
    return parts


def keep_what_was_used(
    tx: sqlite3.Connection, home: Home, owner: str, runs: Collection[str], going: Collection[str]
) -> None:
    """These runs are about to be forgotten. Their trials go on, unless they are among `going`, and
    what they lost so far must still count for them."""
    for choice in all_(tx, owner):
        if choice.id in going:
            continue
        for one in tries(tx, home, owner, choice.terms.task_class):
            if (
                one.run_id not in runs
                or one.choice_id != choice.id
                or one.pick not in ("first", "drawn")
                or place(one.folder) != place(choice.terms.folder)
            ):
                continue
            part = _part(choice, one)
            tx.execute(
                "INSERT INTO forgotten_tries VALUES (?,?,?,?,?,?)",
                (choice.id, one.pick, part.used, part.judged, part.proven, part.cut_off),
            )


def _is(one: Try, model: Known, version: str | None) -> bool:
    """Whether this run was answered by that model, and by the version the yes was for."""
    if one.engine != model.engine or one.mixed:
        return False
    if version is not None and one.said:
        return one.model == version
    return models.same(model.id or model.name, one.model)


def _used(one: Try, unit: Unit) -> int | None:
    if unit == "tries":
        return 0 if one.cut_off and one.cost == 0 else 1
    if unit == "money":
        return one.cost
    used = one.tokens[0] + one.tokens[2]
    return used if used or one.cost == 0 else None


def _rescues(here: Sequence[Try], mine: Sequence[Try]) -> list[int | None]:
    """By task, what the usual model used after the cheaper one had failed."""
    failed = {t.task_id for t in mine if t.first}
    costs: dict[str, list[int | None]] = defaultdict(list)
    for t in here:
        if t.task_id in failed and t.pick == "after":
            costs[t.task_id].append(t.cost)
    return [_sum(c) for c in costs.values()]


def _sum(costs: Sequence[int | None]) -> int | None:
    known = [c for c in costs if c is not None]
    return sum(known) if len(known) == len(costs) else None


def _average(costs: Sequence[int | None]) -> int | None:
    whole = _sum(costs)
    return round(whole / len(costs)) if costs and whole is not None else None


def _began(
    here: Sequence[Try], choice: Choice, since: datetime | None, usual_mean: float
) -> tuple[tuple[list[float], list[float]], int]:
    """What each task took in all, whoever finished it: those that the cheaper model began, and the
    drawn ones. With it, how many have an unknown cost: then no average is known, and there is no
    verdict (R12).

    Only tasks begun after `since`, when the usual cost was known. Before that the draw is more
    frequent, so if the first tasks are larger, more of the large ones are drawn. In simulated years
    with the first ten three times as large, "It saves" was wrong in 5.3 of 100 with these, and in
    0.1 without."""
    began: dict[str, Try] = {}
    whole: dict[str, list[int | None]] = defaultdict(list)
    for t in here:
        whole[t.task_id].append(t.cost)
        if since is None or t.at <= since:
            continue
        if t.first and t.choice_id == choice.id and t.passed is not None:
            began[t.task_id] = t
    sides: dict[str, list[float]] = {"first": [], "drawn": []}
    unpriced = 0
    for task_id, first in began.items():
        model, version = (
            (choice.terms.first, choice.first_version)
            if first.pick == "first"
            else (choice.terms.usual, choice.usual_version)
        )
        if first.pick not in sides or not _is(first, model, version):
            continue
        cost = _sum(whole[task_id])
        if cost is None or first.cost is None:
            unpriced += 1
            continue
        if not first.passed and not first.closed:
            # Still at work: at least what the usual model takes for a task is to come.
            cost = max(cost, round(first.cost + usual_mean))
        sides[first.pick].append(cost)
    return (sides["first"], sides["drawn"]), unpriced
