"""HF25 and HF26: older texts count less and are not lost, and a note can replace another one."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from theworker_harness.context.messages import tokens
from theworker_harness.context.names import put
from theworker_harness.context.place import Reach
from theworker_harness.context.records import Found, Records, render
from theworker_harness.core import chat, forget, memories, notes
from theworker_harness.core.errors import CoreError
from theworker_harness.home import Home
from theworker_harness.memory import load
from theworker_harness.memory.load import Said
from theworker_harness.store.db import stamp

from .test_contract import EXAMPLE

NOW = datetime(2030, 1, 1, tzinfo=UTC)


ON = "[memory]\nhalf_life_days = 90\n"


@pytest.fixture(autouse=True)
def ended(home: Home) -> Iterator[None]:
    """Age counts here. By itself it is off: `test_what_is_on_is_what_the_test_run_allows`."""
    home.config_file.write_text(ON, "utf-8")
    yield
    load.close(home.path, 2)


@pytest.fixture
def talk(home: Home, workspace: Path) -> str:
    return chat.create_chat(home, home.owner, workspace, title="Ports")


def say(home: Home, talk: str, *said: tuple[float, str]) -> None:
    """Each so many days ago."""
    with home.db.tx() as tx:
        count = tx.execute("SELECT count(*) FROM messages").fetchone()[0]
        tx.executemany(
            "INSERT INTO messages(id, chat_id, role, text, created_at) VALUES (?,?,'person',?,?)",
            [
                (f"m{count + at}", talk, text, stamp(NOW - timedelta(days=days)))
                for at, (days, text) in enumerate(said)
            ],
        )


def find(home: Home, query: str, limit: int = 2_000, now: datetime = NOW) -> Found:
    return Records(home.db).search(home.owner, query, Reach(), limit=limit, now=now)


def off(home: Home) -> None:
    home.config_file.write_text("[memory]\nhalf_life_days = 0\n", "utf-8")


def said(found: Found) -> list[str]:
    return [hit.text for hit in found.hits]


def test_HF25_the_only_text_that_answers_is_found_however_old_it_is(home: Home, talk: str) -> None:
    say(home, talk, (9_000, "The port of the heron is 4117."), (1, "Lunch is at noon."))
    assert said(find(home, "heron port")) == ["The port of the heron is 4117."]


CALM = range(20)
CROWD = [
    (day / 3, f"The port of billing came up in the meeting number {day}, nothing was decided there")
    for day in range(1, 1_200)
]


@pytest.mark.parametrize("use", ["words", EXAMPLE])
def test_HF25_later_talk_with_the_same_words_does_not_take_all_the_room(
    home: Home, talk: str, use: str
) -> None:
    say(home, talk, (800, "The port of billing is 4117."), *CROWD)
    if use != "words":
        memories.choose(home, use, Said("pieces", "1", "", False, load.fingerprint({})))
        while Records(home.db).catch_up(home.owner):
            pass
    found = find(home, "port of billing")
    assert "The port of billing is 4117." in said(found)
    days = [hit.at for hit in found.hits]
    assert days == sorted(days, reverse=True), "what is shown stays the newest first"
    assert tokens(render(found)) <= 2_000
    recent = [hit for hit in found.hits if hit.at > stamp(NOW - timedelta(days=180))]
    assert len(recent) > len(found.hits) / 2, "newer texts have more of the room"
    config = home.config_file.read_text("utf-8")
    home.config_file.write_text(config.replace("days = 90", "days = 0"), "utf-8")
    assert "The port of billing is 4117." not in said(find(home, "port of billing"))


def test_HF25_of_weaker_matches_the_newer_one_comes_first(home: Home, talk: str) -> None:
    """Both have only a part of the question. The older one has a rarer word."""
    say(
        home,
        talk,
        *[(500, f"heron otter walrus {n}") for n in range(2)],
        (900, "the otter and the walrus sleep"),
        (850, "a walrus is here"),
        (2, "an otter is here"),
        (3, "an otter was there"),
    )

    def newer_first() -> bool:
        lines = said(find(home, "heron otter walrus"))
        return lines.index("an otter is here") < lines.index("a walrus is here")

    assert newer_first()
    off(home)
    assert not newer_first()


def test_HF25_a_good_match_is_before_the_weaker_ones_however_old_it_is(
    home: Home, talk: str
) -> None:
    say(home, talk, (3_000, "The timeout of tickets is 3816 ms."))
    say(home, talk, *[(day, f"tickets was slow on day {day}") for day in range(1, 40)])
    say(home, talk, *[(9, f"the timeout of service{n} is {n}") for n in range(25)])
    say(home, talk, *[(n, f"lunch is at noon, day {n}") for n in range(400)])
    assert said(find(home, "What is the timeout of tickets?"))[0].startswith("The timeout of tick")


def test_HF25_a_weaker_match_takes_no_room_from_a_better_one(home: Home, talk: str) -> None:
    """`otter` is rarer than `lake`. Beside the one text with two of the words both are weak."""
    say(home, talk, (950, "an otter and a heron"))
    say(home, talk, *[(900 + n, f"the otter was seen, number {n}") for n in range(12)])
    say(home, talk, *[(n / 9, f"the lake is cold, number {n}") for n in range(30)])
    say(home, talk, *[(n, f"lunch is at noon, day {n}") for n in range(400)])
    found = find(home, "otter heron lake", limit=450)
    assert len(found.hits) > 5
    assert all("otter" in line for line in said(found))
    assert any("lake" in line for line in said(find(home, "otter heron lake")))


def test_HF25_age_changes_no_count_and_no_match(home: Home, talk: str) -> None:
    say(home, talk, (3_000, "a heron"), (2, "a heron with a port in the billing room"), *CROWD[:90])
    questions = ("heron", "heron port billing", "port of billing", "walrus")
    seen = []
    for _ in range(2):
        found = [find(home, one) for one in questions]
        seen.append([f.more + sum(hit.times for hit in f.hits) for f in found])
        off(home)
    assert seen[0] == seen[1]


def test_HF25_the_same_words_said_again_count_from_the_last_time(home: Home, talk: str) -> None:
    say(home, talk, (900, "the heron sleeps"), (1, "the heron sleeps"), (400, "the heron wakes"))
    found = find(home, "heron")
    assert said(found) == ["the heron sleeps", "the heron wakes"]
    assert (found.hits[0].times, found.hits[0].at[:10]) == (2, "2029-12-31")


def test_HF25_an_old_copy_that_took_the_room_first_changes_no_order(home: Home, talk: str) -> None:
    """The old copy is alone in its part of the time and has its turn before the newer one."""
    recent = [(day, f"the heron was seen on the lake, day {day}") for day in range(1, 30)]
    say(home, talk, (800, "the heron sleeps"), *recent, (25.5, "the heron sleeps"))
    found = find(home, "heron", limit=1_000)
    days = [hit.at for hit in found.hits]
    assert days == sorted(days, reverse=True)
    assert [hit.times for hit in found.hits if hit.text == "the heron sleeps"] == [2]


@pytest.mark.parametrize("days", ["0.001", "1e-300", "1", "1e300"])
@pytest.mark.parametrize("least", ["0", "0.0", "1"])
def test_HF25_every_setting_that_is_allowed_works(
    home: Home, talk: str, workspace: Path, days: str, least: str
) -> None:
    """Also with a stored name: what counts nothing for its age is still there."""
    settings = f"[memory]\nhalf_life_days = {days}\nleast = {least}\n"
    home.config_file.write_text(settings, "utf-8")
    say(home, talk, (9_000, "a heron and an otter"), (8_000, "a heron"), (7_000, "an otter"))
    say(home, talk, (6_000, "a walrus"), (1, "a heron"), *[(n, f"lunch, day {n}") for n in CALM])
    with home.db.tx() as tx:
        put(tx, home.owner, str(workspace.resolve()), "", "walrus", "otter", "yes")
    found = find(home, "heron otter")
    assert sum(hit.times for hit in found.hits) + found.more == 5
    found = find(home, "heron walrus")
    assert sum(hit.times for hit in found.hits) + found.more == 5
    assert len(found.hits) == 4


def test_HF25_a_text_from_a_clock_that_was_ahead_does_no_harm(home: Home, talk: str) -> None:
    say(home, talk, (-900, "the heron of tomorrow"), (3, "the heron of today"))
    assert said(find(home, "heron")) == ["the heron of tomorrow", "the heron of today"]


def test_HF25_with_a_stored_name_the_old_answer_is_found_too(
    home: Home, talk: str, workspace: Path
) -> None:
    say(home, talk, (800, "The port of billing is 4117."), *CROWD)
    with home.db.tx() as tx:
        put(tx, home.owner, str(workspace.resolve()), "", "invoices", "billing", "yes")
    found = find(home, "port of invoices")
    assert "The port of billing is 4117." in said(found)
    assert tokens(render(found)) <= 2_000


# --- A note that replaces another one ------------------------------------------------------------


def test_HF26_a_replaced_note_stands_behind_everything_and_says_so(
    home: Home, talk: str, workspace: Path
) -> None:
    old = notes.remember(home, home.owner, workspace, "The billing port is 8080")
    say(home, talk, (2_000, "billing was slow"), (2_000, "The billing port is 8080"))
    new = notes.remember(home, home.owner, workspace, "The billing port is 9090", old)
    for settings in ("", ON):
        home.config_file.write_text(settings, "utf-8")
        found = find(home, "billing port", now=datetime.now(UTC))
        assert said(found) == [
            "The billing port is 9090",
            "The billing port is 8080",  # somebody else said it too, and that is not replaced
            "billing was slow",
            "The billing port is 8080",
        ]
        assert [hit.mark[:8] for hit in found.hits] == ["", "", "", "replaced"]
        assert f"replaced on {found.hits[0].at[:10]} by {new}" in render(found)
        assert (found.hits[1].times, found.hits[3].times) == (1, 1)


def test_HF26_when_the_new_note_is_forgotten_the_old_one_counts_again(
    home: Home, workspace: Path
) -> None:
    first = notes.remember(home, home.owner, workspace, "The billing port is 1")
    second = notes.remember(home, home.owner, workspace, "The billing port is 2", first)
    third = notes.remember(home, home.owner, workspace, "The billing port is 3", second)

    def marks() -> dict[str, str]:
        return {hit.text[-1]: hit.mark[-len(first) :] for hit in find(home, "billing").hits}

    assert marks() == {"3": "", "2": third, "1": second}
    done = forget.forget(home, "note", second)
    assert (done.left, done.unfinished) == ([], [])
    assert marks() == {"3": "", "1": third}, "the third had replaced what replaced it"
    forget.forget(home, "note", third)
    assert marks() == {"1": ""}
    again = notes.remember(home, home.owner, workspace, "The billing port is 4", first)
    assert marks() == {"4": "", "1": again}


def test_HF26_only_an_own_note_about_the_same_folder_can_be_replaced(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    there = tmp_path / "there"
    there.mkdir()
    old = notes.remember(home, home.owner, workspace, "The billing port is 1")
    for owner, folder, note in (
        (home.owner, there, old),
        ("p2", workspace, old),
        (home.owner, workspace, "note_nothere"),
    ):
        with pytest.raises(CoreError, match="There is no note"):
            notes.remember(home, owner, folder, "The billing port is 2", note)
    new = notes.remember(home, home.owner, workspace, "The billing port is 2", old)
    with pytest.raises(CoreError, match=f"replaced already, by {new}"):
        notes.remember(home, home.owner, workspace, "The billing port is 3", old)
    assert home.db.read().execute("SELECT count(*) FROM notes").fetchone()[0] == 2
