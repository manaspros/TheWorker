"""Forgetting one thing while a run of another writes: nothing of that run is lost."""

from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from theworker_harness.context import blobs
from theworker_harness.context.blobs import Blobs
from theworker_harness.core import forget, tasks
from theworker_harness.home import Home
from theworker_harness.store.db import canonical


def running(home: Home, folder: Path) -> str:
    task_id = tasks.create(home, "local", "Read the long log of the heron", folder)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, engine, status, started_at)"
            " VALUES ('run_on', ?, 'fake', 'running', '2027-01-04T10:00:00.000000Z')",
            (task_id,),
        )
    return task_id


def test_HF12_a_text_that_is_just_being_stored_is_not_taken_for_a_leftover(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run stops between the text and the line that refers to it. A forget begins right there,
    deletes every text that nothing refers to, and still finds none of this run."""
    goes = tasks.create(home, "local", "Feed the seven herons", workspace)
    stays = running(home, workspace)
    orphan = Blobs(home.db).put("local", stays, "read", {}, "an old text")
    with home.db.tx() as tx:
        tx.execute("DELETE FROM blob_refs WHERE blob_id = ?", (orphan,))
    halfway, go_on = threading.Event(), threading.Event()

    def waits(value: object) -> str:
        halfway.set()  # the text is written, and its reference is not
        assert go_on.wait(10)
        return canonical(value)

    monkeypatch.setattr(blobs, "canonical", waits)
    with ThreadPoolExecutor(2) as pool:
        put = pool.submit(Blobs(home.db).put, "local", stays, "read", {"path": "a"}, "a new text")
        assert halfway.wait(10)
        done = pool.submit(forget.forget, home, "task", goes)
        with pytest.raises(TimeoutError):
            done.result(0.5)  # it waits for the run
        go_on.set()
        assert done.result(30).unfinished == []
        kept = put.result(30)
    conn = home.db.read()
    assert [r["id"] for r in conn.execute("SELECT id FROM blobs")] == [kept]
    assert Blobs(home.db).get("local", stays, kept).text == "a new text"
    assert [r["id"] for r in conn.execute("SELECT id FROM tasks")] == [stays]


def test_HF12_a_run_that_goes_on_loses_no_text_while_others_are_forgotten(
    home: Home, workspace: Path
) -> None:
    """Also when both stored the same text."""
    stays = running(home, workspace)
    those = [tasks.create(home, "local", f"Feed heron {n}", workspace) for n in range(6)]
    for task_id in those:
        for n in range(20):
            Blobs(home.db).put("local", task_id, "read", {}, f"page {n} of the log")
    over = threading.Event()

    def write() -> list[tuple[str, str]]:
        made, n = [], 0
        while not over.is_set():
            text = f"page {n} of the log"
            made.append((Blobs(home.db).put("local", stays, "read", {}, text), text))
            n += 1
        home.db.close()
        return made

    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(write)
        try:
            for task_id in those:
                forget.forget(home, "task", task_id)
        finally:
            over.set()
        made = job.result(60)
    assert len(made) > 20
    for blob_id, text in made:
        assert Blobs(home.db).get("local", stays, blob_id).text == text
    assert home.db.read().execute("PRAGMA foreign_key_check").fetchall() == []


def test_HF12_a_text_is_stored_in_one_place_only() -> None:
    """There the text and its reference are written in one transaction. A second place that writes
    them apart would lose texts to a forget."""
    source = Path(forget.__file__).parents[1]
    writes = re.compile(r"INTO\s+blobs\b")
    found = [f.name for f in source.rglob("*.py") if writes.search(f.read_text("utf-8"))]
    assert found == ["blobs.py"]
