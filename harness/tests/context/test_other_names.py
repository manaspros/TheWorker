"""What was said under another name is found by the stored ones, all looked for at once."""

from __future__ import annotations

from pathlib import Path

import pytest

from theworker_harness.context.messages import tokens
from theworker_harness.context.place import Reach
from theworker_harness.context.records import Found, Records, render
from theworker_harness.core import chat, names
from theworker_harness.home import Home

from .test_records import message


def find(home: Home, query: str, limit: int = 2_000) -> Found:
    return Records(home.db).search(home.owner, query, Reach(), limit=limit)


def same(home: Home, talk: str, name: str, *others: str) -> None:
    """The person said that these are the same thing, in the folder of the talk."""
    folder = chat.get_chat(home, home.owner, talk).workspace
    for other in others:
        names.add(home, home.owner, Path(folder), name, other)


def said(found: Found) -> list[tuple[str, str]]:
    return [(h.text, h.found_as) for h in found.hits]


@pytest.fixture
def talk(home: Home, workspace: Path) -> str:
    """Ten services with a port each, and one that is called differently in the question."""
    talk = chat.create_chat(home, home.owner, workspace, title="Ports")
    for n in range(10):
        message(home, talk, f"The port of service{n} is 80{n:02}.", 10 + n)
    message(home, talk, "The port of billing is 4117.", 3)
    message(home, talk, "Lunch is at noon.", 4)
    return talk


def test_HF19_a_hit_by_another_name_says_so(home: Home, talk: str) -> None:
    alone = find(home, "port of invoices")
    assert alone.hits[0].text != "The port of billing is 4117."
    same(home, talk, "invoices", "payments", "billing")
    found = find(home, "port of invoices")
    assert said(found)[0] == ("The port of billing is 4117.", "billing")
    assert {name for _, name in said(found)[1:]} == {""}, "the word port was asked for itself"
    assert "found as billing: The port of billing is 4117." in render(found)


def test_HF19_the_name_that_was_asked_comes_first_when_both_fit(home: Home, talk: str) -> None:
    message(home, talk, "The port of payments is 5000.", 28)
    same(home, talk, "billing", "payments")
    found = find(home, "port of billing")
    assert said(found)[:2] == [
        ("The port of billing is 4117.", ""),
        ("The port of payments is 5000.", "payments"),
    ]


def test_HF19_a_rare_other_name_does_not_push_the_asked_one_down(home: Home, talk: str) -> None:
    for day in range(1, 7):
        message(home, talk, f"billing was slow on day {day}", day)
    message(home, talk, "The zebra has a port, and the zebra is new.", 28)
    same(home, talk, "billing", "zebra")
    first = find(home, "billing port").hits[0]
    assert (first.text, first.found_as) == ("The port of billing is 4117.", "")


def test_HF19_a_name_of_several_words_is_found_as_a_whole(home: Home, talk: str) -> None:
    message(home, talk, "The front-door port is 7001.", 5)
    message(home, talk, "The door of the shed has a port hole.", 6)
    same(home, talk, "gateway", "front door")
    found = find(home, "gateway port")
    assert said(found)[0] == ("The front-door port is 7001.", "front door")
    assert "front door" not in [name for text, name in said(found) if "shed" in text]


def test_HF19_words_in_both_make_one_hit(home: Home, talk: str) -> None:
    message(home, talk, "Billing, which we also call payments, has the port 4118.", 6)
    same(home, talk, "billing", "payments")
    hits = [h for h in find(home, "billing port").hits if "4118" in h.text]
    assert [h.found_as for h in hits] == [""]


def test_HF19_all_names_stay_inside_the_limit(home: Home, talk: str) -> None:
    for n in range(60):
        message(home, talk, f"The port of billing was looked at {n} times " + "x " * 60, 5)
        message(home, talk, f"The port of payments was looked at {n} times " + "x " * 60, 6)
    same(home, talk, "invoices", "billing", "payments")
    for limit in (300, 2_000):
        found = find(home, "port of invoices", limit=limit)
        assert found.hits
        assert tokens(render(found)) <= limit


def test_HF19_a_name_with_many_texts_does_not_crowd_out_the_others(home: Home, talk: str) -> None:
    for n in range(90):
        message(home, talk, f"The port of payments was looked at {n} times, all is well there", 20)
        message(home, talk, f"The port of accounts was looked at {n} times, all is well there", 5)
    # The right one has one old text, and it is there.
    same(home, talk, "invoices", "payments", "billing")
    found = find(home, "port of invoices")
    assert ("The port of billing is 4117.", "billing") in said(found)
    # A name that fits well by itself keeps most of the room beside a wrong one with newer texts.
    same(home, talk, "accounts", "payments")
    by = [h.found_as for h in find(home, "port of accounts").hits]
    assert "payments" in by
    assert by.count("") >= 0.75 * len(by)
    assert by == sorted(by, key=bool), "what was asked for stands first"


