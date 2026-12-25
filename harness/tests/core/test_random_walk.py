"""Try to break the state machine: random operations, with the rules checked after each one."""

from __future__ import annotations

import random
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from core_support import DONE, PERSON, Clock, Fake, check_rules

from theworker_harness.core import approvals, contracts, life, schedule, tasks, tick
from theworker_harness.core.errors import CoreError
from theworker_harness.home import Home
from theworker_harness.store.db import stamp
from theworker_harness.types import CheckResult, Contract, FileCheck, Finished, Limits, PersonCheck

pytest_plugins = ("core_fixtures",)

ABLE = {"fake": Fake().probe()}
BOTH = Contract(checks=[FileCheck(path="done.txt"), PersonCheck()])


class Walk:
    def __init__(self, home: Home, workspace: Path, clock: Clock, seed: int) -> None:
        self.home, self.workspace, self.clock = home, workspace, clock
        self.random = random.Random(seed)
        self.held: list[tick.Claim] = []  # also claims whose worker is presumed dead
        self.log: list[str] = []
        self.refused = self.accepted = self.stale = 0

    def any_task(self) -> str:
        ids = [t.id for t in tasks.list_(self.home, "local")]
        return self.random.choice(ids) if ids else "task_none"

    # Operations

    def create(self) -> None:
        r = self.random
        repeating = r.random() < 0.15
        tasks.create(
            self.home,
            "local",
            "g",
            self.workspace,
            access=r.choice(["read_only", "read_only", "workspace_write", "full"]),
            contract=r.choice([DONE, PERSON, BOTH]),
            limits=Limits(
                max_attempts=r.choice([2, 5]),
                max_no_progress=2,
                max_tokens=r.choice([None, 300]),
                max_microusd=r.choice([None, 5000]),
                expires_at=r.choice([None, None, self.clock.now + timedelta(hours=9)]),
            ),
            rule="FREQ=HOURLY;INTERVAL=3" if repeating else None,
            parent_id=self.any_task() if r.random() < 0.3 else None,
            needs=[self.any_task()] if r.random() < 0.3 and not repeating else [],
        )

    def claim(self) -> None:
        claim = tick.claim_next(self.home, ABLE, f"w{len(self.log)}", set())
        if claim is None:
            return
        # Nobody else may hold the task under the same fence.
        assert all(
            (c.task.id, c.task.fence) != (claim.task.id, claim.task.fence) for c in self.held
        )
        self.held.append(claim)

    def finish(self) -> None:
        if not self.held:
            return
        claim = self.held.pop(self.random.randrange(len(self.held)))
        verdict = self.random.choice(
            ["pass", "pass", "fail", "fail", "needs_person", "tampered", "error"]
        )
        proof = contracts.make(
            claim.task, claim.run_id, [CheckResult.model_validate(self.check(verdict))]
        )
        finished = Finished(
            self.random.choice(["ok", "ok", "error"]),
            self.random.choice(["x", "ASK: which?", "NEXT: 3 h later", "CANNOT: no"]),
            cost_microusd=self.random.choice([None, 900]),
        )
        row = self.home.db.read().execute(
            "SELECT 1 FROM tasks WHERE id = ? AND status = 'running' AND fence = ?",
            (claim.task.id, claim.task.fence),
        )
        current = row.fetchone() is not None
        before = self.home.db.read().execute("SELECT max(seq) FROM events").fetchone()[0]
        try:
            tick.finish(
                self.home,
                claim,
                finished if claim.run_id else None,
                self.random.choice([proof, proof, proof, None]),
                progress=self.random.choice(["same", str(self.random.random())]),
            )
            assert current
        except tick.LeaseLost:
            assert not current
            after = self.home.db.read().execute("SELECT max(seq) FROM events").fetchone()[0]
            assert before == after
            self.stale += 1

    @staticmethod
    def check(status: str) -> dict[str, str]:
        return {"kind": "file", "status": status, "detail": status}

    def renew(self) -> None:
        if self.held:
            tick.renew(self.home, self.random.choice(self.held))

    def time(self) -> None:
        self.clock.move(minutes=self.random.choice([0.2, 1, 2, 45, 600]))

    def recover(self) -> None:
        tick.recover(self.home)

    def answer(self) -> None:
        tasks.answer(self.home, "local", self.any_task(), "go on")

    def confirm(self) -> None:
        tasks.confirm_done(self.home, "local", self.any_task(), self.random.random() < 0.5)

    def cancel(self) -> None:
        if self.random.random() < 0.3:
            tasks.cancel(self.home, "local", self.any_task())

    def wake(self) -> None:
        tasks.wake_now(self.home, "local", self.any_task())

    def reschedule(self) -> None:
        at = self.clock.now + timedelta(hours=self.random.randint(-2, 5))
        tasks.reschedule(self.home, "local", self.any_task(), at)

    def contract(self) -> None:
        chosen = self.random.choice([DONE, PERSON, BOTH])
        tasks.set_contract(self.home, "local", self.any_task(), chosen)

    def limits(self) -> None:
        tasks.raise_limits(self.home, "local", self.any_task(), max_tokens=None, max_attempts=9)

    def propose(self) -> None:
        at = self.clock.now + timedelta(hours=1)
        schedule.propose(self.home, self.any_task(), at, "later")

    def ask(self) -> None:
        approvals.ask(self.home, self.any_task(), "send", {"n": self.random.randint(0, 3)})

    def decide(self) -> None:
        for asked in approvals.pending(self.home, "local")[:1]:
            approvals.decide(self.home, "local", asked.id, self.random.random() < 0.7)

    def step(self) -> None:
        names = [n for n in vars(Walk) if n not in ("any_task", "step", "check", "rules")]
        name = self.random.choice(
            [n for n in names if not n.startswith("_")] + ["claim", "claim", "finish", "create"] * 3
        )
        self.log.append(name)
        try:
            getattr(self, name)()
            self.accepted += 1
        except (CoreError, tick.LeaseLost):
            self.refused += 1

    def rules(self) -> None:
        check_rules(self.home)
        conn = self.home.db.read()
        claims_twice = (
            "SELECT task_id FROM runs WHERE status = 'running' GROUP BY 1 HAVING count(*) > 1"
        )
        assert conn.execute(claims_twice).fetchall() == []
        # HA03: a full-access run exists only after an approval was used.
        assert (
            conn.execute(
                "SELECT t.id FROM runs r JOIN tasks t ON t.id = r.task_id WHERE t.access = 'full'"
                " AND NOT EXISTS (SELECT 1 FROM approvals a WHERE a.task_id = t.id"
                " AND a.action = 'full_access' AND a.status = 'used')"
            ).fetchall()
            == []
        )
        # HL04: no round is longer than the limit.
        assert (
            conn.execute(
                "SELECT id FROM tasks WHERE attempts > json_extract(limits, '$.max_attempts')"
            ).fetchall()
            == []
        )
        # Runs at the same time were never given more than a limit, together.
        for task in life.select(conn, "json_extract(t.limits, '$.max_microusd') IS NOT NULL", ()):
            held = conn.execute(
                f"{tick._TREE} SELECT sum(json_extract(e.data, '$.max_microusd'))"
                " FROM runs r JOIN tree ON r.task_id = tree.id JOIN events e ON e.run_id = r.id"
                " AND e.type = 'run.started' WHERE r.status = 'running'",
                (task.id,),
            ).fetchone()[0]
            assert (held or 0) <= (task.limits.max_microusd or 0)
        # One writer per folder.
        writers = conn.execute(
            "SELECT count(*) FROM tasks WHERE status = 'running' AND access <> 'read_only'"
        ).fetchone()[0]
        assert writers <= 1


