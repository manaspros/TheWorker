"""Rebuilds the rows of seed 401 of round 4, which was stopped before they were written.

uv run python -m bench.recover4          the rows, without a model
uv run python -m bench.recover4 --live   the rest of the round, as amended in PROTOCOL-4.md

It plays the answers in the saved ledgers through the same arms and engine again, without a model.
Each call gets the usage that was billed for it, from spend-4.jsonl. It stops if the new ledger is
not the saved one, or if billed calls are left over. PROTOCOL-4.md says why this was needed.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from theworker_harness.context.messages import Message, from_json, message_tokens
from theworker_harness.home import Home
from theworker_harness.native.models import ChatModel, Reply
from theworker_harness.types import ToolSpec, Usage

from .long import DEPENDENT, EDIT, INDEPENDENT, KINDS
from .round4 import (
    ARMS,
    AUTO,
    CAP_RS,
    CLEAR,
    KEEP,
    LEDGERS,
    LIMIT,
    OUTPUT,
    ROWS,
    SPEND_FILE,
    SUMMARISE,
    SUMMARY,
    Arm,
    Clear,
    Row,
    Shared,
    Summary,
    keep_rows,
    keep_summaries,
    play,
    play_all,
    request_key,
    table,
)
from .run import Metered, Purse, _keep_ledgers, key_from_dotenv, sarvam

SEED = 401
NEXT = 402
NEEDS_RS = {EDIT: 2.9, DEPENDENT: 1.9, INDEPENDENT: 1.6}  # in this order, as the protocol says

# This summary had no text, so the arm asked again without tools. The bill shows that request, the
# only one that found nothing at all in the cache.
_EMPTY = (DEPENDENT, 95)
# Handlers, the table of services, search results, lists of files, settings,
# short results.
_FACTORS = ((1_000, 1.41), (450, 1.18), (360, 2.05), (300, 1.35), (100, 1.75), (-1, 1.2))
_NEAR = 60  # tokens that our guess of a request's size may be off, and 2% of the size


def guess(messages: Sequence[Message]) -> float:
    """What the server counts for these messages. The factors come from the sizes in the ledgers
    of `auto`: they hardly vary, because the generated files are all alike."""
    total = 0.0
    for m in messages:
        for r in m.results:
            size = message_tokens(Message("tools", results=(r,)))
            total += size * next(factor for least, factor in _FACTORS if size > least)
        total += message_tokens(replace(m, results=())) * 1.2
    return total


class Billed:
    """The calls that one conversation of four arms paid for, in the order they ended."""

    def __init__(self, kind: str) -> None:
        lines = [json.loads(line) for line in SPEND_FILE.read_text("utf-8").splitlines()]
        self.rows = [
            Usage(line["input_tokens"], line["cached_tokens"], line["output_tokens"])
            for line in lines
            if line["label"] == f"round 4/{SEED}/{kind}"
        ]
        self.kind = kind
        self.free = set(range(len(self.rows)))
        # As in `Shared`: a request that two arms both sent was paid for once.
        self.sent: dict[str, tuple[int, Reply]] = {}


class Recorded:
    """Stands where the paid model stood, for one arm."""

    def __init__(self, billed: Billed, arm: str, ledger: Sequence[dict[str, Any]]) -> None:
        self._billed, self._arm = billed, arm
        self._replies = iter(
            [from_json(e["message"]) for e in ledger if e.get("message", {}).get("role") == "agent"]
        )
        self._exact = iter([e["input_tokens"] for e in ledger if e["type"] == "measured"])
        self._last = -1
        self._size = 0.0
        self._before: list[Message] = []
        self._rebuilt = False
        self._summed = False  # the last call wrote a summary, whose text is not known
        self.problem: str | None = None  # the engine would turn an error into an answer

    async def reply(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> tuple[Reply, bool]:
        try:
            return self._reply(system, messages, tools)
        except (RuntimeError, StopIteration) as error:
            self.problem = self.problem or f"{type(error).__name__} {error}"
            raise RuntimeError(self.problem) from error

    def _reply(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> tuple[Reply, bool]:
        size = guess(messages)
        self._rebuilt = list(messages[: len(self._before)]) != self._before
        exact = next(self._exact) if self._arm == AUTO else None
        said = None if messages[-1].text == SUMMARISE else next(self._replies)
        key = request_key(system, messages, tools)
        if known := self._billed.sent.get(key):
            at, reply = known
        else:
            at = self._own(messages, size, exact, said) if tools else self._again()
            usage = self._billed.rows[at]
            if said is None and (self._billed.kind, at) == _EMPTY:
                said = Message("agent", "")
            elif said is None:  # the text of a summary is not on record, only its size
                said = Message("agent", "word " * round(usage.output_tokens / 1.2 * 0.8))
            cut_off = usage.output_tokens >= OUTPUT
            reply = Reply(said, "length" if cut_off else "end", usage)
            self._billed.sent[key] = (at, reply)
            self._billed.free.remove(at)
        self._last, self._size, self._before = at, size, list(messages)
        self._summed = messages[-1].text == SUMMARISE
        return reply, known is not None

    def _own(
        self, messages: Sequence[Message], size: float, exact: int | None, said: Message | None
    ) -> int:
        """The billed call that fits this request best, among those that are free."""
        if self._last < 0:
            return 0
        last = self._billed.rows[self._last]
        before = last.input_tokens
        wanted = before + size - self._size
        if not self._rebuilt:  # what the model said last was counted when it was said
            wanted = before + last.output_tokens + guess(messages[len(self._before) + 1 :])
        near = _NEAR + wanted * (0.3 if self._summed else 0.12 if self._rebuilt else 0.02)
        words = None if said is None else message_tokens(said) * 1.2
        best = [
            (
                abs(row.input_tokens - wanted) / (near if self._rebuilt else 100)
                + self._unlike(row, words)
                + 0.1 * abs(n - self._last - len(ARMS))  # the arms took turns
                + self._reread(row, last),
                n,
            )
            for n in sorted(self._billed.free)
            if n > self._last
            and (row := self._billed.rows[n])
            and (
                abs(row.input_tokens - wanted) <= near
                if exact is None
                else row.input_tokens == exact
            )
        ]
        if not best:
            raise RuntimeError(f"{self._arm}: no billed call of about {wanted:.0f} tokens is left")
        return min(best)[1]

    def _again(self) -> int:
        return next(n for n in sorted(self._billed.free) if not self._billed.rows[n].cached_tokens)

    def _reread(self, row: Usage, last: Usage) -> float:
        """The cache holds the call before, so a request that goes on from it rereads that much."""
        if self._rebuilt:  # only the start of the conversation can be in the cache
            return 1.0 * (row.cached_tokens > row.input_tokens * 0.6)
        sent = last.input_tokens + last.output_tokens
        return 0.5 * (row.cached_tokens < sent / 2) + 0.4 * (row.cached_tokens > sent + 64)

    @staticmethod
    def _unlike(row: Usage, words: float | None) -> float:
        if words is None:
            return 0.0 if row.output_tokens > 300 else 1.0
        return 0.5 * abs(row.output_tokens - words) / max(row.output_tokens, words)


def saved(kind: str, arm: str) -> list[dict[str, Any]]:
    path = LEDGERS / f"{SEED}-{arm}-{kind}.jsonl.gz"
    return [json.loads(line) for line in gzip.decompress(path.read_bytes()).splitlines()]


async def recover(kind: str, arms: Sequence[str]) -> tuple[list[Row], Billed]:
    billed, rows = Billed(kind), []
    for arm in arms:
        ledger = saved(kind, arm)
        record = Recorded(billed, arm, ledger)
        model: Arm = {CLEAR: Clear, SUMMARY: Summary}.get(arm, Arm)(
            record,  # type: ignore[arg-type]
            LIMIT,
        )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
            folder = Path(place) / "work"
            folder.mkdir()
            home = Home.open(Path(place) / "home")
            rows += await play(home, folder, arm, kind, SEED, model)
            (path,) = (home.path / "sessions").glob("*.jsonl")
            again = [json.loads(line) for line in path.read_bytes().splitlines()]
            home.db.close()

        if record.problem:
            raise RuntimeError(f"{kind}: {record.problem}")
        if _said(again) != _said(ledger):
            raise RuntimeError(f"{kind}, {arm}: played again, the ledger is not the saved one")
    return rows, billed


def _said(ledger: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Without the tools and prompt of each run, and without `cuttable`, a mark for `cut` that the
    engine no longer writes."""
    return [
        {name: value for name, value in entry.items() if name != "cuttable"}
        for entry in ledger
        if entry["type"] != "setup"
    ]


