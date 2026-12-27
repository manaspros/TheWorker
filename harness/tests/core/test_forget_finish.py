"""A forget is said to be done only when all of it is. What is not goes on by itself."""

from __future__ import annotations

import asyncio
import contextlib
import random
import sqlite3
import string
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from forget_support import in_the_file

from theworker_harness.context.place import Reach
from theworker_harness.context.records import Records
from theworker_harness.core import chat, deleting, forget, life, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.store import db


def with_session(home: Home, folder: Path, n: int = 1) -> tuple[str, Path]:
    task_id = tasks.create(home, "local", f"Ask José Zqxkplanted number {n} about it", folder)
    session = f"s_{n:020x}"
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, engine, engine_session, status, started_at)"
            " VALUES (?,?,'native',?,'ok','2027-01-04T10:00:00.000000Z')",
            (f"run_{n}", task_id, session),
        )
    file = home.path / "sessions" / f"{session}.jsonl"
    file.parent.mkdir(exist_ok=True)
    file.write_text("{}", "utf-8")
    return task_id, file


def todo(home: Home) -> list[str]:
    return [r["what"] for r in home.db.read().execute("SELECT what FROM forget_todo ORDER BY id")]


def test_HF12_a_forget_during_the_sweep_is_not_lost(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sweep has read what there is to do, and deletes. Meanwhile somebody forgets a second
    task, and their program dies before it deletes a file."""
    (first, one), (second, two) = (with_session(home, workspace, n) for n in (1, 2))
    sweep, real = forget.finish, deleting.delete

    def slow(path: Path, file: Path) -> None:
        monkeypatch.setattr(deleting, "delete", real)
        assert forget.forget(home, "task", second).unfinished == ["later"]
        real(path, file)

    with monkeypatch.context() as cut:
        cut.setattr(forget, "finish", lambda home: ["later"])
        forget.forget(home, "task", first)
        monkeypatch.setattr(deleting, "delete", slow)
        sweep(home)
    assert not one.exists()
    assert not two.exists() or "file" in todo(home)
    assert forget.finish(home) == []
    assert not two.exists()
    assert todo(home) == []


async def test_HF12_after_a_crash_everything_is_finished_by_the_sweep(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_id, file = with_session(home, workspace)
    log = home.path / "tick.log"
    log.write_text(f"started {task_id}\nother\n", "utf-8")
    with monkeypatch.context() as cut:
        cut.setattr(forget, "finish", lambda home: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            forget.forget(home, "task", task_id)
    assert todo(home) == ["file", "log", "database"]
    home.db.close()
    again = Home.open(home.path)
    try:
        await tick._tidy(again)
        assert not file.exists()
        assert log.read_text("utf-8") == "other\n"
        assert todo(again) == []
        raw = b"".join(p.read_bytes() for p in home.path.glob("worker.db*"))
        assert task_id.encode() not in raw
    finally:
        again.db.close()


@pytest.fixture
def with_wal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Home]:
    """As with a newer SQLite, which keeps new pages in a second file."""
    monkeypatch.setattr(db, "wal_is_safe", lambda: True)
    monkeypatch.setattr(db, "BUSY_MS", 200)
    home = Home.open(tmp_path / "wal home")
    yield home
    home.db.close()


def test_HF12_with_a_reader_the_database_is_not_said_to_be_clean(
    with_wal: Home, workspace: Path
) -> None:
    home = with_wal
    task_id, _ = with_session(home, workspace)
    with contextlib.closing(sqlite3.connect(home.path / "worker.db")) as reader:
        reader.execute("BEGIN")
        assert reader.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
        done = forget.forget(home, "task", task_id)
        assert in_the_file(home), "the reader still sees it, so it is still there"
        (why,) = done.unfinished
        assert "Another program reads the database" in why
        assert todo(home) == ["journal"]
        reader.execute("ROLLBACK")
    assert forget.finish(home) == []
    assert in_the_file(home) == 0


def test_HF12_a_database_that_is_in_use_is_written_anew_later(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_id, _ = with_session(home, workspace)

    def busy() -> None:
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as cut:
        cut.setattr(home.db, "rewrite", busy)
        assert len(forget.forget(home, "task", task_id).unfinished) == 1
    assert todo(home) == ["database"]
    assert forget.finish(home) == []
    assert todo(home) == []


def test_HF12_a_place_that_is_a_link_stops_it_before_anything_is_deleted(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    """Somebody has moved the conversations to another disk."""
    from test_deleting import link

    task_id, file = with_session(home, workspace)
    file.unlink()
    file.parent.rmdir()
    (tmp_path / "other disk").mkdir()
    link(file.parent, tmp_path / "other disk")
    file.write_text("{}", "utf-8")
    for ask in (forget.plan, forget.forget):
        with pytest.raises(Refused, match="sessions is a link to another place"):
            ask(home, "task", task_id)
    assert file.is_file()
    assert home.db.read().execute("SELECT 1 FROM tasks").fetchone()
    other = tasks.create(home, "local", "A task without a conversation", workspace)
    done = forget.forget(home, "task", other)
    assert done.left == ["sessions: a link to another place, so nobody looked there"]


def test_HF12_two_forgets_at_once_both_finish(home: Home, workspace: Path) -> None:
    made = [with_session(home, workspace, n) for n in range(6)]
    (home.path / "tick.log").write_text("".join(f"ran {t}\n" for t, _ in made) + "end\n", "utf-8")
    together = threading.Barrier(2)

    def those(some: list[tuple[str, Path]]) -> list[forget.Done]:
        together.wait()
        try:
            return [forget.forget(home, "task", task_id) for task_id, _ in some]
        finally:
            home.db.close()

    with ThreadPoolExecutor(2) as pool:
        for one in [pool.submit(those, made[:3]), pool.submit(those, made[3:])]:
            assert all(not done.left for done in one.result(60))
    assert forget.finish(home) == []
    assert todo(home) == []
    assert not any(file.exists() for _, file in made)
    assert (home.path / "tick.log").read_text("utf-8") == "end\n"
    assert in_the_file(home) == 0


def test_HF12_the_same_task_forgotten_twice_at_once_goes_once(home: Home, workspace: Path) -> None:
    from theworker_harness.core.errors import NotFound

    task_id, file = with_session(home, workspace)
    together = threading.Barrier(2)

    def one() -> str:
        together.wait()
        try:
            forget.forget(home, "task", task_id)
        except NotFound:
            return "gone already"
        finally:
            home.db.close()
        return "forgotten"

    with ThreadPoolExecutor(2) as pool:
        said = sorted(f.result(60) for f in [pool.submit(one), pool.submit(one)])
    assert said == ["forgotten", "gone already"]
    assert not file.exists()


def test_HF12_no_beginning_of_a_forgotten_word_stays_in_the_index(
    home: Home, workspace: Path
) -> None:
    """The index keeps beginnings of words to find its pages, and deleting a word leaves them."""
    rng = random.Random(4)

    def text() -> str:
        return " ".join("".join(rng.choices(string.ascii_lowercase, k=9)) for _ in range(300))

    keep, drop = (chat.create_chat(home, "local", workspace, title=t) for t in ("one", "two"))
    kept, gone = [text() for _ in range(60)], [text() for _ in range(20)]
    for n, words in enumerate(kept + gone):
        with home.db.tx() as tx:
            life.say(tx, "local", "person", words, chat_id=keep if n < 60 else drop)
        if n % 7 == 0:
            Records(home.db).catch_up("local")
    Records(home.db).catch_up("local")

    def only_of_the_forgotten() -> list[str]:
        conn = home.db.read()
        ((index,),) = conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'words!_%!_idx' ESCAPE '!'"
        )
        terms = [bytes(t)[1:].decode() for (t,) in conn.execute(f"SELECT term FROM {index}")]
        old, new = " ".join(gone).split(), " ".join(kept).split()
        return [
            t
            for t in terms
            if len(t) > 2
            and any(w.startswith(t) for w in old)
            and not any(w.startswith(t) for w in new)
        ]

    assert only_of_the_forgotten()
    assert forget.forget(home, "chat", drop).unfinished == []
    assert only_of_the_forgotten() == []
    word = kept[0].split()[0]
    assert len(Records(home.db).search("local", word, Reach()).hits) == 1


def test_HF12_one_owner_whose_texts_cannot_be_read_does_not_stop_the_others(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('p_z','Z','x')")
    tasks.create(home, "local", "Feed the heron", workspace)
    tasks.create(home, "p_z", "Feed the stork", workspace)
    really = Records.catch_up

    def broken(self: Records, owner: str, seconds: float = 5.0) -> int:
        if owner == "local":
            raise ValueError("a broken row")
        return really(self, owner, seconds)

    monkeypatch.setattr(Records, "catch_up", broken)
    asyncio.run(tick._index(home))
    assert Records(home.db).owners_behind() == ["local"]
