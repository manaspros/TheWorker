"""Saved work on the page (docs/SAVED-WORK.md)."""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from fastapi.testclient import TestClient

from theworker_harness.core import piece, saved, tasks
from theworker_harness.home import Home
from theworker_harness.skills import registry
from theworker_harness.types import Contract, FileCheck

from .conftest import CHANGE


def waiting(home: Home, workspace: Path, also: Sequence[Sequence[str]] = ()) -> tuple[str, str]:
    """A schedule with a script that waits for a yes."""
    task_id = tasks.create(
        home,
        home.owner,
        "Make the report",
        workspace,
        access="workspace_write",
        contract=Contract(checks=[FileCheck(path="done.txt")]),
        rule="FREQ=DAILY;BYHOUR=9",
    )
    job = saved.job_of(home.db.read(), home, tasks.get(home, home.owner, task_id))
    assert isinstance(job, saved.Job)
    package = piece.make(
        "saved-web",
        workspace,
        steps=[[sys.executable, "a.py"], *also],
        files={"a.py": "print(1)\n"},
    )
    digest = registry.add_package(home, package, origin="saved")
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO saved_jobs(job_hash, owner, task_id, waiting, made_at)"
            " VALUES (?,?,?,?, '2027-01-01T00:00:00Z')",
            (job.key, home.owner, task_id, digest),
        )
    return job.key, digest


def test_HV25_the_page_shows_what_waits_and_takes_the_yes_for_these_bytes(
    local: TestClient, home: Home, workspace: Path
) -> None:
    key, digest = waiting(home, workspace)
    found = local.get("/api/saved").json()
    (job,) = found["jobs"]
    assert (job["state"], job["waiting"]) == ("waiting for your yes", digest)
    card = local.get(f"/api/saved/{key}").json()
    assert card["files"] == {"a.py": "print(1)\n"}
    assert card["weak"]
    wrong = local.post(f"/api/saved/{key}/yes", json={"digest": "0" * 64}, headers=CHANGE)
    assert wrong.status_code >= 400
    done = local.post(f"/api/saved/{key}/yes", json={"digest": digest}, headers=CHANGE)
    assert done.status_code == 200, done.text
    assert local.get("/api/saved").json()["jobs"][0]["state"] == "saved"
    assert local.post(f"/api/saved/{key}/off", json={}, headers=CHANGE).status_code == 200
    assert local.get("/api/saved").json()["jobs"][0]["state"] == "no"


def test_HV25_skills_are_restored_and_expiry_set_on_the_page(
    local: TestClient, home: Home, workspace: Path
) -> None:
    _, digest = waiting(home, workspace)
    registry.approve(home, digest)
    registry.suspend(home, digest, "a test")
    assert local.post(f"/api/skills/{digest}/restore", json={}, headers=CHANGE).status_code == 200
    assert registry.show(home, digest).status == "candidate"
    for days, set_ in ((30, True), (None, False)):
        answer = local.post(f"/api/skills/{digest}/expire", json={"days": days}, headers=CHANGE)
        assert answer.status_code == 200, answer.text
        assert bool(registry.show(home, digest).expires_at) is set_


def test_HV14_a_hosted_server_has_no_saved_work(
    person: Callable[[str], TestClient],
) -> None:
    asha = person("asha")
    assert asha.get("/api/saved").status_code == 404
    for path, body in (("yes", {"digest": "0" * 64}), ("no", {}), ("off", {})):
        answer = asha.post(f"/api/saved/abc/{path}", json=body, headers=CHANGE)
        assert answer.status_code == 404, answer.text
