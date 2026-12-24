"""Sarvam 105B behind the arms' model interface, paid for through the shared spending ledger.

Every call of every arm goes through `Chat.complete_json`, which fixes the temperature at 0 and
switches reasoning off, so no arm can have other settings.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from theworker import stack
from theworker.common import db
from theworker.compare.arms import ModelFailed
from theworker.sarvam import errors, ledger
from theworker.sarvam.chat import Chat, UnusableJson
from theworker.sarvam.settings import SarvamSettings
from theworker.sarvam.transport import Transport

PURPOSE = "COMPARISON"
SETTINGS = {"temperature": 0, "reasoning_effort": "none"}
# The documented limit is 60 a minute, and other work on this machine shares it.
SECONDS_BETWEEN_CALLS = 60 / 45

# Nothing was asked, or the harness asked wrongly. Neither says anything about an arm, so the
# whole run stops. Every other error is a failure of the arm that made the call.
_STOPS_THE_RUN = (
    errors.NotConfigured,
    errors.BudgetExceeded,
    errors.BadInput,
    errors.AuthFailed,
    errors.NoCredits,
    errors.Rejected,
)


@dataclass(frozen=True)
class Billed:
    prompt_tokens: int
    completion_tokens: int
    rupees: Decimal


@dataclass(frozen=True)
class LiveReply:
    data: Any
    usage: Billed
    request_id: str | None


class RunLedger(ledger.Ledger):
    """Remembers its own lines, because other processes write to the same ledger."""

    def __init__(self, pool: db.Pool, cap: Decimal) -> None:
        super().__init__(pool, cap)
        self.pool = pool
        self.entries: list[int] = []

    def reserve(self, product: str, model: str, purpose: str, worst_case: Decimal) -> int:
        entry = super().reserve(product, model, purpose, worst_case)
        self.entries.append(entry)
        return entry

    def lines(self, since: int = 0) -> list[dict[str, Any]]:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT request_id, reserved_at, status, http_status,"
                " coalesce(cost_inr, reserved_inr) AS rupees"
                " FROM ledger WHERE entry_id = ANY(%s) ORDER BY entry_id",
                (self.entries[since:],),
            ).fetchall()


class Pace:
    """Shared by parallel runs, so that together they stay under the rate limit."""

    def __init__(
        self,
        seconds: float = SECONDS_BETWEEN_CALLS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._seconds, self._clock, self._sleep = seconds, clock, sleep
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = self._clock()
            start = max(now, self._next)
            self._next = start + self._seconds
        self._sleep(start - now)


class LiveModel:
    """One per run. Its calls must come one after another, or the costs would mix."""

    def __init__(self, transport: Transport, run_ledger: RunLedger, pace: Pace) -> None:
        self._chat = Chat(transport)
        self._ledger = run_ledger
        self._pace = pace
        # False for a transport that was handed its connection, as in the tests.
        self.live = transport.live
        self.name = self._chat.model

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], max_tokens: int
    ) -> LiveReply:
        self._pace.wait()
        first = len(self._ledger.entries)
        plain = {k: v for k, v in schema.items() if k != "title"}
        try:
            reply = self._chat.complete_json(system, user, plain, max_tokens, purpose=PURPOSE)
        except _STOPS_THE_RUN:
            raise
        except UnusableJson as bad:
            usage = self._billed(first, bad.usage.prompt_tokens, bad.usage.completion_tokens)
            raise ModelFailed(bad.code, usage, bad.request_id) from None
        except errors.SarvamError as bad:
            replied = isinstance(bad, errors.BadReply)
            usage = self._billed(first, 0, 0)
            raise ModelFailed(bad.code, usage, bad.request_id, replied=replied) from None
        usage = self._billed(first, reply.usage.prompt_tokens, reply.usage.completion_tokens)
        return LiveReply(reply.data, usage, reply.request_id)

    def ledger_lines(self) -> list[dict[str, Any]]:
        """Every try that this run sent, retries included."""
        return self._ledger.lines()

    def _billed(self, first: int, prompt: int, completion: int) -> Billed:
        """The rupees come from the ledger, so that retries and lost replies are counted too."""
        rupees = sum((Decimal(x["rupees"]) for x in self._ledger.lines(first)), Decimal(0))
        return Billed(prompt, completion, rupees)


@contextmanager
def connect(runs: int, max_rupees: Decimal) -> Iterator[list[LiveModel]]:
    """One model per run. Together they may add `max_rupees` to what the ledger holds now."""
    settings = SarvamSettings()
    if settings.key() is None:
        raise errors.NotConfigured("NO_KEY")
    with db.pool(_ops_url(settings), max_size=2 * runs + 1) as pool:
        with pool.connection() as conn:
            ledger.prepare(conn)
        cap = ledger.Ledger(pool).total() + max_rupees
        pace = Pace()
        models = []
        for _ in range(runs):
            run_ledger = RunLedger(pool, cap)
            models.append(LiveModel(Transport(settings.key(), run_ledger), run_ledger, pace))
        yield models


def _ops_url(settings: SarvamSettings) -> str:
    """The shared ledger, found the way scripts/sarvam_live.py finds it."""
    if url := settings.ops_url():
        return url
    password = stack.shared_ops_password()
    stack.ensure_database(stack.ADMIN_URL, stack.OPS, password)
    return f"postgresql://{stack.OPS}:{password}@127.0.0.1:5544/{stack.OPS}"
