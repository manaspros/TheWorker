"""Round 2: `keep` against the repaired `cut`. The plan and the rule are in PROTOCOL-2.md.

uv run python -m bench.round2 --report  tables and the default, from the recorded rows

The engine no longer has `cut`. To play the round again, take the code of commit 9bf5cb0.
"""

from __future__ import annotations

import argparse
import gzip
import json
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from theworker_harness.context.ledger import Session
from theworker_harness.context.messages import from_json, message_tokens, tokens

from .compare import differences, interval, load
from .run import HERE, Row, table

ROWS = HERE / "results" / "round-2.jsonl"
LEDGERS = HERE / "results" / "round-2-ledgers"
ARMS = ("keep", "cut")
LONG = "long-session"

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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="store_true", required=True)
    parser.parse_args()
    print(report(load(ROWS), LEDGERS))


if __name__ == "__main__":
    main()
