"""Undo from the page: the same preview, a confirmation of what was seen, and local only (HG14)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from theworker_harness.core import pictures, tasks
from theworker_harness.home import Home

from .conftest import CHANGE


def _run(home: Home, workspace: Path) -> str:
    task = tasks.create(home, home.owner, "edit", workspace, access="workspace_write")
    (workspace / "a.txt").write_bytes(b"before\n")
    pictures.take(home, workspace, "run_1", "before", task=task)
    (workspace / "a.txt").write_bytes(b"after\n")
    pictures.take(home, workspace, "run_1", "after", task=task)
    return task


def test_HG14_the_page_shows_what_changes_and_does_what_was_seen(
    local: TestClient, home: Home, workspace: Path
) -> None:
    task = _run(home, workspace)
    seen = local.get("/api/undo", params={"id": task}).json()
    assert [(c["name"], c["action"]) for c in seen["changes"]] == [("a.txt", "changes")]
    diff = local.get("/api/undo/diff", params={"id": task, "name": "a.txt"}).json()["diff"]
    assert "-after" in diff
    (workspace / "a.txt").write_bytes(b"the person wrote this\n")
    body = {"id": task, "seen": seen["seen"]}
    assert local.post("/api/undo", json=body, headers=CHANGE).status_code == 409
    assert (workspace / "a.txt").read_bytes() == b"the person wrote this\n"
    again = local.get("/api/undo", params={"id": task}).json()
    assert again["changes"][0]["conflict"]
    body = {"id": task, "seen": again["seen"], "also_changed": True}
    done = local.post("/api/undo", json=body, headers=CHANGE)
    assert done.json() == {"changed": 1, "left": []}
    assert (workspace / "a.txt").read_bytes() == b"before\n"
    said = local.get("/api/undo/said", params={"id": task}).json()
    assert "put back" in said[0]["text"]
    redo = local.get("/api/undo", params={"id": task, "kind": "redo"}).json()
    assert redo["changes"]
    nothing = local.get("/api/undo", params={"id": task}).json()
    assert "why" in nothing or nothing["changes"]


def test_HG14_unknown_work_is_not_found(local: TestClient) -> None:
    assert local.get("/api/undo", params={"id": "task_nothing"}).status_code == 404


def test_HG14_a_hosted_server_has_no_undo(
    person: Callable[[str], TestClient], home: Home, workspace: Path
) -> None:
    client = person("ada")
    assert client.get("/api/undo", params={"id": "task_x"}).status_code == 404
    assert client.get("/api/undo/said", params={"id": "task_x"}).status_code == 404
    assert client.post(
        "/api/undo", json={"id": "task_x", "seen": "x"}, headers=CHANGE
    ).status_code in (404, 405)


def test_HG14_a_server_that_a_run_started_changes_nothing(
    local: TestClient, home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = _run(home, workspace)
    seen = local.get("/api/undo", params={"id": task}).json()
    monkeypatch.setenv("WORKER_RUN_TOKEN", "t")
    body = {"id": task, "seen": seen["seen"]}
    answer = local.post("/api/undo", json=body, headers=CHANGE)
    assert answer.status_code == 409
    assert "Only a person" in answer.text
    assert (workspace / "a.txt").read_bytes() == b"after\n"
