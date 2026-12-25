"""Round 4: what to do when a conversation reaches its limit. The plan is in PROTOCOL-4.md.

uv run python -m bench.round4            offline, scripted, free
uv run python -m bench.round4 --live     Sarvam 105B, under round 4's own spending cap
uv run python -m bench.round4 --pilot 1  development seeds, never counted
uv run python -m bench.round4 --report   tables and the default, from the recorded rows
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import tempfile
import time
from collections import defaultdict
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from theworker_harness.context.messages import Message, ToolCall, message_tokens, to_json
from theworker_harness.context.rewind import ENOUGH
from theworker_harness.context.tools import context_tools
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine, Search
from theworker_harness.native.models import ChatModel, Reply
from theworker_harness.types import (
    Finished,
    Note,
    RunRequest,
    Started,
    TextDelta,
    ToolSpec,
    Usage,
)

from .compare import interval
from .long import DEPENDENT, EDIT, INDEPENDENT, KINDS, build, check
from .run import (
    ANSWER_FORMAT,
    HERE,
    CapReached,
    Metered,
    Purse,
    _keep_ledgers,
    answer_of,
    key_from_dotenv,
    rupees,
    same,
    sarvam,
)

CAP_RS = 29.6  # before tax; Rs 34.93 with 18% GST, under the Rs 35 limit
SPEND_FILE = HERE / "spend-4.jsonl"
ROWS = HERE / "results" / "round-4.jsonl"
LEDGERS = HERE / "results" / "round-4-ledgers"
KEEP, AUTO, CLEAR, SUMMARY = ARMS = ("keep", "auto", "clear", "summary")
RIVALS = (CLEAR, SUMMARY)
LIMIT = 10_000
SEEDS = tuple(range(401, 409))
FEWER_RIGHT = 0.03
OUTPUT = 1_500
AT_ONCE = 3  # the purse holds the most that each call under way could cost
TURNS = {INDEPENDENT: 14, DEPENDENT: 14, EDIT: 80}


def request_key(system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> str:
    asked = [system, [to_json(m) for m in messages], [[t.name, t.description] for t in tools]]
    return hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()


class Shared:
    """Pays for a request once. Below the limit all arms send the same one, so the conversations
    part exactly where their remedies do, and what differs afterwards is due to those."""

    def __init__(self, inner: ChatModel, gate: asyncio.Semaphore | None = None) -> None:
        self._inner = inner
        self._gate = gate or asyncio.Semaphore(1)
        self.known: dict[str, Reply] = {}
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def reply(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> tuple[Reply, bool]:
        key = request_key(system, messages, tools)
        async with self._locks[key]:
            if known := self.known.get(key):
                return known, True
            async with self._gate:
                async for part in self._inner.stream(system, messages, tools):
                    if isinstance(part, Reply):
                        self.known[key] = part
            return self.known[key], False


class Arm:
    """One arm's model. It counts every call as its own, also those that another arm paid for."""

    def __init__(self, shared: Shared, limit: int) -> None:
        self._shared, self._limit = shared, limit
        self.calls: list[Usage] = []
        self.shared = 0
        self.rebuilds = 0
        self.name = "bench"
        self.price = None
        self.priced = False

    async def ask(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> Reply:
        reply, known = await self._shared.reply(system, messages, tools)
        self.calls.append(reply.usage)
        self.shared += known
        return reply

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        yield await self.ask(system, messages, tools)


class AtLimit(Arm):
    """A usual remedy, put between an engine that keeps everything and the model. Its size is
    measured as `auto` measures it, and it acts under the same conditions."""

    def __init__(self, shared: Shared, limit: int) -> None:
        super().__init__(shared, limit)
        self._view: list[Message] = []
        self._seen = 0
        self._ratio = 1.5

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        self._view += messages[self._seen :]
        self._seen = len(messages)
        if self._size(self._view) >= self._limit:
            await self.remedy(system, tools)
        reply = await self.ask(system, self._view, tools)
        counted = reply.usage.input_tokens / sum(map(message_tokens, self._view))
        self._ratio = min(max(counted, 0.75), 2.0)
        yield reply

    def _size(self, view: Sequence[Message]) -> float:
        return self._ratio * sum(map(message_tokens, view))

    async def remedy(self, system: str, tools: Sequence[ToolSpec]) -> None:
        raise NotImplementedError


class Clear(AtLimit):
    """Blanks the oldest tool results, and keeps the newest three. If that leaves the conversation
    more than half full it keeps fewer, but always those that the model has not seen."""

    async def remedy(self, system: str, tools: Sequence[ToolSpec]) -> None:
        for newest in (3, 2, 1, 0):
            view = self._cleared(newest)
            if self._size(view) <= self._limit / 2:
                break
        size = self._size(self._view)
        if size - self._size(view) >= size * ENOUGH:
            self.rebuilds += 1
            self._view = view

    def _cleared(self, newest: int) -> list[Message]:
        places = [(i, j) for i, m in enumerate(self._view[:-1]) for j, _ in enumerate(m.results)]
        old = set(places[: len(places) - newest])
        return [
            replace(
                m,
                results=tuple(
                    replace(r, text="[Old tool result cleared]") if (i, j) in old else r
                    for j, r in enumerate(m.results)
                ),
            )
            for i, m in enumerate(self._view)
        ]


SUMMARISE = """Stop here for a moment. This conversation is about to be replaced by a summary that \
you write now, because it has become too long. Do not call a tool and do not answer the last \
question yet. Write the summary so that the work can go on from it alone. Give:
1. What the person asked for, with every instruction that still holds, word for word.
2. Every question answered so far, with its answer.
3. Every fact found in the files that may be needed again, with exact names, numbers and paths.
4. Every file changed, and how.
5. What is being done right now, what is finished and what is left to do."""


class Summary(AtLimit):
    """The model summarises the conversation. The person's newest message stays word for word, and
    so do the newest steps after it, up to a quarter of the limit."""

    def __init__(self, shared: Shared, limit: int) -> None:
        super().__init__(shared, limit)
        self.wrote: list[str] = []

    async def remedy(self, system: str, tools: Sequence[ToolSpec]) -> None:
        last = max(i for i, m in enumerate(self._view) if m.role == "person")
        start = len(self._view)
        for at in range(len(self._view) - 1, last, -1):
            if self._view[at].role == "agent" and (
                self._size(self._view[at:]) <= self._limit / 4 or at == len(self._view) - 2
            ):
                start = at
        size = self._size(self._view)
        if size - self._size([self._view[last], *self._view[start:]]) < size * ENOUGH:
            return
        asked = [*self._view, Message("person", SUMMARISE)]
        reply = await self.ask(system, asked, tools)
        if not reply.message.text.strip():  # it called a tool after all
            reply = await self.ask(system, asked, ())
        text = (
            "The conversation so far was replaced by this summary:\n\n"
            f"{reply.message.text.strip()}\n\nThe newest message, word for word:\n\n"
            f"{self._person(self._view[last].text)}"
        )
        self._view = [Message("person", text), *self._view[start:]]
        self.rebuilds += 1
        self.wrote.append(reply.message.text.strip())

    @staticmethod
    def _person(text: str) -> str:
        return text.rsplit("The newest message, word for word:\n\n", 1)[-1]


@dataclass
class Row:
    seed: int
    arm: str
    kind: str
    stage: int
    asked: int
    right: int
    expected: str
    given: str
    status: str
    calls: int
    shared: int  # of the calls: those that another arm had already paid for
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    rs: float
    largest_input: int
    rebuilds: int
    seconds: float
    error: str | None


Maker = Callable[[int, str], ChatModel]


async def play(home: Home, folder: Path, arm: str, kind: str, seed: int, model: Arm) -> list[Row]:
    tasks, job = build(folder, seed)
    home.config_file.write_text(f"[context]\nlimit_tokens = {LIMIT}\n", "utf-8")
    offered = [t for t in context_tools(home) if t.name in ("recall", "note")]
    search: Search = "auto" if arm == AUTO else "keep"
    stages = [(s.question, s.answer) for s in tasks[kind].stages] if kind != EDIT else []
    rows: list[Row] = []
    session: str | None = None
    for number, (question, answer) in enumerate(stages or [(job.prompt, "")], 1):
        first, shared, rebuilds = len(model.calls), model.shared, model.rebuilds
        request = RunRequest(
            f"{seed}/{arm}/{kind}/{number}",
            question,
            folder,
            "workspace_write" if kind == EDIT else "read_only",
            session_id=session,
            system="" if kind == EDIT else ANSWER_FORMAT,
            max_turns=TURNS[kind],
            timeout_s=1_800 if kind == EDIT else 400,
        )
        started = time.monotonic()
        finished: Finished | None = None
        async for event in NativeEngine(home, model, offered, search=search).run(request):
            match event:
                case Started(session_id=session_id):
                    session = session_id or session
                case Note(kind="cut"):
                    model.rebuilds += 1
                case Finished():
                    finished = event
        assert finished is not None
        if "CapReached" in (finished.error or ""):
            raise CapReached(finished.error)
        used = model.calls[first:]
        total = Usage(
            sum(u.input_tokens for u in used),
            sum(u.cached_tokens for u in used),
            sum(u.output_tokens for u in used),
        )
        if kind == EDIT:
            points = check(folder, job)
            asked, right = len(points), sum(points.values())
            given = ", ".join(name for name, good in points.items() if not good)
        else:
            given = answer_of(finished.text)
            asked, right = 1, int(finished.status == "ok" and same(given, answer))
        rows.append(
            Row(
                seed,
                arm,
                kind,
                number,
                asked,
                right,
                answer,
                given,
                finished.status,
                len(used),
                model.shared - shared,
                total.input_tokens,
                total.cached_tokens,
                total.output_tokens,
                rupees(total),
                max((u.input_tokens for u in used), default=0),
                model.rebuilds - rebuilds,
                round(time.monotonic() - started, 1),
                finished.error,
            )
        )
        if session is None:
            break
    return rows


def keep_summaries(model: Arm, name: Path) -> None:
    if isinstance(model, Summary):
        texts = json.dumps(model.wrote, ensure_ascii=False, indent=1)
        name.with_name(f"{name.name}.summaries.json").write_text(texts, "utf-8")


async def play_all(
    make: Maker,
    purse: Purse | None,
    seeds: Sequence[int],
    *,
    kinds: Sequence[str] = KINDS,
    arms: Sequence[str] = ARMS,
    ledgers: Path | None = None,
    at_once: int = AT_ONCE,
    on_rows: Callable[[list[Row]], None] = lambda _rows: None,
) -> tuple[list[Row], str | None]:
    """Seed after seed, so that a stop by the cap leaves whole seeds behind."""
    rows: list[Row] = []
    gate = asyncio.Semaphore(at_once)
    kinds_of_arm: dict[str, type[Arm]] = {CLEAR: Clear, SUMMARY: Summary}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:

        async def one(shared: Shared, arm: str, kind: str, seed: int) -> list[Row]:
            here = Path(place) / f"{seed}-{kind}-{arm}"
            folder = here / "work"
            folder.mkdir(parents=True)
            home = Home.open(here / "home")
            model = kinds_of_arm.get(arm, Arm)(shared, LIMIT)
            done = await play(home, folder, arm, kind, seed, model)
            home.db.close()
            if ledgers is not None:
                _keep_ledgers(home, ledgers / f"{seed}-{arm}-{kind}")
                keep_summaries(model, ledgers / f"{seed}-{arm}-{kind}")
            return done

        for seed in seeds:
            jobs = []
            for kind in kinds:
                label = f"round 4/{seed}/{kind}"
                shared = Shared(Metered(make(seed, kind), label, purse, OUTPUT), gate)
                jobs += [one(shared, arm, kind, seed) for arm in arms]
            results = await asyncio.gather(*jobs, return_exceptions=True)
            for result in results:
                if isinstance(result, CapReached):
                    return rows, f"seed {seed}: {result}"
                if isinstance(result, BaseException):
                    raise result
            done = [row for result in results if isinstance(result, list) for row in result]
            on_rows(done)
            rows += done
    return rows, None


class Acting:
    """Plays offline: it knows where each answer is, reads that file, and answers. It decides by
    the newest messages alone, so it goes on after any remedy. It tests the plumbing only."""

    name = "acting"
    priced = False

    def __init__(self, seed: int, kind: str) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tasks, self._job = build(Path(folder), seed)
        self._stages = {s.question: s for s in tasks[kind].stages} if kind != EDIT else {}

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        did = messages[-2].calls[0] if messages[-1].role == "tools" else None
        asked = next(m.text for m in reversed(messages) if m.role == "person")
        if asked == SUMMARISE:
            step: ToolCall | str = "All that matters."
        elif self._stages:
            stage = next(s for q, s in self._stages.items() if asked.endswith(q))
            read = {"path": stage.path or "docs/services.md"}
            step = f"ANSWER: {stage.answer}" if did else ToolCall("r", "read_file", read)
        else:
            step = self._edit(did)
        message = (
            Message("agent", step) if isinstance(step, str) else Message("agent", calls=(step,))
        )
        size = sum(map(message_tokens, messages)) + 1_000
        yield Reply(message, "end", Usage(size, size // 2, message_tokens(message)))

    def _edit(self, did: ToolCall | None) -> ToolCall | str:
        names = list(self._job.expected)
        if did is None:
            return ToolCall("r", "read_file", {"path": f"services/{names[0]}/handlers.py"})
        if did.name == "write_file":
            return "Done."
        name = did.input["path"].split("/")[1]
        wanted = self._job.expected[name]
        if did.name == "read_file":
            old = 'UPLOAD_ROWS = LIMITS["bulk"]\n'
            new = f'REJECT_CODE = "{wanted["REJECT_CODE"]}"\n'
            new += f"COLLECT_LIMIT = {wanted['COLLECT_LIMIT']}\n"
            path = f"services/{name}/config.py"
            return ToolCall("e", "edit_file", {"path": path, "old": old, "new": old + new})
        if name != names[-1]:
            path = f"services/{names[names.index(name) + 1]}/handlers.py"
            return ToolCall("r", "read_file", {"path": path})
        lines = [
            f"{n}: {w['REJECT_CODE']}, {w['COLLECT_LIMIT']}, {w['PAGE_SIZE']}"
            for n, w in self._job.expected.items()
        ]
        text = "\n".join([*lines, f"total: {self._job.total}"])
        return ToolCall("w", "write_file", {"path": "docs/moved.md", "text": text})


@dataclass(frozen=True)
class Verdict:
    default: str
    lines: tuple[str, ...]


def judge(rows: Sequence[Row]) -> Verdict:
    """The rule of PROTOCOL-4.md."""
    right = {a: sum(r.right for r in rows if r.arm == a) for a in ARMS}
    cost = {a: sum(r.rs for r in rows if r.arm == a) for a in ARMS}
    asked = sum(r.asked for r in rows if r.arm == AUTO)
    margin = int(asked * FEWER_RIGHT)
    better = max(RIVALS, key=lambda a: (right[a], -cost[a]))
    good = asked > 0 and right[AUTO] >= right[better] - margin
    cheap = cost[AUTO] <= cost[better]
    return Verdict(
        AUTO if good and cheap else KEEP,
        (
            f"the better rival is {better}, with {right[better]} of {asked} right",
            f"auto has {right[AUTO]} right (may be {margin} fewer: {'yes' if good else 'no'})",
            f"auto cost Rs {cost[AUTO]:.3f} against {cost[better]:.3f}"
            f" (no higher: {'yes' if cheap else 'no'})",
            f"behind the ceiling, keep without a limit: {right[KEEP] - right[AUTO]} answers of"
            f" {asked}, Rs {cost[AUTO] - cost[KEEP]:+.3f}",
        ),
    )


def table(rows: Sequence[Row]) -> str:
    lines = [
        "| Conversations | Arm | Right | Calls | Input tokens | of which cached | Output"
        " | Largest call | Rebuilds | Cost, Rs |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for kind in (*KINDS, "**all**"):
        for arm in ARMS:
            some = [r for r in rows if r.arm == arm and kind in (r.kind, "**all**")]
            if some:
                lines.append(
                    f"| {kind} | {arm} | {sum(r.right for r in some)}/{sum(r.asked for r in some)}"
                    f" | {sum(r.calls for r in some)} | {sum(r.input_tokens for r in some):,}"
                    f" | {sum(r.cached_tokens for r in some):,}"
                    f" | {sum(r.output_tokens for r in some):,}"
                    f" | {max(r.largest_input for r in some):,}"
                    f" | {sum(r.rebuilds for r in some)} | {sum(r.rs for r in some):.3f} |"
                )
    return "\n".join(lines)


def report(rows: Sequence[Row]) -> str:
    talks: dict[tuple[int, str], dict[str, list[Row]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        talks[row.seed, row.kind][row.arm].append(row)
    out = [table(rows), "\n## auto less each other arm, mean for one conversation\n"]
    out += ["| Less | Right | Cost, Rs |", "|---|---|---|"]
    for other in (KEEP, *RIVALS):
        cells = []
        for of, form in ((lambda r: r.right, "{:+.2f}"), (lambda r: r.rs, "{:+.3f}")):
            values = [
                sum(map(of, arms[AUTO])) - sum(map(of, arms[other]))
                for arms in talks.values()
                if arms[AUTO] and arms[other]
            ]
            if values:
                low, high = map(form.format, interval(values))
                cells.append(f"{form.format(sum(values) / len(values))} ({low} to {high})")
        out.append(f"| {other} | " + " | ".join(cells) + " |")
    out += ["\n## Each conversation: right, cost in Rs, rebuilds\n"]
    out += [f"| Seed | Kind | {' | '.join(ARMS)} |", "|---|---|" + "---|" * len(ARMS)]
    for (seed, kind), arms in sorted(talks.items()):
        cells = [
            f"{sum(r.right for r in arms[a])}/{sum(r.asked for r in arms[a])},"
            f" {sum(r.rs for r in arms[a]):.2f}, {sum(r.rebuilds for r in arms[a])}"
            for a in ARMS
        ]
        out.append(f"| {seed} | {kind} | {' | '.join(cells)} |")
    verdict = judge(rows)
    out += ["\n## The rule\n", *(f"- {line}" for line in verdict.lines)]
    out += [f"\nThe default is: {verdict.default}", "\n## What was wrong\n"]
    out += [
        f"- {r.seed}/{r.arm}/{r.kind}/{r.stage}: "
        + (f"wrong: {r.given}" if r.kind == EDIT else f"wanted {r.expected!r}, got {r.given!r}")
        + f" ({r.error or r.status})"
        for r in rows
        if r.right < r.asked
    ]
    return "\n".join(out)


def keep_rows(rows: Sequence[Row], path: Path = ROWS) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as file:
        for row in rows:
            file.write(json.dumps(asdict(row), ensure_ascii=False) + "\n")


def load(path: Path) -> list[Row]:
    return [Row(**json.loads(line)) for line in path.read_text("utf-8").splitlines()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--pilot", type=int, nargs="+", default=[])
    parser.add_argument("--kinds", nargs="+", choices=KINDS, default=list(KINDS))
    parser.add_argument("--into", type=Path, help="where a pilot leaves its rows and ledgers")
    args = parser.parse_args()
    if args.report:
        print(report(load(ROWS)))
        return
    if not args.live and not args.pilot:
        rows, _ = asyncio.run(play_all(Acting, None, SEEDS[:1], kinds=args.kinds))
        print(report(rows))
        return
    if args.live and ROWS.exists():
        parser.error(f"{ROWS} exists. A live run is not repeated over its own results.")
    if set(args.pilot) & set(SEEDS):
        parser.error("A pilot must not use the seeds of the live run.")
    key_from_dotenv()
    purse, model = Purse(SPEND_FILE, CAP_RS), sarvam(OUTPUT)
    into = None if args.live else args.into
    out, ledgers = (ROWS, LEDGERS) if args.live else (into and into / "rows.jsonl", into)

    def keep(rows: list[Row]) -> None:
        if out is not None:
            keep_rows(rows, out)

    seeds = SEEDS if args.live else args.pilot
    kinds = KINDS if args.live else args.kinds
    rows, stopped = asyncio.run(
        play_all(
            lambda _seed, _kind: model, purse, seeds, kinds=kinds, ledgers=ledgers, on_rows=keep
        )
    )
    print(report(rows))
    if stopped:
        print(f"\nStopped by the spending cap in {stopped}. That seed is left out.")
    print(f"\nSpent on every live call of round 4: Rs {purse.spent:.3f} of Rs {CAP_RS} before tax")


if __name__ == "__main__":
    main()
