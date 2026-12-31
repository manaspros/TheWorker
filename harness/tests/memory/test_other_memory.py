"""HF24: whatever somebody else's memory does, it breaks no privacy, no forgetting and no search."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from theworker_harness.context import records
from theworker_harness.context.names import put
from theworker_harness.context.place import Reach, project_of
from theworker_harness.context.records import Found, Records, Used, render
from theworker_harness.context.tools import context_tools
from theworker_harness.core import chat, forget, memories, names, tasks, tick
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
    called, version = "pieces" if name == EXAMPLE else "good", str(options.get("version", "1"))
    agreed = Said(called, version, sends_out, False, load.fingerprint(options))
    memories.choose(home, full, agreed)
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
    assert "worker memory use words" in str(done.unfinished)  # what the person can do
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


def test_HF23_another_version_gets_all_texts_anew_after_a_yes(
    home: Home, two: dict[str, str]
) -> None:
    use(home, "Newer", version="1")
    find(home, "heron")
    first = records.used(home.db.read())
    use(home, "Newer", version="2")
    assert Records(home.db).counts(home.owner) == (0, 4)
    assert len(find(home, "heron").hits) == 4
    second = records.used(home.db.read())
    assert (first.version, second.version) == ("1", "2")
    assert first.folder != second.folder


def test_HF23_what_nobody_agreed_to_gets_no_text_and_no_question(
    home: Home, two: dict[str, str], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    told = tmp_path / "told"
    full = use(home, "TellsQuestions", to=str(told), url="local-Zqxk")
    find(home, "heron")
    agreed, before = records.used(home.db.read()), told.read_text("utf-8")
    config = home.config_file.read_text("utf-8")
    home.config_file.write_text(config.replace("local-Zqxk", "https://elsewhere-Zqxk"), "utf-8")
    message(home, two["talk"], "The heron is new.", 9)
    for _ in range(2):
        with pytest.raises(NotAnswered) as error:
            find(home, "heron")
        assert "[memory.options]" in str(error.value)
        assert f"worker memory use {full}" in str(error.value)
        assert "Zqxk" not in str(error.value) + caplog.text
    assert "Zqxk" not in str([tuple(r) for r in home.db.read().execute("SELECT * FROM settings")])
    assert (told.read_text("utf-8"), records.used(home.db.read())) == (before, agreed)
    # The options that the person agreed to count again as they are.
    home.config_file.write_text(config, "utf-8")
    assert "The heron is new." in texts(find(home, "heron"))
    assert records.used(home.db.read()) == agreed


@pytest.mark.parametrize(
    ("said", "what"),
    [
        (Said("good", "0", "", False), "its version, 0 before and 1 now"),
        (Said("better", "1", "", False), "its name, better before and good now"),
    ],
)
def test_HF23_a_memory_that_says_something_else_is_not_used(
    home: Home, two: dict[str, str], said: Said, what: str
) -> None:
    home.config_file.write_text("", "utf-8")
    agreed = Said(said.name, said.version, "", False, load.fingerprint({}))
    memories.choose(home, f"{BAD}:Good", agreed)
    with pytest.raises(NotAnswered) as error:
        find(home, "heron")
    assert what in str(error.value)
    assert f"worker memory use {BAD}:Good" in str(error.value)
    assert Records(home.db).counts(home.owner) == (0, 4)


def test_HF23_one_with_another_version_at_each_start_makes_no_folders(
    home: Home, two: dict[str, str]
) -> None:
    use(home, "NewEachTime")
    for _ in range(3):
        with pytest.raises(NotAnswered, match="its version"):
            find(home, "heron")
        load.close(home.path, 2)
    assert len(list((home.path / "memory").iterdir())) == 1
    memories.choose(home, "words", None)
    assert len(find(home, "heron").hits) == 4


def until(true: Callable[[], bool]) -> None:
    end = time.monotonic() + 15
    while not true():
        assert time.monotonic() < end, "it did not come"
        time.sleep(0.02)


def test_HF24_after_a_change_the_old_memory_gets_no_more_and_no_text_is_lost(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    """Another program is just giving the old one its first texts."""
    talk = chat.create_chat(home, home.owner, workspace)
    for n in range(50):
        message(home, talk, f"The heron number {n} sleeps", 4)
    use(home, "Waits", at=str(tmp_path))
    given = tmp_path / "given"
    code = (
        "import sys; from pathlib import Path; from theworker_harness.home import Home;"
        " from theworker_harness.context.records import Records;"
        " home = Home.open(Path(sys.argv[1])); Records(home.db).catch_up(home.owner, 15)"
    )
    with subprocess.Popen([sys.executable, "-c", code, str(home.path)]) as other:
        until(given.exists)
        memories.choose(home, "words", None)
        (tmp_path / "go on").touch()
        assert other.wait(20) == 0
    assert len(given.read_text("utf-8").split()) == 20, "only what it was given before"
    while Records(home.db).catch_up(home.owner):
        pass
    for n in range(50):
        assert f"The heron number {n} sleeps" in texts(find(home, f"heron number {n}"))
    assert forget.finish(home) == []
    assert list((home.path / "memory").iterdir()) == []


def test_HF24_after_one_that_hangs_going_back_to_the_words_loses_no_text(
    home: Home, two: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(home, "Waits", at=str(tmp_path))
    monkeypatch.setattr(load, "ANSWER_S", 0.3)
    with pytest.raises(NotAnswered, match="did not answer"):
        find(home, "heron")
    (late,) = [one for one in threading.enumerate() if one.name.startswith("memory ")]
    memories.choose(home, "words", None)
    (tmp_path / "go on").touch()
    late.join(10)
    assert not late.is_alive()
    assert Records(home.db).counts(home.owner) == (0, 4), "nothing is noted as given"
    assert len(find(home, "heron").hits) == 4


def test_HF24_a_change_just_before_the_old_memory_is_given_texts_stops_it(
    home: Home, two: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    told = tmp_path / "told"
    use(home, "TellsQuestions", to=str(told))
    real = Records._texts

    def meanwhile(self: Records, *args: object) -> object:
        found = real(self, *args)  # type: ignore[arg-type]
        records.switch(home.db, Used(), instead_of=records.used(home.db.read()))
        return found

    with monkeypatch.context() as patch:
        patch.setattr(Records, "_texts", meanwhile)
        Records(home.db).catch_up(home.owner)
    assert not told.exists()
    assert Records(home.db).counts(home.owner) == (0, 4)


def test_HF24_a_change_away_from_the_words_in_the_middle_loses_no_text(
    home: Home, two: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = Records._look_up

    def meanwhile(self: Records, *args: object) -> None:
        real(self, *args)  # type: ignore[arg-type]
        records.switch(home.db, Used(BAD, folder="m_1"), instead_of=Used())

    with monkeypatch.context() as patch:
        patch.setattr(Records, "_look_up", meanwhile)
        Records(home.db).catch_up(home.owner)
    assert Records(home.db).counts(home.owner) == (0, 4)
    assert "words_" not in str(tables(home))


def test_HF24_the_old_memory_does_not_speak_for_the_new_one_about_a_deleted_text(
    home: Home, two: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    use(home, "Good")
    find(home, "heron")
    with home.db.tx() as tx:
        tx.execute("DELETE FROM messages WHERE chat_id = ?", (two["talk"],))
    old = Records(home.db)._other()
    assert old is not None
    new = replace(records.used(home.db.read()), folder="m_new")
    records.switch(home.db, new, instead_of=records.used(home.db.read()))
    with home.db.tx() as tx:
        tx.execute("INSERT INTO records_gone(seq, owner) VALUES (1, ?)", (home.owner,))
    with monkeypatch.context() as patch:
        patch.setattr(Records, "_other", lambda self: old)
        Records(home.db).catch_up(home.owner)
    assert home.db.read().execute("SELECT count(*) FROM records_gone").fetchone()[0] == 1


KEY = "sk-ant-api03-" + "Zq7x" * 9


@pytest.mark.parametrize("name", ["TellsQuestions", "TellsQuestionsAndNames"])
def test_HF24_a_key_in_a_question_does_not_reach_another_memory(
    home: Home, workspace: Path, tmp_path: Path, name: str
) -> None:
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, f"The port of billing is 4117, the key is {KEY}")
    told = tmp_path / "told"
    use(home, name, to=str(told))
    names.add(home, home.owner, workspace, "invoices", "billing")
    with (
        home.db.tx() as tx
    ):  # `names.add` refuses it. An older one may not have been known as a key
        put(tx, home.owner, str(workspace.resolve()), "", "invoices", KEY, "yes")
    for query in (f"port of invoices {KEY}", "x " * 480 + KEY):  # the second is cut in the key
        find(home, query)
    said = told.read_text("utf-8")
    assert "question: port of invoices" in said
    assert "billing" in said.split("question:", 1)[1]
    assert "Zq7x" not in said
    memories.choose(home, "words", None)
    assert find(home, "port of invoices").hits


def test_HF24_the_words_of_an_error_reach_no_log(
    home: Home, workspace: Path, caplog: pytest.LogCaptureFixture
) -> None:
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, "The heron Zqxkplanted sleeps")
    use(home, "RaisesWithTexts")
    asyncio.run(tick._index(home))
    assert "failed with ValueError" in caplog.text
    assert "Zqxkplanted" not in caplog.text
    with pytest.raises(NotAnswered) as error:
        find(home, "heron")
    assert "Zqxkplanted" not in "".join(traceback.format_exception(error.value))
    memories.choose(home, "words", None)
    find(home, "heron")
    use(home, "RaisesOurs")
    with pytest.raises(NotAnswered, match="failed with NotAnswered") as error:
        find(home, "heron")
    assert "Zqxkplanted" not in "".join(traceback.format_exception(error.value)) + caplog.text


@pytest.mark.parametrize("name", ["Closes", "ClosesNothing"])
def test_HF24_what_the_old_memory_had_open_is_closed(
    home: Home, two: dict[str, str], tmp_path: Path, name: str, caplog: pytest.LogCaptureFixture
) -> None:
    told = tmp_path / "told"
    use(home, name, to=str(told), fails=True)
    assert find(home, "heron").hits
    memories.choose(home, "words", None)
    assert forget.finish(home) == []
    assert list((home.path / "memory").iterdir()) == []
    if name == "Closes":
        assert told.read_text("utf-8") == "closed, same thread: True"
        assert "ValueError" in caplog.text
        assert "the heron" not in caplog.text


@pytest.mark.parametrize("name", ["Hangs", "Good"])
def test_HF24_a_memory_whose_folder_is_gone_does_not_start_empty(
    home: Home, two: dict[str, str], name: str
) -> None:
    use(home, name, seconds=0)
    find(home, "heron")
    load.close(home.path, 2)
    (folder,) = (home.path / "memory").iterdir()
    folder.rmdir()
    with pytest.raises(NotAnswered, match="failed with FileNotFoundError"):
        find(home, "heron")
    use(home, name, seconds=0)  # it is given everything again
    assert len(find(home, "heron").hits) == 4


def test_a_number_of_days_that_is_too_large_is_said(home: Home) -> None:
    home.config_file.write_text(f"[memory]\nhalf_life_days = 1{'0' * 400}\n", "utf-8")
    with pytest.raises(NotAnswered, match="half_life_days has to be"):
        find(home, "heron")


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
    home.config_file.write_text("[memory.options]\nneighbours = true\n", "utf-8")
    assert load.settings(home.path).neighbours
