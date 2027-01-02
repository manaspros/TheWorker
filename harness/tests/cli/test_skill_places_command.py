"""`worker skills` with places, publishing and measuring (docs/SKILLS.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from theworker_harness.cli import signin, skills
from theworker_harness.cli.main import build_parser, main
from theworker_harness.connect import person
from theworker_harness.home import Home
from theworker_harness.skills import places, registry

SKILL = "---\nname: tidy-notes\ndescription: Keep meeting notes tidy.\n---\nKeep it short.\n"


class Worker:
    def __init__(self, home: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.home, self._capsys = home, capsys

    def __call__(self, *words: str) -> tuple[int, str]:
        code = main(["--home", str(self.home), *words])
        said = self._capsys.readouterr()
        return code, said.out + said.err


@pytest.fixture
def worker(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Worker:
    return Worker(tmp_path / "home", capsys)


def add(worker: Worker, tmp_path: Path, text: str = SKILL) -> None:
    folder = tmp_path / "tidy-notes"
    folder.mkdir(exist_ok=True)
    (folder / "SKILL.md").write_text(text, "utf-8")
    assert worker("skills", "add", str(folder))[0] == 0
    home = Home.open(worker.home)
    assert worker("skills", "approve", registry.list_(home)[-1].digest[:8], "--yes")[0] == 0
    home.db.close()


def test_HS10_publish_says_what_others_see_and_refuses_a_path(
    worker: Worker, tmp_path: Path
) -> None:
    add(worker, tmp_path, SKILL + f"See {Path.home()}\n")
    code, said = worker("skills", "publish", "tidy-notes", str(tmp_path / "index"), "--as", "asha")
    assert code != 0
    assert "SKILL.md line 6" in said
    assert not (tmp_path / "index").exists()


def test_HS09_places_search_install_and_take_back(worker: Worker, tmp_path: Path) -> None:
    add(worker, tmp_path)
    where = str(tmp_path / "index")
    assert worker("skills", "places", "add", where, "--as", "asha")[0] == 0
    code, said = worker("skills", "publish", "tidy-notes", "asha", "--yes")
    assert code == 0
    assert "publisher name asha" in said
    assert "SKILL.md" in said
    assert "yours" in worker("skills", "places")[1]
    assert worker("skills", "unpublish", "tidy-notes", "--to", "asha", "--reason", "old")[0] == 0
    assert worker("skills", "updates")[1].strip() == "Nothing newer."
    assert worker("skills", "updates", "--daily", "on")[0] == 0


def test_HS14_measuring_needs_a_terminal(worker: Worker, tmp_path: Path) -> None:
    add(worker, tmp_path)
    code, said = worker("skills", "measure", "tidy-notes", "--task", "task_1")
    assert code != 0
    assert "terminal" in said
    assert "never measured" in worker("skills", "measure", "tidy-notes")[1]


def test_HS18_a_process_of_a_run_changes_nothing_from_the_command_line(
    worker: Worker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(worker, tmp_path)
    monkeypatch.setattr(signin, "interactive", lambda: True)
    monkeypatch.setattr(person, "at_a_terminal", lambda: True)
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    where = str(tmp_path / "index")
    for words in (
        ("places", "add", where, "--as", "asha"),
        ("places", "remove", "asha"),
        ("publish", "tidy-notes", where, "--as", "asha"),
        ("unpublish", "tidy-notes", "--to", where, "--reason", "x", "--as", "asha"),
        ("update", "tidy-notes"),
        ("updates", "--daily", "on"),
        ("measure", "tidy-notes", "--task", "task_1"),
        ("leave-out", "tidy-notes", "--model", "claude"),
        ("suspend", "tidy-notes"),
        ("revoke", "tidy-notes", "--reason", "x"),
        ("rollback", "tidy-notes"),
        ("place", "tidy-notes", "--for", "claude"),
        ("install", "tidy-notes", "--from", where),
    ):
        code, said = worker("skills", *words)
        assert code != 0, words
        assert "process of a run" in said, words


def state(home: Path) -> tuple[list[str], dict[str, bytes]]:
    opened = Home.open(home)
    rows = list(opened.db.read().iterdump())
    opened.db.close()
    files = {
        p.relative_to(home).as_posix(): p.read_bytes()
        for p in home.rglob("*")
        if p.is_file() and not p.name.startswith("worker.db") and "locks" not in p.parts
    }
    return rows, files


def test_HS18_no_skills_command_stores_anything_for_a_run(
    worker: Worker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every subcommand is listed here, so that a new one cannot be forgotten."""
    add(worker, tmp_path)
    where = str(tmp_path / "index")
    assert worker("skills", "places", "add", where, "--as", "asha")[0] == 0
    assert worker("skills", "publish", "tidy-notes", where, "--as", "asha", "--yes")[0] == 0
    folder = str(tmp_path / "tidy-notes")
    every: dict[str, list[tuple[str, ...]] | None] = {
        "list": [()],
        "search": [("notes",), ("notes", "--from", where)],
        "add": [(folder,), ("--starters",)],
        "show": [("tidy-notes",)],
        "approve": [("tidy-notes", "--yes")],
        "suspend": [("tidy-notes",)],
        "rollback": [("tidy-notes",)],
        "run": None,  # a run is told to use it (core/piece.py): it runs approved commands only
        "restore": [("tidy-notes",)],
        "expire": [("tidy-notes", "3d")],
        "revoke": [("tidy-notes", "--reason", "x")],
        "publish": [("tidy-notes", where, "--as", "asha", "--yes")],
        "install": [("tidy-notes", "--from", where)],
        "place": [("tidy-notes", "--for", "claude")],
        "unplace": [("tidy-notes", "--for", "claude")],
        "log": [()],
        "places": [(), ("add", where, "--as", "asha"), ("remove", "asha")],
        "unpublish": [("tidy-notes", "--to", where, "--reason", "x", "--as", "asha")],
        "updates": [(), ("--daily", "on")],
        "update": [("tidy-notes",)],
        "measure": [("tidy-notes",), ("tidy-notes", "--task", "task_1")],
        "leave-out": [("tidy-notes", "--model", "claude")],
    }

    def commands(parser: Any) -> Any:
        found = (getattr(a, "choices", None) for a in parser._actions)
        return next(choices for choices in found if isinstance(choices, dict))

    assert set(commands(commands(build_parser())["skills"])) == set(every)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    before, outside = state(worker.home), sorted(Path(where).rglob("*"))
    for name, ways in every.items():
        for words in ways or ():
            worker("skills", name, *words)
            assert state(worker.home) == before, (name, words)
            assert sorted(Path(where).rglob("*")) == outside, (name, words)


