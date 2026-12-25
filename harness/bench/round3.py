"""Round 3, the last: `keep` against `after`. The plan and the rule are in PROTOCOL-3.md.

uv run python -m bench.round3           offline, scripted, free
uv run python -m bench.round3 --live    Sarvam 105B, under round 3's own spending cap
uv run python -m bench.round3 --pilot   one dependent session on a seed that is not counted
uv run python -m bench.round3 --report  tables and the default, from the recorded rows
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path

from theworker_harness.native.models import ChatModel

from .compare import differences, interval, load
from .round2 import LONG, SHORT, Verdict, effects
from .run import HERE, Maker, Purse, Row, bench, key_from_dotenv, sarvam, scripted, table

CAP_RS = 21.0  # before tax; Rs 24.78 with 18% GST, under the Rs 25 limit
SPEND_FILE = HERE / "spend-3.jsonl"
ROWS = HERE / "results" / "round-3.jsonl"
LEDGERS = HERE / "results" / "round-3-ledgers"
ARMS = ("keep", "after")
DEPENDENT = "long-dependent"
SEEDS = tuple(range(201, 209))
SHORT_SEEDS = SEEDS[:6]
PILOT_SEED = 200
# Both arms get what the product offers with either setting, so their prompts are the same.
OFFERED = dict.fromkeys(ARMS, ("recall", "note"))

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


async def play_all(
    make: Maker,
    purse: Purse | None,
    ledgers: Path,
    on_rows: Callable[[list[Row]], None],
    seeds: Sequence[int] = SEEDS,
    only: Sequence[str] | None = None,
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
            only=only or [LONG, DEPENDENT, *(SHORT if seed in SHORT_SEEDS else ())],
            plain=True,
            dependent=True,
            offered=OFFERED,
            ledgers=ledgers,
            on_rows=on_rows,
        )
        if stopped:
            return rows, stopped
        rows += done
    return rows, None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("--live", "--pilot", "--report"):
        parser.add_argument(name, action="store_true")
    args = parser.parse_args()
    if args.report:
        print(report(load(ROWS), LEDGERS))
        return
    with tempfile.TemporaryDirectory() as folder:
        if not args.live and not args.pilot:
            rows, _ = asyncio.run(play_all(scripted, None, Path(folder), lambda _: None, SEEDS[:1]))
            print(report(rows, Path(folder)))
            return
        if args.live and ROWS.exists():
            parser.error(f"{ROWS} exists. A live run is not repeated over its own results.")
        key_from_dotenv()
        purse, model = Purse(SPEND_FILE, CAP_RS), sarvam(1_500)

        def make(_arm: str, _stage: object) -> ChatModel:
            return model

        def keep(rows: list[Row]) -> None:
            with ROWS.open("a", encoding="utf-8", newline="\n") as file:
                for row in rows:
                    file.write(json.dumps(asdict(row), ensure_ascii=False) + "\n")

        if args.pilot:
            rows, stopped = asyncio.run(
                play_all(make, purse, Path(folder), lambda _: None, [PILOT_SEED], [DEPENDENT])
            )
            print(report(rows, Path(folder)))
        else:
            rows, stopped = asyncio.run(play_all(make, purse, LEDGERS, keep))
            print(report(rows, LEDGERS))
    if stopped:
        print(f"\nStopped by the spending cap in {stopped}. That seed is left out.")
    print(f"\nSpent on every live call of round 3: Rs {purse.spent:.3f} of Rs {CAP_RS} before tax")


if __name__ == "__main__":
    main()
