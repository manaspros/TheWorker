"""A cap in dollars that outlives the process. Nothing starts that could take the total over it."""

from __future__ import annotations

import json
from pathlib import Path


class Stop(Exception):
    """The text says why nothing more is started."""


class Purse:
    """All in microdollars. `path` holds a line for each start, written before it."""

    def __init__(self, path: Path, cap: int) -> None:
        self._path, self.cap = path, cap
        lines = path.read_text("utf-8").splitlines() if path.exists() else []
        self._paid: dict[int, int] = {}  # by number; a start that never ended costs its highest
        for line in lines:
            entry = json.loads(line)
            self._paid[entry["number"]] = entry["microusd"]

    @property
    def spent(self) -> int:
        return sum(self._paid.values())

    @property
    def left(self) -> int:
        return max(0, self.cap - self.spent)

    def hold(self, most: int, label: str) -> int:
        if most > self.left:
            raise Stop(
                f"{label} could cost {usd(most)}, and only {usd(self.left)} of {usd(self.cap)} is"
                f" left. Paid so far, in {self._path.name}: {usd(self.spent)}."
            )
        number = len(self._paid)
        self._write(number, most, label)
        return number

    def settle(self, number: int, cost: int | None, label: str) -> None:
        """Without a known cost, the highest stays charged."""
        if cost is not None:
            self._write(number, cost, label)

    def _write(self, number: int, microusd: int, label: str) -> None:
        self._paid[number] = microusd
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"number": number, "microusd": microusd, "label": label}) + "\n")


def usd(microusd: float) -> str:
    return f"${microusd / 1_000_000:.4f}".rstrip("0").rstrip(".")


def agreed(pay: float | None, highest: int) -> bool:
    """Whether the person named an amount that covers the highest cost."""
    return pay is not None and round(pay * 1_000_000) >= highest
