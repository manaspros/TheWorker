"""HF22: the harder check of stored names (bench/PROTOCOL-MEMORY-3.md)."""

from __future__ import annotations

from bench import memory_names_2 as bench
from bench.memory_world import NAMES, make
from theworker_harness.context.names import stems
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
