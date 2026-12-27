"""Names that mean the same: a person says so, an agent may only propose, and the search uses it."""

from __future__ import annotations

import re
from itertools import pairwise
from pathlib import Path

import pytest

from theworker_harness.connect import bots
from theworker_harness.context.names import MOST_MEANT, MOST_OPEN, Names
from theworker_harness.context.place import Reach, project_of, reach_of
from theworker_harness.context.records import Records, render
from theworker_harness.context.tools import context_tools
from theworker_harness.core import chat, forget, names, notices
from theworker_harness.core.errors import CoreError, NotFound
from theworker_harness.home import Home
from theworker_harness.types import ToolContext, ToolError


def say(home: Home, folder: Path, *texts: str, owner: str | None = None, bot: str = "") -> str:
    talk = chat.create_chat(home, owner or home.owner, folder, bot_id=bot or None, title="Talk")
    with home.db.tx() as tx:
        for n, text in enumerate(texts):
            tx.execute(
                "INSERT INTO messages(id, chat_id, role, text, created_at) VALUES (?,?,?,?,?)",
                (f"m{n}{talk}", talk, "person", text, f"2027-01-{n + 1:02}T09:00:00.000000Z"),
            )
    return talk


def found(home: Home, words: str, reach: Reach | None = None, owner: str | None = None) -> str:
    return render(Records(home.db).search(owner or home.owner, words, reach or Reach()))


def first(home: Home, words: str, reach: Reach | None = None) -> tuple[str, str]:
    hits = Records(home.db).search(home.owner, words, reach or Reach()).hits
    return (hits[0].text, hits[0].found_as) if hits else ("", "")


def person(home: Home, ident: str) -> str:
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES (?,?,'x')", (ident, ident))
    return ident


def folder(tmp_path: Path, name: str) -> Path:
    (tmp_path / name).mkdir()
    return tmp_path / name


def ctx_of(home: Home, workspace: Path, talk: str) -> ToolContext:
    return ToolContext("r", home.owner, workspace, "read_only", chat_id=talk)


def note(home: Home, ctx: ToolContext, *same: str) -> str:
    tool = next(t for t in context_tools(home) if t.name == "note")
    return tool.handler(ctx, {"text": "They are one service.", "same_thing": list(same)})


# --- What the person says -----------------------------------------------------------------------


def test_HF20_a_stored_pair_is_used_both_ways_and_said_in_the_hit(
    home: Home, workspace: Path
) -> None:
    say(home, workspace, "The port of billing is 4117.", "The port of the lake is busy.")
    assert first(home, "port of the invoices")[0] == "The port of the lake is busy."
    names.add(home, home.owner, workspace, "Invoices", "billing")
    assert first(home, "port of the invoices") == ("The port of billing is 4117.", "billing")
    assert "found as billing" in found(home, "Which port has the invoice?")
    say(home, workspace, "invoices are blue")
    assert ("invoices are blue", "Invoices") in [
        (h.text, h.found_as) for h in Records(home.db).search(home.owner, "billing", Reach()).hits
    ]
    assert "found as" not in found(home, "port of the lake"), "no name of a pair was asked for"


def test_HF20_both_names_can_be_read_and_each_pair_can_be_taken_back(
    home: Home, workspace: Path
) -> None:
    say(home, workspace, "The port of billing is 4117.")
    pair = names.add(home, home.owner, workspace, "invoices", "billing")
    (kept,) = Names(home.db).all(home.owner)
    assert (kept.id, kept.name, kept.other, kept.status) == (pair, "invoices", "billing", "yes")
    assert kept.folder == project_of(home.db, home.owner, workspace)
    assert re.match(r"20\d\d-\d\d-\d\d", kept.at)
    told = notices.recent(home, home.owner)[0].text
    assert pair in told
    assert "billing" not in told
    with pytest.raises(NotFound):
        names.undo(home, "p2", pair)
    names.undo(home, home.owner, pair)
    assert Names(home.db).all(home.owner) == []
    assert found(home, "invoices").startswith("Nothing in the record matches.")
    with pytest.raises(NotFound):
        names.undo(home, home.owner, pair)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("", "billing"),
        ("the", "billing"),
        ("billing", "it"),
        ("thing", "billing"),
        ("the new project", "billing"),
        ("Billing", "billings"),
        ("billing", "billing service"),
        ("billing", "x" * 61),
        ("billing", '"" -- (*)'),
        ("billing", "sk-ant-api03-" + "Zq7x" * 10),
    ],
)
def test_HF20_what_is_no_name_is_refused(home: Home, workspace: Path, one: str, other: str) -> None:
    for pair in ((one, other), (other, one)):
        with pytest.raises(CoreError):
            names.add(home, home.owner, workspace, *pair)
    assert Names(home.db).all(home.owner) == []


