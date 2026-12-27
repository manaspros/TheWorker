"""`worker recall`: what was said before, for the person."""

from __future__ import annotations

from pathlib import Path

import pytest
from cli_support import Run

from theworker_harness.core import chat, tasks
from theworker_harness.home import Home

pytest_plugins = ("cli_fixtures",)

_VARIABLES = ("CLAUDECODE", "AI_AGENT", "WORKER_RUN_ID", "WORKER_RUN_TOKEN")


@pytest.fixture(autouse=True)
def by_hand(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("theworker_harness.connect.person.in_a_run", lambda: False)
    monkeypatch.setattr("theworker_harness.connect.person.agent_of", lambda: "another program")


def test_recall_shows_who_said_it_and_when(
    cli: Run, home: Home, workspace: Path, tmp_path: Path
) -> None:
    tasks.create(home, home.owner, "Feed the heron", workspace)
    other = tmp_path / "other"
    other.mkdir()
    chat.create_chat(home, home.owner, other, title="x")
    tasks.create(home, home.owner, "Paint the heron", other)
    code, out = cli("recall", "heron")
    assert code == 0
    assert "you gave the task" in out
    assert "Feed the heron" in out
    assert "Paint the heron" in out
    code, out = cli("recall", "--here", "heron")
    assert "Feed the heron" in out
    assert "Paint the heron" not in out
    assert "Nothing in the record matches" in cli("recall", "walrus")[1]


@pytest.mark.parametrize("name", _VARIABLES)
def test_an_agent_does_not_read_everything_with_it(
    cli: Run, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    from theworker_harness.connect import person

    monkeypatch.undo()
    monkeypatch.setattr("theworker_harness.connect.person.in_a_run", lambda: False)
    for one in _VARIABLES:
        monkeypatch.delenv(one, raising=False)
    monkeypatch.setenv(name, "1")
    assert person.an_agent()


def test_an_agent_is_refused(cli: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_AGENT", "1")
    code, out = cli("recall", "heron")
    assert code != 0
    assert "only you can use it" in out


def test_a_note_is_written_down_and_found(
    cli: Run, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(workspace)
    code, out = cli("remember", "the", "heron", "sleeps at noon")
    assert code == 0
    assert "worker forget note note_" in out
    assert "you wrote down: the heron sleeps at noon" in cli("recall", "--here", "heron")[1]
    monkeypatch.setenv("AI_AGENT", "1")
    code, out = cli("remember", "the heron flew off")
    assert code != 0
    assert "an agent cannot write one" in out