@pytest.mark.parametrize("seed", range(4))
def test_HL01_HL02_random_operations_never_break_the_rules(
    home: Home, workspace: Path, clock: Clock, seed: int, caplog: pytest.LogCaptureFixture
) -> None:
    home.db.read().execute("PRAGMA synchronous = OFF")  # speed only: nothing crashes here
    walk = Walk(home, workspace, clock, seed)
    for _ in range(300):
        try:
            walk.step()
            walk.rules()
        except (AssertionError, sqlite3.Error) as error:
            raise AssertionError(f"seed {seed} after {walk.log[-15:]}") from error
    assert caplog.records == []  # `claim_next` logs a task it could not start
    # The walk must really go places.
    assert walk.accepted > 200
    seen = {
        r["key"]
        for r in home.db.read().execute(
            "SELECT DISTINCT json_extract(data, '$.on') AS key FROM events"
            " WHERE type = 'task.waiting' UNION SELECT DISTINCT json_extract(data, '$.status')"
            " FROM events WHERE type = 'task.closed'"
        )
    }
    assert {"person", "done"} <= seen
    # Every open task can still be reached: with time, each one wakes, ends or asks again.
    clock.move(days=40)
    tick.recover(home)
    while tick.claim_next(home, ABLE, "last", set()):
        pass
    late = life.select(
        home.db.read(),
        "t.status LIKE 'waiting%' AND w.due_at <= ?",
        (stamp(clock.now),),
    )
    # The claims above were never finished, so they hold their folder and their part of the money.
    conn = home.db.read()
    busy = [t for t in late if t.access == "read_only" and tick._allowance(conn, t, 1) != 0]
    assert busy == []
    walk.rules()
