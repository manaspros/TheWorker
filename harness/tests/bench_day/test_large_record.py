"""The record of what was said when it is large: a short measurement, and the stored long one."""

from __future__ import annotations

import json
from pathlib import Path

from bench import record
from theworker_harness.context.records import TOLD_TOKENS

STORED = Path(record.__file__).parent / "results" / "record.json"


def test_HF08_a_larger_record_finds_as_much_in_the_same_room(tmp_path: Path) -> None:
    small, large = (record.measure(tmp_path, n) for n in (record.SMALL, 8_000))
    assert small.found >= 0.95 * small.asked
    assert (small.found - large.found) / small.asked <= record.ALLOWED
    assert large.most_tokens <= TOLD_TOKENS


def test_HF08_the_stored_measurement_holds() -> None:
    """A million texts take too long for each test run. `uv run python -m bench.record` makes it
    anew."""
    found = json.loads(STORED.read_text("utf-8"))
    large = record.Size(**found["large"])
    assert (large.texts, large.asked) == (1_000_000, 200)
    assert record.holds(record.Size(**found["small"]), large)
