"""Forget a task, a chat, a project, a connection, a person or a note, and say what stays.

`plan` changes nothing and says what would go. `forget` takes the rows out in one transaction, then
the files, then writes the database anew. A crash in between is finished by `finish_files`.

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
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from ..connect import bots, connections, rows
from ..connect.model import ConnectError
from ..context import records
from ..context.ledger import session_path
from ..home import LOCAL_OWNER, Home
from . import choices, clock, git, leftover, orchestrate, used_up
from .errors import NotFound, Refused
from .life import OPEN

_log = logging.getLogger(__name__)

Kind = Literal["task", "chat", "project", "connection", "person", "note"]
FILES = "forget.files"  # the setting that says which files a forget still has to delete
_ID = re.compile(r"[A-Za-z0-9_-]+")
_TITLE = 8  # characters. A shorter title may be any word
_TOLD = 12  # names in a list before it is cut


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
    "blobs": Table(stays="a text goes when nothing refers to it any more: `_delete`"),
    "events": Table(f"{_WORK} OR owner IN {{person}} OR told_of_one(owner, type, data)"),
    "messages": Table("task_id IN {task} OR chat_id IN {chat}"),
    "runs": Table("id IN {run}"),
    "tasks": Table("id IN {task}"),
    "chats": Table("id IN {chat}"),
    "bots": Table("id IN {bot}"),
    "secrets": Table("names_one(id)"),
    "settings": Table("setting_of_one(key, value)"),
    "people": Table(stays="a row that others refer to keeps its id and nothing else: `_person`"),
    "notes": Table("id IN {note} OR owner IN {person}"),
    "records": Table(stays="triggers delete a record with its text"),
    "records_gone": Table(stays="the index is told in the same transaction: `records.take_out`"),
    "forgetting": Table(stays="it is empty after each forget"),
    "forgotten_use": Table(stays="bare amounts, so that the limits still count them: `used_up`"),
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
    files_left: list[str]  # that could not be deleted yet
    compacted: bool


@dataclass
class _Set:
    """Everything that belongs to what is being forgotten."""

    ids: dict[str, set[str]] = field(default_factory=dict)
    titles: set[str] = field(default_factory=set)  # those that are long enough to mean one thing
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
        stays = _stays(home, tx, kind, ident, found)
        name = _name(tx, kind, ident)
        raise _Undo
    return Plan(kind, ident, name, said, stays)


def forget(home: Home, kind: Kind, ident: str) -> Done:
    """Only after a person has said yes to the plan. Raises `Refused` when it cannot go now."""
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
        _keep_amounts(home, tx, found)
        _write(tx, found)
        _delete(tx, found, kind)
        if files:
            before = _stored(tx)
            rows.set_setting(tx, FILES, {"files": [*before, *files]})
        tx.execute("DELETE FROM forgetting")
    left = finish_files(home)
    _clean_logs(home, leftover.Needles(found.names(), [*found.titles, *words]))
    try:
        home.db.compact()
        compacted = True
    except sqlite3.OperationalError:  # another program works with it
        compacted = False
    return Done(leftover.look(home, found.names(), words), left, compacted)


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
    add("session", "runs", "id", "run", "engine_session")
    add("session", "chats", "id", "chat", "engine_session")
    for table, of in (("tasks", "task"), ("chats", "chat")):
        for one in found.of(of):
            query = f"SELECT title, owner FROM {table} WHERE id = ?"  # noqa: S608
            row = tx.execute(query, (one,)).fetchone()
            found.owners.add(row["owner"])
            if len(row["title"]) >= _TITLE:
                found.titles.add(row["title"])
    _add_repeated(tx, found)


def _add_repeated(tx: sqlite3.Connection, found: _Set) -> None:
    """Questions about other work whose answer repeats words of this one. And who asked: a task that
    stays has read the answer."""
    texts = _Texts(tx, found)
    for owner in sorted(found.owners):
        for row in tx.execute(
            "SELECT id, question, answer FROM asks WHERE owner = ?", (owner,)
        ).fetchall():
            if row["id"] not in found.of("ask") and texts.are_in(row["question"], row["answer"]):
                found.add("ask", [row["id"]])
    # A reader's answer names the copy that was asked after it. They are one question.
    for row in tx.execute(
        "SELECT id, json_extract(answer, '$.copy') AS copy FROM asks"
        " WHERE json_extract(answer, '$.copy') IS NOT NULL"
    ).fetchall():
        if {row["id"], row["copy"]} & found.of("ask"):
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
    """The words of what is being forgotten, read once and only when somebody asked something."""

    def __init__(self, tx: sqlite3.Connection, found: _Set) -> None:
        self._tx, self._found = tx, found
        self._all: list[str] | None = None

    def are_in(self, question: str, answer: str) -> bool:
        if self._all is None:
            said = _texts(self._tx, self._found)
            self._needles = leftover.Needles(
                self._found.names(), [*self._found.titles, *leftover.phrases(said)]
            )
            for column, of in (("task_id", "task"), ("chat_id", "chat")):
                query = f"SELECT data FROM events WHERE {column} = ?"  # noqa: S608
                for one in sorted(self._found.of(of)):
                    said += [t for r in self._tx.execute(query, (one,)) for t in _strings(r[0])]
            self._all = [_squeezed(text) for text in said]
        if self._needles.found(question) or self._needles.found(answer):
            return True
        quotes = json.loads(answer).get("quotes") or []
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


def _check_tree(home: Home, root: Path) -> None:
    """A folder of ours that we may delete. `delete_all` would not go through a link either, but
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
    names, people = found.names(), found.of("person")

    def names_one(text: str) -> bool:
        return not names.isdisjoint(_ID.findall(text))

    def told_of_one(owner: str, type_: str, text: str) -> bool:
        """A notice names a task by its title only."""
        if names_one(text):
            return True
        if type_ != "notice" or owner not in found.owners:
            return False
        said = str(json.loads(text).get("text", ""))
        return any(t in said for t in found.titles)

    def setting_of_one(key: str, value: str) -> bool:
        if key == FILES:
            return False
        if names_one(key) or names_one(value):
            return True
        return bool(people) and (
            bool(people.intersection(_ID.findall(key))) or _is_of(value, people)
        )

    tx.create_function("names_one", 1, names_one)
    tx.create_function("told_of_one", 3, told_of_one)
    tx.create_function("setting_of_one", 2, setting_of_one)


