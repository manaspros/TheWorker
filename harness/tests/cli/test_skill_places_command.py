"""`worker skills` with places, publishing and measuring (docs/SKILLS.md)."""

from __future__ import annotations

from pathlib import Path

import pytest

from theworker_harness.cli import signin
from theworker_harness.cli.main import main
from theworker_harness.connect import person
from theworker_harness.home import Home
from theworker_harness.skills import registry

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
    code, said = worker("skills", "publish", "tidy-notes", "asha")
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
