"""Forget a task, a chat, a project, a connection, a person or a note, and say what stays.

`plan` changes nothing and says what would go. `forget` takes the rows out in one transaction, which
also notes what is still to do: the files, the lines in the logs, and writing the database anew.
`finish` does that and strikes each thing out when it is done. The sweep calls it too, so a forget
that was cut off, or that met something in use, goes on by itself.

`TABLES` names every table of the database, with what goes or why nothing does. A test walks
through the schema and fails for a table that is missing there.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Literal

from ..connect import bots, connections, rows
from ..connect.model import ConnectError
from ..context import records
from ..context.ledger import session_path
from ..home import LOCAL_OWNER, Home
from ..memory.words import pack
from . import (
    choices,
    clock,
    deleting,
    forget_settings,
    git,
    leftover,
    notices,
    orchestrate,
    pictures,
    saved,
    used_up,
)
from .errors import NotFound, Refused
from .life import OPEN
from .locks import held

_log = logging.getLogger(__name__)

Kind = Literal["task", "chat", "project", "connection", "person", "note"]
_ID = re.compile(r"[A-Za-z0-9_-]+")
_WAIT_S = 120  # for another program that deletes
_TOLD = 12  # names in a list before it is cut
_TITLE = 8  # characters. A shorter title stands in too many lines of a log to be worth saying


@dataclass(frozen=True)
class Table:
    goes: str = ""  # {task} is every task that is being forgotten, and so on
    stays: str = ""  # why nothing goes, or by what else it goes


_SCOPE = "scope IN {task} OR scope IN {chat} OR owner IN {person}"
_WORK = "task_id IN {task} OR chat_id IN {chat} OR run_id IN {run}"

# In this order, as some are found by the rows of others.
TABLES: dict[str, Table] = {
    "findings": Table(f"{_SCOPE} OR id IN {{finding}}"),
    "blob_refs": Table(
        _SCOPE + " OR EXISTS (SELECT 1 FROM forgetting g"  # noqa: S608
        " JOIN connections c ON c.id = g.id JOIN calls k ON k.connection_id = c.id"
        " WHERE g.kind = 'connection'"
        " AND blob_refs.scope IN (k.task_id, k.chat_id)"
        " AND (substr(blob_refs.tool, 1, length(c.name) + 2) = c.name || '__'"
        " OR (blob_refs.tool = 'note' AND blob_refs.created_at >= k.created_at)))"
    ),
    "rewards": Table("proof_id IN (SELECT id FROM proofs WHERE task_id IN {task})"),
    "skill_uses": Table("task_id IN {task} OR run_id IN {run}"),
    "run_models": Table("run_id IN {run} OR choice_id IN {choice}"),
    "forgotten_tries": Table("choice_id IN {choice}"),
    "model_choices": Table("id IN {choice}"),
    "task_starts": Table("task_id IN {task}"),
    "task_deps": Table("task_id IN {task} OR needs_id IN {task}"),
    "watches": Table("task_id IN {task}"),
    "approvals": Table("task_id IN {task}"),
    "wakes": Table("task_id IN {task}"),
    "proofs": Table("task_id IN {task}"),
    "asks": Table("id IN {ask}"),
    "programs": Table("id IN {program}"),
    "connection_tests": Table(
        "connection_id IN {connection} OR call_id IN {call} OR person IN {person}"
    ),
    "calls": Table("id IN {call}"),
    "grants": Table("connection_id IN {connection} OR sign_in_id IN {sign_in}"),
    "sign_ins": Table("id IN {sign_in}"),
    "connection_tools": Table("connection_id IN {connection}"),
    "commands": Table("connection_id IN {connection}"),
    "connections": Table("id IN {connection}"),
    "bot_members": Table("bot_id IN {bot} OR person IN {person}"),
    "bot_skills": Table("bot_id IN {bot}"),
    "skill_trials": Table("task_id IN {task}"),
    "skill_measures": Table(stays="a digest, numbers and our own words"),
    "skill_left_out": Table(stays="a digest and the name of a model"),
    "blobs": Table(stays="a text goes when nothing refers to it any more: `_delete`"),
    "events": Table(
        # What a person said in another task stays there, also when it names an id of this work.
        f"{_WORK} OR owner IN {{person}} OR (names_one(data)"
        " AND NOT (type = 'message' AND json_extract(data, '$.role') = 'person'))"
    ),
    "messages": Table("task_id IN {task} OR chat_id IN {chat}"),
    "runs": Table("id IN {run}"),
    "tasks": Table("id IN {task}"),
    "chats": Table("id IN {chat}"),
    "bots": Table("id IN {bot}"),
    "secrets": Table("names_one(id)"),
    "settings": Table("setting_of_one(key, value)"),
    "people": Table(stays="a row that others refer to keeps its id and nothing else: `_person`"),
    "notes": Table("id IN {note} OR owner IN {person}"),
    "saved_jobs": Table("task_id IN {task} OR made_in IN {task} OR owner IN {person}"),
    "same_names": Table("id IN {name} OR owner IN {person}"),
    "records": Table(stays="triggers delete a record with its text"),
    "records_gone": Table(stays="the index is told in the same transaction: `records.take_out`"),
    "used_service": Table("work IN {task} OR work IN {chat}"),
    "forget_todo": Table(stays="a row goes when what it says is done: `finish`"),
    "forgetting": Table(stays="it is empty after each forget"),
    "forgotten_use": Table(stays="bare amounts, so that the limits still count them: `used_up`"),
    "unlisted_sessions": Table(
        stays="a hash of the id of a session whose work was forgotten, so that `ask` leaves it out"
    ),
    "engine_pauses": Table(stays="about a provider. No words of a person or of work"),
    "model_list": Table(stays="prices of models"),
    "skills": Table(stays="a person approved it for every bot. `worker skills` removes one"),
    "skill_active": Table(stays="which version of a skill is used"),
    "skill_log": Table(stays="a chained log of skills, which breaks when a row goes"),
}

_CALLED = {
    "tasks": "tasks, with their subtasks",
    "chats": "chats",
    "messages": "messages",
    "runs": "runs, with what they cost",
    "proofs": "proofs",
    "findings": "findings",
    "notes": "notes that you wrote down",
    "same_names": "pairs of names that mean the same",
    "blob_refs": "notes of agents and stored texts",
    "calls": "requests to connected services, the record of what was sent with them",
    "asks": "questions about them",
    "connections": "connections",
    "sign_ins": "sign-ins",
    "bots": "bots that only they used",
}


@dataclass(frozen=True)
class Plan:
    kind: Kind
    ident: str
    name: str
    goes: list[str]
    stays: list[str]


@dataclass(frozen=True)
class Done:
    left: list[str]  # where the final search still found something
    unfinished: list[str]  # what could not be done yet, and why. It goes on by itself


class Unfinished(list[str]):
    """What could not be done yet. `left` is what was left for good, for a person to look at."""

    def __init__(self) -> None:
        super().__init__()
        self.left: list[str] = []


@dataclass
class _Set:
    """Everything that belongs to what is being forgotten."""

    ids: dict[str, set[str]] = field(default_factory=dict)
    owners: set[str] = field(default_factory=set)
    # Other work that got its words from a service or by a question: the column, and the id. The log
    # of its tools and the record that the built-in engine continues from repeat them.
    heard: set[tuple[str, str]] = field(default_factory=set)
    told: list[tuple[str, list[str]]] = field(default_factory=list)  # a run, and what it was told

    def add(self, kind: str, found: Iterable[Any]) -> None:
        self.ids.setdefault(kind, set()).update(str(one) for one in found if one)

    def of(self, kind: str) -> set[str]:
        return self.ids.get(kind, set())

    def names(self) -> set[str]:
        """Ids that stand for nothing else. A person's may be a word such as `local`."""
        return {i for kind, ids in self.ids.items() if kind != "person" for i in ids}


