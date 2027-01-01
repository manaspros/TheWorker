"""How often the rule of `skills/verdict.py` is wrong, by simulation (bench/PROTOCOL-SKILLS.md).

Every simulated task has its own chance to pass, drawn for it. The skill adds `lift` to it (or
takes it away), and each run passes or fails by chance alone.
"""

from __future__ import annotations

import random
import sys
from collections import Counter

from theworker_harness.skills import verdict

SHAPES = (6, 10, 20, 40)  # pairs
LIFTS = (0.0, 0.2, 0.4, -0.4)
TRIES = 20_000


def measure(pairs: int, lift: float, seed: int, tries: int = TRIES) -> Counter[str]:
    draw = random.Random(seed)  # noqa: S311
    said: Counter[str] = Counter()
    for _ in range(tries):
        found = []
        for _ in range(pairs):
            base = draw.random()
            with_ = min(1.0, max(0.0, base + lift))
            found.append((draw.random() < with_, draw.random() < base))
        said[verdict.verdict(found)] += 1
    return said


def main(seed: int) -> None:
    for level in (0.1, 0.05, 0.025) if seed == 1 else (verdict.LEVEL,):
        verdict.LEVEL = level
        print("level", level, "seed", seed)
        for pairs in SHAPES:
            for lift in LIFTS:
                said = measure(pairs, lift, seed)
                shares = {word: f"{said[word] / TRIES:.3f}" for word in said}
                print(f"  {pairs:>3} pairs, lift {lift:+.1f}: {dict(sorted(shares.items()))}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
