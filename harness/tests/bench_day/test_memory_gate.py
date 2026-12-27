"""The gate for facts: the questions are those that were fixed before anything was tuned."""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path

from bench import memory_world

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