class _Undo(Exception):
    pass


# --- What a person asks for -----------------------------------------------------------------------


def plan(home: Home, kind: Kind, ident: str) -> Plan:
    """What would go and what stays. Raises `Refused` when it cannot go now."""
    said: list[str] = []
    with contextlib.suppress(_Undo), home.db.tx() as tx:
        found = _collect(home, tx, kind, ident)
        _check(home, tx, found)
        _write(tx, found)
        for table, called in _CALLED.items():
            query = f"SELECT count(*) FROM {table} WHERE {_where(table)}"  # noqa: S608
            if count := tx.execute(query).fetchone()[0]:
                said.append(f"{count} {called}")
        still_open = tx.execute(
            f"SELECT count(*) FROM tasks WHERE status IN {OPEN} AND parent_id IS NULL"  # noqa: S608
            " AND id IN (SELECT id FROM forgetting WHERE kind = 'task')"
        ).fetchone()[0]
        if still_open:
            said.append(f"{still_open} of the tasks have not ended, or come back at set times")
        files = [f for f in _files(home, tx, found) if Path(f["path"]).exists()]
        said += _of_files(files)
        if kept := pictures.count(home, **_pictured(kind, ident, found)):
            said.append(f"{kept} pictures of folders, which undo goes by")
        stays = _stays(home, tx, kind, ident, found)
        name = _name(tx, kind, ident)
        raise _Undo
    return Plan(kind, ident, name, said, stays)


def forget(home: Home, kind: Kind, ident: str) -> Done:
    """Only after a person has said yes to the plan. Raises `Refused` when it cannot go now."""
    with _in_plain_words():
        with contextlib.suppress(_Undo), home.db.tx() as tx:  # nothing is ended before this is sure
            _check(home, tx, _collect(home, tx, kind, ident))
            raise _Undo
        lone = _end_sign_ins(home, kind, ident)
        with home.db.tx() as tx:
            tx.execute("PRAGMA defer_foreign_keys=ON")
            found = _collect(home, tx, kind, ident, lone)
            _check(home, tx, found)
            words = leftover.phrases(_texts(tx, found))
            files = _files(home, tx, found)
            files += _of_pictures(home, _pictured(kind, ident, found))
            _note_entries(files)
            lines = _lines_with_words(home, tx, found, words)
            _keep_amounts(home, tx, found)
            _write(tx, found)
            _unlist_sessions(tx, found)
            _delete(home, tx, found)
            _note_todo(tx, files, found.names(), lines)
            tx.execute("DELETE FROM forgetting")
    unfinished = finish(home)
    left = list(getattr(unfinished, "left", []))
    return Done(left + leftover.look(home, found.names(), words), list(unfinished))


def sweep(home: Home) -> None:
    """`finish` with nobody waiting for the answer: what is left for good is told as a notice."""
    left = getattr(finish(home), "left", [])
    if left:
        with home.db.tx() as tx:
            for one in left:
                notices.tell(tx, home.owner, "forget", one)


@contextlib.contextmanager
def _in_plain_words() -> Iterator[None]:
    try:
        yield
    except sqlite3.OperationalError as error:
        if not _is_busy(error):
            raise
        raise Refused(
            "Another program is using the database, so this was not forgotten. Try again when that"
            " program has ended or is done."
        ) from error


def _is_busy(error: sqlite3.OperationalError) -> bool:
    return (getattr(error, "sqlite_errorcode", 0) & 0xFF) in (
        sqlite3.SQLITE_BUSY,
        sqlite3.SQLITE_LOCKED,
    )


def delete_copies(home: Home) -> None:
    """The whole database as it was before an update, with all that was forgotten since."""
    for copy in home.db.old_copies():
        copy.unlink()


# --- What belongs to it ---------------------------------------------------------------------------


