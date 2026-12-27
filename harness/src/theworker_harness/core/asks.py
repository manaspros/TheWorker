"""The record of questions (docs/ASK.md): who asked what about whom, how it was answered, and what
that used. A question is no run, so the sums that add up runs add these too."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from ..context.record import MAX_TOKENS
from ..home import Home
from ..store.db import canonical, new_id, parse_time, stamp
from ..types import Usage
from . import clock
from .errors import Refused

Way = Literal["state", "finding", "reader", "copy", "notice"]
Status = Literal["asked", "running", "answered", "not_said", "refused", "failed"]

PER_RUN = 3  # questions of one run that start a model, and as many notes for the person
AT_ONCE = 2  # on this computer
SECONDS = 120.0
MOST = 50_000  # microdollars that one question may cost
MOST_TOKENS = MAX_TOKENS + 5_000  # with our own words, the question and the answer
WAIT_S = 60.0  # for a place, and for the process that holds the run
CROWDED = "Questions at work may use up what is left of the limit. Ask again later."
_PAIR = "ask.pair."
_SERVED = "ask.run."
_OUTSIDE = "ask.outside_microusd"
_COPIES = "ask.copies"
_COPY = "ask.copy."
_SHOWN = "ask.shown."  # the version with which it was shown that no tool of a copy runs
_MISSES = 2  # among the last few copies, and no more are made
_WINDOW = 5
_IS_COPY = "a.way = 'copy'"
# A copy may use more than a reader. How much stands in its row from the start.
MOST_OF = f"coalesce(json_extract(a.answer, '$.most'), {MOST})"
MOST_TOKENS_OF = f"coalesce(json_extract(a.answer, '$.most_tokens'), {MOST_TOKENS})"


@dataclass(frozen=True)
class Ask:
    id: str
    owner: str
    asked_by: Literal["person", "agent"]
    run_id: str | None
    task_id: str | None
    about_task: str | None
    about: str | None
    question: str
    way: Way | None
    status: Status
    step: int | None
    step_at: datetime | None
    answer: dict[str, Any]
    engine: str | None
    model: str | None
    usage: Usage
    cost_microusd: int | None
    created_at: datetime
    until: datetime
    ended_at: datetime | None

    @property
    def open(self) -> bool:
        """Still being answered. After its time, the process that did it is gone."""
        return self.ended_at is None and self.until > clock.now()


def add(
    tx: sqlite3.Connection,
    owner: str,
    asked_by: str,
    question: str,
    *,
    run_id: str | None = None,
    task_id: str | None = None,
    about_task: str | None = None,
    about: str | None = None,
    outside: bool = False,
    step: int | None = None,
    step_at: datetime | None = None,
) -> str:
    """A question that waits for its answer."""
    ask_id, now = new_id("ask"), clock.now()
    tx.execute(
        "INSERT INTO asks(id, owner, asked_by, run_id, task_id, about_task, about, outside,"
        " question, status, step, step_at, created_at, until)"
        " VALUES (?,?,?,?,?,?,?,?,?,'asked',?,?,?,?)",
        (
            ask_id,
            owner,
            asked_by,
            run_id,
            task_id,
            about_task,
            about,
            int(outside),
            question,
            step,
            stamp(step_at) if step_at else None,
            stamp(now),
            stamp(now + timedelta(seconds=SECONDS + WAIT_S)),
        ),
    )
    return ask_id


def end(
    tx: sqlite3.Connection, ask_id: str, way: Way, status: Status, answer: Mapping[str, Any]
) -> None:
    before = tx.execute("SELECT answer FROM asks WHERE id = ?", (ask_id,)).fetchone()
    if before is None:
        return  # forgotten, after its time was over
    whole = {**json.loads(before["answer"]), **answer}
    tx.execute(
        "UPDATE asks SET way = ?, status = ?, answer = ?, ended_at = ? WHERE id = ?",
        (way, status, canonical(whole), clock.stamp(), ask_id),
    )


def get(home: Home, ask_id: str) -> Ask:
    row = home.db.read().execute("SELECT * FROM asks WHERE id = ?", (ask_id,)).fetchone()
    return _ask(row)


def about(home: Home, owner: str, task_id: str, limit: int = 20) -> list[Ask]:
    """Newest first."""
    rows = home.db.read().execute(
        "SELECT * FROM asks WHERE owner = ? AND about_task = ? ORDER BY rowid DESC LIMIT ?",
        (owner, task_id, limit),
    )
    return [_ask(r) for r in rows]


def _ask(r: sqlite3.Row) -> Ask:
    usage = json.loads(r["usage"])
    return Ask(
        id=r["id"],
        owner=r["owner"],
        asked_by=r["asked_by"],
        run_id=r["run_id"],
        task_id=r["task_id"],
        about_task=r["about_task"],
        about=r["about"],
        question=r["question"],
        way=r["way"],
        status=r["status"],
        step=r["step"],
        step_at=parse_time(r["step_at"]) if r["step_at"] else None,
        answer=json.loads(r["answer"]),
        engine=r["engine"],
        model=r["model"],
        usage=Usage(**usage) if usage else Usage(known=False),
        cost_microusd=r["cost_microusd"],
        created_at=parse_time(r["created_at"]),
        until=parse_time(r["until"]),
        ended_at=parse_time(r["ended_at"]) if r["ended_at"] else None,
    )


# --- What the person decides ----------------------------------------------------------------------


def allow(home: Home, owner: str, of: str, to: str, yes: bool) -> None:
    """Whether the words of agents of one provider may go to another."""
    of, to = of.strip().lower(), to.strip().lower()
    if not of or not to or of == to:
        raise Refused("Name two different providers.")
    key = _pair(owner, of, to)
    with home.db.tx() as tx:
        if yes:
            tx.execute(
                "INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (key, clock.stamp())
            )
        else:
            tx.execute("DELETE FROM settings WHERE key = ?", (key,))


def pairs(home: Home, owner: str) -> list[tuple[str, str]]:
    rows = home.db.read().execute(
        "SELECT key FROM settings WHERE substr(key, 1, ?) = ? ORDER BY key", (len(_PAIR), _PAIR)
    )
    found = [json.loads(r["key"].removeprefix(_PAIR)) for r in rows]
    return [(of, to) for whose, of, to in found if whose == owner]


def allowed(conn: sqlite3.Connection, owner: str, of: str, to: str) -> bool:
    if of == to:
        return True
    query = "SELECT 1 FROM settings WHERE key = ?"
    return conn.execute(query, (_pair(owner, of, to),)).fetchone() is not None


def _pair(owner: str, of: str, to: str) -> str:
    return _PAIR + canonical([owner, of, to])


# --- Copies of an agent ---------------------------------------------------------------------------


def copies_limit(conn: sqlite3.Connection) -> int:
    """What copies may cost in one day, in microdollars. 0: they are off, as they are at first."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_COPIES,)).fetchone()
    return int(row["value"]) if row else 0