def own_share(found: Found) -> float:
    """Of the lines, those that the name in the question found."""
    return sum(h.found_as == "" for h in found.hits) / len(found.hits)


@pytest.mark.parametrize(
    "question",
    ["port of billing", "Which port does billing listen on?", "Remind me, which port has billing?"],
)
def test_HF19_a_name_that_is_known_loses_no_line_to_another_name(
    home: Home, talk: str, question: str
) -> None:
    """Whatever else is asked. A wrong pair may cost no answer."""
    for n in range(90):
        message(home, talk, f"The port of payments was looked at {n} times, all is well there", 20)
        message(home, talk, f"The port of billing was looked at {n} times, all is well there", 5)
    alone = [h.text for h in find(home, question).hits]
    assert len(alone) > 20
    same(home, talk, "billing", "payments")
    both = find(home, question)
    assert set(alone) <= {h.text for h in both.hits}
    assert 1 <= [h.found_as for h in both.hits].count("payments") <= 10
    assert tokens(render(both)) <= 2_000


@pytest.mark.parametrize("question", ["port of invoices", "Which port do the invoices listen on?"])
def test_HF19_a_name_that_stands_nowhere_leaves_most_of_the_room_to_the_other(
    home: Home, talk: str, question: str
) -> None:
    for n in range(90):
        message(home, talk, f"The port of billing was looked at {n} times, all is well there", 5)
        message(home, talk, f"The port of walrus{n} was looked at, and all is well there", 20)
    same(home, talk, "invoices", "billing")
    assert 0.1 <= own_share(find(home, question)) <= 0.3


def test_HF19_a_known_name_keeps_its_room_when_the_other_fits_better(home: Home, talk: str) -> None:
    """The answer often does not repeat the word of the question: "billing listens on 4117"."""
    for n in range(90):
        message(home, talk, f"The colour of payments was looked at {n} times, all is well", 20)
        message(home, talk, f"billing was looked at {n} times, all is well there, all is well", 5)
    alone = [h.text for h in find(home, "colour of billing").hits]
    same(home, talk, "billing", "payments")
    assert set(alone) <= {h.text for h in find(home, "colour of billing").hits}


def test_HF19_after_a_rename_the_line_under_the_new_name_is_shown_too(
    home: Home, talk: str
) -> None:
    """Both names are in the texts then. Only a few lines are left for the new one beside many with
    the old one, and the one about the port comes before newer small talk."""
    for n in range(90):
        message(home, talk, f"The port of billing was looked at {n} times, all is well there", 5)
        message(home, talk, f"accounts was slow {n} times this morning, all is well there now", 20)
    message(home, talk, "The port of accounts is 6001.", 19)
    same(home, talk, "billing", "accounts")
    hits = said(find(home, "Which port does billing listen on?"))
    assert ("The port of accounts is 6001.", "accounts") in hits
    assert len([text for text, _ in hits if "slow" in text]) < 8


def test_HF19_one_name_that_stands_for_two_in_two_folders_finds_both(
    home: Home, talk: str, tmp_path: Path
) -> None:
    there = tmp_path / "there"
    there.mkdir()
    second = chat.create_chat(home, home.owner, there, title="There")
    message(home, second, "The port of billing is 5000.", 3)
    same(home, talk, "invoices", "billing")
    same(home, second, "accounts", "billing")
    for question in ("invoices accounts", "accounts invoices"):
        assert sorted(said(find(home, question)), reverse=True) == [
            ("The port of billing is 5000.", "billing"),
            ("The port of billing is 4117.", "billing"),
        ]


def test_HF19_when_little_was_found_it_says_that_another_name_may_help(
    home: Home, talk: str
) -> None:
    assert 'No text found has "invoices"' in render(find(home, "port of invoices"))
    assert "another name" in render(find(home, "walrus"))
    for day in (7, 8):
        message(home, talk, f"Is the port of billing written down? Day {day}", day)
    same(home, talk, "invoices", "billing")
    for enough in (find(home, "port of billing"), find(home, "port of invoices")):
        assert "another name" not in render(enough)


def test_HF19_a_withheld_text_is_counted_once_for_all_names(home: Home, workspace: Path) -> None:
    from theworker_harness.core import tasks

    from .test_records import run

    one = tasks.create(home, home.owner, "One", workspace)
    run(home, one, "claude", "The billing port moved.")
    names.add(home, home.owner, workspace, "billing", "moved")
    found = Records(home.db).search(home.owner, "billing port", Reach(engine="codex"))
    assert (found.hits, found.withheld) == ([], 1)
