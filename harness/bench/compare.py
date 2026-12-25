"""Reads a results file: the table, the differences to `keep`, and the rule of PROTOCOL.md.

uv run python -m bench.compare results/live.jsonl
"""

from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path

from .run import HERE, Row, table

MARGIN = 3  # correct answers, from PROTOCOL.md


def load(path: Path) -> list[Row]:
    return [Row(**json.loads(line)) for line in path.read_text("utf-8").splitlines()]


def interval(values: Sequence[float], rounds: int = 10_000) -> tuple[float, float]:
    """95% bootstrap interval of the mean of paired differences."""
    rng = random.Random(0)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(rounds))
    return means[int(rounds * 0.025)], means[int(rounds * 0.975)]


def differences(rows: Sequence[Row], arm: str, of: Callable[[Row], float]) -> list[float]:
    """One value for each conversation: the arm less `keep`."""
    sums: dict[tuple[int, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for row in rows:
        sums[row.repeat, row.task][row.arm] += of(row)
    return [both[arm] - both["keep"] for both in sums.values() if {arm, "keep"} <= set(both)]


def choose(rows: Sequence[Row]) -> str:
    right = {a: sum(r.correct for r in rows if r.arm == a) for a in ("keep", "find", "cut")}
    cost = {a: sum(r.rs for r in rows if r.arm == a) for a in right}
    passing = [
        a for a in ("find", "cut") if right[a] >= right["keep"] - MARGIN and cost[a] < cost["keep"]
    ]
    if len(passing) == 2 and abs(right["find"] - right["cut"]) <= MARGIN:
        return min(passing, key=lambda a: cost[a])
    return max(passing, key=lambda a: right[a], default="keep")


def main() -> None:
    rows = load(HERE / sys.argv[1])
    print(table(rows))
    print("\n| Arm less `keep`, per conversation | Input tokens | Cost, Rs | Correct |")
    print("|---|---|---|---|")
    for arm in dict.fromkeys(r.arm for r in sorted(rows, key=lambda r: r.arm)):
        if arm == "keep":
            continue
        cells = []
        for of, form in (
            (lambda r: r.input_tokens, "{:+,.0f}"),
            (lambda r: r.rs, "{:+.3f}"),
            (lambda r: r.correct, "{:+.2f}"),
        ):
            values = differences(rows, arm, of)
            low, high = interval(values)
            mean = sum(values) / len(values)
            cells.append(
                " ".join([form.format(mean), "(", form.format(low), "to", form.format(high), ")"])
            )
        print(f"| {arm} | " + " | ".join(cells).replace("( ", "(").replace(" )", ")") + " |")
    print(f"\nBy the rule in PROTOCOL.md the default is: {choose(rows)}")
    print("\nWrong answers:")
    for r in rows:
        if not r.correct:
            what = f"wanted {r.expected!r}, got {r.given!r}"
            print(f"- {r.repeat}/{r.arm}/{r.task}/{r.stage}: {what} ({r.error or r.status})")


if __name__ == "__main__":
    main()
