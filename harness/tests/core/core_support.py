"""Fakes shared by the core tests: a clock that moves by hand and an engine that does as told."""

from __future__ import annotations

import asyncio
import atexit
import shutil
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from theworker_harness.core import contracts, tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import (
    Capabilities,
    CommandCheck,
    Contract,
    Engine,
    EngineEvent,
    FileCheck,
    Finished,
    PersonCheck,
    RunRequest,
    Started,
    TextDelta,
    Usage,
)

PY = sys.executable
DONE = Contract(checks=[FileCheck(path="done.txt")])
PERSON = Contract(checks=[PersonCheck()])


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2027, 1, 4, 10, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def move(self, **by: float) -> None:
        self.now += timedelta(**by)


Act = Callable[[RunRequest], "str | Finished | None"]


@dataclass
class Fake:
    """Calls `act` with the request. Its answer is the final text, or the whole finish."""

    act: Act = lambda request: None
    name: str = "fake"
    cost: int | None = 1000
    pause: float = 0
    resume: bool = False
    local_only: bool = False
    available: bool = True
    requests: list[RunRequest] = field(default_factory=list)
    closed: int = 0

    def probe(self) -> Capabilities:
        return Capabilities(
            self.name,
            self.available,
            version="1.0",
            resume=self.resume,
            local_only=self.local_only,
        )

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        try:
            yield Started(f"session-{len(self.requests)}", "fake-model")
            if self.pause:
                await asyncio.sleep(self.pause)
            out = self.act(request)
            if isinstance(out, Finished):
                yield out
                return
            yield TextDelta(out or "I am done.")
            yield Finished("ok", out or "I am done.", Usage(100, 0, 10), self.cost, exit_code=0)
        finally:
            self.closed += 1


def writes(name: str, text: str = "x") -> Act:
    def act(request: RunRequest) -> str:
        (request.cwd / name).write_text(text, "utf-8")
        return "done"

    return act


def python(code: str, **options: object) -> CommandCheck:
    return CommandCheck.model_validate({"argv": [PY, "-c", code], **options})


def make(home: Home, workspace: Path, **options: object) -> str:
    options = {"contract": DONE, "access": "workspace_write", **options}
    return tasks.create(home, home.owner, "Do the thing", workspace, **options)  # type: ignore[arg-type]


def has(path: str) -> Contract:
    return Contract(checks=[FileCheck(path=path)])


def by_goal(home: Home, **acts: object) -> Fake:
    """An engine that does what the goal's first word says."""

    def act(request: RunRequest) -> str:
        goal = request.prompt.split("The task:\n")[1].split()[0]
        return acts[goal](request)  # type: ignore[operator,no-any-return]

    return Fake(act)


def used_a_connection(home: Home, task_id: str) -> None:
    """The record of one ended call at another service, made by the task's last run."""
    with home.db.tx() as tx:
        tx.execute(
            "INSERT OR IGNORE INTO bots(id, name, created_by, created_at)"
            " VALUES ('bot_x', 'Helper', 'local', '2027-01-01T00:00:00Z')"
        )
        tx.execute(
            "INSERT OR IGNORE INTO connections(id, bot_id, name, url, auth, created_at) VALUES"
            " ('conn_x', 'bot_x', 'notes', 'https://n.example/mcp', 'none', '2027-01-01T00:00:00Z')"
        )
        tx.execute(
            "INSERT INTO calls(id, connection_id, epoch, mode, actor, run_id, task_id, tool,"
            " args_hash, args_shown, status, created_at, expires_at, ended_at)"
            " VALUES (?, 'conn_x', 1, 'shared', 'local', ?, ?, 'read', 'h', '{}', 'ok',"
            " '2027-01-01T00:00:00Z', '2027-01-02T00:00:00Z', '2027-01-01T00:00:01Z')",
            (f"call_{task_id}", tasks.last_run(tx, task_id), task_id),
        )


def git_in(folder: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@localhost", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


_STARTED: dict[tuple[tuple[str, str], ...], Path] = {}


def start_repo(folder: Path, files: dict[str, str]) -> Path:
    """A repository with one commit. Git makes it once, and each test gets a copy: starting git
    is most of the time of these tests."""
    key = tuple(files.items())
    if key not in _STARTED:
        made = Path(tempfile.mkdtemp(prefix="worker-repo-"))
        atexit.register(shutil.rmtree, made, ignore_errors=True)
        git_in(made, "init", "-q", "-b", "main")
        for name, text in files.items():
            (made / name).parent.mkdir(exist_ok=True)
            (made / name).write_text(text, "utf-8")
        git_in(made, "add", "-A")
        git_in(made, "commit", "-q", "-m", "start")
        _STARTED[key] = made
    shutil.copytree(_STARTED[key], folder, dirs_exist_ok=True)
    return folder


async def claim_run(home: Home, engine: Engine, worker: str) -> tick.Claim | None:
    """The next claim that starts an engine, after the checks if they run first."""
    able = {engine.name: engine.probe()}
    claim = tick.claim_next(home, able, worker, set())
    if claim is None or claim.before is None:
        return claim
    proof = await contracts.prove(home, claim.task, None)
    return tick._after_the_checks(home, able, claim, claim.before, proof)


def due(home: Home, task_id: str) -> datetime:
    wake = tasks.get(home, home.owner, task_id).wake
    assert wake is not None
    return wake.due_at


def check_rules(home: Home) -> None:
    """SPEC section 2 as far as rows can show it."""
    conn = home.db.read()
    for query in (
        "SELECT t.id FROM tasks t WHERE t.status LIKE 'waiting%' AND 1 <>"
        " (SELECT count(*) FROM wakes w WHERE w.task_id = t.id AND w.status = 'pending')",
        "SELECT w.id FROM wakes w JOIN tasks t ON t.id = w.task_id WHERE w.status = 'pending'"
        " AND t.status NOT LIKE 'waiting%'",
        "SELECT t.id FROM tasks t LEFT JOIN proofs p ON p.id = t.proof_id"
        " WHERE t.status = 'done' AND (p.passed IS NOT 1 OR p.task_id <> t.id)",
        "SELECT r.id FROM runs r JOIN tasks t ON t.id = r.task_id WHERE r.status = 'running'"
        " AND (t.status <> 'running' OR t.fence <> r.fence)",
        "SELECT w.proof_id FROM rewards w JOIN proofs p ON p.id = w.proof_id"
        " WHERE w.passed <> p.passed",
        "SELECT run_id FROM rewards w JOIN proofs p ON p.id = w.proof_id"
        " WHERE w.arm_kind = 'engine' GROUP BY run_id HAVING count(*) > 1",
        "SELECT id FROM events WHERE type = 'task.repaired'",
    ):
        rows = conn.execute(query.replace("SELECT id FROM events", "SELECT seq FROM events"))
        assert rows.fetchall() == [], query
