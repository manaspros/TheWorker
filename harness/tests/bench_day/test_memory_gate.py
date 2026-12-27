"""HF07 and the gate for a notebook of facts (bench/PROTOCOL-MEMORY.md)."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from bench import memory, memory_world
from theworker_harness.context.records import TOLD_TOKENS

HERE = Path(memory_world.__file__)


def test_HF07_the_generator_is_the_one_that_was_fixed() -> None:
    text = HERE.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(text).hexdigest() in (HERE.parent / "PROTOCOL-MEMORY.md").read_text(
        "utf-8"
    )


def test_HF07_every_question_has_the_answer_that_it_claims() -> None:
    world = memory_world.make(999)
    assert Counter(q.kind for q in world.questions) == {
        "changed": 80,
        "unchanged": 60,
        "implied": 30,
        "unanswerable": 30,
    }
    end = memory_world.month_end(memory_world.MONTHS)
    texts = [m.text for m in world.messages]
    known = {(f.name, f.attribute) for f in world.facts}
    for question in world.questions:
        if question.kind == "unanswerable":
            assert (question.name, question.attribute) not in known
            continue
        fact = world.facts[question.fact]
        value = fact.present(end)
        assert value
        assert any(value in text for text in texts)
        assert len(fact.statements) == 1 or fact.kind != "unchanged"


def test_HF07_the_present_value_is_found_after_a_month(tmp_path: Path) -> None:
    answers = memory.run(999, tmp_path, months=(1,))
    good, asked = memory.right(memory.own_words(answers, 1))
    assert asked == 70
    assert good >= memory.ENOUGH * asked
    assert max(a.tokens for a in answers) <= TOLD_TOKENS


def test_HF07_the_stored_result_of_a_year_holds_and_facts_did_not_pass() -> None:
    found = json.loads((HERE.parent / "results" / "memory.json").read_text("utf-8"))
    assert found["seeds"] == [1, 2, 3]
    assert found["questions"] == 600
    assert found["kept"] == "record"
    assert memory.holds(found)
    points, low, _ = found["facts_minus_record"]["20%"]["changed"]
    assert not (points >= 5 and low > 0)
    assert not found["facts_pass"]