def _collect(
    home: Home, tx: sqlite3.Connection, kind: Kind, ident: str, lone: Iterable[str] = ()
) -> _Set:
    """`lone`: bots that the person has just been taken out of, when nobody else was in them."""
    found = _Set()

    def ids(query: str, *values: object) -> list[str]:
        return [r[0] for r in tx.execute(query, values)]

    if kind == "task":
        row = tx.execute("SELECT parent_id FROM tasks WHERE id = ?", (ident,)).fetchone()
        if row is None:
            raise NotFound("task")
        if row["parent_id"]:
            top = _top(tx, ident)
            raise Refused(
                f"This belongs to the task {top}, which rests on its result. A task goes whole or"
                f" not at all: worker forget task {top}"
            )
        found.add("task", [ident])
    elif kind == "chat":
        if not ids("SELECT id FROM chats WHERE id = ?", ident):
            raise NotFound("chat")
        found.add("chat", [ident])
    elif kind == "project":
        owner = home.owner
        found.add(
            "task",
            (
                r["id"]
                for r in tx.execute(
                    "SELECT id, workspace FROM tasks WHERE owner = ? AND parent_id IS NULL",
                    (owner,),
                )
                if _same_folder(r["workspace"], ident)
            ),
        )
        for name, query in (
            ("chat", "SELECT id, workspace AS folder FROM chats WHERE owner = ?"),
            ("finding", "SELECT id, workspace AS folder FROM findings WHERE owner = ?"),
            ("choice", "SELECT id, folder FROM model_choices WHERE owner = ?"),
            ("note", "SELECT id, folder FROM notes WHERE owner = ?"),
            ("name", "SELECT id, folder FROM same_names WHERE owner = ?"),
        ):
            rows_ = tx.execute(query, (owner,)).fetchall()
            found.add(name, (r["id"] for r in rows_ if _same_folder(r["folder"], ident)))
        if not any(found.ids.values()):
            raise Refused(f"There is nothing about the folder {ident}.")
    elif kind == "connection":
        if not ids("SELECT id FROM connections WHERE id = ?", ident):
            raise NotFound("connection")
        found.add("connection", [ident])
    elif kind == "note":
        if not ids("SELECT id FROM notes WHERE id = ?", ident):
            raise NotFound("note")
        found.add("note", [ident])
    else:
        if not ids("SELECT id FROM people WHERE id = ?", ident):
            raise NotFound("person")
        found.add("person", [ident])
        found.add("task", ids("SELECT id FROM tasks WHERE owner = ?", ident))
        found.add("chat", ids("SELECT id FROM chats WHERE owner = ?", ident))
        found.add("choice", ids("SELECT id FROM model_choices WHERE owner = ?", ident))
        found.add("note", ids("SELECT id FROM notes WHERE owner = ?", ident))
        found.add("bot", (b for b in {*lone, *_lone(tx, ident)} if _only_theirs(tx, b, ident)))
        for bot in found.of("bot"):
            found.add("connection", ids("SELECT id FROM connections WHERE bot_id = ?", bot))
        found.add("sign_in", ids("SELECT id FROM sign_ins WHERE principal = ?", f"person:{ident}"))
        for bot in found.of("bot"):
            found.add("sign_in", ids("SELECT id FROM sign_ins WHERE principal = ?", f"bot:{bot}"))
    _add_children(tx, found)
    _add_parts(tx, found)
    return found


def _add_children(tx: sqlite3.Connection, found: _Set) -> None:
    new = found.of("task")
    while new:
        below: set[str] = set()
        for task in new:
            below |= {r[0] for r in tx.execute("SELECT id FROM tasks WHERE parent_id = ?", (task,))}
        new = below - found.of("task")
        found.add("task", new)


def _add_parts(tx: sqlite3.Connection, found: _Set) -> None:
    """Runs, calls, programs and what else has an id of its own, so that every mention is found."""

    def add(kind: str, table: str, column: str, of: str, what: str = "id") -> None:
        query = f"SELECT {what} FROM {table} WHERE {column} = ?"  # noqa: S608
        for one in sorted(found.of(of)):
            found.add(kind, (r[0] for r in tx.execute(query, (one,))))

    for column, of in (("task_id", "task"), ("chat_id", "chat")):
        add("run", "runs", column, of)
        add("message", "messages", column, of)
    for column, of in (
        ("task_id", "task"),
        ("chat_id", "chat"),
        ("run_id", "run"),
        ("connection_id", "connection"),
        ("actor", "person"),
    ):
        add("call", "calls", column, of)
    for column, of in (
        ("task_id", "task"),
        ("chat_id", "chat"),
        ("run_id", "run"),
        ("bot_id", "bot"),
        ("actor", "person"),
    ):
        add("program", "programs", column, of)
    for connection in found.of("connection"):
        query = "SELECT id FROM programs WHERE instr(links, ?)"
        found.add("program", (r[0] for r in tx.execute(query, (connection,))))
    add("ask", "asks", "task_id", "task")
    add("ask", "asks", "about_task", "task")
    add("ask", "asks", "run_id", "run")
    add("ask", "asks", "owner", "person")
    for connection in found.of("connection"):  # an answer may repeat what the service showed
        query = (
            "SELECT DISTINCT a.id FROM asks a JOIN calls c ON c.task_id = a.about_task"
            " WHERE c.connection_id = ? AND a.created_at >= c.created_at"
        )
        found.add("ask", (r[0] for r in tx.execute(query, (connection,))))
        for column in ("task_id", "chat_id"):
            query = f"SELECT DISTINCT {column} FROM calls WHERE connection_id = ?"  # noqa: S608
            found.heard |= {(column, r[0]) for r in tx.execute(query, (connection,)) if r[0]}
    for part in ("approvals", "wakes", "proofs"):
        add(part, part, "task_id", "task")
    for of in ("task", "chat"):
        add("finding", "findings", "scope", of)
    # A pair of names holds words of the agent that proposed it, also after the person's yes.
    for of in ("task", "chat"):
        add("name", "same_names", "work", of)
    add("name", "same_names", "owner", "person")
    for connection in found.of("connection"):  # and those may repeat what the service showed
        query = (
            "SELECT n.id FROM same_names n JOIN calls c ON n.work IN (c.task_id, c.chat_id)"
            " WHERE c.connection_id = ? AND n.created_at >= c.created_at"
        )
        found.add("name", (r[0] for r in tx.execute(query, (connection,))))
    add("session", "runs", "id", "run", "engine_session")
    add("session", "chats", "id", "chat", "engine_session")
    for table, of in (("tasks", "task"), ("chats", "chat")):
        for one in found.of(of):
            query = f"SELECT owner FROM {table} WHERE id = ?"  # noqa: S608
            found.owners.add(tx.execute(query, (one,)).fetchone()["owner"])
    _add_repeated(tx, found)


def _add_repeated(tx: sqlite3.Connection, found: _Set) -> None:
    """Questions about other work whose answer repeats words of this one, and who asked: a task that
    stays has read the answer. The way there is by ids: a question that names one, or one about a
    task that had been told of this work before. The words then say whether its answer repeats it.
    Without such an id the same words are no proof, and what has them stays."""
    asked = tx.execute(
        "SELECT id, task_id, about, about_task, question, answer, created_at,"
        " json_extract(answer, '$.copy') AS copy FROM asks"
    ).fetchall()
    names, before = found.names(), -1
    while len(found.of("ask")) > before:
        before = len(found.of("ask"))
        texts = _Texts(tx, found)
        told: dict[str, str] = {}  # who read one of these answers, and when first
        for row in asked:
            if row["id"] in found.of("ask") and row["task_id"]:
                at = min(told.get(row["task_id"], row["created_at"]), row["created_at"])
                told[row["task_id"]] = at
        for row in asked:
            # A reader's answer names the copy that was asked after it. They are one question.
            if {row["id"], row["copy"]} & found.of("ask"):
                found.add("ask", [row["id"], row["copy"]])
                continue
            said = f"{row['about'] or ''} {row['question']} {row['answer']}"
            since = told.get(row["about_task"])
            if not names.isdisjoint(_ID.findall(said)) or (
                since is not None and row["created_at"] >= since and texts.are_in(row)
            ):
                found.add("ask", [row["id"], row["copy"]])
    for ask in sorted(found.of("ask")):
        row = tx.execute(
            "SELECT run_id, task_id, question, answer FROM asks WHERE id = ?", (ask,)
        ).fetchone()
        if row["run_id"] and row["run_id"] not in found.of("run"):
            found.told.append((row["run_id"], [row["question"], *_strings(row["answer"])]))
            if row["task_id"]:
                found.heard.add(("task_id", row["task_id"]))


