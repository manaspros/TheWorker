"""HF22: the harder check of stored names (bench/PROTOCOL-MEMORY-3.md)."""

from __future__ import annotations

import json
from pathlib import Path

from bench import memory_names_2 as bench
from bench.memory_names import OTHER, SAME
from bench.memory_world import NAMES, make
from theworker_harness.context.names import stems
from theworker_harness.context.records import TOLD_TOKENS
from theworker_harness.context.search import words


def test_HF22_false_pairs_join_two_services_that_are_both_talked_about() -> None:
    false = bench.pairs(999, "only false")
    assert sorted(name for pair in false for name in pair) == sorted(NAMES)
    mixed = bench.pairs(999, "a tenth false")
    wrong = [(one, other) for one, other in mixed if NAMES[one] != other]
    assert (len(mixed), len(wrong)) == (60, 6)
    assert all(other in NAMES and other != one for one, other in wrong)
    for arm, count in (("alone", 0), ("right 50", 30), ("right 100", 60)):
        assert [NAMES[one] == other for one, other in bench.pairs(999, arm)] == [True] * count


def test_HF22_each_sentence_has_a_word_that_stands_in_no_message() -> None:
    world = make(999)
    said = {stem for text in stems([m.text for m in world.messages]) for stem in text}
    for sentence in bench.SENTENCES:
        assert {"{name}", "{attribute}"} <= set(sentence.replace(",", "").replace(".", "").split())
        plain = " ".join(words(sentence.replace("{name}", "").replace("{attribute}", "")))
        (own,) = stems([plain])
        assert set(own) - said, sentence


def test_HF22_both_names_of_a_thing_are_asked_for_in_the_same_sentence() -> None:
    world = make(999)
    one, other = (q for q in world.questions if q.fact == 0)
    first, second = (dict(bench.forms(q, 999))[bench.SENTENCE] for q in (one, other))
    assert first.replace(one.name, NAMES[one.name]) == second


def test_HF22_both_stored_runs_are_published_the_first_failed_and_the_second_holds() -> None:
    results = Path(bench.__file__).parent / "results"
    page = (results.parent / "RESULTS-MEMORY-3.md").read_text("utf-8")
    for name, seeds, holds in (
        ("memory-names-2-before.json", range(14, 24), {"short": True, "sentence": False}),
        ("memory-names-2.json", range(24, 34), {"short": True, "sentence": True}),
    ):
        found = json.loads((results / name).read_text("utf-8"))
        assert found["seeds"] == list(seeds)
        assert found["holds"] == bench.holds(found["rows"]) == holds
        for arms in found["rows"].values():
            for arm, row in arms.items():
                same, other = row[SAME], row[OTHER]
                assert (same["asked"], other["asked"]) == (700, 700)
                assert row["most_tokens"] <= TOLD_TOKENS
                if arm != "alone":
                    lost = f"| {same['right']} | +{same['won']} \u2212{same['lost']} |"
                    assert f"{lost} {other['right']} | +{other['won']}" in page
