"""HF24: a memory is changed, or a text forgotten, while a call of a memory still runs."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.context import records
from theworker_harness.context.records import Records, Used
from theworker_harness.core import chat, forget, leftover, memories
from theworker_harness.core.errors import CoreError
from theworker_harness.home import Home
from theworker_harness.memory import load
from theworker_harness.memory.load import NotAnswered
from theworker_harness.memory.words import Words
from theworker_harness.store.locks import held

from ..context.test_records import message, texts
from .test_contract import BAD, EXAMPLE
from .test_other_memory import find, until, use

_START = (
    "import os, sys, time; from pathlib import Path; from theworker_harness.home import Home;"
    " from theworker_harness.context import records; from theworker_harness.core import memories;"
    " from theworker_harness.context.records import Records; from theworker_harness.memory import"
    " load; from theworker_harness.memory.load import Said; home = Home.open(Path(sys.argv[1]))\n"
)
_GIVE = "Records(home.db).catch_up(home.owner)"


@pytest.fixture(autouse=True)
def ended(home: Home) -> Iterator[None]:
    yield
    load.close(home.path, 2)


@pytest.fixture
def talk(home: Home, workspace: Path) -> str:
    """The chat with the text that is forgotten. There is another one that stays."""
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, "The heron Zqxkplanted sleeps", 4)
    message(home, chat.create_chat(home, home.owner, workspace), "The otter wakes", 5)
    return talk


def program(home: Home, code: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", _START + code, str(home.path)])


def on_disk(home: Home) -> bool:
    files = [p for p in (home.path / "memory").rglob("*") if p.is_file()]
    return any(b"Zqxkplanted" in p.read_bytes() for p in files)


def folders(home: Home) -> list[str]:
    return sorted(p.name for p in (home.path / "memory").iterdir())


def to_the(home: Home, name: str) -> None:
    if name == "words":
        memories.choose(home, "words", None)
    else:
        use(home, name)


@pytest.mark.parametrize("to", ["words", EXAMPLE])
def test_HF24_the_old_memory_writes_late_in_another_program_and_nothing_stays(
    home: Home, talk: str, tmp_path: Path, to: str
) -> None:
    use(home, "SlowWithTexts", at=str(tmp_path))
    old = records.used(home.db.read()).folder
    with program(home, _GIVE) as other:
        until((tmp_path / "began").exists)
        to_the(home, to)
        done = forget.forget(home, "chat", talk)
        assert "still runs" in str(done.unfinished), "it is not said to be forgotten"
        (tmp_path / "go on").touch()
        assert other.wait(20) == 0
    assert forget.finish(home) == []
    assert old not in folders(home)
    assert not on_disk(home)
    assert not list((home.path / "locks").glob(f"*{old}*"))


def test_HF24_the_old_memory_writes_late_in_this_program_and_nothing_stays(
    home: Home, talk: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(home, "SlowWithTexts", at=str(tmp_path))
    with monkeypatch.context() as patch:
        patch.setattr(load, "ANSWER_S", 0.3)
        with pytest.raises(NotAnswered, match="did not answer"):
            find(home, "heron")
    (late,) = [one for one in threading.enumerate() if one.name.startswith("memory ")]
    memories.choose(home, "words", None)
    assert "still runs" in str(forget.forget(home, "chat", talk).unfinished)
    (tmp_path / "go on").touch()
    late.join(10)
    assert forget.finish(home) == []
    assert (folders(home), on_disk(home)) == ([], False)


def test_HF24_what_a_memory_writes_when_it_is_closed_does_not_stay(
    home: Home, talk: str, tmp_path: Path
) -> None:
    """Another program has the old one open and does nothing with it just now."""
    use(home, "WritesAtTheEnd", at=str(tmp_path))
    code = f"{_GIVE}; Path({str(tmp_path / 'began')!r}).touch(); sys.stdin.read(); "
    code += "load.close(home.path, 20)"
    with subprocess.Popen(
        [sys.executable, "-c", _START + code, str(home.path)], stdin=subprocess.PIPE
    ) as other:
        until((tmp_path / "began").exists)
        memories.choose(home, "words", None)
        assert "still runs" in str(forget.forget(home, "chat", talk).unfinished)
        (tmp_path / "go on").touch()
        other.communicate(timeout=20)
    assert forget.finish(home) == []
    assert (folders(home), on_disk(home)) == ([], False)


def test_HF24_a_text_forgotten_while_the_memory_writes_it_is_not_said_to_be_gone(
    home: Home, talk: str, tmp_path: Path
) -> None:
    """No other memory is chosen. What it wrote late is taken out in the next round."""
    use(home, "SlowWithTexts", at=str(tmp_path))
    with program(home, _GIVE) as other:
        until((tmp_path / "began").exists)
        for what, which in (("chat", talk), ("person", home.owner)):
            done = forget.forget(home, what, which)  # type: ignore[arg-type]
            assert "deleted texts are still in the memory" in str(done.unfinished)
        (tmp_path / "go on").touch()
        assert other.wait(20) == 0
    assert "still in the memory" not in str(forget.finish(home))


def test_HF24_an_old_memory_that_hangs_does_not_hold_up_the_new_one(
    home: Home, talk: str, tmp_path: Path
) -> None:
    use(home, "SlowWithTexts", at=str(tmp_path))
    old = records.used(home.db.read()).folder
    with program(home, _GIVE) as other:
        until((tmp_path / "began").exists)
        use(home, EXAMPLE)
        assert len(find(home, "heron otter").hits) == 2
        assert Records(home.db).counts(home.owner) == (2, 0)
        assert "still runs" in str(forget.finish(home))
        other.kill()  # then the operating system lets go of its lock, and the next round deletes
    assert forget.finish(home) == []
    assert folders(home) == [records.used(home.db.read()).folder] != [old]


def _choice(name: str, called: str) -> str:
    said = f"Said({called!r}, '1', '', False, load.fingerprint({{}}))"
    return f"memories.choose(home, {name!r}, {said})"


def test_HF23_of_two_changes_at_once_one_comes_after_the_other(
    home: Home, talk: str, tmp_path: Path
) -> None:
    home.config_file.write_text("# mine\n[limits]\nday = 5\n", "utf-8")
    for turn in range(4):
        go, ready = tmp_path / f"go {turn}", [tmp_path / f"ready {turn} {n}" for n in (1, 2)]
        both = []
        for here, choice in zip(
            ready, (_choice(f"{BAD}:Good", "good"), _choice(EXAMPLE, "pieces")), strict=True
        ):
            wait = f"Path({str(here)!r}).touch()\nwhile not Path({str(go)!r}).exists(): pass\n"
            both.append(program(home, wait + choice))
        until(lambda ready=ready: all(one.exists() for one in ready))  # type: ignore[misc]
        go.touch()
        assert [one.wait(30) for one in both] == [0, 0]
        now = records.used(home.db.read())
        assert load.settings(home.path).use == now.use
        assert "day = 5" in home.config_file.read_text("utf-8")
        assert len(find(home, "heron").hits) >= 1
        load.close(home.path, 2)
        assert forget.finish(home) == []
        assert folders(home) == [now.folder]
    assert not list(home.path.glob("*.part"))


def test_HF23_a_change_during_another_one_is_told_so(
    home: Home, talk: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(records, "CHANGE_S", 0.2)
    with held(records.change_lock(home.path), 0):
        with pytest.raises(CoreError, match="another change of the memory"):
            memories.choose(home, "words", None)
        # The file already names the next one, and the database does not yet.
        home.config_file.write_text(f'[memory]\nuse = "{EXAMPLE}"\n', "utf-8")
        with pytest.raises(NotAnswered, match="is being changed just now"):
            find(home, "heron")


@pytest.mark.parametrize("to", ["words", EXAMPLE])
@pytest.mark.parametrize(
    "ends",
    [
        "o = memories._write\ndef f(*a): o(*a); os._exit(9)\nmemories._write = f\n",
        "records.drop_all = lambda *a: os._exit(9)\n",
        "o = records.switch\ndef f(*a, **k): o(*a, **k); os._exit(9)\nrecords.switch = f\n",
    ],
    ids=["after the file", "in the database", "after the database"],
)
def test_HF23_a_change_that_was_cut_off_leaves_nothing_that_nobody_deletes(
    home: Home, talk: str, ends: str, to: str
) -> None:
    use(home, "Good")
    find(home, "heron")
    load.close(home.path, 2)
    home.config_file.write_text(home.config_file.read_text("utf-8"), "utf-8")
    choice = "memories.choose(home, 'words', None)" if to == "words" else _choice(to, "pieces")
    with program(home, ends + choice) as other:
        assert other.wait(30) == 9
    assert forget.finish(home) == []
    now = records.used(home.db.read())
    assert folders(home) == ([now.folder] if now.folder else [])
    to_the(home, to)
    assert len(find(home, "heron").hits) >= 1
    assert forget.finish(home) == []
    now = records.used(home.db.read())
    assert folders(home) == ([now.folder] if now.folder else [])


def test_HF24_who_waits_behind_a_change_asks_the_new_memory(
    home: Home, talk: str, tmp_path: Path
) -> None:
    use(home, "SlowSearch", at=str(tmp_path))
    Records(home.db).catch_up(home.owner)
    said: list[object] = []

    def ask() -> None:
        try:
            said.append(texts(find(home, "otter")))
        except NotAnswered as error:
            said.append(error)
        finally:
            home.db.close()

    both = [threading.Thread(target=ask) for _ in range(2)]
    both[0].start()
    until((tmp_path / "asked").exists)
    old = Records(home.db)._other()
    both[1].start()
    time.sleep(0.3)  # it waits behind the first one
    memories.choose(home, "words", None)
    for one in both:
        one.join(10)
    assert old is not None
    began = time.monotonic()
    with pytest.raises(NotAnswered, match="was changed at this moment"):
        old.call(lambda memory: 1)
    assert time.monotonic() - began < 0.5
    assert "The otter wakes" in str(said[1])
    assert "hangs" not in str(said) + str([type(one) for one in said])
    assert "did not answer" not in str(said)


def test_HF24_a_check_that_hangs_leaves_no_folder(home: Home, tmp_path: Path) -> None:
    code = (
        f"import tempfile; tempfile.tempdir = {str(tmp_path)!r}; load.ANSWER_S = 0.2\n"
        f"memories.check(home, {f'{BAD}:WritesLater'!r})\n"
        f"while not Path({str(tmp_path / 'wrote')!r}).exists(): time.sleep(0.02)\n"
    )
    with program(home, code) as other:
        assert other.wait(40) == 0
    assert (tmp_path / "wrote").exists(), "it wrote after the check had ended"
    assert list(tmp_path.glob("worker-memory-*")) == []


def test_HF24_a_timeout_of_the_memory_itself_is_an_error(
    home: Home, talk: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its own `TimeoutError` does not count as another program that gives the texts."""
    use(home, "TimesOut")
    with pytest.raises(NotAnswered, match="failed with TimeoutError"):
        find(home, "heron")


