"""Skill folders, and tasks, runs, uses and proofs written the way core writes them."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from theworker_harness.home import Home
from theworker_harness.skills import registry
from theworker_harness.store.db import new_id, now


def make_skill(
    parent: Path,
    name: str = "tidy-notes",
    body: str = "Keep notes short.\n",
    *,
    front: str = "",
    version: str | None = None,
    files: dict[str, bytes] | None = None,
) -> Path:
    folder = parent / name
    folder.mkdir(parents=True, exist_ok=True)
    meta = f'metadata:\n  version: "{version}"\n' if version else ""
    head = f"---\nname: {name}\ndescription: Keep meeting notes tidy and short.\n{front}{meta}---\n"
    (folder / "SKILL.md").write_bytes((head + body).encode())
    for path, data in (files or {}).items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(data)
    return folder


def approved(home: Home, folder: Path) -> str:
    digest = registry.add(home, folder)
    registry.approve(home, digest)
    return digest


def new_task(home: Home, parent: str | None = None) -> str:
    task, wake, at = new_id("task"), new_id("wake"), now()
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO wakes(id, task_id, occurrence_key, kind, reason, due_at, created_at)"
            " VALUES (?,?,?,'start','new',?,?)",
            (wake, task, wake, at, at),
        )
        tx.execute(
            "INSERT INTO tasks(id, owner, parent_id, title, goal, workspace, contract, limits,"
            " status, next_wake_id, created_at, updated_at)"
            " VALUES (?,?,?,'t','g','.','{}','{}','waiting_wake',?,?,?)",
            (task, home.owner, parent, wake, at, at),
        )
    return task


def new_run(home: Home, task: str, *digests: str) -> str:
    run = new_id("run")
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, engine, status, started_at) VALUES (?,?,'x','ok',?)",
            (run, task, now()),
        )
    for digest in digests:
        with home.db.tx() as tx:
            tx.execute(
                "INSERT INTO skill_uses(run_id, task_id, digest) VALUES (?,?,?)",
                (run, task, digest),
            )
    return run


def prove(
    home: Home, task: str, run: str | None, outcome: str, *, earned: bool = True
) -> list[str]:
    """outcome: 'pass', 'fail', 'error' or 'needs_person'. Core rewards only an earned pass."""
    proof, passed = new_id("proof"), outcome == "pass"
    results = json.dumps([{"kind": "command", "status": outcome, "detail": ""}])
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO proofs(id, task_id, run_id, contract_hash, passed, results, created_at)"
            " VALUES (?,?,?,'h',?,?,?)",
            (proof, task, run, passed, results, now()),
        )
        if passed and earned and run:
            tx.execute(
                "INSERT INTO rewards(proof_id, task_class, arm_kind, arm, passed, at)"
                " VALUES (?,'general','engine','native',1,?)",
                (proof, now()),
            )
        return registry.on_proof(tx, proof, task, run, passed)


def attempt(home: Home, digest: str, outcome: str, task: str | None = None) -> list[str]:
    task = task or new_task(home)
    return prove(home, task, new_run(home, task, digest), outcome)


def tomorrow(days: int = 1) -> timedelta:
    return timedelta(days=days)
