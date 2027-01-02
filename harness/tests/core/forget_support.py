"""A home in which every free text column of every table holds a planted word.

The word says with what its row has to go, such as `Zqxk-task-person`. So one look at what is left
tells whether too little or too much was deleted, and a new column fails until somebody has said
what it holds.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from core_support import git_in, start_repo

from theworker_harness.core.forget import Kind
from theworker_harness.core.life import contract_dump
from theworker_harness.home import Home
from theworker_harness.types import Contract, PersonCheck

AT = "2027-01-0{}T09:00:00.000000Z"
WORD = re.compile(r"José Zqxk((?:-[a-z]+)+)")

# Columns that hold no free text: ids, times, and words of ours that a CHECK or the code fixes.
FIXED = re.compile(
    r"id|.*_id|.*_at|at|owner|actor|person|kind|status|role|mode|auth|access|state|key_in|policy"
    r"|decided_by|approved_by|created_by|added_by|made_by|set_by|asked_by|probe_by|digest|.*_hash"
    r"|scope|work|ref|about_task|way|until|key_id|nonce|limit_unit|pick|engine_session|bot_id"
    r"|fence|tz|project|said_by|principal|action|type|arm_kind|approved|args_secret|waiting_on"
    r"|replaces|waiting_kind|lease_.*|workspace|folder|step_at|hash|occurrence_key"
)
JSON = {
    "contract", "payload", "limits", "results", "usage", "answer", "args", "evidence", "searched",
    "blob_ids", "tools", "command", "schema", "scopes", "links", "accounts", "log", "look", "seen",
    "data", "value",
}  # fmt: skip


def word(*goes: str) -> str:
    return "José Zqxk-" + "-".join(goes)


def contract_of(*goes: str) -> str:
    """One that can be read again."""
    return contract_dump(Contract(checks=[PersonCheck(question=f"Is {word(*goes)} there?")]))


def ident(prefix: str, *of: object) -> str:
    return f"{prefix}_{hashlib.sha256(repr(of).encode()).hexdigest()[:20]}"


class Planter:
    def __init__(self, home: Home) -> None:
        self.home = home
        self.tx: sqlite3.Connection = home.db.read()
        self.filled: dict[str, set[str]] = {}
        self.suffix = ""

    def row(self, table: str, goes: tuple[str, ...], **given: Any) -> None:
        """Insert a row; each free text column that is not given gets the word."""
        values = dict(given)
        for column in self.tx.execute(f"PRAGMA table_info({table})"):
            name = column["name"]
            if column["type"] == "BLOB":
                values[name] = b"x"
            if name in values or column["type"] != "TEXT":
                continue
            if FIXED.fullmatch(name):
                if column["notnull"] and column["dflt_value"] is None:
                    values[name] = "x"
                continue
            text = f"A note about {word(*goes)} {self.suffix} in {table} {name}"
            values[name] = json.dumps({"text": text}) if name in JSON else text
            self.filled.setdefault(table, set()).add(name)
        names = ",".join(values)
        marks = ",".join("?" * len(values))
        self.tx.execute(f"INSERT INTO {table}({names}) VALUES ({marks})", list(values.values()))


class World:
    """The work of one owner: a top task with a subtask, a chat, a bot of their own with a
    connection that both used, and what every one of them leaves behind."""

    def __init__(
        self,
        planter: Planter,
        owner: str,
        folder: Path,
        name: str = "first",
        words: str | None = None,
    ) -> None:
        """`words`: what its texts end with. Two worlds with the same have the same texts."""
        self.owner, self.folder, self.name = owner, folder, name
        self.home, self.words = planter.home, words or name
        planter.suffix = self.words
        made = (owner, name)
        for one in (
            "top", "sub", "chat", "bot", "conn", "run", "subrun", "chatrun", "call", "chatcall",
            "msg", "chatmsg", "proof", "wake", "sign", "prog", "choice", "test", "ask", "appr", "f",
            "note", "asker", "askrun", "quoting", "served",
        ):  # fmt: skip
            prefix = {
                "top": "task", "sub": "task", "asker": "task", "subrun": "run", "chatrun": "run",
                "askrun": "run", "quoting": "ask", "served": "ask",
            }.get(one, one)  # fmt: skip
            setattr(self, one, ident(prefix, one, *made))
        self.session = "s_" + ident("s", "session", *made)[2:]
        self.chat_session = "s_" + ident("s", "chat session", *made)[2:]
        self.ask_session = "s_" + ident("s", "ask session", *made)[2:]
        self._rows(planter)
        self._files()

    def __getattr__(self, name: str) -> str:  # for mypy: the ids set above
        raise AttributeError(name)

    def _rows(self, p: Planter) -> None:
        both = ("project", "person")
        task, chat = ("task", *both), ("chat", *both)
        own = {"created_at": AT.format(1)}
        with self.home.db.tx() as tx:
            p.tx = tx
            tx.execute("PRAGMA defer_foreign_keys=ON")
            p.suffix = self.name  # two bots cannot have one name
            p.row("bots", ("person",), id=self.bot, created_by=self.owner, **own)
            p.suffix = self.words
            p.row("bot_members", ("person",), bot_id=self.bot, person=self.owner, role="admin")
            conn = ("connection", "person")
            p.row(
                "connections",
                conn,
                id=self.conn,
                bot_id=self.bot,
                name=f"notes{self.name}",
                url="https://n.example/mcp",
                auth="oauth",
                **own,
            )
            p.row("connection_tools", conn, connection_id=self.conn, read_only=1, policy="ask")
            p.row("commands", conn, connection_id=self.conn, digest="d")
            sign = {
                "principal": f"person:{self.owner}",
                "made_by": self.owner,
                "client_id": self.name,
            }
            p.row("sign_ins", ("person",), id=self.sign, auth="key", made_at=AT.format(1), **sign)
            p.row(
                "grants",
                ("person",),
                connection_id=self.conn,
                sign_in_id=self.sign,
                epoch=1,
                granted_at=AT.format(1),
            )
            p.row(
                "skills",
                ("never",),
                digest=f"d{self.name}{self.owner}",
                version=self.name,
                status="supported",
                **own,
            )
            p.row(
                "bot_skills",
                ("person",),
                bot_id=self.bot,
                state="on",
                added_by=self.owner,
                added_at="x",
            )
            for t, parent, words in ((self.top, None, task), (self.sub, self.top, task)):
                place = self.home.path / "worktrees" / t if parent else self.folder
                p.row(
                    "tasks",
                    words,
                    id=t,
                    owner=self.owner,
                    parent_id=parent,
                    contract=contract_of(*words),
                    limits="{}",
                    contract_hash="h",
                    bot_id=self.bot,
                    status="running",
                    engine="native",
                    lease_owner="w",
                    lease_until=AT.format(9),
                    workspace=str(place),
                    updated_at=AT.format(1),
                    **own,
                )
                p.row("task_starts", words, task_id=t)
                p.row("saved_jobs", words, job_hash=f"h{t}", owner=self.owner, task_id=t)
                p.row("watches", words, task_id=t, set_by="person")
                p.row(
                    "approvals",
                    words,
                    id=ident("appr", t),
                    task_id=t,
                    action="a",
                    payload_hash="h",
                    status="asked",
                    asked_at="x",
                    expires_at="x",
                )
                p.row(
                    "wakes",
                    words,
                    id=ident("wake", t),
                    task_id=t,
                    occurrence_key=t,
                    kind="start",
                    status="fired",
                    due_at="x",
                    **own,
                )
                run = self.run if parent is None else self.subrun
                p.row(
                    "runs",
                    words,
                    id=run,
                    task_id=t,
                    engine="native",
                    status="running",
                    engine_session=self.session if parent is None else None,
                    started_at=AT.format(2),
                    summary=None,
                )
                text = f"I finished {word(*words)} {self.words} and it works well."
                tx.execute(
                    "UPDATE runs SET status = 'ok', summary = ?, ended_at = ? WHERE id = ?",
                    (text, AT.format(2), run),
                )
                p.row(
                    "proofs",
                    words,
                    id=ident("proof", t),
                    task_id=t,
                    run_id=run,
                    contract_hash="h",
                    passed=1,
                    **own,
                )
                p.row(
                    "rewards",
                    words,
                    proof_id=ident("proof", t),
                    arm_kind="engine",
                    passed=1,
                    at="x",
                )
                tx.execute(
                    "UPDATE tasks SET status = 'done', proof_id = ?, lease_owner = NULL,"
                    " lease_until = NULL WHERE id = ?",
                    (ident("proof", t), t),
                )
                p.row(
                    "skill_uses", words, run_id=run, task_id=t, digest=f"d{self.name}{self.owner}"
                )
                p.row(
                    "skill_measures",
                    words,
                    id=f"m{run}",
                    digest=f"d{self.name}{self.owner}",
                    state="done",
                    why="",
                    planned=1,
                    limit_tokens=1,
                    made_at="x",
                    **{"owner": self.owner},
                )
                p.row(
                    "skill_trials",
                    words,
                    measure_id=f"m{run}",
                    number=1,
                    task_id=t,
                    pair=0,
                    with_skill=1,
                    passed=1,
                    loaded=0,
                    tokens=0,
                    cached=0,
                    reported=0,
                    seconds=0,
                    at="x",
                )
                p.row("messages", words, id=ident("msg", t), task_id=t, role="person", **own)
            p.row("task_deps", task, task_id=self.sub, needs_id=self.top)

            def known(name: str) -> str:
                text = f"{name} is {word(*both)}"
                return json.dumps({"engine": "native", "name": text, "id": text, "address": text})

            p.suffix = self.name  # one for each kind of work in a folder
            p.row(
                "model_choices",
                both,
                id=self.choice,
                owner=self.owner,
                folder=str(self.folder),
                limit_unit="tries",
                limit_value=1,
                drawn_every=4,
                status="yes",
                decided_by=self.owner,
                first=known("first"),
                usual=known("usual"),
                **own,
            )
            p.filled["model_choices"] |= {"first", "usual"}
            p.filled["tasks"] |= {"contract", "limits"}  # there is no text in limits
            p.suffix = self.words
            p.row("run_models", task, run_id=self.run, pick="first", choice_id=self.choice)
            p.row(
                "chats",
                chat,
                id=self.chat,
                owner=self.owner,
                bot_id=self.bot,
                engine="native",
                engine_session=self.chat_session,
                workspace=str(self.folder),
                updated_at="x",
                **own,
            )
            p.row(
                "runs",
                chat,
                id=self.chatrun,
                chat_id=self.chat,
                engine="native",
                status="ok",
                engine_session=self.chat_session,
                started_at=AT.format(2),
                ended_at="x",
            )
            for role in ("person", "agent"):
                p.row(
                    "messages",
                    chat,
                    id=ident("msg", self.chat, role),
                    chat_id=self.chat,
                    role=role,
                    **own,
                )
            for call, work, words in (
                (self.call, {"task_id": self.top, "run_id": self.run}, task),
                (self.chatcall, {"chat_id": self.chat, "run_id": self.chatrun}, chat),
            ):
                used = (*words, "connection")
                p.row(
                    "calls",
                    used,
                    id=call,
                    connection_id=self.conn,
                    epoch=1,
                    mode="shared",
                    actor=self.owner,
                    status="ok",
                    created_at=AT.format(3),
                    expires_at="x",
                    sent_at="x",
                    ended_at="x",
                    sign_in_id=self.sign,
                    **work,
                )
                p.row("settings", used, key=f"connect.result.{call}")
                p.row("secrets", used, id=f"args/{call}")
                scope = work.get("task_id") or work.get("chat_id")
                at = {"owner": self.owner, "at": AT.format(4)}
                p.row("events", used, type="tool_finished", **at, **work)
                p.row("events", words, type="text", **at, **work)
                for tool in (f"notes{self.name}__read", "note"):
                    text = f"It answered {word(*used)} to {tool} of {scope}"
                    blob = hashlib.sha256(text.encode()).hexdigest()
                    tx.execute("INSERT INTO blobs VALUES (?,?,?)", (blob, text, "x"))
                    p.filled.setdefault("blobs", set()).add("text")
                    p.row(
                        "blob_refs",
                        used,
                        blob_id=blob,
                        owner=self.owner,
                        scope=scope,
                        tool=tool,
                        created_at=AT.format(4),
                    )
            p.row(
                "connection_tests",
                (*task, "connection"),
                id=self.test,
                person=self.owner,
                connection_id=self.conn,
                epoch=1,
                call_id=self.call,
                passed=1,
                took_ms=1,
                at="x",
            )
            p.row(
                "programs",
                (*task, "connection"),
                id=self.prog,
                bot_id=self.bot,
                actor=self.owner,
                run_id=self.run,
                task_id=self.top,
                status="over",
                call_id=None,
                links=json.dumps({"notes": self.conn}),
                alive_at="x",
                ended_at="x",
                **own,
            )
            p.row("secrets", (*task, "connection"), id=f"program/{self.prog}")
            p.row("secrets", conn, id=f"client/{self.conn}")
            p.row("secrets", ("person",), id=f"key/{self.sign}")
            asked: dict[str, Any] = {
                "owner": self.owner, "asked_by": "person", "engine": "native", "status": "answered",
                "about": None, "until": "x", "ended_at": "x",
            }  # fmt: skip
            p.row("asks", task, id=self.ask, about_task=self.sub, **asked, **own)
            # Asked after the task had used the service, so its answer may repeat that.
            served = {"about_task": self.top, "created_at": AT.format(4)}
            p.row("asks", (*task, "connection"), id=self.served, **asked | served)
            self._another_that_asked(p, asked)
            for scope, words in ((self.top, task), (self.chat, chat)):
                p.row(
                    "findings",
                    words,
                    id=ident("f", scope),
                    owner=self.owner,
                    scope=scope,
                    workspace=str(self.folder),
                    status="found",
                    **own,
                )
            wrote = {"owner": self.owner, "folder": str(self.folder), **own}
            p.row("notes", ("note", *both), id=self.note, **wrote)
            p.row("notes", both, id=ident("note", "other", self.owner, self.name), **wrote)
            for by, goes in (
                (None, both), (self.top, (*task, "connection")), (self.chat, (*chat, "connection"))
            ):  # fmt: skip
                kept = {"id": ident("same", by, self.owner, self.name), "work": by, "status": "yes"}
                p.row("same_names", goes, **kept, **wrote | {"created_at": AT.format(4)})
            told = json.dumps({"about": "note", "text": f"To take it back: {self.note}"})
            p.row("events", (), owner=self.owner, type="notice", data=told, at="x")
            title = tx.execute("SELECT title FROM tasks WHERE id = ?", (self.top,)).fetchone()[0]
            told = json.dumps({"about": "watch", "text": f"Look at {title}"})
            p.row(
                "events", (), owner=self.owner, type="notice", data=told, task_id=self.top, at="x"
            )
            p.row("settings", ("person",), key=f"told.model.drop.{self.owner}.x{self.name}")
            p.row("settings", task, key=f"told.watch.{self.top}")
            p.row("settings", chat, key=f"chat.waits.{self.chat}")
        self.title = str(title)

    def _another_that_asked(self, p: Planter, asked: dict[str, Any]) -> None:
        """A task of the same folder asked about the conversation of this one with its engine."""
        both = ("project", "person")
        work = {"task_id": self.asker, "run_id": self.askrun}
        p.row(
            "tasks",
            both,
            id=self.asker,
            owner=self.owner,
            bot_id=self.bot,
            status="cancelled",
            engine="native",
            workspace=str(self.folder),
            created_at=AT.format(1),
            updated_at="x",
        )
        p.row(
            "runs",
            both,
            id=self.askrun,
            task_id=self.asker,
            engine="native",
            status="ok",
            engine_session=self.ask_session,
            started_at=AT.format(4),
            ended_at="x",
        )
        query = "SELECT text FROM messages WHERE id = ?"
        said = p.tx.execute(query, (ident("msg", self.top),)).fetchone()[0]
        p.row(
            "asks",
            ("task", *both),
            id=self.quoting,
            **work,
            **asked | {"asked_by": "agent", "about": f"claude:{self.session}"},
            answer=json.dumps({"text": "Yes.", "quotes": [{"step": 1, "text": said}]}),
            created_at=AT.format(4),
        )
        told = json.dumps({"id": "t1", "ok": True, "output": f"Found:\n  step 1: {said!r}"})
        at = {"owner": self.owner, "at": AT.format(4)}
        p.row("events", (), type="tool_finished", data=told, **at, **work)
        p.row("events", both, type="tool_finished", **at, **work)
        p.row("events", both, type="text", **at, **work)

    def _files(self) -> None:
        path = self.home.path
        both = ("project", "person")
        texts = {
            f"sessions/{self.session}.jsonl": ("task", "connection", *both),
            f"sessions/{self.chat_session}.jsonl": ("chat", "connection", *both),
            f"sessions/{self.ask_session}.jsonl": ("task", *both),
            f"worktrees/{self.sub}/new.txt": ("task", *both),
            f"programs/{self.conn}/tmp/cache.txt": ("connection", "person"),
            f"workspaces/{self.owner}/{self.name}notes.txt": ("person",),
        }
        for name, goes in texts.items():
            file = path / name
            if name.startswith("worktrees"):
                branch = f"worker/{self.sub}"
                git_in(self.folder, "worktree", "add", "-q", "-b", branch, str(file.parent))
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps({"text": f"About {word(*goes)}"}) + "\n", "utf-8")
        with (path / "tick.log").open("a", encoding="utf-8") as log:
            log.write(f"started {self.top}\nended {self.sub}\nnothing to do\n")


def words_left(home: Home) -> dict[str, set[str]]:
    """The planted words that a search which reads every format still finds, by place."""
    left: dict[str, set[str]] = {}

    def note(place: str, text: str) -> None:
        for form in (text, plain(text)):
            for hit in WORD.finditer(unicodedata.normalize("NFC", form)):
                left.setdefault(hit[1], set()).add(place)

    conn = home.db.read()
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    for table in tables:
        for row in conn.execute(f"SELECT * FROM {table}"):
            for value in row:
                if isinstance(value, str):
                    note(table, value)
    for table in (t for t in tables if re.fullmatch(r"words_[0-9a-f]+", t)):
        conn.execute("DROP TABLE IF EXISTS temp.terms")
        conn.execute(f"CREATE VIRTUAL TABLE temp.terms USING fts5vocab(main, {table}, instance)")
        docs = {r[0] for r in conn.execute("SELECT doc FROM temp.terms WHERE term LIKE 'zqxk%'")}
        rows = {r[0] for r in conn.execute(f"SELECT rowid FROM {table} WHERE body LIKE '%Zqxk%'")}
        assert docs == rows, "the index has words of texts that are gone"
        conn.execute("DROP TABLE temp.terms")
    for file in home.path.rglob("*"):
        if file.is_file() and not file.name.startswith("worker.db"):
            raw = file.read_bytes()
            if re.fullmatch(r"[0-9a-f]{38}", file.name):
                raw = zlib.decompress(raw)
            note(file.relative_to(home.path).parts[0], raw.decode("utf-8", "replace"))
    return left


def plain(text: str) -> str:
    return re.sub(r"\\+u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), text)


def in_the_file(home: Home) -> int:
    """How often the word stands in the bytes of the database, also where no row is any more."""
    raw = b"".join(p.read_bytes() for p in home.path.glob("worker.db*") if "version" not in p.name)
    return raw.count(b"Zqxk")


def rows_of(home: Home, world: World) -> Iterator[tuple[object, ...]]:
    """Every row that names something of this world."""
    names = {v for v in vars(world).values() if isinstance(v, str) and len(v) >= 8}
    conn = home.db.read()
    for (table,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'words%'"
    ).fetchall():
        for row in conn.execute(f"SELECT * FROM {table}"):
            if any(isinstance(v, str) and any(n in v for n in names) for v in row):
                yield table, *row


def repo(folder: Path) -> Path:
    return start_repo(folder, {"a.txt": "one\n"})


_IDENT = re.compile(r"[a-z]+_[0-9a-f]{20}")


def idents(world: World) -> set[str]:
    return {v for v in vars(world).values() if isinstance(v, str) and _IDENT.fullmatch(v)}


def named_by(home: Home, names: set[str]) -> list[tuple[object, ...]]:
    """Every row with one of these ids, also inside a text."""
    conn = home.db.read()
    query = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'words%'"
    return [
        (table, *row)
        for (table,) in conn.execute(query).fetchall()
        for row in conn.execute(f"SELECT rowid, * FROM {table}")
        if any(isinstance(v, str) and not names.isdisjoint(_IDENT.findall(v)) for v in row)
    ]


def files_of(home: Home, names: set[str]) -> dict[str, bytes]:
    return {
        str(file.relative_to(home.path)): file.read_bytes()
        for file in home.path.rglob("*")
        if file.is_file() and not names.isdisjoint(_IDENT.findall(str(file)))
    }


def target(kind: Kind, world: World) -> str:
    return {
        "task": world.top,
        "chat": world.chat,
        "project": str(world.folder),
        "connection": world.conn,
        "person": world.owner,
        "note": world.note,
    }[kind]
