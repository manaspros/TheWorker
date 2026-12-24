"""One claim on one piece of work: its timer, its lease and its fencing number."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta

from theworker.agent import lab, store
from theworker.agent.brain import Brain
from theworker.agent.lab import KillPoint
from theworker.agent.settings import Settings
from theworker.agent.wire import Wire
from theworker.common import clock
from theworker.common.db import Conn, Pool, Row
from theworker.contracts import SendKind


class StaleLease(Exception):
    """Another worker may own this now. Write nothing more."""


class Moved(Exception):
    """The person changed the case while the step was thinking. Look again."""


CLAIM = """
WITH due AS (
    SELECT t.timer_id, t.resource FROM timers t
    LEFT JOIN leases l ON l.resource = t.resource
    WHERE t.status = 'PENDING' AND t.due_at <= %(now)s
      AND (l.resource IS NULL OR l.until <= clock_timestamp())
    ORDER BY t.kind IN ('POLL', 'NOTICES', 'TRANSLATE'), t.due_at
    LIMIT 1
    FOR UPDATE OF t SKIP LOCKED
), taken AS (
    INSERT INTO leases (resource, owner, pid, fence, until)
    SELECT resource, %(owner)s, %(pid)s, nextval('fence_seq'),
           clock_timestamp() + make_interval(secs => %(seconds)s)
    FROM due
    ON CONFLICT (resource) DO UPDATE
        SET owner = EXCLUDED.owner, pid = EXCLUDED.pid, fence = EXCLUDED.fence,
            until = EXCLUDED.until
        WHERE leases.until <= clock_timestamp()
    RETURNING resource, fence
)
SELECT t.*, taken.fence AS lease_fence
FROM taken JOIN due USING (resource) JOIN timers t USING (timer_id)
"""


@dataclass
class Work:
    settings: Settings
    pool: Pool
    brain: Brain
    wire: Wire
    timer: Row
    fence: int

    @property
    def resource(self) -> str:
        return str(self.timer["resource"])

    @contextmanager
    def tx(self) -> Iterator[Conn]:
        """The only way a step writes. It holds the lease row, so a takeover waits for the commit,
        and a finished step renews the lease: progress keeps a lease, being alive does not."""
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE leases SET until ="
                " greatest(until, clock_timestamp() + make_interval(secs => %s))"
                " WHERE resource = %s AND fence = %s AND until > clock_timestamp() RETURNING 1",
                (self.settings.lease_seconds, self.resource, self.fence),
            ).fetchone()
            if row is None:
                raise StaleLease
            conn.execute(
                "SELECT set_config('tw.resource', %s, true), set_config('tw.fence', %s, true)",
                (self.resource, str(self.fence)),
            )
            yield conn

    @contextmanager
    def case_tx(self, case: Row) -> Iterator[tuple[Conn, Row]]:
        """For writing what was worked out from `case`, if the case is still the same."""
        with self.tx() as conn:
            now = store.only(store.lock_case(conn, case["case_id"]))
            if now["rev"] != case["rev"]:
                raise Moved
            yield conn, now

    def before_slow_call(self) -> None:
        """A model may take longer than a normal lease. The offline rules never do."""
        slow = self.brain.name != "rules"
        self.renew(self.settings.slow_lease_seconds if slow else None)

    def renew(self, seconds: float | None = None) -> None:
        """Before each request of a step that makes several and writes nothing in between."""
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE leases SET until ="
                " greatest(until, clock_timestamp() + make_interval(secs => %s))"
                " WHERE resource = %s AND fence = %s AND until > clock_timestamp() RETURNING 1",
                (seconds or self.settings.lease_seconds, self.resource, self.fence),
            ).fetchone()
        if row is None:
            raise StaleLease

    def release(self) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "UPDATE leases SET until = clock_timestamp() WHERE resource = %s AND fence = %s",
                (self.resource, self.fence),
            )

    def finish(self, conn: Conn) -> None:
        """If someone woke this timer again after it was claimed, it stays and is served again."""
        conn.execute(
            "UPDATE timers SET status = 'DONE' WHERE timer_id = %s AND status = 'PENDING'"
            " AND nudge = %s",
            (self.timer["timer_id"], self.timer["nudge"]),
        )

    def again(self, conn: Conn, seconds: float) -> None:
        conn.execute(
            "UPDATE timers SET due_at = %s, failures = 0 WHERE timer_id = %s"
            " AND status = 'PENDING'",
            (clock.now(conn) + timedelta(seconds=seconds), self.timer["timer_id"]),
        )

    def kill_here(self, point: KillPoint, kind: SendKind | None = None) -> None:
        lab.kill_here(self.pool, self.settings.lab, point, kind)


def claim(settings: Settings, pool: Pool, brain: Brain, wire: Wire, owner: str) -> Work | None:
    with pool.connection() as conn:
        row = conn.execute(
            CLAIM,
            {
                "now": clock.now(conn),
                "owner": owner,
                "pid": os.getpid(),
                "seconds": settings.lease_seconds,
            },
        ).fetchone()
    if row is None:
        return None
    return Work(settings, pool, brain, wire, row, row["lease_fence"])


def settle(conn: Conn, case_id: str, delay: float = 0.0) -> None:
    """Leave the case with a STEP timer if, and only if, there is something to do now.

    Everyone who gives a case something to do holds its row lock, as the caller does, so a wake-up
    cannot slip in between the look and the write.
    """
    store.drop_timers(conn, case_id, "STEP")
    row = store.only(
        conn.execute(
            "SELECT c.state IN ('INTAKE', 'READING', 'FIXING', 'RULE_CHANGED', 'REFUSED')"
            " OR EXISTS (SELECT 1 FROM sends s WHERE s.case_id = c.case_id"
            "            AND s.state IN ('INTENT', 'IN_FLIGHT'))"
            " OR (c.state = 'AWAITING_APPROVAL' AND EXISTS (SELECT 1 FROM approvals a"
            "     WHERE a.case_id = c.case_id AND a.skill_id IS NULL AND a.status = 'GRANTED'))"
            " AS busy FROM cases c WHERE c.case_id = %s",
            (case_id,),
        ).fetchone()
    )
    if row["busy"]:
        store.wake_case(conn, case_id, after=delay)