class _Texts:
    """The words of what is being forgotten, read once and only when they are needed."""

    def __init__(self, tx: sqlite3.Connection, found: _Set) -> None:
        self._tx, self._found = tx, found
        self._all: list[str] | None = None

    def are_in(self, ask: sqlite3.Row) -> bool:
        if self._all is None:
            said = _texts(self._tx, self._found)
            self._needles = leftover.Needles(self._found.names(), leftover.phrases(said))
            for column, of in (("task_id", "task"), ("chat_id", "chat")):
                query = f"SELECT data FROM events WHERE {column} = ?"  # noqa: S608
                for one in sorted(self._found.of(of)):
                    said += [t for r in self._tx.execute(query, (one,)) for t in _strings(r[0])]
            self._all = [_squeezed(text) for text in said]
        if self._needles.found(ask["question"]) or self._needles.found(ask["answer"]):
            return True
        quotes = json.loads(ask["answer"]).get("quotes") or []
        words = (_squeezed(str(quote.get("text", ""))) for quote in quotes)
        return any(len(w) >= leftover.SHORTEST and any(w in t for t in self._all) for w in words)


def _squeezed(text: str) -> str:
    return " ".join(text.split())


def _strings(data: str) -> list[str]:
    """Every text in some JSON."""

    def walk(value: Any) -> Iterator[str]:
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict | list):
            for one in value.values() if isinstance(value, dict) else value:
                yield from walk(one)

    return list(walk(json.loads(data)))


def _check(home: Home, tx: sqlite3.Connection, found: _Set) -> None:
    """Whole or not at all: refuse before anything is touched."""
    for person in found.of("person"):
        query = "SELECT 1 FROM people WHERE id = ? AND server_admin = 1"
        if tx.execute(query, (person,)).fetchone():
            raise Refused(
                "This account manages the accounts of the server, and nobody else could then."
                " Give that to another account first: worker web --hosted --admin NAME"
            )
    for run in found.of("run"):
        row = tx.execute("SELECT status FROM runs WHERE id = ?", (run,)).fetchone()
        if row["status"] == "running":
            raise Refused("Something in it is running now. Stop it first, then forget it.")
    for column, work in sorted(found.heard):
        query = f"SELECT 1 FROM runs WHERE {column} = ? AND status = 'running'"  # noqa: S608
        if tx.execute(query, (work,)).fetchone():
            raise Refused(f"{work} has read some of it and is running now. Stop it first.")
    for ask in found.of("ask"):
        query = "SELECT 1 FROM asks WHERE id = ? AND ended_at IS NULL AND until > ?"
        if tx.execute(query, (ask, clock.stamp())).fetchone():
            raise Refused("A question about it is being answered. Try again in a few minutes.")
    for program in found.of("program"):
        query = "SELECT ended_at, status FROM programs WHERE id = ?"
        row = tx.execute(query, (program,)).fetchone()
        if row["ended_at"] is None and row["status"] != "waiting":
            raise Refused("A program of it is running now. Stop it first, then forget it.")
    for call in found.of("call"):
        row = tx.execute("SELECT sent_at, ended_at FROM calls WHERE id = ?", (call,)).fetchone()
        if row["sent_at"] and not row["ended_at"]:
            raise Refused("A request to a service is on its way. Try again when it has ended.")
    for place in sorted({Path(file["path"]).parent for file in _files(home, tx, found)}):
        if _is_link(place):
            raise Refused(
                f"{place} is a link to another place, and TheWorker deletes nothing behind a link."
                " Put the folder itself back there, then forget again. Nothing was forgotten."
            )
    for task in found.of("task"):
        for row in tx.execute(
            "SELECT t.id FROM task_deps d JOIN tasks t ON t.id = d.task_id"  # noqa: S608
            f" WHERE d.needs_id = ? AND t.status IN {OPEN}",
            (task,),
        ):
            if row["id"] not in found.of("task"):
                raise Refused(f"The task {row['id']} waits for {task}. End it first.")
        root = home.path / "worktrees" / task
        if root.exists() or root.is_symlink() or root.is_junction():
            _check_tree(home, root)
    for file in _files(home, tx, found):
        if "repo" in file:
            try:
                orchestrate.listed(Path(file["repo"]), Path(file["path"]), standing=True)
            except OSError as error:
                raise Refused(f"{error} Nothing was forgotten.") from error


def _check_tree(home: Home, root: Path) -> None:
    """A folder of ours that we may delete. Deleting would not go through a link either, but
    somebody who put one there should hear of it."""
    try:
        out = _is_link(root) or root.resolve() != home.path.resolve() / "worktrees" / root.name
        links = [root] if out else orchestrate.leads_out(root)
        why = None if links else orchestrate.protected(root)
    except OSError as error:
        raise Refused(f"{root} cannot be read: {error.strerror}. Nothing was forgotten.") from error
    if links:
        raise Refused(
            f"{links[0]} is a link to another folder. Remove the link, then forget again. Nothing"
            " was forgotten."
        )
    if why:
        raise Refused(f"{why} Nothing was forgotten.")


def _top(tx: sqlite3.Connection, task: str) -> str:
    query = "SELECT parent_id FROM tasks WHERE id = ?"
    while (row := tx.execute(query, (task,)).fetchone()) and row["parent_id"]:
        task = row["parent_id"]
    return task


def _lone(conn: sqlite3.Connection, person: str) -> list[str]:
    mine = conn.execute("SELECT bot_id FROM bot_members WHERE person = ?", (person,)).fetchall()
    return [r["bot_id"] for r in mine if _only_theirs(conn, r["bot_id"], person)]


def _only_theirs(tx: sqlite3.Connection, bot: str, person: str) -> bool:
    query = (
        "SELECT 1 FROM bot_members WHERE bot_id = :bot AND person <> :person"
        " UNION ALL SELECT 1 FROM tasks WHERE bot_id = :bot AND owner <> :person"
        " UNION ALL SELECT 1 FROM chats WHERE bot_id = :bot AND owner <> :person"
        " UNION ALL SELECT 1 FROM calls JOIN connections c ON c.id = connection_id"
        " WHERE c.bot_id = :bot AND actor <> :person LIMIT 1"
    )
    return tx.execute(query, {"bot": bot, "person": person}).fetchone() is None