def copies_on(conn: sqlite3.Connection) -> bool:
    return copies_limit(conn) > 0


def copies_left(conn: sqlite3.Connection) -> int:
    """What is left of it today. One at work, and one of unknown use, takes its highest cost."""
    return _left_today(conn, copies_limit(conn) - reserved(conn, _IS_COPY)[1], _IS_COPY)


def set_copies(home: Home, owner: str, microusd: int) -> None:
    """For one day. 0 switches them off."""
    if owner != home.owner:
        raise Refused("Only the person who runs this server can do that.")
    if microusd < 0:
        raise Refused("A limit cannot be less than 0.")
    with home.db.tx() as tx:
        # What was learned about them is forgotten, so that switching them on again tries again.
        tx.execute("DELETE FROM settings WHERE substr(key, 1, ?) = ?", (len(_COPY), _COPY))
        tx.execute("DELETE FROM settings WHERE key = ?", (_COPIES,))
        if microusd:
            tx.execute("INSERT INTO settings(key, value) VALUES (?, ?)", (_COPIES, str(microusd)))


def copied_in(conn: sqlite3.Connection, run_id: str | None) -> bool:
    """Whether this run had its one copy."""
    query = "SELECT 1 FROM asks WHERE run_id = ? AND way = 'copy' AND engine IS NOT NULL"
    return conn.execute(query, (run_id,)).fetchone() is not None


def copies_stopped(conn: sqlite3.Connection, engine: str, version: str) -> str | None:
    """Why, if they are. After misses that ends with a new version, or when the person switches them
    on again. After a tool that ran, only the person ends it."""
    seen = _seen(conn, engine, version)
    if seen["alarm"]:
        return f"Copies of agents of {engine} are stopped, because a tool ran in one."
    return (
        f"Copies of agents of {engine} are stopped for this version." if seen["stopped"] else None
    )


