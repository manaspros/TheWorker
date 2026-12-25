"""What the rounds share: the model and its price, the spending cap, the counts and the table.

The engine no longer has `cut`. To play round 1, take the code of commit dfc13f8. Its recorded
rows are read by `uv run python -m bench.compare results/live.jsonl`.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
import threading
import time
import unicodedata
import uuid
from collections import defaultdict
from collections.abc import AsyncGenerator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from theworker_harness.context.messages import Message
from theworker_harness.home import Home
from theworker_harness.native.models import ChatModel, OpenAICompatible, Reply
from theworker_harness.types import (
    TextDelta,
    ToolSpec,
    Usage,
)

HERE = Path(__file__).parent
RS_PER_MILLION = {"fresh": 10.0, "cached": 0.25, "output": 25.0}  # docs/research/sarvam.md
SECONDS_BETWEEN_CALLS = 1.05  # 60 a minute

ARMS = ("keep", "clear", "find", "cut", "after")  # of rounds 1 to 3, in the order of the table
ANSWER_FORMAT = (
    "The questions are about the files in the workspace. End every answer with one line:"
    " ANSWER: <value>. Give only the value there, with no unit and no explanation. If you have"
    " searched and the files do not say, that line is ANSWER: NOT PRESENT"
)


def rupees(usage: Usage) -> float:
    fresh = usage.input_tokens - usage.cached_tokens
    return (
        fresh * RS_PER_MILLION["fresh"]
        + usage.cached_tokens * RS_PER_MILLION["cached"]
        + usage.output_tokens * RS_PER_MILLION["output"]
    ) / 1_000_000


class CapReached(Exception):
    pass


class Purse:
    """Refuses a call that could take the total over the cap. The total outlives the process."""

    def __init__(self, path: Path, cap_rs: float) -> None:
        self._path, self._cap = path, cap_rs
        self._lock = threading.Lock()  # scouts call from their own threads
        self._held = 0.0
        self._next = 0.0
        self.spent = 0.0
        if path.exists():
            lines = path.read_text("utf-8").splitlines()
            self.spent = sum(json.loads(line)["rs"] for line in lines)

    def hold(self, request_bytes: int, max_output: int) -> float:
        # No token is shorter than a byte, so this is the most the call can cost.
        most = rupees(Usage(request_bytes + 500, 0, max_output))
        with self._lock:
            if self.spent + self._held + most > self._cap:
                raise CapReached(f"Rs {self.spent:.2f} spent, the next could cost Rs {most:.2f}")
            self._held += most
        return most

    def settle(self, held: float, usage: Usage | None, label: str) -> None:
        cost = held if usage is None else rupees(usage)  # a failed call counts in full
        row = {"label": label, "rs": cost, **(asdict(usage) if usage else {"failed": True})}
        with self._lock:
            self._held -= held
            self.spent += cost
            with self._path.open("a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(row) + "\n")

    async def pace(self) -> None:
        with self._lock:
            wait = self._next - time.monotonic()
            self._next = max(self._next, time.monotonic()) + SECONDS_BETWEEN_CALLS
        if wait > 0:
            await asyncio.sleep(wait)


class Metered:
    """Counts every call of one run, the scout's included, and marks its prompts as its own so
    that no arm reads a cache another arm filled."""

    def __init__(self, inner: ChatModel, label: str, purse: Purse | None, output: int) -> None:
        self._inner, self._label, self._purse, self._output = inner, label, purse, output
        self._mark = f"[run {uuid.uuid4().hex}]\n"
        self.calls: list[Usage] = []
        self.failures: list[str] = []

    @property
    def name(self) -> str:
        return self._inner.name

    @property
    def priced(self) -> bool:
        return self._inner.priced

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        system = self._mark + system
        held = 0.0
        if self._purse and isinstance(self._inner, OpenAICompatible):
            body = json.dumps(self._inner.body(system, messages, tools), ensure_ascii=False)
            held = self._purse.hold(len(body.encode()), self._output)
            await self._purse.pace()
        usage: Usage | None = None
        try:
            async for event in self._inner.stream(system, messages, tools):
                if isinstance(event, Reply):
                    if self._purse and not event.measured:
                        raise RuntimeError("the server sent no usage, so the cost is unknown")
                    usage = event.usage
                    self.calls.append(usage)
                yield event
        except Exception as error:
            self.failures.append(f"{type(error).__name__}: {error}")
            raise
        finally:
            if self._purse:
                self._purse.settle(held, usage, self._label)


@dataclass
class Row:
    repeat: int
    arm: str
    task: str
    stage: int
    expected: str
    given: str
    correct: bool
    status: str
    calls: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    rs: float
    largest_input: int
    looks: int
    repeated_looks: int
    cuts: int
    tokens_cut: int
    refused_reports: int
    seconds: float
    error: str | None


def answer_of(text: str) -> str:
    found = re.findall(r"ANSWER:\s*(.+)", text)
    return found[-1].strip() if found else ""


def same(given: str, expected: str) -> bool:
    def plain(text: str) -> str:
        text = unicodedata.normalize("NFKC", text).casefold().replace(",", "")
        return re.sub(r"[`*\"'“”]", "", text).strip(" .।")

    return bool(given) and plain(given) == plain(expected)


def sarvam(output: int) -> OpenAICompatible:
    return OpenAICompatible(
        "sarvam-105b",
        "https://api.sarvam.ai/v2",
        key_env="SARVAM_API_KEY",
        max_tokens=output,
        extra={"reasoning_effort": "none", "temperature": 0},
    )


def key_from_dotenv() -> None:
    if os.environ.get("SARVAM_API_KEY"):
        return
    for line in (HERE.parents[1] / ".env").read_text("utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "SARVAM_API_KEY":
            os.environ["SARVAM_API_KEY"] = value.strip().strip("\"'")


def _keep_ledgers(home: Home, name: Path) -> None:
    name.parent.mkdir(parents=True, exist_ok=True)
    for path in (home.path / "sessions").glob("*.jsonl"):
        name.with_name(f"{name.name}.jsonl.gz").write_bytes(gzip.compress(path.read_bytes()))


def table(rows: Sequence[Row]) -> str:
    """Raw counts for each task and arm, then the totals."""
    arms = [arm for arm in ARMS if any(r.arm == arm for r in rows)]
    names = list(dict.fromkeys(r.task for r in sorted(rows, key=lambda r: r.task)))
    lines = [
        "| Task | Arm | Correct | Calls | Input tokens | of which cached | Output | Largest call"
        " | Repeated looks | Cost, Rs |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    groups: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for row in rows:
        groups[row.task, row.arm].append(row)
        groups["**all**", row.arm].append(row)
    for name in [*names, "**all**"]:
        for arm in arms:
            some = groups[name, arm]
            if not some:
                continue
            lines.append(
                f"| {name} | {arm} | {sum(r.correct for r in some)}/{len(some)}"
                f" | {sum(r.calls for r in some)} | {sum(r.input_tokens for r in some):,}"
                f" | {sum(r.cached_tokens for r in some):,}"
                f" | {sum(r.output_tokens for r in some):,}"
                f" | {max(r.largest_input for r in some):,}"
                f" | {sum(r.repeated_looks for r in some)}"
                f" | {sum(r.rs for r in some):.3f} |"
            )
    return "\n".join(lines)
