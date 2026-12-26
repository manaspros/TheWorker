"""A form that is sent twice makes one task, and a finished task becomes a repeating one."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from theworker_harness.core import clock, tick
from theworker_harness.home import Home
from theworker_harness.types import Engine

from .conftest import CHANGE

KEY = "0123456789abcdef"
LOOK = {"kind": "files", "patterns": ["*.txt"]}


def send(client: TestClient, **form: Any) -> Any:
    return client.post("/api/tasks", json={"goal": "Sort the notes", **form}, headers=CHANGE)


def test_the_same_key_gives_the_same_task(local: TestClient) -> None:
    first = send(local, key=KEY).json()["id"]
    assert send(local, key=KEY).json() == {"id": first}
    other = send(local, key=KEY + "1").json()["id"]
    assert other != first
    assert send(local).json()["id"] not in (first, other)
    assert len(local.get("/api/tasks").json()) == 3


def test_two_that_arrive_together_make_one_task(local: TestClient) -> None:
    together, made = threading.Barrier(6), []

    def go() -> None:
        together.wait()
        made.append(send(local, key=KEY).json()["id"])

    threads = [threading.Thread(target=go) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(made) == 6
    assert len(set(made)) == 1
    assert len(local.get("/api/tasks").json()) == 1


def test_a_refused_form_uses_no_key_and_leaves_nothing(local: TestClient) -> None:
    wrong = send(local, key=KEY, every="hour", watch={"kind": "files", "patterns": ["../x"]})
    assert wrong.status_code == 409
    assert "cannot be watched" in wrong.json()["detail"]
    assert local.get("/api/tasks").json() == []
    right = send(local, key=KEY, every="hour", watch=LOOK)
    assert right.status_code == 200
    (row,) = local.get("/api/schedules").json()
    assert row["watch"] == "the files *.txt"


def test_a_job_has_one_key_too(local: TestClient) -> None:
    form = {"run": ["git --version"], "key": KEY}
    first = send(local, **form)
    assert first.status_code == 200, first.text
    assert send(local, **form).json() == first.json()


def test_a_key_is_forgotten_after_a_month_and_never_stored_as_it_was(
    local: TestClient, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    def keys() -> list[str]:
        found = home.db.read().execute("SELECT key FROM settings WHERE key LIKE 'task.key:%'")
        return [r["key"] for r in found]

    send(local, key=KEY)
    assert len(keys()) == 1
    assert KEY not in keys()[0]
    before = clock.now()
    monkeypatch.setattr(clock, "now", lambda: before.replace(year=before.year + 1))
    send(local, key=KEY + "1")
    assert len(keys()) == 1


def test_HW02_a_key_says_nothing_about_other_people(person: Callable[[str], TestClient]) -> None:
    asha, bela = person("asha"), person("bela")
    hers = send(asha, key=KEY).json()["id"]
    assert send(bela, key=KEY).json()["id"] != hers
    answer = send(bela, every="hour", watch=LOOK, follows=hers)
    assert answer.status_code == 404
    command = {"kind": "command", "argv": ["whoami"]}
    assert send(asha, remember=command).status_code == 403


async def test_HT01_a_finished_task_goes_on_as_a_watch_that_knows_the_list(
    local: TestClient, home: Home, engines: dict[str, Engine], workspace: Path
) -> None:
    (workspace / "a.txt").write_text("a", "utf-8")
    check = {"kind": "command", "argv": ["git", "--version"]}
    first = send(local, remember=LOOK, checks=[check]).json()["id"]
    await tick.tick(home, engines)
    assert local.get(f"/api/tasks/{first}").json()["status"] == "done"
    again = {"every": "10m", "watch": LOOK, "only_on_change": True}
    known = send(local, **again, follows=first).json()
    assert known["knows_first_list"] is True
    other = send(local, **again | {"watch": {"kind": "files", "patterns": ["b"]}}, follows=first)
    assert other.json()["knows_first_list"] is False


@pytest.mark.parametrize("form", [{"follows": "x"}, {"every": "hour", "remember": LOOK}])
def test_what_does_not_fit_together_is_refused(local: TestClient, form: dict[str, Any]) -> None:
    assert send(local, **form).status_code == 400
