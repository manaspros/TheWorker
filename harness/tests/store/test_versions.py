"""Data of an older version opens in this one with everything kept, or stays as it was (HU09)."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from contextlib import closing
from importlib.resources import files
from pathlib import Path

import pytest

from theworker_harness import store
from theworker_harness.context.place import Reach
from theworker_harness.context.records import Records
from theworker_harness.home import Home
from theworker_harness.store import db as stored
from theworker_harness.store.db import OLDEST, SCHEMA_VERSION, Db

AT = "2026-12-20T09:00:00.000000Z"
LATER = "2026-12-23T09:00:00.000000Z"
# People's data was made with these bytes. A change of the schema is a new step, never an edit.
FIRST = "d3b2ceb2a3fefd637db373be6f44c9e953caa0e1dd02735b2f28515b14ac10cb"

ROWS: dict[str, list[tuple[object, ...]]] = {
    "people": [("local", "You", None, AT), ("p2", "Sam", "hash", AT)],
    "bots": [("bot_1", "Helper", "Be brief.", "auto", None, "local", AT, None)],
    "bot_members": [("bot_1", "local", "admin"), ("bot_1", "p2", "member")],
    "chats": [("chat_1", "local", "bot_1", "Talk", "native", None, "C:/w", "s1", AT, AT)],
    "messages": [("msg_1", "chat_1", None, "person", "Héllo 🙂", AT)],
    "runs": [("run_1", None, "chat_1", 0, "native", "1", "m", "s", "ok", 0, "x", "{}", 5, AT, AT)],
    "connections": [
        (
            "conn_1",
            "bot_1",
            "notes",
            "https://n.example/mcp",
            "oauth",
            "shared",
            3,
            "[]",
            None,
            "on",
            AT,
        )
    ],
    "connection_tools": [("conn_1", "read", "Reads", "{}", "pin", 1, "allow")],
    "secrets": [("key/sign_1", "k", b"\x00\x01nonce", b"\xffsealed", None)],
    "sign_ins": [
        (
            "sign_1",
            "bot:bot_1",
            "https://n.example/mcp",
            "",
            "oauth",
            "team",
            "[]",
            "local",
            AT,
            None,
            None,
        )
    ],
    "grants": [("conn_1", "sign_1", 3, AT)],
    "calls": [
        (
            f"call_{n}",
            "conn_1",
            3,
            "shared",
            "local",
            "run_1",
            None,
            "chat_1",
            "read",
            None,
            "h",
            "{}",
            status,
            "sign_1",
            None,
            None,
            None,
            AT,
            LATER,
            AT if ended else None,
            ended,
        )
        for n, status, ended in (
            (3, "ok", AT),
            (1, "needs_approval", None),
            (2, "unknown", AT),
        )
    ],
    "skills": [
        (
            "d" * 64,
            "tax",
            "1",
            "About tax",
            "local",
            None,
            None,
            "candidate",
            None,
            0,
            AT,
            None,
            "[]",
            AT,
        )
    ],
    "skill_active": [("tax", "d" * 64)],
    "settings": [("connect.issuer.conn_1", '"https://n.example"'), ("x", "{}")],
    "events": [(7, AT, "local", None, "chat_1", "run_1", "run.ended", "{}")],
}


def version_5(path: Path) -> dict[str, list[tuple[object, ...]]]:
    """A database as version 5 left it, with rows. Returns every table's content."""
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.executescript(files(store).joinpath("schema.sql").read_text("utf-8"))
        conn.execute("PRAGMA foreign_keys=ON")
        for table, listed in ROWS.items():
            for row in listed:
                conn.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(row))})", row)
        conn.execute("PRAGMA user_version=5")
        return content(conn)


def content(conn: sqlite3.Connection) -> dict[str, list[tuple[object, ...]]]:
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    found = {}
    for (name,) in tables:
        columns = [r[1] for r in conn.execute(f"PRAGMA table_info({name})")]
        rows = conn.execute(f"SELECT rowid, * FROM {name} ORDER BY rowid").fetchall()
        found[name] = [("columns", *columns), *map(tuple, rows)]
    return found


def shape(path: Path) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(path)) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()
        found = conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            " ORDER BY type, name"
        )
        return [version, *found.fetchall()]


def read(path: Path) -> tuple[int, dict[str, list[tuple[object, ...]]]]:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0], content(conn)