async def recovered() -> tuple[list[Row], Billed]:
    rows: list[Row] = []
    for kind in (INDEPENDENT, DEPENDENT):
        # `auto` recorded its sizes, so it goes first; `keep` is the largest and the easiest.
        some, billed = await recover(kind, (AUTO, KEEP, CLEAR, SUMMARY))
        if billed.free:
            raise RuntimeError(f"{kind}: billed calls left over: {sorted(billed.free)}")
        rows += some
    some, billed = await recover(EDIT, (AUTO, KEEP, CLEAR))  # the rest was the stopped summary's
    return rows + some, billed


class Rereading(Summary):
    """The cache of the stopped run is gone. The call with which this arm parts from the others
    would have found there what the call before it had sent, and it is counted like that."""

    async def ask(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> Reply:
        before = self.calls[-1] if self.calls and self.shared == len(self.calls) else None
        reply = await super().ask(system, messages, tools)
        if before and self.shared < len(self.calls):
            cached = max(reply.usage.cached_tokens, before.input_tokens // 32 * 32)
            self.calls[-1] = replace(reply.usage, cached_tokens=cached)
        return reply


async def again(billed: Billed, model: ChatModel, purse: Purse | None, into: Path) -> list[Row]:
    """The edit conversation of `summary` on seed 401, from where the arms part."""
    shared = Shared(Metered(model, f"round 4/{SEED}/{EDIT}, summary again", purse, OUTPUT))
    shared.known = {key: reply for key, (_, reply) in billed.sent.items()}
    arm = Rereading(shared, LIMIT)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        folder = Path(place) / "work"
        folder.mkdir()
        home = Home.open(Path(place) / "home")
        rows = await play(home, folder, SUMMARY, EDIT, SEED, arm)
        home.db.close()
        _keep_ledgers(home, into / f"{SEED}-{SUMMARY}-{EDIT}")
        keep_summaries(arm, into / f"{SEED}-{SUMMARY}-{EDIT}")
    return rows


async def finish(model: ChatModel, purse: Purse) -> None:
    rows, billed = await recovered()
    rows += await again(billed, model, purse, LEDGERS)
    keep_rows(sorted(rows, key=lambda r: (KINDS.index(r.kind), ARMS.index(r.arm), r.stage)))
    print(f"seed {SEED} is complete, Rs {purse.spent:.3f} spent", flush=True)
    for kind, needs in NEEDS_RS.items():
        if CAP_RS - purse.spent < needs:
            print(f"{NEXT}, {kind}: not started, Rs {CAP_RS - purse.spent:.2f} is left", flush=True)
            continue
        _, stopped = await play_all(
            lambda _seed, _kind: model,
            purse,
            (NEXT,),
            kinds=(kind,),
            ledgers=LEDGERS,
            at_once=1,  # so that little of the money is held back for calls under way
            on_rows=keep_rows,
        )
        print(f"{NEXT}, {kind}: {stopped or 'complete'}, Rs {purse.spent:.3f} spent", flush=True)


def main() -> None:
    if "--live" not in sys.argv[1:]:
        rows, _ = asyncio.run(recovered())
        print(table(rows))
        return
    if ROWS.exists():
        sys.exit(f"{ROWS} exists. A live run is not repeated over its own results.")
    key_from_dotenv()
    asyncio.run(finish(sarvam(OUTPUT), Purse(SPEND_FILE, CAP_RS)))


if __name__ == "__main__":
    main()