def copy_was(tx: sqlite3.Connection, engine: str, version: str, *, kept: bool) -> bool:
    """Counts whether the provider still had the conversation. True if this stops copies."""
    seen = _seen(tx, engine, version)
    if seen["alarm"]:
        return False
    newest = [*seen["missed"], not kept][-_WINDOW:]
    # One that was at work can end later and well. That does not start copies again.
    stopped = seen["stopped"] or sum(newest) >= _MISSES
    _see(tx, engine, {"version": version, "missed": newest, "stopped": stopped, "alarm": False})
    return stopped and not seen["stopped"]


def copy_ran_a_tool(tx: sqlite3.Connection, engine: str) -> None:
    """What was shown about its version is not true."""
    _see(tx, engine, {"alarm": True})
    tx.execute("DELETE FROM settings WHERE key = ?", (_SHOWN + engine,))


def _seen(conn: sqlite3.Connection, engine: str, version: str) -> dict[str, Any]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_COPY + engine,)).fetchone()
    held: dict[str, Any] = json.loads(row["value"]) if row else {}
    if held.get("alarm") or held.get("version") == version:
        return held
    return {"missed": [], "stopped": False, "alarm": False}


def _see(tx: sqlite3.Connection, engine: str, held: Mapping[str, Any]) -> None:
    tx.execute(
        "INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)",
        (_COPY + engine, canonical(held)),
    )


# --- What a model used ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Used:
    engine: str
    tokens: int
    cost: int | None  # None: unknown
    known: bool  # the tokens were counted
    working: bool
    most: tuple[int, int] = (MOST_TOKENS, MOST)

    @property
    def charged(self) -> tuple[int, int]:
        """The tokens and the money that a limit counts. Of unknown use, it is the most that one
        may use: nothing else is sure, and a cheap run before it says nothing about it."""
        return (
            self.tokens if self.known else max(self.tokens, self.most[0]),
            self.most[1] if self.cost is None else self.cost,
        )


def used(conn: sqlite3.Connection, where: str, values: tuple[object, ...]) -> list[Used]:
    """What the questions that started a model used, forgotten ones too. If its process died, that
    is not known. `where` may name the owner, `task_id`, `created_at`, `outside` and `way`."""
    rows = conn.execute(
        "SELECT a.engine, coalesce(json_extract(a.usage, '$.input_tokens'), 0)"  # noqa: S608
        " + coalesce(json_extract(a.usage, '$.output_tokens'), 0) AS tokens,"
        " a.cost_microusd AS cost, coalesce(json_extract(a.usage, '$.known'), 0) AS known,"
        " a.ended_at IS NULL AND a.until > ? AS working,"
        f" {MOST_TOKENS_OF} AS most_tokens, {MOST_OF} AS most"
        f" FROM asks a WHERE a.engine IS NOT NULL AND {where}"
        " UNION ALL SELECT a.engine, a.tokens, a.cost_microusd, a.known, 0, a.most_tokens, a.most"
        " FROM (SELECT *, at AS created_at, CASE WHEN copy THEN 'copy' ELSE 'reader' END AS way"
        " FROM forgotten_use WHERE what = 'ask') a"
        f" WHERE {where}",
        (clock.stamp(), *values, *values),
    ).fetchall()
    return [
        Used(
            r["engine"],
            r["tokens"],
            r["cost"],
            bool(r["known"]),
            bool(r["working"]),
            (r["most_tokens"], r["most"]),
        )
        for r in rows
    ]


