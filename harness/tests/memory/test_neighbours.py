"""Words that stand side by side in the question count more where a text keeps them together."""

from __future__ import annotations

from pathlib import Path

import pytest

from theworker_harness.context.names import put
from theworker_harness.core import chat
from theworker_harness.home import Home
from theworker_harness.memory import load, words
from theworker_harness.memory.port import Question

from ..context.test_records import message
from .test_age import find, said


@pytest.fixture
def talk(home: Home, workspace: Path) -> str:
    home.config_file.write_text("[memory]\nhalf_life_days = 0\nneighbours = true\n", "utf-8")
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, "The night train to the coast is late.", 3)
    message(home, talk, "Train the new people before the night shift, says the coast guard.", 9)
    return talk


def worth(home: Home, question: str) -> dict[str, float]:
    """By the first word of a text, how relevant it is."""
    conn = home.db.read()
    find(home, question)  # so that all is in the index
    asked = Question(question, 300, set)
    found: dict[str, float] = {}
    for on in (False, True):
        for one in words.Words(conn, neighbours=on).search(home.owner, asked).matches:
            text = conn.execute(
                "SELECT m.text FROM records r JOIN messages m ON m.id = r.ref"
                " WHERE r.owner = ? AND r.seq = ?",
                (home.owner, one.id),
            ).fetchone()["text"]
            name = " ".join(text.split()[:2])
            found[name] = one.relevance / found.get(name, 1.0) if on else one.relevance
    return found


def test_a_text_that_keeps_the_words_together_rises_by_at_most_half(home: Home, talk: str) -> None:
    raised = worth(home, "night train")
    assert raised == pytest.approx({"The night": 1.5, "Train the": 1.0})
    # Two of the three pairs: `to the` does not separate, and the order counts.
    raised = worth(home, "Is the night train to the coast slow?")
    assert raised == pytest.approx({"The night": 1 + 2 / 3 / 2, "Train the": 1.0})
    assert worth(home, "train night")["The night"] == pytest.approx(1.0)
    assert worth(home, "trains") == pytest.approx({"The night": 1.0, "Train the": 1.0})


def test_it_loses_no_match_and_is_off_when_nobody_asked_for_it(home: Home, talk: str) -> None:
    for n in range(12):
        message(home, talk, f"The coast is clear, number {n}", 10)
    with_it = find(home, "night train to the coast")
    home.config_file.write_text("[memory]\nhalf_life_days = 0\n", "utf-8")
    assert not load.settings(home.path).neighbours
    without = find(home, "night train to the coast")
    assert set(said(with_it)) == set(said(without))
    assert with_it.more == without.more


def test_with_another_name_the_pair_is_the_one_with_that_name(home: Home, talk: str) -> None:
    message(home, talk, "The sleeper train to the coast was cancelled.", 2)
    folder = chat.get_chat(home, home.owner, talk).workspace
    with home.db.tx() as tx:
        put(tx, home.owner, str(folder), "", "night", "sleeper", "yes")
    hits = {hit.text: hit.found_as for hit in find(home, "night train").hits}
    assert hits["The sleeper train to the coast was cancelled."] == "sleeper"


def test_only_so_much_text_is_looked_at(
    home: Home, talk: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(words, "_TEXT", 70)  # room for the newest of two that fit as well
    assert worth(home, "night train") == pytest.approx({"The night": 1.0, "Train the": 1.0})
