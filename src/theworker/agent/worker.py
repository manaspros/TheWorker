"""`python -m theworker.agent.worker`: claims due work, runs one step, lets go.

It can be killed at any moment. Everything it knows is in Postgres, and a killed worker's lease
simply runs out.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
from datetime import timedelta

import psycopg

from theworker.agent import lab, steps, store, work
from theworker.agent.brain import Brain, brain_for
from theworker.agent.lab import KillPoint
from theworker.agent.settings import Settings
from theworker.agent.wire import Wire
from theworker.agent.work import Moved, StaleLease, Work
from theworker.common import clock, db, ids
from theworker.common.db import Pool

log = logging.getLogger("theworker.agent")

IDLE_SECONDS = 0.15
_STALE_FENCE = "TW001"
_LONGEST_BACKOFF = 300.0


def quiet_logs() -> None:
    """IDs and codes only. Libraries that would print URLs or rows are turned down."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for name in ("httpx", "httpcore", "psycopg", "psycopg.pool", "pypdf"):
        logging.getLogger(name).setLevel(logging.ERROR)


def register(pool: Pool, settings: Settings) -> str:
    run_id = ids.new("wr")
    with pool.connection() as conn:
        conn.execute("INSERT INTO worker_runs (run_id, pid) VALUES (%s, %s)", (run_id, os.getpid()))
        store.wake(conn, "notices", "NOTICES", clock.now(conn))
        keep_peers(conn, settings)
    return run_id


def keep_peers(conn: db.Conn, settings: Settings) -> None:
    for name, peer in settings.peers.items():
        conn.execute(
            "INSERT INTO peers (name, url, public_key) VALUES (%s, %s, %s) ON CONFLICT (name)"
            " DO UPDATE SET url = EXCLUDED.url, public_key = EXCLUDED.public_key",
            (name, peer.url, peer.public_key),
        )


def run_once(settings: Settings, pool: Pool, brain: Brain, wire: Wire, owner: str) -> bool:
    """False when nothing was due."""
    job = work.claim(settings, pool, brain, wire, owner)
    if job is None:
        return False
    where = (job.resource, job.timer["kind"], job.fence)
    try:
        steps.run(job)
    except StaleLease:
        log.warning("code=STALE_LEASE resource=%s kind=%s fence=%s", *where)
        return True
    except Moved:
        log.info("code=CASE_MOVED resource=%s kind=%s fence=%s", *where)
    except psycopg.OperationalError:
        raise
    except Exception as error:
        # The message and traceback may quote a row, so only the type is logged.
        state = getattr(error, "sqlstate", None)
        if state == _STALE_FENCE:
            log.warning("code=STALE_LEASE resource=%s kind=%s fence=%s", *where)
            return True
        place = _place(error)
        log.error(
            "code=STEP_FAILED resource=%s kind=%s fence=%s error=%s sqlstate=%s at=%s",
            *where, type(error).__name__, state or "-", place,
        )  # fmt: skip
        _back_off(job)
    job.release()
    return True


def _place(error: BaseException) -> str:
    """File and line of the innermost frame of ours: enough to find a bug, and no values."""
    place, frame = "-", error.__traceback__
    while frame is not None:
        name = frame.tb_frame.f_globals.get("__name__", "")
        if name.startswith("theworker."):
            place = f"{name}:{frame.tb_lineno}"
        frame = frame.tb_next
    return place


def _back_off(job: Work) -> None:
    wait = min(2.0 ** job.timer["failures"], _LONGEST_BACKOFF)
    try:
        with job.tx() as conn:
            conn.execute(
                "UPDATE timers SET failures = failures + 1, due_at = %s"
                " WHERE timer_id = %s AND status = 'PENDING'",
                (clock.now(conn) + timedelta(seconds=wait), job.timer["timer_id"]),
            )
    except StaleLease:
        log.warning("code=STALE_LEASE resource=%s fence=%s", job.resource, job.fence)


def main() -> None:
    quiet_logs()
    settings = Settings.from_env()
    pool = db.pool(settings.database_url, max_size=4)
    wire = Wire(settings)
    brain = brain_for(settings.brain)
    owner = register(pool, settings)
    stop = threading.Event()
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if number := getattr(signal, name, None):
            signal.signal(number, lambda *_: stop.set())
    log.info("code=WORKER_STARTED run=%s pid=%s brain=%s", owner, os.getpid(), brain.name)
    while not stop.is_set():
        try:
            lab.kill_here(pool, settings.lab, KillPoint.NOW)
            busy = run_once(settings, pool, brain, wire, owner)
        except psycopg.OperationalError:
            log.error("code=DATABASE_UNAVAILABLE")
            busy = False
            stop.wait(1)
        if not busy:
            stop.wait(IDLE_SECONDS)
    wire.close()
    pool.close()
    log.info("code=WORKER_STOPPED run=%s", owner)


if __name__ == "__main__":
    main()