def test_HF20_a_word_that_is_nearly_everywhere_is_refused(home: Home, workspace: Path) -> None:
    say(home, workspace, *(f"server {n % 28} says hello {n}" for n in range(28)))
    names.add(home, home.owner, workspace, "machine", "server")  # too few texts to tell
    names.undo(home, home.owner, Names(home.db).all(home.owner)[0].id)
    for _ in range(20):
        say(home, workspace, *(f"server {n} says hello" for n in range(28)))
    with pytest.raises(CoreError, match="server"):
        names.add(home, home.owner, workspace, "machine", "server")


def test_HF20_the_same_pair_is_stored_once(home: Home, workspace: Path, tmp_path: Path) -> None:
    pair = names.add(home, home.owner, workspace, "invoices", "billing")
    assert names.add(home, home.owner, workspace, "Billing", "invoice") == pair
    assert len(Names(home.db).all(home.owner)) == 1
    assert names.add(home, home.owner, folder(tmp_path, "b"), "invoices", "billing") != pair


# --- Chains and circles -------------------------------------------------------------------------


def test_HF20_a_chain_and_a_circle_end(home: Home, workspace: Path) -> None:
    chain = ["alder", "birch", "cedar", "dogwood", "elm", "fir"]
    for one, other in zip(chain, [*chain[1:], chain[0]], strict=True):
        names.add(home, home.owner, workspace, one, other)
    say(home, workspace, *(f"the {name} stands" for name in chain))
    hits = Records(home.db).search(home.owner, "alder", Reach()).hits
    assert hits[0].found_as == ""
    # It is a circle: birch and fir are one step away, cedar and elm two, dogwood three.
    assert {h.found_as for h in hits} == {"", "birch", "fir", "cedar", "elm", "dogwood"}


def test_HF20_a_chain_is_followed_for_three_steps(home: Home, workspace: Path) -> None:
    chain = ["alder", "birch", "cedar", "dogwood", "elm", "ficus"]
    for one, other in pairwise(chain):
        names.add(home, home.owner, workspace, one, other)
    say(home, workspace, *(f"the {name} stands" for name in chain))
    assert "dogwood stands" in found(home, "alder")
    assert "elm stands" not in found(home, "alder")


def test_HF20_a_name_with_very_many_others_uses_a_few(home: Home, workspace: Path) -> None:
    many = [f"walrus{n}" for n in range(150)]
    for one in many:
        names.add(home, home.owner, workspace, "heron", one)
    say(home, workspace, *(f"{one} sleeps" for one in many[:20]))
    hits = Records(home.db).search(home.owner, "heron", Reach()).hits
    assert [h.found_as for h in hits] == many[:MOST_MEANT][::-1], "the oldest pairs first"


def test_HF20_the_longer_name_counts(home: Home, workspace: Path) -> None:
    names.add(home, home.owner, workspace, "cold storage", "archive")
    names.add(home, home.owner, workspace, "storage", "attic")
    say(home, workspace, "the attic is dusty", "the archive is large")
    assert first(home, "Where is the cold storage?") == ("the archive is large", "archive")
    assert "attic" not in found(home, "Where is the cold storage?")
    assert first(home, "Where is the storage?") == ("the attic is dusty", "attic")


# --- An agent proposes --------------------------------------------------------------------------


