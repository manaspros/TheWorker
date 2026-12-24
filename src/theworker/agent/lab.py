"""Kill points. The lab arms a row; the worker reads it at each point and ends its own process."""

from __future__ import annotations

import logging
import os
from enum import StrEnum

from theworker.common.db import Pool
from theworker.contracts import SendKind

log = logging.getLogger("theworker.agent")


class KillPoint(StrEnum):
    BEFORE_INTENT = "BEFORE_INTENT"
    AFTER_INTENT = "AFTER_INTENT"
    AFTER_REQUEST_SENT = "AFTER_REQUEST_SENT"
    AFTER_REPLY = "AFTER_REPLY"
    AFTER_RECORD = "AFTER_RECORD"
    NOW = "NOW"


def kill_here(pool: Pool, enabled: bool, point: KillPoint, kind: SendKind | None = None) -> None:
    if not enabled:
        return
    with pool.connection() as conn:
        row = conn.execute(
            "UPDATE lab_kills SET armed = false, fired_pid = %(pid)s WHERE kill_id = ("
            " SELECT kill_id FROM lab_kills WHERE armed AND point = %(point)s"
            " AND (kind IS NULL OR %(kind)s::text IS NULL OR kind = %(kind)s)"
            " ORDER BY kill_id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING kill_id",
            {"pid": os.getpid(), "point": point, "kind": kind},
        ).fetchone()
    # The row is committed as spent, so the next worker does not die here too.
    if row is not None:
        log.warning("code=LAB_KILL point=%s kind=%s", point.value, kind.value if kind else "-")
        os._exit(137)
