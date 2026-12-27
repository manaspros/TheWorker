"""A cap in dollars that outlives the process. Nothing starts that could take the total over it,
also when two runs use the same file at the same time."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from theworker_harness.core import locks


class Stop(Exception):
    """The text says why nothing more is started."""


class Purse:
    """All in microdollars. `path` holds a line for each start, written before it. What is paid is
    read from there each time, because another run can have written to it."""

    def __init__(self, path: Path, cap: int) -> None:
        self._path, self.cap = path, cap
        self.measured = 0  # starts of this run whose cost was reported

    def _paid(self) -> dict[int, int]:
        """By number. A start that never ended costs its highest."""
        lines = self._path.read_text("utf-8").splitlines() if self._path.exists() else []
        paid = {entry["number"]: entry["microusd"] for entry in map(json.loads, lines)}
        if any(type(amount) is not int or amount < 0 for amount in paid.values()):
            raise Stop(f"{self._path.name} holds an amount that cannot have been paid. Look at it.")
        return paid

    @property
    def spent(self) -> int:
        with self._alone():
            return sum(self._paid().values())

    @property
    def left(self) -> int:
        return max(0, self.cap - self.spent)

    def hold(self, most: int, label: str) -> int:
        with self._alone():
            paid = self._paid()
            spent = sum(paid.values())
            left = max(0, self.cap - spent)
            if most > left:
                raise Stop(
                    f"{label} could cost {usd(most)}, and only {usd(left)} of {usd(self.cap)} is"
                    f" left. Paid so far, in {self._path.name}: {usd(spent)}."
                )
            self._write(len(paid), most, label)
            return len(paid)

    def settle(self, number: int, cost: int | None, label: str) -> None:
        """Without a known cost, the highest stays charged."""
        if cost is not None:
            with self._alone():
                self._write(number, cost, label)
            self.measured += 1

    @contextmanager
    def _alone(self) -> Iterator[None]:
        with locks.held(self._path.with_suffix(".lock"), 30):
            yield

    def _write(self, number: int, microusd: int, label: str) -> None:
        with self._path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"number": number, "microusd": microusd, "label": label}) + "\n")


def usd(microusd: float) -> str:
    return f"${microusd / 1_000_000:.4f}".rstrip("0").rstrip(".")


def agreed(pay: float | None, highest: int) -> bool:
    """Whether the person named an amount that covers the highest cost."""
    return pay is not None and round(pay * 1_000_000) >= highest