def _same_folder(one: str, other: str) -> bool:
    return os.path.normcase(one) == os.path.normcase(other)


# --- Taking it out --------------------------------------------------------------------------------


def _write(tx: sqlite3.Connection, found: _Set) -> None:
    tx.execute("DELETE FROM forgetting")
    for kind, ids in found.ids.items():
        tx.executemany("INSERT INTO forgetting VALUES (?,?)", ((kind, one) for one in ids))
    names = found.names()

    def names_one(text: str) -> bool:
        return not names.isdisjoint(_ID.findall(text))

    tx.create_function("names_one", 1, names_one)
    tx.create_function("setting_of_one", 2, partial(forget_settings.goes, found.ids))


def _where(table: str) -> str:
    return re.sub(
        r"\{(\w+)\}",
        lambda m: f"(SELECT id FROM forgetting WHERE kind = '{m[1]}')",  # noqa: S608
        TABLES[table].goes,
    )


def _keep_amounts(home: Home, tx: sqlite3.Connection, found: _Set) -> None:
    """What limits count. First of all, as it is read from what goes."""
    for owner in sorted(found.owners - found.of("person")):
        choices.keep_what_was_used(tx, home, owner, found.of("run"), found.of("choice"))
    used_up.keep(tx, *(found.of(kind) for kind in ("run", "ask", "task", "person")))


def _delete(home: Home, tx: sqlite3.Connection, found: _Set) -> None:
    _after_a_service(tx, found)
    _after_an_answer(tx, found)
    _saved_work(home, tx)
    for table, rule in TABLES.items():
        if rule.goes:
            tx.execute(f"DELETE FROM {table} WHERE {_where(table)}")  # noqa: S608
    forget_settings.drop_placements(tx, home, found.of("task"))
    tx.execute("DELETE FROM blobs WHERE id NOT IN (SELECT blob_id FROM blob_refs)")
    for person in found.of("person"):
        _person(tx, person)
    records.take_out(tx)


def _saved_work(home: Home, tx: sqlite3.Connection) -> None:
    """The scripts of a forgotten job go with it: their rows here, their files by `finish`."""
    for digest in saved.forget_rows(tx, _where("saved_jobs")):
        folder = home.path / "skills" / digest
        tx.executemany(
            "INSERT INTO forget_todo(what, path) VALUES ('file', ?)",
            [(str(folder),), (f"{folder}.json",)],
        )


def _after_a_service(tx: sqlite3.Connection, found: _Set) -> None:
    """What a service answered is also in the log of the runs that used it, and in the record that
    the built-in engine continues from. And what an agent wrote since may repeat it: the calls that
    say so go, so a bare mark stays with the task or chat."""
    for call in found.of("call"):
        tx.execute(
            "INSERT INTO used_service SELECT coalesce(task_id, chat_id), created_at FROM calls"
            " WHERE id = ? AND coalesce(task_id, chat_id) IS NOT NULL"
            " ON CONFLICT(work) DO UPDATE SET at = min(at, excluded.at)",
            (call,),
        )
    for connection in found.of("connection"):
        uses = tx.execute(
            "SELECT task_id, chat_id, min(created_at) AS at FROM calls WHERE connection_id = ?"
            " GROUP BY task_id, chat_id",
            (connection,),
        ).fetchall()
        for use in uses:
            column = "task_id" if use["task_id"] else "chat_id"
            work = use["task_id"] or use["chat_id"]
            tx.execute(
                f"DELETE FROM events WHERE {column} = ? AND at >= ?"  # noqa: S608
                " AND type IN ('tool_started','tool_finished')",
                (work, use["at"]),
            )
    for column, work in found.heard:
        tx.execute(f"UPDATE runs SET engine_session = NULL WHERE {column} = ?", (work,))  # noqa: S608
        if column == "chat_id":
            tx.execute("UPDATE chats SET engine_session = NULL WHERE id = ?", (work,))


def _after_an_answer(tx: sqlite3.Connection, found: _Set) -> None:
    """The log of another run's tools holds what it asked and what it was told."""
    for run, texts in found.told:
        needles = leftover.Needles(found.names(), leftover.phrases(texts))
        for row in tx.execute(
            "SELECT seq, data FROM events WHERE run_id = ?"
            " AND type IN ('tool_started','tool_finished')",
            (run,),
        ).fetchall():
            if needles.found(row["data"]):
                tx.execute("DELETE FROM events WHERE seq = ?", (row["seq"],))


