"""What was said under another name: the asker gives other names, and all are looked for at once."""

from __future__ import annotations

from pathlib import Path

import pytest

from theworker_harness.context.messages import tokens
from theworker_harness.context.names import MOST_GIVEN
from theworker_harness.context.place import Reach
from theworker_harness.context.records import Found, Records, render
from theworker_harness.context.tools import context_tools
from theworker_harness.core import chat
from theworker_harness.home import Home
from theworker_harness.types import ToolContext, ToolError

from .test_records import message


def find(home: Home, query: str, *others: str, limit: int = 2_000) -> Found:
    return Records(home.db).search(home.owner, query, Reach(), others=others, limit=limit)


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
    found = find(home, "port of invoices", "payments", "billing")
    assert said(found)[0] == ("The port of billing is 4117.", "billing")
    assert {name for _, name in said(found)[1:]} == {""}, "the word port was asked for itself"
    assert "found as billing: The port of billing is 4117." in render(found)


def test_HF19_the_name_that_was_asked_comes_first_when_both_fit(home: Home, talk: str) -> None:
    message(home, talk, "The port of payments is 5000.", 28)
    found = find(home, "port of billing", "payments")
    assert said(found)[:2] == [
        ("The port of billing is 4117.", ""),
        ("The port of payments is 5000.", "payments"),
    ]


def test_HF19_a_rare_other_name_does_not_push_the_asked_one_down(home: Home, talk: str) -> None:
    for day in range(1, 7):
        message(home, talk, f"billing was slow on day {day}", day)
    message(home, talk, "The zebra has a port, and the zebra is new.", 28)
    first = find(home, "billing port", "zebra").hits[0]
    assert (first.text, first.found_as) == ("The port of billing is 4117.", "")


def test_HF19_a_name_of_several_words_is_found_as_a_whole(home: Home, talk: str) -> None:
    message(home, talk, "The front-door port is 7001.", 5)
    message(home, talk, "The door of the shed has a port hole.", 6)
    found = find(home, "gateway port", "front door")
    assert said(found)[0] == ("The front-door port is 7001.", "front door")
    assert "front door" not in [name for text, name in said(found) if "shed" in text]


def test_HF19_words_in_both_make_one_hit(home: Home, talk: str) -> None:
    message(home, talk, "Billing, which we also call payments, has the port 4118.", 6)
    hits = [h for h in find(home, "billing port", "payments").hits if "4118" in h.text]
    assert [h.found_as for h in hits] == [""]


def test_HF19_all_names_stay_inside_the_limit(home: Home, talk: str) -> None:
    for n in range(60):
        message(home, talk, f"The port of billing was looked at {n} times " + "x " * 60, 5)
        message(home, talk, f"The port of payments was looked at {n} times " + "x " * 60, 6)
    for limit in (300, 2_000):
        found = find(home, "port of invoices", "billing", "payments", limit=limit)
        assert found.hits
        assert tokens(render(found)) <= limit


def test_HF19_a_name_with_many_texts_does_not_crowd_out_the_others(home: Home, talk: str) -> None:
    for n in range(90):
        message(home, talk, f"The port of payments was looked at {n} times, all is well there", 20)
        message(home, talk, f"The port of accounts was looked at {n} times, all is well there", 5)
    # The right one has one old text, and it is there.
    found = find(home, "port of invoices", "payments", "billing")
    assert ("The port of billing is 4117.", "billing") in said(found)
    # A name that fits well by itself keeps most of the room beside a wrong one with newer texts.
    names = [h.found_as for h in find(home, "port of accounts", "payments").hits]
    assert names.count("") >= 0.75 * len(names)
    assert names == sorted(names), "what was asked for stands first"


def test_HF19_names_that_say_nothing_change_nothing(home: Home, talk: str) -> None:
    before = render(find(home, "port of billing"))
    for useless in ("", "  ", "the of", '"', "NEAR( OR *", "billing", "Billing port", "walrus"):
        assert render(find(home, "port of billing", useless)) == before, useless


def test_HF19_only_the_first_names_are_looked_for_and_it_says_so(home: Home, talk: str) -> None:
    many = [f"walrus{n}" for n in range(MOST_GIVEN)]
    found = find(home, "port of invoices", *many, "billing")
    assert "billing" not in [h.found_as for h in found.hits]
    assert f"Only the first {MOST_GIVEN} other names were looked for." in render(found)


def test_HF19_when_little_was_found_it_says_that_another_name_may_help(
    home: Home, talk: str
) -> None:
    assert 'No text found has "invoices"' in render(find(home, "port of invoices"))
    assert "other_names" in render(find(home, "walrus"))
    assert "--also" in render(find(home, "walrus"), you=True)
    for day in (7, 8):
        message(home, talk, f"Is the port of billing written down? Day {day}", day)
    for enough in (find(home, "port of billing"), find(home, "port of invoices", "billing")):
        assert "other_names" not in render(enough)


def test_HF19_the_tool_takes_other_names(home: Home, talk: str, workspace: Path) -> None:
    ctx = ToolContext("r", home.owner, workspace, "read_only", chat_id=talk)
    recall = next(t for t in context_tools(home) if t.name == "recall")
    assert "other names" in recall.description
    assert recall.schema["properties"]["other_names"]["maxItems"] == MOST_GIVEN
    told = recall.handler(ctx, {"query": "invoices port", "other_names": ["billing"]})
    assert "found as billing" in told
    for wrong in ("billing", [1], {"a": 1}):
        with pytest.raises(ToolError, match="other_names"):
            recall.handler(ctx, {"query": "invoices port", "other_names": wrong})
    with pytest.raises(ToolError, match="query"):
        recall.handler(ctx, {"other_names": ["billing"]})


def test_HF19_a_withheld_text_is_counted_once_for_all_names(home: Home, workspace: Path) -> None:
    from theworker_harness.core import tasks

    from .test_records import run

    one = tasks.create(home, home.owner, "One", workspace)
    run(home, one, "claude", "The billing port moved.")
    reach = Reach(engine="codex")
    found = Records(home.db).search(home.owner, "billing port", reach, others=["port", "moved"])
    assert (found.hits, found.withheld) == ([], 1)
