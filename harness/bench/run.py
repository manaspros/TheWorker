"""Runs the arms of PROTOCOL.md and writes raw counts.

uv run python -m bench.run                 offline, scripted, free
uv run python -m bench.run --live --name x Sarvam 105B, under the spending cap
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import os
import random
import re
import tempfile
import threading
import time
import unicodedata
import uuid
from collections import defaultdict
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.context.tools import context_tools
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine, Search
from theworker_harness.native.models import ChatModel, OpenAICompatible, Reply, Scripted
from theworker_harness.types import (
    Finished,
    Note,
    RunRequest,
    Started,
    TextDelta,
    ToolFinished,
    ToolSpec,
    ToolStarted,
    Usage,
)

from .corpus import Stage, Task, build

HERE = Path(__file__).parent
SPEND_FILE = HERE / "spend.jsonl"
CAP_RS = 33.0  # before tax; Rs 38.94 with 18% GST, under the Rs 40 limit
RS_PER_MILLION = {"fresh": 10.0, "cached": 0.25, "output": 25.0}  # docs/research/sarvam.md
SECONDS_BETWEEN_CALLS = 1.05  # 60 a minute

ARMS: dict[str, Search] = {"keep": "keep", "clear": "keep", "find": "find", "cut": "cut"}
SHOWN = (*ARMS, "after")  # with the arm of round 3, which the engine no longer has
KEEP_RESULTS = 3  # for the `clear` arm
MAX_TURNS = 14
OFFERED: dict[str, Sequence[str]] = {"find": ("find", "recall"), "cut": ("recall",)}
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


class ClearOld:
    """The usual remedy: old tool results are blanked, and the newest few are kept."""

    def __init__(self, inner: ChatModel) -> None:
        self._inner = inner

    @property
    def name(self) -> str:
        return self._inner.name

    @property
    def priced(self) -> bool:
        return self._inner.priced

    def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        total = sum(len(m.results) for m in messages)
        seen = 0
        view = []
        for message in messages:
            results = []
            for result in message.results:
                seen += 1
                old = seen <= total - KEEP_RESULTS
                results.append(replace(result, text="[cleared]") if old else result)
            view.append(replace(message, results=tuple(results)))
        return self._inner.stream(system, view, tools)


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


Maker = Callable[[str, Stage], ChatModel]


async def play(
    home: Home,
    folder: Path,
    arm: str,
    task: Task,
    repeat: int,
    make: Maker,
    purse: Purse | None,
    output: int,
    offered: Mapping[str, Sequence[str]] = OFFERED,
) -> list[Row]:
    """One conversation: every stage is a new message in the same session."""
    rows: list[Row] = []
    session: str | None = None
    looked: set[str] = set()
    label = f"{repeat}/{arm}/{task.name}"
    meter = Metered(make(arm, task.stages[0]), label, purse, output)
    for number, stage in enumerate(task.stages, 1):
        if purse is None:  # a scripted model knows one stage only
            meter = Metered(make(arm, stage), label, purse, output)
        first_call = len(meter.calls)
        first_failure = len(meter.failures)
        model: ChatModel = ClearOld(meter) if arm == "clear" else meter
        tools = [t for t in context_tools(home, meter) if t.name in offered.get(arm, ())]
        engine = NativeEngine(home, model, tools, search=ARMS[arm])
        request = RunRequest(
            f"{label}/{number}",
            stage.question,
            folder,
            "read_only",
            session_id=session,
            system=ANSWER_FORMAT,
            max_turns=MAX_TURNS,
            timeout_s=300,
        )
        looks = again = cuts = cut_tokens = refused = 0
        started = time.monotonic()
        finished: Finished | None = None
        async for event in engine.run(request):
            match event:
                case Started(session_id=session_id):
                    session = session_id or session
                case ToolStarted(name=name, input=args) if name != "report":
                    key = f"{name} {json.dumps(dict(args), sort_keys=True)}"
                    looks += 1
                    again += key in looked
                    looked.add(key)
                case ToolFinished(ok=False, output=text) if "quote" in text.lower():
                    refused += 1
                case Note(kind="cut", data=data):
                    cuts += 1
                    cut_tokens += data["tokens_removed"]
                case Finished():
                    finished = event
        assert finished is not None
        failed = meter.failures[first_failure:]
        if any(f.startswith("CapReached") for f in failed):
            raise CapReached(failed[-1])
        used = meter.calls[first_call:]
        total = Usage(
            sum(u.input_tokens for u in used),
            sum(u.cached_tokens for u in used),
            sum(u.output_tokens for u in used),
        )
        given = answer_of(finished.text)
        rows.append(
            Row(
                repeat,
                arm,
                task.name,
                number,
                stage.answer,
                given,
                finished.status == "ok" and same(given, stage.answer),
                finished.status,
                len(used),
                total.input_tokens,
                total.cached_tokens,
                total.output_tokens,
                rupees(total),
                max((u.input_tokens for u in used), default=0),
                looks,
                again,
                cuts,
                cut_tokens,
                refused,
                round(time.monotonic() - started, 1),
                finished.error,
            )
        )
        if session is None:
            break
    return rows


def scripted(arm: str, stage: Stage) -> ChatModel:
    """A model that knows where the answer is. It tests the plumbing, not the arms."""
    quotes = [{"path": stage.path, "line": 1, "quote": stage.quote}]
    claim: dict[str, Any] = {"status": "found", "answer": stage.answer, "evidence": quotes}
    if not stage.path:
        claim |= {"status": "absent", "evidence": []}
    looking = [
        ToolCall("a", "search_text", {"pattern": "retries"}),
        ToolCall("b", "read_file", {"path": stage.path or "docs/services.md"}),
    ]
    end = f"Done.\nANSWER: {stage.answer}"
    if arm == "find":
        ask = ToolCall("f", "find", {"question": stage.question})
        return Scripted([ask, looking, ToolCall("r", "report", claim), end])
    if arm == "cut":
        report = ToolCall("r", "report", {"question": stage.question, **claim})
        return Scripted([looking, report, end])
    return Scripted([looking, end])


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


async def bench(
    repeats: Sequence[int],
    make: Maker,
    purse: Purse | None,
    *,
    output: int = 1_500,
    together: int = 1,
    arms: Sequence[str] = tuple(ARMS),
    only: Sequence[str] | None = None,
    plain: bool = False,
    dependent: bool = False,
    offered: Mapping[str, Sequence[str]] = OFFERED,
    ledgers: Path | None = None,
    on_rows: Callable[[list[Row]], None] = lambda _rows: None,
) -> tuple[list[Row], str | None]:
    """All arms on one generated repository per repeat. A repeat is complete or left out."""
    rows: list[Row] = []
    stopped: str | None = None
    gate = asyncio.Semaphore(together)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        for repeat in repeats:
            folder = Path(place) / f"repo{repeat}"
            folder.mkdir()
            tasks = build(folder, repeat, plain=plain, dependent=dependent)
            jobs = [(arm, t) for arm in arms for t in tasks if only is None or t.name in only]
            random.Random(repeat).shuffle(jobs)

            async def one(
                number: int, arm: str, task: Task, folder: Path = folder, repeat: int = repeat
            ) -> list[Row]:
                async with gate:
                    # A home of its own: no arm sees what another arm has stored.
                    home = Home.open(Path(place) / f"home{repeat}-{number}")
                    done = await play(home, folder, arm, task, repeat, make, purse, output, offered)
                    home.db.close()
                    if ledgers is not None:
                        _keep_ledgers(home, ledgers / f"{repeat}-{arm}-{task.name}")
                    on_rows(done)
                    return done

            results = await asyncio.gather(
                *(one(n, arm, task) for n, (arm, task) in enumerate(jobs)), return_exceptions=True
            )
            for result in results:
                if isinstance(result, CapReached):
                    stopped = f"repeat {repeat}: {result}"
                elif isinstance(result, BaseException):
                    raise result
                else:
                    rows += result
            if stopped:
                break
    return rows, stopped


def _keep_ledgers(home: Home, name: Path) -> None:
    name.parent.mkdir(parents=True, exist_ok=True)
    for path in (home.path / "sessions").glob("*.jsonl"):
        name.with_name(f"{name.name}.jsonl.gz").write_bytes(gzip.compress(path.read_bytes()))


def table(rows: Sequence[Row]) -> str:
    """Raw counts for each task and arm, then the totals."""
    arms = [arm for arm in SHOWN if any(r.arm == arm for r in rows)]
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--name", default="offline")
    parser.add_argument("--repeats", type=int, nargs="+", default=[1])
    parser.add_argument("--tasks", nargs="+", help="only these, for a pilot")
    parser.add_argument("--arms", nargs="+", choices=list(ARMS), default=list(ARMS))
    args = parser.parse_args()
    output = 1_500
    purse: Purse | None = None
    make: Maker = scripted
    if args.live:
        key_from_dotenv()
        purse = Purse(SPEND_FILE, CAP_RS)
        live = sarvam(output)
        make = lambda _arm, _stage: live  # noqa: E731

    out = HERE / "results" / f"{args.name}.jsonl"
    out.parent.mkdir(exist_ok=True)

    def keep(rows: list[Row]) -> None:
        with out.open("a", encoding="utf-8", newline="\n") as file:
            for row in rows:
                file.write(json.dumps(asdict(row), ensure_ascii=False) + "\n")

    if args.live and out.exists():
        parser.error(f"{out} exists. A live run is not repeated over its own results.")
    out.unlink(missing_ok=True)
    rows, stopped = asyncio.run(
        bench(
            args.repeats,
            make,
            purse,
            output=output,
            together=2 if args.live else 1,
            arms=args.arms,
            only=args.tasks,
            on_rows=keep,
        )
    )
    print(table(rows))
    if stopped:
        print(f"\nStopped by the spending cap in {stopped}")
    if purse:
        print(f"\nSpent so far on every live call: Rs {purse.spent:.3f} of Rs {CAP_RS} before tax")


if __name__ == "__main__":
    main()
