"""Round 3, the last: `keep` against `after`. The plan and the rule are in PROTOCOL-3.md.

uv run python -m bench.round3 --report  tables and the default, from the recorded rows

The engine no longer has `after`. To play the round again, take the code of commit 9bf5cb0.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .compare import differences, interval, load
from .round2 import LONG, Verdict, effects
from .run import HERE, Row, table

ROWS = HERE / "results" / "round-3.jsonl"
LEDGERS = HERE / "results" / "round-3-ledgers"
ARMS = ("keep", "after")
DEPENDENT = "long-dependent"

FEWER_RIGHT = 0.03  # of the questions of a group
LEAST_SESSIONS = 6  # of each long kind, finished in both arms

# Rupees for a million fresh, cached and output tokens. The last two are for comparison only.
PRICES = {
    "Sarvam 105B (cached 1/40)": (10.0, 0.25, 25.0),
    "the same, cached at 1/10": (10.0, 1.0, 25.0),
    "the same, no cache": (10.0, 10.0, 25.0),
}


def group(task: str) -> str:
    return {LONG: "long", DEPENDENT: "dependent"}.get(task, "short")


def judge(rows: Sequence[Row]) -> Verdict:
    """The rule of PROTOCOL-3.md."""
    holds, lines = [], []
    for name in ("short", "long", "dependent"):
        some = [r for r in rows if group(r.task) == name]
        right = {a: sum(r.correct for r in some if r.arm == a) for a in ARMS}
        cost = {a: sum(r.rs for r in some if r.arm == a) for a in ARMS}
        asked = sum(r.arm == "keep" for r in some)
        margin = int(asked * FEWER_RIGHT)
        good = bool(asked) and right["after"] >= right["keep"] - margin
        text = f"{name}: correct {right['after']} against {right['keep']} of {asked}"
        text += f" (may be {margin} fewer: {'yes' if good else 'no'})"
        text += f"; Rs {cost['after']:.3f} against {cost['keep']:.3f}"
        if name != "short":
            sessions = differences(some, "after", lambda r: r.rs)
            cheap = len(sessions) >= LEAST_SESSIONS and cost["after"] < cost["keep"]
            text += f" (lower, over at least {LEAST_SESSIONS} sessions: {'yes' if cheap else 'no'})"
            text += f", cheaper in {sum(d < 0 for d in sessions)} of {len(sessions)} sessions"
            good = good and cheap
        holds.append(good)
        lines.append(f"{text}: {'holds' if good else 'does not hold'}")
    return Verdict("after" if all(holds) else "keep", tuple(lines))


def report(rows: Sequence[Row], ledgers: Path) -> str:
    out: list[str] = []
    found = effects(ledgers)
    for name, title in (
        ("short", "Short: one and five questions"),
        ("long", "Long: twelve questions on twelve services"),
        ("dependent", "Dependent: twelve questions along one chain"),
    ):
        some = [r for r in rows if group(r.task) == name]
        if not some:
            continue
        out += [f"\n## {title}\n", table(some), ""]
        for what, of, form in (
            ("input tokens", lambda r: r.input_tokens, "{:+,.0f}"),
            ("cost, Rs", lambda r: r.rs, "{:+.3f}"),
            ("correct", lambda r: r.correct, "{:+.2f}"),
        ):
            values = differences(some, "after", of)
            low, high = interval(values)
            mean = form.format(sum(values) / len(values))
            out.append(
                f"- after less keep, mean per conversation, {what}: {mean}"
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
        out += ["", "| At the price of | keep, Rs | after, Rs |", "|---|---|---|"]
        for label, price in PRICES.items():
            cost = [sum(_cost(r, price) for r in some if r.arm == arm) for arm in ARMS]
            out.append(f"| {label} | {cost[0]:.3f} | {cost[1]:.3f} |")
    out += ["\n## Each long session\n"]
    out += ["| Kind | Seed | Arm | Correct | Input tokens | Largest call | Cost, Rs | Cuts |"]
    out.append("|---|---|---|---|---|---|---|---|")
    for task in (LONG, DEPENDENT):
        for seed in sorted({r.repeat for r in rows if r.task == task}):
            for arm in ARMS:
                some = [r for r in rows if (r.task, r.repeat, r.arm) == (task, seed, arm)]
                out.append(
                    f"| {group(task)} | {seed} | {arm} | {sum(r.correct for r in some)}/{len(some)}"
                    f" | {sum(r.input_tokens for r in some):,}"
                    f" | {max(r.largest_input for r in some):,}"
                    f" | {sum(r.rs for r in some):.3f} | {sum(r.cuts for r in some)} |"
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


def _cost(row: Row, price: tuple[float, float, float]) -> float:
    fresh, cached, output = price
    return (
        (row.input_tokens - row.cached_tokens) * fresh
        + row.cached_tokens * cached
        + row.output_tokens * output
    ) / 1_000_000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="store_true", required=True)
    parser.parse_args()
    print(report(load(ROWS), LEDGERS))


if __name__ == "__main__":
    main()
