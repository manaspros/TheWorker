"""A simulated day of a small team, to count what the always-on harness spends and misses.

The harness is the real one: its loop (`serve`), claims, leases, prompts, tools, model client with
its retries, checks and database. Simulated are the time (skiploop.py), the model's server and what
happens outside (day_world.py). Nothing leaves this computer and nothing is paid.

`uv run python -m bench.day --name today` runs the day and stores results/day-today.json.
`uv run python -m bench.day --report` prints the tables of all stored days.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import platform
import subprocess
import tempfile
import time
from collections import Counter
from collections.abc import AsyncIterator, Coroutine, Iterable, Mapping
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

import httpx

from theworker_harness.context.messages import tokens
from theworker_harness.core import chat, clock, tasks, tick, watches
from theworker_harness.core.controls import EngineControls
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Anthropic
from theworker_harness.toolbox import task_tools
from theworker_harness.types import (
    Capabilities,
    Contract,
    Engine,
    EngineEvent,
    FileCheck,
    Finished,
    PersonCheck,
    RunRequest,
    TextDelta,
)

from .day_world import (
    DAY,
    DOWN,
    KILLED,
    LIMITED,
    PERSON_LOOKS,
    RESTARTED,
    Job,
    Play,
    World,
    chat_reply,
    chat_times,
    events,
    jobs,
)
from .skiploop import SkipLoop

SEED = 1
RESULTS = Path(__file__).parent / "results"
MIDNIGHT = datetime(2027, 1, 4, tzinfo=UTC)
ANSWER_S = 6.0  # how long the model takes for one answer
_KEY = "WORKER_BENCH_DAY_KEY"
CHAT = "chat"
DAYS = ("calm", "rough")

# What one request of these programs holds before the conversation grows, from the recorded runs in
# tests/engines/fixtures: Claude Code 46,553 tokens in 6 requests; Codex 11,549 for one more request
# in a session. Both include our own text and tools. They are estimates for this day.
CLAUDE_REQUEST = 7_759
CODEX_REQUEST = 11_549


@dataclass(frozen=True)
class Request:
    """One request to the model's server. A refused one has used no tokens."""

    at: float
    run: int
    refused: str = ""  # "down" or "limited"
    system: int = 0
    tools: int = 0
    messages: int = 0
    output: int = 0

    @property
    def input(self) -> int:
        return self.system + self.tools + self.messages


@dataclass
class Run:
    number: int
    work: str
    at: float
    wanted: bool  # there was something to do when it started
    play: Play | None = None