def test_HU09_the_schema_of_version_5_does_not_change() -> None:
    text = files(store).joinpath("schema.sql").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(text).hexdigest() == FIRST
    steps = {int(f.name.removesuffix(".sql")) for f in files(store).joinpath("steps").iterdir()}
    assert steps == set(range(OLDEST + 1, SCHEMA_VERSION + 1))


def test_HU09_data_of_version_5_opens_with_everything_kept(tmp_path: Path) -> None:
    path = tmp_path / "worker.db"
    before = version_5(path)
    home = Home.open(tmp_path)
    home.db.close()
    version, after = read(path)
    assert version == SCHEMA_VERSION
    for table, (columns, *rows) in before.items():
        new_columns, *new_rows = after[table]
        # New columns may stand behind the old ones. The old ones, their values and the order of
        # the rows are the same.
        wide = len(columns)
        assert new_columns[:wide] == columns, table
        assert [r[:wide] for r in new_rows] == rows, table


LATER_ROWS: dict[str, list[tuple[object, ...]]] = {
    "tasks": [("task_1", "C:/w"), ("task_2", "C:/w")],
    "asks": [("ask_1", "task_1", "task_2", "What is the port?", '{"text":"7792"}')],
    "model_choices": [("choice_1", "yes"), ("choice_2", "no")],
    "run_models": [("run_2", "small", 0, "first", "choice_1")],
    "model_list": [("codex", "small", 1.0, 0.5, 2.0, AT)],
    "task_starts": [("task_1", "c0ffee", None)],
}


def version_9(path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, list[tuple[object, ...]]]:
    """The same data one version ago, with rows in the tables that came after version 5."""
    version_5(path)
    with monkeypatch.context() as earlier:
        earlier.setattr(stored, "SCHEMA_VERSION", 9)
        Db(path).close()
    path.with_name("worker.db.version-5").unlink()
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        for ident, folder in LATER_ROWS["tasks"]:
            conn.execute(
                "INSERT INTO tasks(id, owner, title, goal, workspace, engine, contract, limits,"
                " status, created_at, updated_at) VALUES (?,'local','Ports',"
                "'Find the port of the heron',?,'codex','{}','{}','cancelled',?,?)",
                (ident, folder, AT, AT),
            )
        conn.execute(
            "INSERT INTO runs(id, task_id, fence, engine, engine_version, model, status,"
            " summary, usage, cost_microusd, started_at, ended_at, peak_mb) VALUES ('run_2',"
            "'task_1',1,'codex','1','small','ok','The heron listens there','{}',7,?,?,300)",
            (AT, AT),
        )
        conn.executemany(
            "INSERT INTO asks(id, owner, asked_by, task_id, about_task, question, answer, way,"
            " status, created_at, until, ended_at)"
            f" VALUES (?,'local','person',?,?,?,?,'reader','answered','{AT}','{AT}','{AT}')",
            LATER_ROWS["asks"],
        )
        conn.executemany(
            "INSERT INTO model_choices(id, owner, task_class, folder, first, usual, limit_unit,"
            " limit_value, drawn_every, status, why, created_at, decided_by, decided_at)"
            " VALUES (?,'local','code','C:/w','{}','{}','money',9,5,?,'w','2026','local','2026')",
            LATER_ROWS["model_choices"],
        )
        for table in ("run_models", "model_list", "task_starts"):
            for row in LATER_ROWS[table]:
                conn.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(row))})", row)
        return content(conn)


def test_HU09_data_of_version_9_opens_with_everything_kept_and_can_be_searched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "worker.db"
    before = version_9(path, monkeypatch)
    assert read(path)[0] == 9
    assert all(len(before[table]) > 1 for table in LATER_ROWS)
    home = Home.open(tmp_path)
    version, after = read(path)
    assert version == SCHEMA_VERSION
    for table, rows in before.items():  # new columns may stand behind the old ones
        wide = len(rows[0])
        assert [row[:wide] for row in after[table]] == rows, table
    columns, *people = after["people"]
    marked = columns.index("server_admin")
    # Until this version the oldest account was the admin. That is written down now.
    assert [row[1] for row in people if row[marked]] == ["p2"]
    found = Records(home.db).search("local", "heron", Reach())
    said = Records(home.db).search("local", "Héllo", Reach())
    home.db.close()
    assert sorted(hit.kind for hit in found.hits) == ["goal", "run"]  # equal goals are one
    assert [hit.kind for hit in said.hits] == ["person"]
    assert read(tmp_path / "worker.db.version-9") == (9, before)
    Db(tmp_path / "new.db").close()
    ours = [row for row in shape(path) if "words_" not in str(row)]  # the index of one person
    assert ours == shape(tmp_path / "new.db")


