"""Round 2: `keep` against the repaired `cut`. The plan and the rule are in PROTOCOL-2.md.

uv run python -m bench.round2           offline, scripted, free
uv run python -m bench.round2 --live    Sarvam 105B, under round 2's own spending cap
uv run python -m bench.round2 --report  tables and the default, from the recorded rows
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import NamedTuple

from theworker_harness.context.ledger import Session
from theworker_harness.context.messages import from_json, message_tokens, tokens
from theworker_harness.native.models import ChatModel

from .compare import differences, interval, load
from .run import (
    HERE,
    Maker,
    Purse,
    Row,
    bench,
    key_from_dotenv,
    sarvam,
    scripted,
    table,
)

CAP_RS = 21.0  # before tax; Rs 24.78 with 18% GST, under the Rs 25 limit
SPEND_FILE = HERE / "spend-2.jsonl"
ROWS = HERE / "results" / "round-2.jsonl"
LEDGERS = HERE / "results" / "round-2-ledgers"
ARMS = ("keep", "cut")
LONG = "long-session"
SHORT = (
    "one-setting",
    "one-followed",
    "one-joined",
    "one-hindi",
    "one-absent",
    "chain-queue",
    "chain-error",
    "chain-compare",
)
SEEDS = tuple(range(101, 109))
SHORT_SEEDS = SEEDS[:6]

FEWER_RIGHT = 0.03  # of the questions
SHORT_COST = 1.10
LONG_WINS = 0.75  # of the long sessions
LEAST_LONG = 6


class Verdict(NamedTuple):
    default: str
    lines: tuple[str, ...]


def judge(rows: Sequence[Row]) -> Verdict:
    """The rule of PROTOCOL-2.md."""
    groups = {
        "short": [r for r in rows if r.task != LONG],
        "long": [r for r in rows if r.task == LONG],
    }
    holds, lines = {}, []
    for name, some in groups.items():
        right = {a: sum(r.correct for r in some if r.arm == a) for a in ARMS}
        cost = {a: sum(r.rs for r in some if r.arm == a) for a in ARMS}
        asked = sum(r.arm == "keep" for r in some)
        margin = int(asked * FEWER_RIGHT)
        enough = bool(asked) and right["cut"] >= right["keep"] - margin
        if name == "short":
            cheap = cost["cut"] <= cost["keep"] * SHORT_COST
            wins = ""
        else:
            saved = [d < 0 for d in differences(some, "cut", lambda r: r.rs)]
            cheap = (
                len(saved) >= LEAST_LONG
                and cost["cut"] < cost["keep"]
                and sum(saved) >= LONG_WINS * len(saved)
            )
            wins = f", cheaper in {sum(saved)} of {len(saved)} sessions"
        holds[name] = enough and cheap
        lines.append(
            f"{name}: correct {right['cut']} against {right['keep']} of {asked}"
            f" (may be {margin} fewer: {'yes' if enough else 'no'});"
            f" Rs {cost['cut']:.3f} against {cost['keep']:.3f}{wins}"
            f" ({'yes' if cheap else 'no'}): {'holds' if holds[name] else 'does not hold'}"
        )
    return Verdict("cut" if all(holds.values()) else "keep", tuple(lines))


class Effect(NamedTuple):
    """What happened in one conversation, from its ledger. Tokens are the harness's estimate."""

    cuts: int
    read: int  # tokens of tool results that entered the conversation
    avoided: int  # tokens not sent again because of the cuts, over all later calls


def effect(lines: Sequence[str]) -> Effect:
    entries = [json.loads(line) for line in lines]
    session = Session()
    cuts = read = avoided = gone = late = written = 0
    for at, entry in enumerate(entries):
        if entry["type"] == "cut":
            pair = [from_json(e["message"]) for e in entries[at + 1 : at + 3]]
            removed = sum(map(message_tokens, session.view[entry["to"] :]))
            saved = removed - sum(map(message_tokens, pair))
            cuts += 1
            written = 2  # the next two messages are the harness's, not the model's
            if entry["findings"]:
                gone += saved
            else:
                late = saved  # `after`: the model has already given the answer that follows
        elif entry["type"] == "message":
            message = from_json(entry["message"])
            if written:
                written -= 1
            elif message.role == "agent":
                avoided += gone  # this call was sent without the text cut before it
                gone, late = gone + late, 0
            elif message.role == "tools":
                read += sum(tokens(r.text) for r in message.results)
        session._apply(entry)  # replays the ledger without a file
    return Effect(cuts, read, avoided)


def effects(folder: Path) -> dict[tuple[str, str, str], Effect]:
    """By seed, arm and task."""
    out = {}
    for path in sorted(folder.glob("*.jsonl.gz")):
        seed, arm, task = path.name.removesuffix(".jsonl.gz").split("-", 2)
        out[seed, arm, task] = effect(gzip.decompress(path.read_bytes()).decode().splitlines())
    return out


