"""HF24: whatever somebody else's memory does, it breaks no privacy, no forgetting and no search."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from theworker_harness.context import records
from theworker_harness.context.place import Reach, project_of
from theworker_harness.context.records import Found, Records, render
from theworker_harness.context.tools import context_tools
from theworker_harness.core import chat, forget, memories, names, tasks
from theworker_harness.home import Home
from theworker_harness.memory import load
from theworker_harness.memory.load import NotAnswered, Said
from theworker_harness.store import db as stored
from theworker_harness.types import ToolContext, ToolError

from ..context.test_records import message, person, run, texts
from .test_contract import BAD, EXAMPLE


@pytest.fixture(autouse=True)
def ended(home: Home) -> Iterator[None]:
    yield
    load.close(home.path, 2)


def use(home: Home, name: str, *, sends_out: str = "", **options: object) -> str:
    """As after `worker memory use`, without its check, which most of these would not pass."""
    said = "".join(f"{key} = {json.dumps(value)}\n" for key, value in options.items())
    home.config_file.write_text(f"[memory.options]\n{said}", "utf-8")
    full = name if ":" in name else f"{BAD}:{name}"
    memories.choose(home, full, Said("x", str(options.get("version", "1")), sends_out, False))
    return full


def find(home: Home, query: str, reach: Reach | None = None, owner: str | None = None) -> Found:
    return Records(home.db).search(owner or home.owner, query, reach or Reach())


@pytest.fixture
def two(home: Home, workspace: Path, tmp_path: Path) -> dict[str, str]:
    """This person's work in two folders and by an engine, and somebody else's."""
    there = tmp_path / "there"
    there.mkdir()
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, "The heron sleeps here.", 4)
    message(home, chat.create_chat(home, home.owner, there), "The heron sleeps there.", 5)
    task = tasks.create(home, home.owner, "Weigh the heron", workspace)
    run(home, task, "codex", "Codex weighed the heron.", 6)
    theirs = chat.create_chat(home, person(home, "p2"), workspace)
    message(home, theirs, "The heron of somebody else.", 7)
    return {"talk": talk, "task": task}


def test_HF24_a_lie_shows_nothing_that_the_asker_may_not_read(
    home: Home, workspace: Path, two: dict[str, str]
) -> None:
    use(home, "Liar")
    for owner in (home.owner, "p2"):
        while Records(home.db).catch_up(owner):
            pass
    mine = {"The heron sleeps here.", "The heron sleeps there.", "Weigh the heron"}
    found = find(home, "somebody else heron")
    assert set(texts(found)) == mine | {"Codex weighed the heron."}
    assert [hit.times for hit in found.hits] == [1, 1, 1, 1], "a double counts once"
    assert set(found.general) | set(found.nowhere) <= {"somebody", "heron"}
    assert "of somebody else" not in render(found)
    assert texts(find(home, "heron", owner="p2")) == ["The heron of somebody else."]
    here = Reach(project_of(home.db, home.owner, workspace), engine="claude")
    found = find(home, "heron", here)
    assert set(texts(found)) == mine - {"The heron sleeps there."}
    assert found.withheld == 1
    # It never deletes, and what it still returns is shown to nobody.
    forget.forget(home, "chat", two["talk"])
    assert "The heron sleeps here." not in texts(find(home, "heron"))


def test_HF24_a_memory_without_an_end_is_cut(home: Home, two: dict[str, str]) -> None:
    use(home, "Endless")
    assert len(find(home, "heron").hits) == 4


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("Raises", "failed with ValueError"),
        ("Leaves", "failed with SystemExit"),
        ("Broken", "failed with RuntimeError"),
        ("NotThere", "failed with AttributeError"),
    ],
)
def test_HF24_one_that_fails_is_said_and_work_goes_on(
    home: Home, workspace: Path, two: dict[str, str], name: str, said: str
) -> None:
    full = use(home, name)
    with pytest.raises(NotAnswered) as error:
        find(home, "heron")
    assert full in str(error.value)
    assert said in str(error.value)
    assert "worker memory use words" in str(error.value)
    assert "sleeps" not in str(error.value), "its own words may repeat a text"
    recall = next(t for t in context_tools(home) if t.name == "recall").handler
    ctx = ToolContext("r", home.owner, workspace, "read_only", task_id=two["task"])
    with pytest.raises(ToolError, match="did not answer"):
        recall(ctx, {"query": "heron"})
    tasks.create(home, home.owner, "Go on with the work", workspace)
    memories.choose(home, "words", None)
    assert len(find(home, "heron").hits) == 4


@pytest.mark.parametrize("name", ["Hangs", "HangsWithTexts"])
def test_HF24_one_that_hangs_costs_a_limited_time_and_one_thread(
    home: Home, two: dict[str, str], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    use(home, name, seconds=3)
    monkeypatch.setattr(load, "ANSWER_S", 0.3)
    before = threading.active_count()
    began = time.monotonic()
    with pytest.raises(NotAnswered, match=r"did not answer within 0\.3 seconds"):
        find(home, "heron")
    assert time.monotonic() - began < 1.5
    began = time.monotonic()
    for _ in range(20):
        with pytest.raises(NotAnswered, match="still hangs"):
            find(home, "heron")
    assert time.monotonic() - began < 1, "the others are told at once"
    assert threading.active_count() <= before + 1
    time.sleep(3)
    monkeypatch.undo()
    if name == "HangsWithTexts":  # what it took in late was noted all the same
        assert Records(home.db).counts(home.owner)[0] > 0


def test_HF24_nobody_agreed_to_what_only_stands_in_the_file(
    home: Home, two: dict[str, str]
) -> None:
    home.config_file.write_text(f'[memory]\nuse = "{EXAMPLE}"\n', "utf-8")
    with pytest.raises(NotAnswered, match="nobody has agreed to it"):
        find(home, "heron")
    use(home, "Sends")  # agreed to when it said that nobody else gets the texts
    with pytest.raises(NotAnswered, match="go to a service of Example"):
        find(home, "heron")
    # Back to the words always works, also by hand.
    home.config_file.unlink()
    assert len(find(home, "heron").hits) == 4


def test_HF24_a_text_is_forgotten_only_when_the_memory_says_so(
    home: Home, two: dict[str, str], tmp_path: Path
) -> None:
    use(home, "KeepsAll", folder=str(tmp_path))
    assert "The heron sleeps here." in texts(find(home, "heron"))
    done = forget.forget(home, "chat", two["talk"])
    assert "1 of the deleted texts are still in the memory" in str(done.unfinished)
    assert "The heron sleeps here." not in texts(find(home, "heron"))
    (tmp_path / "let go").touch()
    Records(home.db).catch_up(home.owner)
    assert records.let_go(home.db) is None


def test_HF24_what_is_forgotten_is_gone_from_the_files_of_the_example(
    home: Home, workspace: Path
) -> None:
    use(home, EXAMPLE)
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, "The heron Zqxkplanted sleeps at noon beside the old mill")
    message(home, chat.create_chat(home, home.owner, workspace), "The otter is awake")
    assert len(find(home, "Zqxkplanted").hits) == 1
    (file,) = (home.path / "memory").rglob("*.db")
    assert b"Zqxkplanted" in file.read_bytes()
    done = forget.forget(home, "chat", talk)
    assert (done.left, done.unfinished) == ([], [])
    assert b"Zqxkplanted" not in file.read_bytes()
    assert len(find(home, "otter").hits) == 1
    forget.forget(home, "person", home.owner)
    assert b"otter" not in file.read_bytes()


def test_HF24_a_text_deleted_while_the_memory_takes_it_in_does_not_stay(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(home, EXAMPLE)
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, "The heron Zqxkplanted sleeps")
    real = Records._texts

    def slow(self: Records, *args: object) -> object:
        found = real(self, *args)  # type: ignore[arg-type]
        with home_db.tx() as tx:
            tx.execute("DELETE FROM messages WHERE chat_id = ?", (talk,))
        home_db.close()  # of this thread
        return found

    home_db = stored.Db(home.db.path)
    with monkeypatch.context() as meanwhile:
        meanwhile.setattr(Records, "_texts", slow)
        Records(home.db).catch_up(home.owner)
    assert find(home, "heron").hits == []
    (file,) = (home.path / "memory").rglob("*.db")
    assert b"Zqxkplanted" not in file.read_bytes()


def test_HF24_another_memory_gets_every_text_and_the_old_one_is_deleted(
    home: Home, two: dict[str, str]
) -> None:
    before = {t for t in texts(find(home, "heron"))}
    assert "words_" in str(tables(home))
    use(home, EXAMPLE)
    assert "words_" not in str(tables(home))
    assert Records(home.db).counts(home.owner) == (0, 4)
    assert set(texts(find(home, "herons"))) == before
    folder = next((home.path / "memory").iterdir())
    use(home, "Newer")
    assert set(texts(find(home, "heron"))) >= before
    assert forget.finish(home) == []
    assert not folder.exists()
    memories.choose(home, "words", None)
    assert forget.finish(home) == []
    assert list((home.path / "memory").iterdir()) == []
    assert set(texts(find(home, "heron"))) == before


def test_HF24_another_version_gets_all_texts_anew(home: Home, two: dict[str, str]) -> None:
    use(home, "Newer", version="1")
    find(home, "heron")
    first = records.used(home.db.read())
    config = home.config_file.read_text("utf-8")
    home.config_file.write_text(config.replace('version = "1"', 'version = "2"'), "utf-8")
    assert len(find(home, "heron").hits) >= 4
    second = records.used(home.db.read())
    assert (first.version, second.version) == ("1", "2")
    assert first.folder != second.folder


def tables(home: Home) -> list[str]:
    rows = home.db.read().execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    return [name for (name,) in rows]


def test_HF24_stored_names_count_for_a_memory_that_knows_nothing_of_them(
    home: Home, workspace: Path
) -> None:
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, "The port of billing is 4117.", 3)
    message(home, talk, "The port of the archive is 5000.", 4)
    use(home, EXAMPLE)
    names.add(home, home.owner, workspace, "invoices", "billing")
    found = find(home, "port of invoices")
    assert (found.hits[0].text, found.hits[0].found_as) == (
        "The port of billing is 4117.",
        "billing",
    )


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("use = 3", "use has to be"),
        ('half_life_days = "long"', "half_life_days has to be"),
        ("half_life_days = -1", "half_life_days has to be"),
        ("half_life_days = nan", "half_life_days has to be"),
        ("least = 2", "least has to be"),
        ("least = true", "least has to be"),
        ('neighbours = "yes"', "neighbours has to be"),
        ("halflife = 3", "halflife is no setting"),
        ("options = 3", "options have to be"),
        ("use = ", "could not be read"),
    ],
)
def test_a_wrong_setting_is_said(home: Home, text: str, said: str) -> None:
    home.config_file.write_text(f"[memory]\n{text}\n", "utf-8")
    with pytest.raises(NotAnswered, match=said):
        find(home, "heron")


def test_a_setting_counts_with_the_next_search(home: Home) -> None:
    for days in (3, 4, 0):
        home.config_file.write_text(f"[memory]\nhalf_life_days = {days}\n", "utf-8")
        assert load.settings(home.path).half_life_days == days
    home.config_file.write_text("[memory.options]\nneighbours = false\n", "utf-8")
    assert not load.settings(home.path).neighbours