def test_HU09_old_data_ends_with_the_same_schema_as_new(tmp_path: Path) -> None:
    version_5(tmp_path / "old.db")
    for name in ("old.db", "new.db"):
        Db(tmp_path / name).close()
    assert shape(tmp_path / "old.db") == shape(tmp_path / "new.db")


def test_HU09_the_changed_data_still_keeps_its_rules(tmp_path: Path) -> None:
    version_5(tmp_path / "worker.db")
    home = Home.open(tmp_path)
    with pytest.raises(sqlite3.IntegrityError, match="R15"), home.db.tx() as tx:
        tx.execute("UPDATE calls SET status = 'ready' WHERE id = 'call_3'")
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"), home.db.tx() as tx:
        tx.execute("UPDATE calls SET run_id = NULL WHERE id = 'call_1'")  # only a test has no run
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"), home.db.tx() as tx:
        tx.execute("UPDATE calls SET run_id = 'none' WHERE id = 'call_1'")
    home.db.close()


def test_HU09_a_copy_of_the_old_data_is_made_first(tmp_path: Path) -> None:
    path = tmp_path / "worker.db"
    before = version_5(path)
    db = Db(path)
    kept = db.copy_of(5)
    db.close()
    assert read(kept) == (5, before)
    assert sorted(f.name for f in tmp_path.iterdir() if "part" in f.name) == []
    Db(path).close()
    assert read(kept) == (5, before)  # opening again makes no other one


def failing(monkeypatch: pytest.MonkeyPatch, before: str) -> None:
    """The step breaks at the statement that has these words, after those in front of it ran."""
    whole = stored._statements

    def cut(script: str):  # type: ignore[no-untyped-def]
        for statement in whole(script):
            if before in statement:
                raise sqlite3.OperationalError("the disk is full")
            yield statement

    monkeypatch.setattr(stored, "_statements", cut)


@pytest.mark.parametrize("at", ["CREATE TABLE calls_6", "DROP TABLE calls", "program_over"])
def test_HU09_a_failed_step_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, at: str
) -> None:
    path = tmp_path / "worker.db"
    before, was = version_5(path), shape(path)
    with monkeypatch.context() as broken:
        failing(broken, at)
        with pytest.raises(RuntimeError, match="It is as it was"):
            Db(path)
    assert read(path) == (5, before)
    assert shape(path) == was
    Db(path).close()  # and the next start brings it along
    assert read(path)[0] == SCHEMA_VERSION


def test_HU09_without_a_copy_nothing_is_changed(tmp_path: Path) -> None:
    path = tmp_path / "worker.db"
    before = version_5(path)
    (tmp_path / "worker.db.version-5.part").mkdir()  # so the copy cannot be written
    with pytest.raises(RuntimeError, match="Nothing was changed"):
        Db(path)
    assert read(path) == (5, before)


def test_HU09_rows_that_point_nowhere_stop_the_change(tmp_path: Path) -> None:
    path = tmp_path / "worker.db"
    version_5(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("DELETE FROM runs")  # this connection does not check references
    with pytest.raises(RuntimeError, match="It is as it was"):
        Db(path)
    assert read(path)[0] == 5


@pytest.mark.parametrize(
    ("version", "words"),
    [(SCHEMA_VERSION + 1, "newer version"), (999, "newer version"), (4, "early version")],
)
def test_HU09_data_of_other_versions_is_refused(tmp_path: Path, version: int, words: str) -> None:
    path = tmp_path / "worker.db"
    before = version_5(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute(f"PRAGMA user_version={version}")
    with pytest.raises(RuntimeError, match=words):
        Db(path)
    assert read(path) == (version, before)
    assert list(tmp_path.glob("*version-*")) == []


def test_HU09_two_that_open_at_once_change_it_once(tmp_path: Path) -> None:
    path = tmp_path / "worker.db"
    version_5(path)
    errors: list[BaseException] = []
    gate = threading.Barrier(4)

    def start() -> None:
        try:
            gate.wait()
            Db(path).close()
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=start) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert read(path)[0] == SCHEMA_VERSION
    assert len(read(path)[1]["calls"]) == 4