def test_HF20_an_agent_only_proposes_and_the_persons_yes_counts(
    home: Home, workspace: Path
) -> None:
    talk = say(home, workspace, "The port of billing is 4117.")
    ctx = ctx_of(home, workspace, talk)
    before = found(home, "invoices")
    assert "only after the person's yes" in note(home, ctx, "invoices", "billing")
    assert found(home, "invoices") == before
    (pair,) = Names(home.db).all(home.owner)
    assert (pair.status, pair.work) == ("proposed", talk)
    told = [n for n in notices.recent(home, home.owner) if n.about == "name"]
    assert "worker names" in told[0].text
    assert "already" in note(home, ctx, "billing", "invoices")
    with pytest.raises(NotFound):
        names.yes(home, "p2", pair.id)
    names.yes(home, home.owner, pair.id)
    assert first(home, "invoices") == ("The port of billing is 4117.", "billing")
    assert "already" in note(home, ctx, "billing", "invoices")
    assert len(Names(home.db).all(home.owner)) == 1


def test_HF20_what_the_person_says_too_is_the_persons(home: Home, workspace: Path) -> None:
    note(home, ctx_of(home, workspace, say(home, workspace, "x")), "invoices", "billing")
    names.add(home, home.owner, workspace, "billing", "invoices")
    (pair,) = Names(home.db).all(home.owner)
    assert (pair.status, pair.work, pair.name) == ("yes", None, "billing")


def test_HF20_an_agent_cannot_flood_the_person(home: Home, workspace: Path) -> None:
    ctx = ctx_of(home, workspace, say(home, workspace, "x"))
    for n in range(MOST_OPEN):
        note(home, ctx, "heron", f"walrus{n}")
    with pytest.raises(ToolError, match="wait"):
        note(home, ctx, "heron", "one more")
    for wrong in (["heron"], ["heron", "otter", "seal"], ["the", "heron"]):
        with pytest.raises(ToolError):
            note(home, ctx, *wrong)


def test_HF20_no_tool_can_say_yes(home: Home) -> None:
    from theworker_harness.toolbox import toolbox

    for tool in toolbox(home):
        assert not re.search(r"names\.(add|yes|undo)", str(tool)), tool.name
    source = Path(names.__file__).parents[1]
    for part in ("context", "native", "engines", "skills", "toolbox.py", "mcp_server.py"):
        place = source / part
        for file in [place] if place.is_file() else place.rglob("*.py"):
            assert "core.names" not in file.read_text("utf-8"), file


# --- Nobody learns of what is outside their reach -------------------------------------------------