def _person(tx: sqlite3.Connection, person: str) -> None:
    whose = hashlib.sha256(f"person:{person}".encode()).hexdigest()[:32]
    tx.execute("DELETE FROM secrets WHERE instr(id, ?)", (f"oauth/{whose}/",))
    records.forget_owner(tx, person)
    if person == LOCAL_OWNER:
        return  # the person at this computer is always there, as "You"
    if any(
        tx.execute(f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1", (person,)).fetchone()  # noqa: S608
        for table, column in _to_people(tx)
    ):
        tx.execute(
            "UPDATE people SET name = 'Removed person', password_hash = NULL WHERE id = ?",
            (person,),
        )
    else:
        tx.execute("DELETE FROM people WHERE id = ?", (person,))


def _to_people(tx: sqlite3.Connection) -> list[tuple[str, str]]:
    tables = [r[0] for r in tx.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return [
        (table, key["from"])
        for table in tables
        for key in tx.execute(f"PRAGMA foreign_key_list({table})")
        if key["table"] == "people"
    ]


def _end_sign_ins(home: Home, kind: Kind, ident: str) -> list[str]:
    """As when a connection or a member is removed: so the service is told, while we still can.
    Returns the bots that only this person used."""
    if kind == "connection":
        _remove_connection(home, ident, home.owner)
    if kind != "person":
        return []
    lone = _lone(home.db.read(), ident)
    for bot in lone:
        query = "SELECT id FROM connections WHERE bot_id = ?"
        for row in home.db.read().execute(query, (bot,)).fetchall():
            _remove_connection(home, row["id"], ident)
    bots.drop_person(home, ident)
    return lone


def _remove_connection(home: Home, ident: str, by: str) -> None:
    query = "SELECT status FROM connections WHERE id = ?"
    row = home.db.read().execute(query, (ident,)).fetchone()
    if row is None or row["status"] == "removed":
        return
    try:
        connections.remove(home, by, ident)
    except ConnectError as error:
        raise Refused(str(error)) from error


def _texts(tx: sqlite3.Connection, found: _Set) -> list[str]:
    """The words that the final search looks for."""
    queries = (
        ("task", "SELECT goal FROM tasks WHERE id = ?"),
        ("message", "SELECT text FROM messages WHERE id = ?"),
        ("run", "SELECT summary FROM runs WHERE id = ?"),
        ("ask", "SELECT question FROM asks WHERE id = ?"),
        ("ask", "SELECT json_extract(answer, '$.text') FROM asks WHERE id = ?"),
        ("finding", "SELECT answer FROM findings WHERE id = ?"),
        ("call", "SELECT args_shown FROM calls WHERE id = ?"),
        ("note", "SELECT text FROM notes WHERE id = ?"),
    )
    texts = [
        r[0] for kind, q in queries for one in sorted(found.of(kind)) for r in tx.execute(q, (one,))
    ]
    return [t for t in texts if t]


# --- Files ----------------------------------------------------------------------------------------


def _sessions(tx: sqlite3.Connection, found: _Set) -> set[str]:
    """Those of the forgotten runs and chats, and of work that had read some of it."""
    sessions = set(found.of("session"))
    for column, work in found.heard:
        query = f"SELECT engine_session FROM runs WHERE {column} = ?"  # noqa: S608
        sessions |= {r[0] for r in tx.execute(query, (work,)) if r[0]}
    return sessions


def _unlist_sessions(tx: sqlite3.Connection, found: _Set) -> None:
    """A session of Claude Code or Codex stays, as it is theirs. `ask` left it out as one of our
    own runs, and goes on doing so. Only a hash of its id is kept."""
    tx.executemany(
        "INSERT OR IGNORE INTO unlisted_sessions(hash) VALUES (?)",
        [(session_hash(one),) for one in sorted(_sessions(tx, found))],
    )


def session_hash(session: str) -> str:
    return hashlib.sha256(session.encode()).hexdigest()


def _files(home: Home, tx: sqlite3.Connection, found: _Set) -> list[dict[str, Any]]:
    """What is ours under the home folder and belongs to it. Relative to nothing: full paths."""
    files: list[dict[str, Any]] = []
    for session in sorted(_sessions(tx, found)):
        with contextlib.suppress(ValueError):  # of another engine, which keeps its own
            files.append({"path": str(session_path(home.path / "sessions", session))})
    for task in sorted(found.of("task")):
        root = home.path / "worktrees" / task
        row = tx.execute(
            "SELECT p.workspace FROM tasks t JOIN tasks p ON p.id = t.parent_id WHERE t.id = ?",
            (task,),
        ).fetchone()
        if row is not None:
            note = {"was": deleting.mark(root)}
            files.append({"path": str(root), "repo": row["workspace"], "note": note})
    for connection in sorted(found.of("connection")):
        files.append({"path": str(rows.own_folder(home, connection))})
    for person in sorted(found.of("person")):
        files.append({"path": str(home.path / "workspaces" / person)})
    return files


def _pictured(kind: Kind, ident: str, found: _Set) -> dict[str, Any]:
    """Which pictures of folders go (`pictures.py`)."""
    work = sorted(found.of("task") | found.of("chat"))
    return {"work": work} | ({"folder": ident} if kind == "project" else {})


def _of_pictures(home: Home, which: dict[str, Any]) -> list[dict[str, Any]]:
    there = pictures.root(home)
    return [{"path": str(there), "note": which}] if there.is_dir() else []


def _note_entries(files: list[dict[str, Any]]) -> None:
    """Which entry of git each work folder has, noted with the forget itself. So a later try, also
    after a crash, removes that one only."""
    for file in files:
        if "repo" not in file:
            continue
        root = Path(file["path"])
        with contextlib.suppress(OSError):  # such as a locked one: then none is noted, none goes
            standing = os.path.lexists(root)
            if listed := orchestrate.listed(Path(file["repo"]), root, standing=standing):
                file["note"]["entries"] = listed.ours


def _of_files(files: list[dict[str, Any]]) -> list[str]:
    trees = sum("repo" in f for f in files)
    others = len(files) - trees - sum(Path(f["path"]).name == "pictures" for f in files)
    said = []
    if trees:
        said.append(f"{trees} work folders of subtasks, with what was never merged")
    if others:
        said.append(f"{others} other files and folders of TheWorker")
    return said


def _note_todo(
    tx: sqlite3.Connection, files: list[dict[str, Any]], ids: set[str], lines: list[str]
) -> None:
    """In `ids`: of a work folder which one it was, of the logs what to look for."""
    add = "INSERT INTO forget_todo(what, path, repo, ids) VALUES (?,?,?,?)"
    tx.executemany(
        add,
        [
            ("file", f["path"], f.get("repo"), json.dumps(f["note"]) if "note" in f else None)
            for f in files
        ],
    )
    tx.execute(add, ("log", None, None, json.dumps({"ids": sorted(ids), "lines": lines})))
    tx.execute(add, ("database", None, None, None))


def _lines_with_words(
    home: Home, tx: sqlite3.Connection, found: _Set, words: list[str]
) -> list[str]:
    """The lines of our logs that hold its title or its words and no id. They may as well be about
    something else, so they stay, and `finish` says so. Only a hash of each line is noted, so the
    words are not kept for this."""
    titles = [
        r[0]
        for kind, table in (("task", "tasks"), ("chat", "chats"))
        for one in sorted(found.of(kind))
        for r in tx.execute(f"SELECT title FROM {table} WHERE id = ?", (one,))  # noqa: S608
    ]
    by_id = leftover.Needles(found.names(), [])
    by_words = leftover.Needles(set(), words + [t for t in titles if len(t) >= _TITLE])
    hashes = set()
    for log in home.path.glob("*.log"):
        with contextlib.suppress(OSError):
            for line in log.read_bytes().splitlines():
                if by_words.in_bytes(line) and not by_id.in_bytes(line):
                    hashes.add(hashlib.sha256(line).hexdigest())
    return sorted(hashes)


def finish(home: Home) -> list[str]:
    """Do what forgets have left to do, also those of others and from before a crash. Returns what
    could not be done yet, as `Unfinished`, which also has what was left for good. One program at
    a time, as each of them writes the same files."""
    try:
        records.note_unused(home.db)
        if not _todo(home):
            return Unfinished()
        with held(home.path / "locks" / "forget", _WAIT_S):
            return _finish(home)
    except TimeoutError:
        return ["Another program is still deleting."]
    except sqlite3.OperationalError as error:
        if not _is_busy(error):
            raise
        return ["Another program is using the database."]


def _todo(home: Home) -> list[sqlite3.Row]:
    return home.db.read().execute("SELECT * FROM forget_todo ORDER BY id").fetchall()


def _finish(home: Home) -> Unfinished:
    unfinished = Unfinished()
    if why := records.let_go(home.db):
        unfinished.append(why)
    rows = _todo(home)
    for row in rows:
        why = None
        if row["what"] == "file":
            why = _delete_file(home, Path(row["path"]), row["repo"], row, unfinished.left)
        elif row["what"] == "log":
            note = json.loads(row["ids"])
            if isinstance(note, list):  # noted by version 10, which had the ids alone
                note = {"ids": note, "lines": []}
            why = _clean_logs(home, note, unfinished.left)
            if why is not None and note["lines"]:  # said once, though the row is tried again
                _renote(home, row["id"], note | {"lines": []})
        else:
            continue
        if why is None:
            _strike(home, row["id"])
        else:
            unfinished.append(why)
    # Last of all and once for them all: it also takes the paths and ids of what is done.
    whole = [row for row in rows if row["what"] in ("database", "journal")]
    if whole and (why := _rewrite(home, whole)):
        unfinished.append(why)
    return unfinished


def _renote(home: Home, row: int, note: dict[str, Any]) -> None:
    with home.db.tx() as tx:
        tx.execute("UPDATE forget_todo SET ids = ? WHERE id = ?", (json.dumps(note), row))


def _strike(home: Home, *done: int) -> None:
    with home.db.tx() as tx:
        tx.executemany("DELETE FROM forget_todo WHERE id = ?", [(one,) for one in done])


def _rewrite(home: Home, rows: list[sqlite3.Row]) -> str | None:
    ids = [row["id"] for row in rows]
    try:
        if any(row["what"] == "database" for row in rows):
            pack(home.db)
            home.db.rewrite()
            with home.db.tx() as tx:
                tx.executemany(
                    "UPDATE forget_todo SET what = 'journal' WHERE id = ?", [(one,) for one in ids]
                )
        if home.db.empty_journal():
            _strike(home, *ids)
            return None
    except sqlite3.OperationalError as error:
        _log.warning("the database could not be written anew yet: %s", error)
    return (
        "Another program reads the database, so what was deleted can still be in its bytes. It is"
        " written anew when that program has ended."
    )


def _delete_memory(home: Home, path: Path) -> str | None:
    """Only when nothing of that memory runs any more: a late call would write the texts again."""
    try:
        with records.nobody_uses(home.path, path.name):
            deleting.patiently(partial(deleting.delete, home.path, path))
            return orchestrate.made_again(path)
    except TimeoutError:
        return (
            f"{path}: a program has this memory open, or a call of it still runs. It is deleted"
            " when that has ended. If it hangs, end that program."
        )
    except OSError as error:
        _log.warning("%s could not be deleted yet: %s", path, error)
        return f"{path}: {error.strerror or error}"


def _delete_file(
    home: Home,
    path: Path,
    repo: str | None,
    row: sqlite3.Row | None = None,
    left: list[str] | None = None,
) -> str | None:
    """None when there is nothing more to do, else why not. A work folder that somebody else has
    put at the place of ours is left for good, and said in `left`."""
    left = [] if left is None else left
    if path.parent == home.path / "memory":
        return _delete_memory(home, path)
    if path == pictures.root(home):
        which = json.loads((row["ids"] if row else None) or "{}")
        try:
            pictures.forget(home, which.get("work", ()), which.get("folder"))
        except (OSError, TimeoutError, pictures.NoPicture) as error:
            return f"Pictures of folders: {error}"
        return None
    try:
        if repo is None:
            deleting.patiently(partial(deleting.delete, home.path, path))
            return orchestrate.made_again(path)
        note = json.loads((row["ids"] if row else None) or "{}")
        gone = note.get("gone", False)
        # A row of version 10 does not say which folder stood there, so nothing proves it ours.
        ours = not gone and (row is None or ("was" in note and deleting.mark(path) == note["was"]))
        standing = ours and os.path.lexists(path)
        listed = orchestrate.listed(Path(repo), path, standing=standing)
        if row and listed:  # only the very entry that was noted when it was forgotten is ours
            noted = note.get("entries", {})
            listed = orchestrate.only(listed, noted)
            if standing and noted and listed.others and not listed.ours:
                ours = False  # its entry was made anew, so the folder was too
        kept = not ours and not gone and os.path.lexists(path)
        delete = deleting.delete if ours else deleting.delete_begun
        deleting.patiently(partial(delete, home.path, path))
        if row:  # from here on, whatever stands there is not ours
            _renote(home, row["id"], note | {"gone": True})
        if listed:
            with held(orchestrate.lock_of(home.path, listed.repo), _WAIT_S):
                orchestrate.strike(listed, path)
    except OSError as error:
        _log.warning("%s could not be deleted yet: %s", path, error)
        return f"{path}: {error.strerror or error}"
    if kept:
        left.append(
            f"{path} was left. It cannot be proven that it is the folder that was there when this"
            " was forgotten. Look into it before you delete it."
        )
    elif why := orchestrate.made_again(path):
        left.append(why)
    if listed:
        left.extend(orchestrate.not_ours(listed, path))
    return None


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _clean_logs(home: Home, note: dict[str, list[str]], left: list[str]) -> str | None:
    """Take out the lines with an id of it. A program that writes at this moment may lose a line. A
    log with another name in another place is somebody's file too, and is not written."""
    needles = leftover.Needles(set(note["ids"]), [])
    said = set(note["lines"])
    others = []
    for log in home.path.glob("*.log"):
        try:
            shared = _is_link(log) or log.stat().st_nlink > 1
            with log.open("rb" if shared else "r+b") as file:
                before = file.read()
                lines = before.splitlines(keepends=True)
                kept = b"".join(x for x in lines if not needles.in_bytes(x))
                if stay := sum(
                    hashlib.sha256(x.rstrip(b"\r\n")).hexdigest() in said for x in lines
                ):
                    left.append(
                        f"{log.name}: {stay} of its lines hold words of it and no id. They may be"
                        " about something else, so they stay."
                    )
                if kept == before:
                    continue
                if shared or os.fstat(file.fileno()).st_nlink > 1:
                    others.append(f"{log.name} is a link or has another name in another place")
                    continue
                file.seek(0)
                file.write(kept)
                file.truncate()
        except OSError as error:
            others.append(f"{log.name}: {error.strerror or error}")
    if not others:
        return None
    return f"The lines about it in the logs. {'. '.join(others)}."


# --- What stays -----------------------------------------------------------------------------------


def _name(tx: sqlite3.Connection, kind: Kind, ident: str) -> str:
    column = {"task": "title", "chat": "title", "connection": "name", "person": "name"}.get(kind)
    if column is None:
        return ident
    table = {"task": "tasks", "chat": "chats", "connection": "connections", "person": "people"}
    query = f"SELECT {column} FROM {table[kind]} WHERE id = ?"  # noqa: S608
    return " ".join(str(tx.execute(query, (ident,)).fetchone()[0]).split())


def _stays(home: Home, tx: sqlite3.Connection, kind: Kind, ident: str, found: _Set) -> list[str]:
    said = []
    for find in (_elsewhere, _in_git, _with_engines):
        said += find(home, tx, kind, ident, found)
    if found.of("run") or found.of("ask"):
        said.append(
            "What it used, as bare amounts with the day and the engine, so that your limits still"
            " count it."
        )
    if kind != "connection":
        said.append("Files in your own folders, also those that the agents wrote there.")
    said.append(
        "What was sent to a model's provider or to a connected service. Only they can delete it."
    )
    said.append("Backups and synced copies of this computer, and what the disk keeps of old files.")
    if copies := home.db.old_copies():
        names = _listed([c.name for c in copies])
        said.append(
            f"Copies of all data from before an update ({names}). You are asked about them."
        )
    return said


_Find = Callable[[Home, sqlite3.Connection, Kind, str, _Set], list[str]]


def _elsewhere(
    home: Home, tx: sqlite3.Connection, kind: Kind, ident: str, found: _Set
) -> list[str]:
    said = []
    if kind == "chat":
        made = [
            r["id"]
            for r in tx.execute(
                "SELECT DISTINCT t.id FROM events e JOIN tasks t ON instr(e.data, t.id)"
                " WHERE e.chat_id = ? AND e.type = 'chat.task'",
                (ident,),
            )
        ]
        if made:
            said.append(f"The tasks that were made from this chat: {_listed(made)}.")
    if kind == "project":
        below = sum(
            Path(r["workspace"]).is_relative_to(ident) and not _same_folder(r["workspace"], ident)
            for r in tx.execute(
                "SELECT workspace FROM tasks WHERE owner = ? AND parent_id IS NULL"
                " UNION ALL SELECT workspace FROM chats WHERE owner = ?",
                (home.owner, home.owner),
            )
        )
        if below:
            said.append(f"{below} tasks and chats about folders inside this one.")
    if kind == "connection":
        work = tx.execute(
            "SELECT count(DISTINCT coalesce(task_id, chat_id)) FROM calls WHERE connection_id = ?",
            (ident,),
        ).fetchone()[0]
        if work:
            said.append(
                f"What the agents wrote in the {work} tasks and chats that used it. Their answers"
                " may repeat what it showed. Forget those tasks and chats too if they must not."
            )
    if kind == "person":
        shared = [
            r["name"]
            for r in tx.execute(
                "SELECT b.id, b.name FROM bots b LEFT JOIN bot_members m"
                " ON m.bot_id = b.id AND m.person = ?"
                " WHERE m.person IS NOT NULL OR b.created_by = ?",
                (ident, ident),
            )
            if r["id"] not in found.of("bot")
        ]
        if shared:
            said.append(
                f"Bots that others use too ({_listed(shared)}), with their instructions and the"
                " sign-ins that everybody there shares."
            )
        said.append("The log of skills, which says who approved which one.")
    others = sum(
        tx.execute(
            "SELECT count(*) FROM asks WHERE id = ? AND asked_by = 'agent'"
            " AND (run_id IS NULL OR run_id NOT IN (SELECT id FROM forgetting WHERE kind = 'run'))",
            (ask,),
        ).fetchone()[0]
        for ask in found.of("ask")
    )
    if others:
        said.append(
            f"What other agents wrote after they had asked about it. That was {others} times."
        )
    return said


def _in_git(home: Home, tx: sqlite3.Connection, kind: Kind, ident: str, found: _Set) -> list[str]:
    """Commits are the person's. We say where they are and leave them."""
    names: list[str] = []
    aside: set[str] = set()
    folder, runs = None, found.of("run")
    for task in sorted(found.of("task")):
        row = tx.execute(
            "SELECT p.workspace FROM tasks t JOIN tasks p ON p.id = t.parent_id"
            " WHERE t.id = ? AND t.owner = ?",
            (task, home.owner),
        ).fetchone()
        if row is None or not Path(row["workspace"]).is_dir():
            continue
        with contextlib.suppress(git.Unsafe, OSError, subprocess.SubprocessError):
            repo = git.find(Path(row["workspace"]))
            branch = f"worker/{task}"
            if repo and git.run(repo.top, "rev-parse", "--verify", "--quiet", branch)[0] == 0:
                names.append(branch)
                folder = repo.top
            if repo:
                put = git.run(repo.top, "for-each-ref", "--format=%(refname)", orchestrate.ASIDE)
                ours = {
                    ref for ref in put[1].split() if ref.removeprefix(orchestrate.ASIDE) in runs
                }
                aside |= ours
                folder = repo.top if ours else folder
    said = []
    if names:
        said.append(
            f"Commits in your git repository {folder}, on the branches {_listed(names)}."
            " `git branch -D` deletes one."
        )
    if aside:
        said.append(
            f"Work of a model that failed, as commits in your git repository {folder}:"
            f" {_listed(sorted(aside))}. `git update-ref -d` deletes one."
        )
    return said


def _with_engines(
    home: Home, tx: sqlite3.Connection, kind: Kind, ident: str, found: _Set
) -> list[str]:
    engines = [
        r["engine"]
        for r in tx.execute(
            "SELECT DISTINCT engine FROM runs WHERE id IN"
            " (SELECT id FROM forgetting WHERE kind = 'run')"
            " OR (task_id IN (SELECT task_id FROM calls WHERE connection_id = ?))"
            " OR (chat_id IN (SELECT chat_id FROM calls WHERE connection_id = ?)) ORDER BY engine",
            (ident, ident),
        )
        if r["engine"] != "native"
    ]
    if not engines:
        return []
    return [
        f"What {_listed(engines)} keeps of these sessions in its own folders on this computer. If"
        " one was cut off, also its last instructions, in the folder for temporary files."
    ]


def _listed(names: list[str]) -> str:
    more = len(names) - _TOLD
    return ", ".join(names[:_TOLD]) + (f" and {more} more" if more > 0 else "")