def outside_limit(conn: sqlite3.Connection) -> int:
    """For one day, in microdollars. Nothing, until the person says otherwise."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_OUTSIDE,)).fetchone()
    return int(row["value"]) if row else 0


def set_outside(home: Home, owner: str, microusd: int) -> None:
    if owner != home.owner:
        raise Refused("Only the person who runs this server can do that.")
    if microusd < 0:
        raise Refused("A limit cannot be less than 0.")
    home.set_setting(_OUTSIDE, str(microusd))


def reserved(
    conn: sqlite3.Connection, where: str = "1", values: tuple[object, ...] = ()
) -> tuple[int, int]:
    """The tokens and the money that the questions at work may use at the most. For the next
    question only: a run is not held back by something that is over in two minutes."""
    row = conn.execute(
        f"SELECT coalesce(sum({MOST_TOKENS_OF}), 0), coalesce(sum({MOST_OF}), 0) FROM asks a"  # noqa: S608
        f" WHERE a.status = 'running' AND a.until > ? AND {where}",
        (clock.stamp(), *values),
    ).fetchone()
    return row[0], row[1]


def outside_left(conn: sqlite3.Connection) -> int:
    """What those that have ended leave of it. See `reserved` for those at work."""
    return _left_today(conn, outside_limit(conn), "a.outside = 1")


def _left_today(conn: sqlite3.Connection, limit: int, where: str) -> int:
    from . import caps  # which counts questions too

    start, end = caps.day()
    today = f"{where} AND a.created_at >= ? AND a.created_at < ?"
    over = (one for one in used(conn, today, (stamp(start), stamp(end))) if not one.working)
    return max(0, limit - sum(one.charged[1] for one in over))


def serve(tx: sqlite3.Connection, run_id: str) -> None:
    """The process that holds this run answers its questions."""
    tx.execute(
        "DELETE FROM settings WHERE substr(key, 1, ?) = ? AND substr(key, ?) NOT IN"
        " (SELECT id FROM runs WHERE status = 'running')",
        (len(_SERVED), _SERVED, len(_SERVED) + 1),
    )
    tx.execute("INSERT INTO settings(key, value) VALUES (?, '')", (_SERVED + run_id,))


def serve_no_more(tx: sqlite3.Connection, run_id: str) -> None:
    tx.execute("DELETE FROM settings WHERE key = ?", (_SERVED + run_id,))
    for ask_id in waiting(tx, run_id):
        end(tx, ask_id, "state", "failed", {"why": "The run that asked has ended."})


def served(conn: sqlite3.Connection, run_id: str | None) -> bool:
    query = "SELECT 1 FROM settings WHERE key = ?"
    return bool(run_id) and conn.execute(query, (f"{_SERVED}{run_id}",)).fetchone() is not None


def waiting(conn: sqlite3.Connection, run_id: str) -> list[str]:
    """Questions of a run that nobody has taken up yet."""
    rows = conn.execute(
        "SELECT id FROM asks WHERE run_id = ? AND status = 'asked' ORDER BY rowid", (run_id,)
    )
    return [r["id"] for r in rows]


def of_run(conn: sqlite3.Connection, run_id: str) -> int:
    """Its questions that started a model, or are about to."""
    found: int = conn.execute(
        "SELECT count(*) FROM asks WHERE run_id = ? AND (engine IS NOT NULL OR ended_at IS NULL)",
        (run_id,),
    ).fetchone()[0]
    return found


def open_of(conn: sqlite3.Connection, owner: str) -> int:
    """Questions of a person that have no answer yet."""
    found: int = conn.execute(
        "SELECT count(*) FROM asks WHERE owner = ? AND asked_by = 'person' AND ended_at IS NULL"
        " AND until > ?",
        (owner, clock.stamp()),
    ).fetchone()[0]
    return found


def working(conn: sqlite3.Connection) -> int:
    """On this computer, whoever asked."""
    found: int = conn.execute(
        "SELECT count(*) FROM asks WHERE status = 'running' AND until > ?", (clock.stamp(),)
    ).fetchone()[0]
    return found


def begin(
    tx: sqlite3.Connection,
    ask_id: str,
    engine: str,
    version: str | None,
    model: str,
    *,
    way: Way = "reader",
    most: tuple[int, int] | None = None,
) -> None:
    """A model is about to be started. From now on the question may have cost something: `most` says
    how many tokens and how much money, if that is more than a reader may use."""
    limits = {"most_tokens": most[0], "most": most[1]} if most else {}
    tx.execute(
        "UPDATE asks SET status = 'running', way = ?, answer = ?, engine = ?, engine_version = ?,"
        " model = ?, until = ? WHERE id = ?",
        (
            way,
            canonical(limits),
            engine,
            version,
            model,
            stamp(clock.now() + timedelta(seconds=SECONDS + 10)),
            ask_id,
        ),
    )


def spent(tx: sqlite3.Connection, ask_id: str, usage: Usage, cost_microusd: int | None) -> None:
    tx.execute(
        "UPDATE asks SET usage = ?, cost_microusd = ? WHERE id = ?",
        (canonical(asdict(usage)), cost_microusd, ask_id),
    )
