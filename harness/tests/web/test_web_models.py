"""Settings, Models over HTTP: the counts, the suggestion with its yes and no, and the way back."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from theworker_harness.core import choices, contracts, tasks, tick
from theworker_harness.core.choices import Limit
from theworker_harness.home import Home
from theworker_harness.types import (
    Capabilities,
    Contract,
    FileCheck,
    Finished,
    Started,
    Usage,
)

from .conftest import CHANGE, PORT, FakeEngine, make_local


@pytest.fixture
def page(home: Home, workspace: Path) -> Iterator[TestClient]:
    home.config_file.write_text('[engines.claude]\nmodel = "opus"\n', "utf-8")
    app = make_local(home, {"claude": FakeEngine("claude")}, workspace)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        client.post("/api/login", json={"token": "start-token"}, headers=CHANGE)
        yield client


def did(home: Home, folder: Path, model: str, passed: bool, cost: int | None) -> None:
    """One task that a file alone decides, as a cheaper model could have begun it."""
    file = f"{uuid4().hex}.txt"
    contract = Contract(checks=[FileCheck(path=file)])
    task_id = tasks.create(home, home.owner, "Do it", folder, task_class="code", contract=contract)
    claim = tick.claim_next(home, {"claude": Capabilities("claude", True)}, "w", set())
    assert claim is not None
    tick._note_start(home, claim, Started("s", model))
    if passed:
        (folder / file).write_text("x", "utf-8")
    with ThreadPoolExecutor(1) as pool:  # a browser test has a loop in this thread
        proof = pool.submit(
            lambda: asyncio.run(contracts.prove(home, claim.task, claim.run_id))
        ).result()
    tick.finish(home, claim, Finished("ok", "", Usage(1000, 0, 100), cost), proof)
    if not passed:
        tasks.cancel(home, home.owner, task_id)


def suggested(home: Home, folder: Path) -> str:
    seen = choices.terms(
        home, "local", "claude", "haiku", "code", folder, ["claude"], Limit("money", 300_000)
    )
    with home.db.tx() as tx:
        return choices.add(tx, home, "local", seen, "suggested", "This is no proof.")


def test_HF06_the_page_has_the_same_counts_as_the_command(
    page: TestClient, home: Home, workspace: Path
) -> None:
    for passed in (True, False):
        did(home, workspace, "claude-opus-5-6", passed, 300_000)
    did(home, workspace, "claude-haiku-5-5", True, None)
    found: dict[str, Any] = page.get("/api/models").json()
    opus, haiku = sorted(found["lines"], key=lambda x: -x["tried"])
    assert (opus["label"], opus["proven"], opus["tried"]) == ("claude/claude-opus-5-6", 1, 2)
    assert (opus["per_proven"], opus["spent_on_failed"], opus["enough"]) == (
        600_000,
        300_000,
        False,
    )
    assert (haiku["per_proven"], haiku["unknown"]) == (None, 1)
    could = found["could_be_replayed"]
    assert could["ended"] == could["possible"] + sum(could["left_out"].values()) == 3
    # The page of the engines tells the models of one engine apart too.
    (engine,) = page.get("/api/engines").json()
    rows = {c["model"]: (c["passed"], c["failed"]) for c in engine["counts"]}
    assert rows == {"claude-opus-5-6": (1, 1), "claude-haiku-5-5": (1, 0)}


def test_HF03_a_suggestion_begins_with_a_yes_on_the_page(
    page: TestClient, home: Home, workspace: Path
) -> None:
    choice = suggested(home, workspace)
    (shown,) = page.get("/api/models").json()["choices"]
    assert (shown["status"], shown["first"], shown["usual"]) == (
        "suggested",
        "claude/haiku",
        "claude/opus",
    )
    said = " ".join(shown["covers"])
    for part in ("sign-in", str(workspace), "$0.30", "'code'"):
        assert part in said
    begun = page.post(f"/api/models/{choice}", json={"yes": True}, headers=CHANGE)
    assert begun.status_code == 200, begun.text
    (running,) = begun.json()["choices"]
    assert running["status"] == "yes"
    assert "not enough yet" in " ".join(running["account"])
    ended = page.post(f"/api/models/{choice}/stop", json={}, headers=CHANGE).json()
    assert [c["status"] for c in ended["choices"]] == ["stopped"]


def test_HF03_a_program_that_only_knows_the_address_cannot_say_yes(
    page: TestClient, home: Home, workspace: Path
) -> None:
    """Such as an engine in its run: this server is no part of the run, so it needs the sign-in,
    which is in no file."""
    waits, runs = suggested(home, workspace), tasks.create(home, "local", "x", workspace)
    assert runs
    stranger = TestClient(page.app, base_url=f"http://127.0.0.1:{PORT}")
    for path, body in ((waits, {"yes": True}), (f"{waits}/stop", None)):
        answer = stranger.post(f"/api/models/{path}", json=body, headers=CHANGE)
        assert answer.status_code == 401
    assert page.post(f"/api/models/{waits}", json={"yes": True}).status_code == 403  # another site
    assert choices.get(home.db.read(), "local", waits).status == "suggested"
    kept = [p for p in home.path.rglob("*") if p.is_file()]
    assert kept
    assert not any(b"start-token" in p.read_bytes() for p in kept)


def test_a_no_on_the_page_is_kept(page: TestClient, home: Home, workspace: Path) -> None:
    choice = suggested(home, workspace)
    answer = page.post(f"/api/models/{choice}", json={"yes": False}, headers=CHANGE)
    assert answer.json()["choices"] == []
    assert choices.get(home.db.read(), "local", choice).status == "no"
    again = page.post(f"/api/models/{choice}", json={"yes": True}, headers=CHANGE)
    assert again.status_code >= 400
    assert "decided already" in again.text


def test_HF03_a_change_since_it_was_shown_is_refused(
    page: TestClient, home: Home, workspace: Path
) -> None:
    choice = suggested(home, workspace)
    home.config_file.write_text('[engines.claude]\nmodel = "sonnet"\n', "utf-8")
    answer = page.post(f"/api/models/{choice}", json={"yes": True}, headers=CHANGE)
    assert answer.status_code >= 400
    assert "changed since" in answer.text
    assert choices.get(home.db.read(), "local", choice).status == "suggested"


def test_an_unknown_choice_is_not_found(page: TestClient) -> None:
    for path, body in (("x", {"yes": True}), ("x/stop", {})):
        answer = page.post(f"/api/models/{path}", json=body, headers=CHANGE)
        assert answer.status_code == 404
