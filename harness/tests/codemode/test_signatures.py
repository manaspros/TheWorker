"""Signatures and search, made from schemas that nobody vetted."""

from __future__ import annotations

from theworker_harness.codemode import signatures


def test_a_name_means_one_tool_whatever_others_there_are() -> None:
    name = signatures.python_name
    # Without a mark only where it says which tool it is.
    assert name("a", "import") == "a__import"
    assert name("a-b", "add_note") == "a_b__add_note"
    assert name("a--b", "add_note") == "a__b__add_note"
    pairs = [
        ("a-b", "x"),
        ("a--b", "c"),
        ("a", "b__c"),
        ("a", "_b"),
        ("1up", "go"),
        ("t-1up", "go"),
        ("n", "add-note"),
        ("n", "add.note"),
        ("n", "add_note"),
    ]
    # A tool that is named like another one's mark does not get that name.
    pairs.append(("n", name("n", "add-note").removeprefix("n__")))
    found = [name(*pair) for pair in pairs]
    assert len(set(found)) == len(pairs), found
    assert all(n.isidentifier() for n in found)
    assert name("n", "add_note") == "n__add_note"
    assert name("n", "add-note").startswith("n__add_note_")


def test_only_known_type_words_and_checked_names_stand_outside_quotes() -> None:
    schema = {
        "type": "object",
        "required": ["id"],
        "properties": {
            "limit": {"type": "integer"},
            "id": {"type": "string"},
            "state": {"enum": ["open", "closed"]},
            "class": {"type": "string"},
            "x): pass\nimport os #": {"type": "evil()"},
            "tags": {"type": ["array", "null"]},
        },
    }
    said = signatures.signature("svc__find", schema)
    assert "\n" not in said
    assert said.startswith("svc__find(id: str, limit: int = None, state: Literal[")
    assert "tags: list | None = None" in said
    assert "evil" not in said
    assert '**{"class": str, "x): pass import os #": Any}' in said
    odd: list[dict[str, object]] = [
        {},
        {"properties": []},
        {"properties": {"a": 1}, "required": "a"},
    ]
    for broken in odd:
        assert signatures.signature("svc__x", broken).startswith("svc__x(")


def test_find_shows_the_best_matches_and_names_the_rest() -> None:
    tools: list[tuple[str, dict[str, object], str]] = []
    tools += [(f"svc__tool_{n}", {}, "One of many.") for n in range(40)]
    tools.append(("svc__list_invoices", {}, "Invoices of a customer."))
    said = signatures.find(tools, "unpaid invoices")
    assert said.startswith("svc__list_invoices()\n  # Invoices of a customer.")
    assert said.count("\n  # ") == 1
    assert "Other tools" in said
    assert "svc__tool_39" in said
    assert signatures.find([], "x") == "This bot has no tool that is on."
    long = signatures.describe("svc__x", {}, "word " * 500)
    assert len(long) < 340
