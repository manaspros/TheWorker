"""HF22: whether other names help the search (bench/PROTOCOL-MEMORY-2.md)."""

from __future__ import annotations

import json
from pathlib import Path

from bench import memory_names, memory_world
from bench.memory_names import BETTER, IMPLIED, OTHER, SAME, WORSE
from theworker_harness.context.records import TOLD_TOKENS

HERE = Path(memory_names.__file__).parent


def test_HF22_the_stored_pairs_have_their_share_and_grow_with_it() -> None:
    before: set[tuple[str, str]] = set()
    for share in memory_names.STORED:
        pairs = memory_names.pairs(999, share)
        assert len(pairs) == round(len(memory_world.NAMES) * share / 100)
        assert all(memory_world.NAMES[name] == other for name, other in pairs)
        assert before <= set(pairs)
        before = set(pairs)
    mixed = memory_names.pairs(999, 50, false=True)
    wrong = [name for name, other in mixed if memory_world.NAMES[name] != other]
    assert len(wrong) == len(mixed) / 10


def test_HF22_after_a_month_stored_names_find_more_and_the_same_name_as_much(
    tmp_path: Path,
) -> None:
    rows = memory_names.summary(memory_names.run(999, tmp_path, month=1))["rows"]
    alone = rows["alone"]
    for arm, row in rows.items():
        assert row["most_tokens"] <= TOLD_TOKENS
        assert row[SAME]["right"] >= alone[SAME]["right"] - 1, arm
    assert rows["stored 80"][OTHER]["right"] > alone[OTHER]["right"]


def test_HF22_in_the_stored_result_stored_names_pass_and_names_from_the_asker_do_not() -> None:
    found = json.loads((HERE / "results" / "memory-names.json").read_text("utf-8"))
    assert found["seeds"] == list(range(4, 14))
    rows = found["rows"]
    for row in rows.values():
        assert (row[SAME]["asked"], row[OTHER]["asked"], row[IMPLIED]["asked"]) == (700, 700, 300)
        assert row["most_tokens"] <= TOLD_TOKENS
    assert memory_names.holds(rows)
    assert found["holds"] == {"asker": False, "stored": True}
    # The asker's names helped enough, and cost too much where the asked name was right.
    assert rows["asker 60"][OTHER]["points"][0] >= BETTER
    assert all(rows[f"asker {share}"][SAME]["points"][1] <= WORSE for share in (0, 30, 60, 90))