@dataclass
class Provider:
    """The model's server, and the worker behind it."""

    world: World
    rough: bool
    requests: list[Request] = field(default_factory=list)
    runs: list[Run] = field(default_factory=list)

    async def answer(self, run: Run, request: httpx.Request) -> httpx.Response:
        at = self.world.seconds()
        self.world.refresh()
        if self.rough and DOWN[0] <= at < DOWN[1]:
            self.requests.append(Request(at, run.number, "down"))
            await asyncio.sleep(1)
            raise httpx.ConnectError("no route")
        if self.rough and LIMITED[0] <= at < LIMITED[1]:
            self.requests.append(Request(at, run.number, "limited"))
            left = str(round(LIMITED[1] - at))
            error = {"error": {"message": "Too many requests."}}
            return httpx.Response(429, json=error, headers={"retry-after": left})
        body = json.loads(request.content)
        content = self._next(run, body["messages"])
        size = Request(
            at,
            run.number,
            system=sum(tokens(b["text"]) for b in body.get("system", ())),
            tools=sum(
                tokens(t["name"] + t["description"] + json.dumps(t["input_schema"]))
                for t in body.get("tools", ())
            ),
            messages=sum(_size(m["content"]) for m in body["messages"]),
            output=_size(content),
        )
        # Counted before the wait: a request that is cut off while it is answered is billed too.
        self.requests.append(size)
        await asyncio.sleep(ANSWER_S)
        return httpx.Response(200, content=_stream(content, size))

    def in_this_time(self, event: EngineEvent) -> EngineEvent:
        """The engine adds the provider's `retry-after` to the computer's clock, which is not the
        clock of this day."""
        if isinstance(event, Finished) and event.retry_at is not None:
            return replace(event, retry_at=MIDNIGHT + timedelta(seconds=LIMITED[1]))
        return event

    def _next(self, run: Run, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        last = messages[-1]["content"]
        results = [b["content"] for b in last if b["type"] == "tool_result"]
        if run.play is None:
            raise RuntimeError("this run has no script")
        try:
            calls = run.play.send(results) if results else next(run.play)
        except StopIteration as end:
            return [{"type": "text", "text": end.value}]
        return [
            {"type": "tool_use", "id": f"call_{len(messages)}_{n}", "name": name, "input": given}
            for n, (name, given) in enumerate(calls)
        ]


def _size(blocks: Iterable[Mapping[str, Any]]) -> int:
    """The tokens of the text in a message, estimated as everywhere in the harness."""
    size = 4
    for block in blocks:
        match block["type"]:
            case "text":
                size += tokens(block["text"])
            case "tool_use":
                size += tokens(block["name"] + json.dumps(block["input"], ensure_ascii=False))
            case "tool_result":
                size += tokens(block["content"])
    return size


def _stream(content: list[dict[str, Any]], size: Request) -> bytes:
    """The answer in the form of the Messages API."""
    sent: list[dict[str, Any]] = [
        {"type": "message_start", "message": {"usage": {"input_tokens": size.input}}}
    ]
    for index, block in enumerate(content):
        given = json.dumps(block["input"]) if block["type"] == "tool_use" else ""
        start: dict[str, Any] = {**block, "input": {}} if given else {"type": "text", "text": ""}
        delta = (
            {"type": "input_json_delta", "partial_json": given}
            if given
            else {"type": "text_delta", "text": block["text"]}
        )
        sent.append({"type": "content_block_start", "index": index, "content_block": start})
        sent.append({"type": "content_block_delta", "index": index, "delta": delta})
    stop = "tool_use" if content[0]["type"] == "tool_use" else "end_turn"
    sent.append(
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop},
            "usage": {"output_tokens": size.output},
        }
    )
    return b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in sent)


class Native:
    """The built-in engine as `registry.load` makes it, with the provider above as its server."""

    name = "native"

    def __init__(self, home: Home, provider: Provider, work: Mapping[str, Job]) -> None:
        self._home = home
        self._provider = provider
        self._work = work  # by goal
        self._chats = 0
        self.probes = 0

    def probe(self) -> Capabilities:
        self.probes += 1
        return self._engine(None).probe()

    def _engine(self, run: Run | None) -> NativeEngine:
        async def answer(request: httpx.Request) -> httpx.Response:
            if run is None:
                raise RuntimeError("a probe must not call the model")
            return await self._provider.answer(run, request)

        model = Anthropic("claude-sonnet-5-6", key_env=_KEY, transport=httpx.MockTransport(answer))
        tools = task_tools(self._home, EngineControls(self._home))
        return NativeEngine(self._home, model, extra_tools=tools)

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        world, runs = self._provider.world, self._provider.runs
        run = Run(len(runs), CHAT, world.seconds(), True)
        if job := self._work.get(request.goal):
            run.work = job.name
            first = not any(r.work == job.name for r in runs)
            # The first look of a new task is what the person asked for, whatever it finds.
            run.wanted = world.waiting_for(job.name) or (job.rule is None and first)
            run.play = job.play(world, request.prompt)
        else:
            self._chats += 1
            run.play = chat_reply(self._chats)
        runs.append(run)
        async with aclosing(self._engine(run).run(request)) as events:  # type: ignore[type-var]
            async for event in events:
                yield self._provider.in_this_time(event)