def test_HF21_a_pair_of_somebody_or_somewhere_else_changes_no_byte(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    there = folder(tmp_path, "there")
    shared = bots.create(home, home.owner, "Shared")
    bots.add_member(home, home.owner, shared, person(home, "p2"))
    say(home, there, "The port of billing is 5000.")
    say(home, workspace, "The port of billing is 6000.", owner="p2")
    own = say(home, workspace, "The port of billing is 4117.", "The invoices are late.")
    through = say(home, workspace, "The port of billing is 7000.", bot=shared)

    def told() -> list[str]:
        return [
            found(home, words, reach_of(home.db, ctx_of(home, workspace, talk)))
            for talk in (own, through)
            for words in ("port of invoices", "invoices", "billing", "walrus")
        ]

    before = told()
    names.add(home, home.owner, there, "invoices", "billing")
    names.add(home, "p2", workspace, "invoices", "billing")
    note(home, ctx_of(home, workspace, own), "invoices", "billing")  # and nobody said yes
    assert told() == before
    # A pair of the person's own work is not told to a bot that others use, and is used elsewhere.
    names.add(home, home.owner, workspace, "invoices", "billing")
    after = told()
    assert after[4:] == before[4:]
    assert "found as billing" in after[0]


def test_HF21_an_agent_is_not_told_that_a_pair_exists_elsewhere(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    shared = bots.create(home, home.owner, "Shared")
    bots.add_member(home, home.owner, shared, person(home, "p2"))
    names.add(home, home.owner, workspace, "invoices", "billing")
    names.add(home, home.owner, folder(tmp_path, "there"), "heron", "wader")
    ctx = ctx_of(home, workspace, say(home, workspace, "x", bot=shared))
    for same in (("invoices", "billing"), ("heron", "wader")):
        assert "already" not in note(home, ctx, *same)


def test_HF21_a_pair_counts_only_for_the_texts_of_its_folder(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    there = folder(tmp_path, "there")
    say(home, workspace, "billing here is 4117")
    say(home, there, "billing there is 5000")
    names.add(home, home.owner, workspace, "invoices", "billing")
    everywhere = found(home, "invoices")
    assert "4117" in everywhere
    assert "5000" not in everywhere


def test_HF21_a_pair_that_a_shared_bot_proposed_is_used_by_it(home: Home, workspace: Path) -> None:
    shared = bots.create(home, home.owner, "Shared")
    bots.add_member(home, home.owner, shared, person(home, "p2"))
    talk = say(home, workspace, "The port of billing is 7000.", bot=shared)
    own = say(home, workspace, "The port of billing is 4117.")
    note(home, ctx_of(home, workspace, talk), "invoices", "billing")
    names.yes(home, home.owner, Names(home.db).all(home.owner)[0].id)
    told = found(home, "invoices", reach_of(home.db, ctx_of(home, workspace, talk)))
    assert "7000" in told
    told = found(home, "invoices", reach_of(home.db, ctx_of(home, workspace, own)))
    assert "4117" not in told
    assert "7000" in found(home, "invoices")
    assert "4117" in found(home, "invoices"), "the person sees all of their own"


def test_HF21_every_query_names_an_owner() -> None:
    source = Path(names.__file__).parents[1]
    asked = []
    for file in source.rglob("*.py"):
        text = file.read_text("utf-8")
        place = file.relative_to(source).as_posix()
        for query in re.findall(
            r'"(?:[^"\\]|\\.)*\bsame_names\b(?:[^"\\]|\\.)*"(?:\s*"[^"]*")*', text
        ):
            if re.search(r"\b(SELECT|UPDATE|DELETE|INSERT)\b", query):
                asked.append((place, query))
    places = {place for place, _ in asked}
    assert places <= {"context/names.py", "core/names.py", "core/forget.py"}
    ours = [query for place, query in asked if place != "core/forget.py"]
    assert len(ours) >= 4
    assert [query for query in ours if "owner" not in query] == []


# --- Forgetting ---------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["project", "person", "chat"])
def test_HF12_a_pair_goes_with_its_folder_its_person_and_its_chat(
    home: Home, workspace: Path, tmp_path: Path, kind: forget.Kind
) -> None:
    talk = say(home, workspace, "The port of billing is 4117.")
    note(home, ctx_of(home, workspace, talk), "Qjvxone", "Qjvxtwo")
    names.yes(home, home.owner, Names(home.db).all(home.owner)[0].id)
    names.add(home, home.owner, workspace, "Zqxkone", "Zqxktwo")
    names.add(home, "p2", workspace, "otter", "seal")
    what = {
        "project": project_of(home.db, home.owner, workspace), "person": home.owner, "chat": talk
    }  # fmt: skip
    plan = forget.plan(home, kind, what[kind])
    count = 1 if kind == "chat" else 2
    assert f"{count} pairs of names that mean the same" in plan.goes
    assert forget.forget(home, kind, what[kind]) == forget.Done([], [])
    raw = b"".join(p.read_bytes() for p in home.path.rglob("*") if p.is_file())
    assert b"Qjvx" not in raw
    assert (b"Zqxk" in raw) == (kind == "chat")
    assert len(Names(home.db).all("p2")) == 1


def test_HF12_a_project_with_nothing_but_a_pair_can_be_forgotten(
    home: Home, workspace: Path
) -> None:
    names.add(home, home.owner, workspace, "heron", "wader")
    forget.forget(home, "project", project_of(home.db, home.owner, workspace))
    assert Names(home.db).all(home.owner) == []