def report(rows: Sequence[Row], ledgers: Path) -> str:
    out: list[str] = []
    found = effects(ledgers)
    for name, some in (
        ("Short: one and five questions", [r for r in rows if r.task != LONG]),
        ("Long: twelve questions", [r for r in rows if r.task == LONG]),
    ):
        if not some:
            continue
        out += [f"\n## {name}\n", table(some), ""]
        for what, of, form in (
            ("input tokens", lambda r: r.input_tokens, "{:+,.0f}"),
            ("cost, Rs", lambda r: r.rs, "{:+.3f}"),
            ("correct", lambda r: r.correct, "{:+.2f}"),
        ):
            values = differences(some, "cut", of)
            low, high = interval(values)
            mean = form.format(sum(values) / len(values))
            out.append(
                f"- cut less keep, mean per conversation, {what}: {mean}"
                f" ({form.format(low)} to {form.format(high)}, {len(values)} conversations)"
            )
        for arm in ARMS:
            wanted = {(str(r.repeat), r.arm, r.task) for r in some if r.arm == arm}
            here = [e for key, e in found.items() if key in wanted]
            out.append(
                f"- {arm}: {sum(e.cuts for e in here)} cuts in"
                f" {sum(e.cuts > 0 for e in here)} of {len(here)} conversations;"
                f" about {sum(e.read for e in here):,} tokens of tool results came in;"
                f" about {sum(e.avoided for e in here):,} tokens were not sent again"
                " because of cuts"
            )
    long = [r for r in rows if r.task == LONG]
    out += ["\n## Each long session\n", "| Seed | Arm | Correct | Input tokens | Cost, Rs | Cuts |"]
    out.append("|---|---|---|---|---|---|")
    for seed in sorted({r.repeat for r in long}):
        for arm in ARMS:
            some = [r for r in long if r.repeat == seed and r.arm == arm]
            out.append(
                f"| {seed} | {arm} | {sum(r.correct for r in some)}/{len(some)}"
                f" | {sum(r.input_tokens for r in some):,} | {sum(r.rs for r in some):.3f}"
                f" | {sum(r.cuts for r in some)} |"
            )
    verdict = judge(rows)
    out += ["\n## The rule\n", *(f"- {line}" for line in verdict.lines)]
    out += [f"\nThe default is: {verdict.default}", "\nWrong answers:"]
    out += [
        f"- {r.repeat}/{r.arm}/{r.task}/{r.stage}: wanted {r.expected!r}, got {r.given!r}"
        f" ({r.error or r.status})"
        for r in rows
        if not r.correct
    ]
    return "\n".join(out)


async def play_all(
    make: Maker,
    purse: Purse | None,
    ledgers: Path,
    on_rows: Callable[[list[Row]], None],
    seeds: Sequence[int] = SEEDS,
) -> tuple[list[Row], str | None]:
    """Seed after seed, so that a stop by the cap leaves whole seeds behind."""
    rows: list[Row] = []
    for seed in seeds:
        done, stopped = await bench(
            [seed],
            make,
            purse,
            together=3 if purse else 1,
            arms=ARMS,
            only=[LONG, *SHORT] if seed in SHORT_SEEDS else [LONG],
            plain=True,
            ledgers=ledgers,
            on_rows=on_rows,
        )
        if stopped:
            return rows, stopped
        rows += done
    return rows, None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if args.report:
        print(report(load(ROWS), LEDGERS))
        return
    if not args.live:
        with tempfile.TemporaryDirectory() as folder:
            ledgers = Path(folder)
            rows, _ = asyncio.run(play_all(scripted, None, ledgers, lambda _: None, SEEDS[:1]))
            print(report(rows, ledgers))
        return
    if ROWS.exists():
        parser.error(f"{ROWS} exists. A live run is not repeated over its own results.")
    key_from_dotenv()
    purse, model = Purse(SPEND_FILE, CAP_RS), sarvam(1_500)

    def make(_arm: str, _stage: object) -> ChatModel:
        return model

    def keep(rows: list[Row]) -> None:
        with ROWS.open("a", encoding="utf-8", newline="\n") as file:
            for row in rows:
                file.write(json.dumps(asdict(row), ensure_ascii=False) + "\n")

    rows, stopped = asyncio.run(play_all(make, purse, LEDGERS, keep))
    print(report(rows, LEDGERS))
    if stopped:
        print(f"\nStopped by the spending cap in {stopped}. That seed is left out.")
    print(f"\nSpent on every live call of round 2: Rs {purse.spent:.3f} of Rs {CAP_RS} before tax")


if __name__ == "__main__":
    main()