def _is_of(value: str, people: set[str]) -> bool:
    if value in people:
        return True
    try:
        parsed = json.loads(value)
    except ValueError:
        return False
    return isinstance(parsed, dict) and any(
        parsed.get(name) in people for name in ("owner", "person", "by", "actor")
    )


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


def _delete(tx: sqlite3.Connection, found: _Set, kind: Kind) -> None:
    _after_a_service(tx, found)
    _after_an_answer(tx, found)
    for table, rule in TABLES.items():
        if rule.goes:
            tx.execute(f"DELETE FROM {table} WHERE {_where(table)}")  # noqa: S608
    tx.execute("DELETE FROM blobs WHERE id NOT IN (SELECT blob_id FROM blob_refs)")
    for person in found.of("person"):
        _person(tx, person)
    records.take_out(tx)


def _after_a_service(tx: sqlite3.Connection, found: _Set) -> None:
    """What a service answered is also in the log of the runs that used it, and in the record that
    the built-in engine continues from."""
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
        needles = leftover.Needles(found.names(), [*found.titles, *leftover.phrases(texts)])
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


def _files(home: Home, tx: sqlite3.Connection, found: _Set) -> list[dict[str, str]]:
    """What is ours under the home folder and belongs to it. Relative to nothing: full paths."""
    sessions = set(found.of("session"))
    for column, work in found.heard:
        query = f"SELECT engine_session FROM runs WHERE {column} = ?"  # noqa: S608
        sessions |= {r[0] for r in tx.execute(query, (work,)) if r[0]}
    files: list[dict[str, str]] = []
    for session in sorted(sessions):
        with contextlib.suppress(ValueError):  # of another engine, which keeps its own
            files.append({"path": str(session_path(home.path / "sessions", session))})
    for task in sorted(found.of("task")):
        root = home.path / "worktrees" / task
        row = tx.execute(
            "SELECT p.workspace FROM tasks t JOIN tasks p ON p.id = t.parent_id WHERE t.id = ?",
            (task,),
        ).fetchone()
        if row is not None:
            files.append({"path": str(root), "repo": row["workspace"]})
    for connection in sorted(found.of("connection")):
        files.append({"path": str(rows.own_folder(home, connection))})
    for person in sorted(found.of("person")):
        files.append({"path": str(home.path / "workspaces" / person)})
    return files


def _of_files(files: list[dict[str, str]]) -> list[str]:
    trees = sum("repo" in f for f in files)
    others = len(files) - trees
    said = []
    if trees:
        said.append(f"{trees} work folders of subtasks, with what was never merged")
    if others:
        said.append(f"{others} other files and folders of TheWorker")
    return said


def _stored(conn: sqlite3.Connection) -> list[dict[str, str]]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (FILES,)).fetchone()
    return list(json.loads(row["value"])["files"]) if row else []


def finish_files(home: Home) -> list[str]:
    """Delete the files of a forget. What is in use now stays noted, and is tried again by the
    sweep. Returns those."""
    files = _stored(home.db.read())
    if not files:
        return []
    left = [f for f in files if not _delete_file(home, f)]
    with home.db.tx() as tx:
        if left:
            rows.set_setting(tx, FILES, {"files": left})
        else:
            tx.execute("DELETE FROM settings WHERE key = ?", (FILES,))
    return [f["path"] for f in left]


def _delete_file(home: Home, file: Mapping[str, str]) -> bool:
    path = Path(file["path"])
    places = {
        home.path.resolve() / name for name in ("sessions", "worktrees", "programs", "workspaces")
    }
    try:
        if path.parent.resolve() not in places:
            _log.warning("%s is not a file of TheWorker and stays", path)
            return True
        if _is_link(path):
            _unlink(path)
        elif path.is_dir():
            orchestrate.delete_all(path)
        else:
            path.unlink(missing_ok=True)
    except OSError as error:
        _log.warning("%s could not be deleted yet: %s", path, error)
        return False
    if repo := file.get("repo"):
        # Only its entry in git's list. The folder is gone, so git deletes no file.
        with contextlib.suppress(git.Unsafe, OSError, subprocess.SubprocessError):
            if top := git.find(Path(repo)):
                git.run(top.top, "worktree", "remove", "--force", str(path))
    return True


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _unlink(path: Path) -> None:
    """The link itself, never what it leads to."""
    if path.is_junction() or (os.name == "nt" and path.is_dir()):
        path.rmdir()
    else:
        path.unlink()


def _clean_logs(home: Home, needles: leftover.Needles) -> None:
    """Take out the lines that name it. A program that writes at this moment may lose a line."""
    for log in home.path.glob("*.log"):
        with contextlib.suppress(OSError), log.open("r+b") as file:
            before = file.read()
            kept = b"".join(x for x in before.splitlines(keepends=True) if not needles.in_bytes(x))
            if kept != before:
                file.seek(0)
                file.write(kept)
                file.truncate()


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
    names, folder = [], None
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
    if not names:
        return []
    return [
        f"Commits in your git repository {folder}, on the branches {_listed(names)}."
        " `git branch -D` deletes one."
    ]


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