def test_switch_makes_the_folder_with_the_change(home: Home) -> None:
    records.switch(home.db, Used("a:B", folder="m_1"), instead_of=Used())
    assert folders(home) == ["m_1"]
    assert json.loads(
        home.db.read().execute("SELECT value FROM settings WHERE key='memory'").fetchone()[0]
    )


def test_HF24_a_change_away_from_the_words_in_the_middle_of_a_search(
    home: Home, talk: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    find(home, "heron")
    count = Words._count
    changed: list[int] = []

    def change() -> None:
        use(home, EXAMPLE)
        home.db.close()

    def change_first(self: Words, *a: Any) -> Any:
        if not changed:
            changed.append(1)
            other = threading.Thread(target=change)
            other.start()
            other.join()
        return count(self, *a)

    monkeypatch.setattr(Words, "_count", change_first)
    assert len(find(home, "heron").hits) == 1
    assert changed


def test_HF24_a_change_away_from_the_words_while_forget_looks_for_what_is_left(
    home: Home, talk: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    find(home, "heron")
    tables = leftover._tables
    changed: list[int] = []

    def change_after(conn: sqlite3.Connection) -> list[str]:
        named = tables(conn)
        if not changed:
            changed.append(1)
            use(home, EXAMPLE)
        return named

    monkeypatch.setattr(leftover, "_tables", change_after)
    assert list(leftover._index(home.db.read(), ["Zqxkplanted"])) == []
    assert changed


def test_HF24_the_settings_are_read_again_when_they_are_replaced_at_this_moment(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    home.config_file.write_text("[memory]\nleast = 0.5\n", "utf-8")
    read = Path.read_bytes
    refused: list[int] = []

    def refuse_twice(path: Path) -> bytes:
        if path == home.config_file and len(refused) < 2:
            refused.append(1)
            raise PermissionError(13, "Permission denied")
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", refuse_twice)
    assert load.settings(home.path).least == 0.5