def test_HS10_publish_asks_for_a_yes(
    worker: Worker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(worker, tmp_path)
    where = str(tmp_path / "index")
    code, said = worker("skills", "publish", "tidy-notes", where, "--as", "asha")
    assert code != 0
    assert "--yes" in said
    monkeypatch.setattr(skills, "interactive", lambda: True)
    monkeypatch.setattr(skills, "yes", lambda _: False)
    assert worker("skills", "publish", "tidy-notes", where, "--as", "asha")[0] != 0
    assert not Path(where).exists()
    monkeypatch.setattr(skills, "yes", lambda _: True)
    assert worker("skills", "publish", "tidy-notes", where, "--as", "asha")[0] == 0
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    code, said = worker("skills", "publish", "tidy-notes", where, "--as", "asha", "--yes")
    assert code != 0
    assert "process of a run" in said


def test_HS09_two_places_of_one_name_are_refused_and_no_folder_is_made(
    worker: Worker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(worker, tmp_path)
    monkeypatch.chdir(tmp_path)
    for where in ("team", "public"):
        assert worker("skills", "places", "add", str(tmp_path / where), "--as", "asha")[0] == 0
    home = Home.open(worker.home)
    ids = [places.ident(p) for p in places.all_(home)]
    home.db.close()
    for words in (
        ("publish", "tidy-notes", "asha", "--as", "asha", "--yes"),
        ("unpublish", "tidy-notes", "--to", "asha", "--as", "asha", "--reason", "x"),
    ):
        code, said = worker("skills", *words)
        assert code != 0, words
        assert all(i in said for i in ids), said
        assert not (tmp_path / "asha").exists(), words
    # A bare word that is no place is not made into a folder either.
    code, said = worker("skills", "publish", "tidy-notes", "ahsa", "--as", "asha", "--yes")
    assert code != 0
    assert "no place" in said
    assert not (tmp_path / "ahsa").exists()


def test_HS12_show_has_every_file_of_the_text(worker: Worker, tmp_path: Path) -> None:
    folder = tmp_path / "tidy-notes"
    folder.mkdir()
    (folder / "SKILL.md").write_text(SKILL, "utf-8")
    (folder / "notes.txt").write_text("line\n" * 2500 + "LAST_LINE_OF_NOTES\n", "utf-8")
    assert worker("skills", "add", str(folder))[0] == 0
    code, said = worker("skills", "show", "tidy-notes")
    assert code == 0
    assert "notes.txt" in said
    assert "LAST_LINE_OF_NOTES" in said


def test_HS11_taking_back_says_the_files_stay(worker: Worker, tmp_path: Path) -> None:
    add(worker, tmp_path)
    assert (
        worker("skills", "publish", "tidy-notes", str(tmp_path / "i"), "--as", "a", "--yes")[0] == 0
    )
    code, said = worker(
        "skills",
        "unpublish",
        "tidy-notes",
        "--to",
        str(tmp_path / "i"),
        "--as",
        "a",
        "--reason",
        "x",
    )
    assert code == 0, said
    assert "files are still in the place" in said
    assert "replace the key" in said


def test_HS10_the_confirmation_says_the_counts_that_are_sent(
    worker: Worker, tmp_path: Path
) -> None:
    add(worker, tmp_path)
    code, said = worker(
        "skills", "publish", "tidy-notes", str(tmp_path / "i"), "--as", "a", "--yes"
    )
    assert code == 0
    assert "0 passed and 0 failed tasks" in said


def test_HS18_init_in_a_run_stores_no_starter_skills(
    worker: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    worker("init")
    home = Home.open(worker.home)
    assert registry.list_(home) == []
    home.db.close()