class Day:
    """One day in one folder. `rough` adds an outage, a rate limit, a restart and a kill."""

    def __init__(self, folder: Path, *, rough: bool, seed: int = SEED, until: float = DAY) -> None:
        self.rough = rough
        self.until = until
        self.loop = SkipLoop()
        self.world = World(folder / "team", MIDNIGHT, events(seed), seconds=lambda: self.now)
        self.world.set_up()
        self.home = Home.open(folder / "home")
        self.provider = Provider(self.world, rough)
        self.jobs = {job.name: job for job in jobs()}
        self.engine = Native(self.home, self.provider, {j.goal: j for j in self.jobs.values()})
        self.engines: dict[str, Engine] = {"native": self.engine}
        self.ids: dict[str, str] = {}
        self.asked: list[tuple[float, str]] = []  # what the person found waiting for them
        self.person_events: list[tuple[str, float, str]] = []  # name, when, work that must follow
        self.replies: dict[str, float | None] = {}  # seconds to the first words of each reply
        self._sent: dict[str, tuple[str, float]] = {}  # the chat and time of each message
        self._dead: list[SkipLoop] = []
        self._replies: list[asyncio.Task[None]] = []
        self._chats: list[str] = []
        self._plan = self._outside(seed)

    @property
    def now(self) -> float:
        return self.loop.time()

    def _outside(self, seed: int) -> list[tuple[float, str, Any]]:
        plan: list[tuple[float, str, Any]] = []
        for event in self.world.events:
            plan.append((event.at, "happen", event))
            if event.ends is not None:
                plan.append((event.ends, "ended", event))
        plan += [(job.at, "create", job) for job in self.jobs.values()]
        plan += [(at, "write", n) for n, at in enumerate(chat_times(seed), 1)]
        plan += [(at, "look", None) for at in PERSON_LOOKS]
        return sorted((p for p in plan if p[0] < self.until), key=lambda p: p[0])

    # --- Living through it ------------------------------------------------------------------------

    def live(self) -> None:
        with clock.use(lambda: MIDNIGHT + timedelta(seconds=self.now)):
            if self.rough and self.until > RESTARTED[1]:
                self._run(self._up(RESTARTED[0]))
                self._run(self._outside_only(RESTARTED[1]))
            if self.rough and self.until > KILLED[1]:
                self._run(self._up(KILLED[0], killed=True))
                # The process is gone: nothing in its loop goes on or cleans up.
                self._dead.append(self.loop)
                self.loop = SkipLoop(self.now)
                self._run(self._outside_only(KILLED[1]))
            self._run(self._up(self.until))
            self.world.refresh()

    def _run(self, part: Coroutine[Any, Any, None]) -> None:
        self.loop.run_until_complete(part)

    async def _up(self, until: float, *, killed: bool = False) -> None:
        stop = asyncio.Event()
        serving = asyncio.create_task(tick.serve(self.home, self.engines, stop))
        await self._outside_only(until)
        if killed:
            return
        stop.set()
        await serving
        await asyncio.gather(*self._replies)

    async def _outside_only(self, until: float) -> None:
        while self._plan and self._plan[0][0] < until:
            at, what, about = self._plan.pop(0)
            await asyncio.sleep(max(0.0, at - self.now))
            self._do(what, about)
        await asyncio.sleep(max(0.0, until - self.now))

    def _do(self, what: str, about: Any) -> None:
        match what:
            case "happen":
                self.world.happen(about)
            case "ended":
                self.world.ended(about)
            case "create":
                self._create(about)
            case "write":
                self._replies.append(asyncio.ensure_future(self._write(about)))
            case "look":
                self._look()

    def _create(self, job: Job) -> None:
        check = FileCheck(path=job.path, contains=job.contains) if job.path else PersonCheck()
        self.ids[job.name] = tasks.create(
            self.home,
            self.home.owner,
            job.goal,
            self.world.path(job.folder),
            engine="native",
            access="workspace_write",
            contract=Contract(checks=[check]),
            rule=job.rule,
        )
        if job.look is not None:
            watches.set_watch(self.home, self.home.owner, self.ids[job.name], job.look)
        if job.rule is None:
            self.person_events.append((f"task: {job.name}", self.now, job.name))

    async def _write(self, number: int) -> None:
        if len(self._chats) < 2:
            reports = self.world.path("reports")
            self._chats.append(
                chat.create_chat(self.home, self.home.owner, reports, engine="native")
            )
        chat_id = self._chats[number % len(self._chats)]
        began, first = self.now, None
        question = f"Question {number}: what do the numbers of the last days say?"
        self.replies[f"message {number}"] = None
        self._sent[f"message {number}"] = (chat_id, self.now)
        async for event in chat.send(self.home, self.engines, self.home.owner, chat_id, question):
            if first is None and isinstance(event, TextDelta):
                first = self.now - began
            if isinstance(event, Finished) and event.status == "ok" and first is not None:
                self.replies[f"message {number}"] = round(first)

    def _look(self) -> None:
        """The person opens the page and deals with everything that waits for them."""
        owner = self.home.owner
        for task in tasks.list_(self.home, owner, open_only=True):
            if task.status != "waiting_on" or task.waiting_kind != "person":
                continue
            work = next(n for n, j in self.jobs.items() if j.goal == task.goal)
            self.asked.append((self.now, work))
            if any(isinstance(c, PersonCheck) for c in task.contract.checks):
                tasks.confirm_done(self.home, owner, task.id, yes=True)
            else:
                self.person_events.append((f"answer: {work}", self.now, work))
                tasks.answer(self.home, owner, task.id, "Yes. Please go on.")

    def close(self) -> None:
        """Ends the killed loops too, but only now, when everything has been counted."""
        for loop in [*self._dead, self.loop]:
            left = asyncio.all_tasks(loop)
            for task in left:
                task.cancel()
            if left:
                loop.run_until_complete(asyncio.gather(*left, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_default_executor())
            loop.close()
        self.home.db.close()

    # --- Counting ---------------------------------------------------------------------------------

    def count(self) -> dict[str, Any]:
        answered = [r for r in self.provider.requests if not r.refused]
        per_run = Counter(r.run for r in answered)
        rows: dict[str, dict[str, int]] = {}
        for run in self.provider.runs:
            row = rows.setdefault(
                run.work, dict.fromkeys(("runs", "needless", "no_answer", "calls", "input"), 0)
            )
            row["runs"] += 1
            row["calls"] += per_run[run.number]
            row["input"] += sum(r.input for r in answered if r.run == run.number)
            if not per_run[run.number]:
                row["no_answer"] += 1
            elif not run.wanted:
                row["needless"] += 1
        needless = {r.number for r in self.provider.runs if not r.wanted}
        first: dict[int, int] = {}
        for r in answered:
            first.setdefault(r.run, r.messages)
        grown = sum(r.messages - first[r.run] for r in answered)
        return {
            "calls": len(answered),
            "refused_requests": len(self.provider.requests) - len(answered),
            "input": sum(r.input for r in answered),
            "system": sum(r.system for r in answered),
            "tools": sum(r.tools for r in answered),
            "output": sum(r.output for r in answered),
            "needless_input": sum(r.input for r in answered if r.run in needless),
            "claude_estimate": len(answered) * CLAUDE_REQUEST + grown,
            "codex_estimate": len(answered) * CODEX_REQUEST + grown,
            "work": rows,
            "matter": self._matter(),
            "person": self._answered(),
            "did_not_matter": sum(not e.matters and e.at < self.until for e in self.world.events),
            "replies": self._replied(),
            "replies_late": sum(v is None for v in self.replies.values())
            - sum(v is None for v in self._replied().values()),
            "person_asked": [work for _, work in self.asked],
            "probes": self.engine.probes,
            "tasks": self._tasks(),
            "database": self._database(),
        }

    def _replied(self) -> dict[str, float | None]:
        """With the answers that came later by themselves, up to when they were complete."""
        found = dict(self.replies)
        for name, (chat_id, sent) in self._sent.items():
            if found[name] is not None:
                continue
            for message in chat.messages(self.home, self.home.owner, chat_id):
                at = (message.created_at - MIDNIGHT).total_seconds()
                if message.role == "agent" and at > sent:
                    found[name] = round(at - sent)
                    break
        return found

    def _matter(self) -> dict[str, float | None]:
        """Seconds from each event that matters to the action, or None if there was none."""
        return {
            e.name: round(self.world.handled[e.name] - e.at)
            if e.name in self.world.handled
            else None
            for e in self.world.events
            if e.matters and e.at < self.until
        }

    def _answered(self) -> dict[str, float | None]:
        """Seconds from what the person did to the first answered request of that work."""
        work = {r.number: r.work for r in self.provider.runs}
        found: dict[str, float | None] = {}
        for name, at, follows in self.person_events:
            later = (
                r.at
                for r in self.provider.requests
                if not r.refused and r.at >= at and work[r.run] == follows
            )
            found[name] = next((round(moment - at) for moment in later), None)
        return found

    def _tasks(self) -> dict[str, Any]:
        conn = self.home.db.read()
        lost = conn.execute(
            "SELECT count(*) FROM tasks t LEFT JOIN wakes w ON w.id = t.next_wake_id"
            " WHERE t.status IN ('running','waiting_wake','waiting_on')"
            " AND w.status IS NOT 'pending'"
        ).fetchone()[0]
        skipped = conn.execute(
            "SELECT count(*) FROM events WHERE type = 'occurrence_skipped'"
        ).fetchone()[0]
        ended: dict[str, str] = {}
        for name, job in self.jobs.items():
            if job.rule is None and name in self.ids:
                ended[name] = tasks.get(self.home, self.home.owner, self.ids[name]).status
        stuck = []
        for name, job in self.jobs.items():
            if job.rule is None or name not in self.ids:
                continue
            row = conn.execute(
                "SELECT w.due_at FROM tasks t JOIN wakes w ON w.id = t.next_wake_id"
                " WHERE t.parent_id = ?",
                (self.ids[name],),
            ).fetchone()
            if row is not None:
                stuck.append(f"{name} until {row['due_at'][:16]}Z")
        return {"lost": lost, "one_off": ended, "looks_skipped": skipped, "stuck": stuck}

    def _database(self) -> dict[str, int]:
        conn = self.home.db.read()
        pages, size = (
            conn.execute(f"PRAGMA {name}").fetchone()[0] for name in ("page_count", "page_size")
        )
        rows = {
            name: conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for name in ("tasks", "wakes", "runs", "proofs", "events")
        }
        sessions = [p.stat().st_size for p in (self.home.path / "sessions").rglob("*.jsonl")]
        return {"bytes": pages * size, "session_bytes": sum(sessions), **rows}


def simulate(*, rough: bool, seed: int = SEED, until: float = DAY) -> dict[str, Any]:
    before = os.environ.get(_KEY)
    os.environ[_KEY] = "not-a-real-key-0000"
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            day = Day(Path(folder), rough=rough, seed=seed, until=until)
            empty = day._database()["bytes"]
            try:
                day.live()
                found = day.count()
                found["database"]["bytes_empty"] = empty
                return found
            finally:
                day.close()
    finally:
        if before is None:
            del os.environ[_KEY]
        else:
            os.environ[_KEY] = before


# --- Reporting ------------------------------------------------------------------------------------


def report(stored: list[dict[str, Any]]) -> str:
    """Raw counts, one column for each design and day."""
    columns = [(f"{s['name']}, {day}", s["days"][day]) for s in stored for day in DAYS]

    def table(head: str, lines: list[tuple[str, list[str]]]) -> str:
        names = [head, *(name for name, _ in columns)]
        out = [
            names,
            ["---", *["---:"] * len(columns)],
            *([label, *cells] for label, cells in lines),
        ]
        return "\n".join(f"| {' | '.join(row)} |" for row in out)

    def line(label: str, of: Any) -> tuple[str, list[str]]:
        return label, [f"{v:,}" if isinstance(v := of(c), int) else str(v) for _, c in columns]

    def total(key: str) -> Any:
        return lambda c: sum(row[key] for row in c["work"].values())

    works = list(dict.fromkeys(work for _, c in columns for work in c["work"]))

    def of_work(work: str) -> Any:
        def cell(c: dict[str, Any]) -> str:
            row = c["work"].get(work)
            if row is None:
                return "-"
            return f"{row['runs']} / {row['needless']} / {row['no_answer']} / {row['input']:,}"

        return cell

    main = [
        line("Model calls", lambda c: c["calls"]),
        line("Requests that the provider refused", lambda c: c["refused_requests"]),
        line("Input tokens, native", lambda c: c["input"]),
        line("of these: system text and tool list", lambda c: c["system"] + c["tools"]),
        line("of these: in needless runs", lambda c: c["needless_input"]),
        line("Output tokens, native", lambda c: c["output"]),
        line("Input tokens, Claude Code (estimate)", lambda c: _about(c["claude_estimate"])),
        line("Input tokens, Codex (estimate)", lambda c: _about(c["codex_estimate"])),
        line("Runs", total("runs")),
        line("Needless runs: nothing to do", total("needless")),
        line("Runs without any answer from the provider", total("no_answer")),
        line("Events that mattered", lambda c: len(c["matter"])),
        line("of these missed by midnight", lambda c: _none(c["matter"])),
        line("Event to action, median of the others", lambda c: _minutes(median, c["matter"])),
        line("Event to action, longest of the others", lambda c: _minutes(max, c["matter"])),
        line("Tasks and answers from the person", lambda c: len(c["person"])),
        line("Until a model works on it, longest", lambda c: _minutes(max, c["person"])),
        line("Chat messages", lambda c: len(c["replies"])),
        line("of these never answered", lambda c: _none(c["replies"])),
        line("of these answered later, by itself", lambda c: c.get("replies_late", 0)),
        line("Until the reply starts, longest", lambda c: _minutes(max, c["replies"])),
        line("Times something waited for the person", lambda c: len(c["person_asked"])),
        line("Tasks lost: open, with no next time", lambda c: c["tasks"]["lost"]),
        line("One-off tasks done, of 10", lambda c: _done(c["tasks"]["one_off"])),
        line("Planned looks skipped", lambda c: c["tasks"]["looks_skipped"]),
        line("Standing jobs stuck at midnight", lambda c: len(c["tasks"]["stuck"])),
        line("Engine probes", lambda c: c["probes"]),
        line("Database growth, KB", lambda c: _kb(c, "bytes") - _kb(c, "bytes_empty")),
        line("Session files, KB", lambda c: _kb(c, "session_bytes")),
        line("Event rows", lambda c: c["database"]["events"]),
    ]
    missed = [
        f"- {name}: {', '.join(k for k, v in c['matter'].items() if v is None) or 'nothing'}"
        for name, c in columns
    ]
    return "\n\n".join(
        [
            table("Count", main),
            "Runs / needless / without an answer / input tokens, by kind of work:",
            table("Work", [line(work, of_work(work)) for work in works]),
            "Missed:",
            "\n".join(missed),
        ]
    )


def _about(count: int) -> str:
    return f"about {round(count, -4):,}"


def _none(found: Mapping[str, float | None]) -> int:
    return sum(v is None for v in found.values())


def _minutes(of: Any, found: Mapping[str, float | None]) -> str:
    known = [v for v in found.values() if v is not None]
    return f"{of(known) / 60:.1f} min" if known else "-"


def _done(one_off: Mapping[str, str]) -> int:
    return sum(status == "done" for status in one_off.values())


def _kb(count: Mapping[str, Any], key: str) -> int:
    return round(int(count["database"][key]) / 1024)


def load() -> list[dict[str, Any]]:
    return [json.loads(p.read_text("utf-8")) for p in sorted(RESULTS.glob("day-*.json"))]


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulate a day and count what it costs.")
    parser.add_argument("--name", help="a name for the design that is run, such as `today`")
    parser.add_argument("--code", default="", help="which code this is, if git cannot say")
    parser.add_argument("--report", action="store_true", help="only print what is stored")
    args = parser.parse_args()
    if args.name:
        logging.disable(logging.WARNING)
        began = time.perf_counter()
        days = {day: simulate(rough=day == "rough") for day in DAYS}
        about = {
            "name": args.name,
            "code": args.code or _commit(),
            "decides": decided(),
            "seed": SEED,
            "python": platform.python_version(),
            "system": platform.system(),
            "real_seconds": round(time.perf_counter() - began),
        }
        RESULTS.mkdir(exist_ok=True)
        text = json.dumps({**about, "days": days}, indent=1)
        (RESULTS / f"day-{args.name}.json").write_text(text + "\n", "utf-8", newline="\n")
        print(f"{args.name}: {about['real_seconds']} s of real time\n")
    elif not args.report:
        parser.error("give --name to run the day, or --report")
    print(report(load()))


# The files that decide when a run starts and what follows it, and the day itself.
_DECIDES = (
    "tick",
    "watches",
    "schedules",
    "schedule",
    "life",
    "renewed",
    "contracts",
    "pauses",
    "caps",
)


def decided() -> str:
    """A mark of these files. A stored day with another mark was run on other code."""
    harness = Path(__file__).parent.parent
    core = harness / "src" / "theworker_harness" / "core"
    files = [core / f"{name}.py" for name in _DECIDES]
    mark = hashlib.sha256()
    for path in [*files, harness / "bench" / "day.py", harness / "bench" / "day_world.py"]:
        mark.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return mark.hexdigest()[:16]


def _commit() -> str:
    here = Path(__file__).parent.parent
    said = [
        subprocess.run(["git", *args], cwd=here, capture_output=True, text=True).stdout.strip()
        for args in (("rev-parse", "--short", "HEAD"), ("status", "--porcelain", "--", "src"))
    ]
    return said[0] + (", with changes that are not committed" if said[1] else "")


if __name__ == "__main__":
    main()
