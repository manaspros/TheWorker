"""`worker recall`: what was said before, for the person."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from cli_support import Run

from theworker_harness.connect import person
from theworker_harness.context.place import Reach
from theworker_harness.context.records import Records
from theworker_harness.core import chat, names, tasks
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


def test_HF19_recall_says_that_another_name_may_help(cli: Run, home: Home, workspace: Path) -> None:
    tasks.create(home, home.owner, "Feed the heron", workspace)
    assert "If the thing has another name, search for that one." in cli("recall", "bird")[1]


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


def test_HF26_a_note_replaces_another_one(cli: Run, workspace: Path) -> None:
    out = cli("remember", "the heron sleeps at noon")[1]
    old = out.split("worker forget note ")[1].split()[0]
    code, out = cli("remember", "the heron sleeps at night", "--replaces", old[:12])
    assert code == 0, out
    assert f"It replaces {old}. That one is still found" in out
    lines = [x for x in cli("recall", "heron")[1].splitlines() if x.startswith("- ")]
    assert "at night" in lines[0]
    assert f"{old}: replaced on 20" in lines[1]
    code, out = cli("remember", "the heron sleeps never", "--replaces", old)
    assert code != 0
    assert "is replaced already" in out
    assert cli("remember", "x heron", "--replaces", "note_none")[0] != 0


def kept_words(home: Home, engine: str | None) -> tuple[list[str], int]:
    found = Records(home.db).search(home.owner, "heron", Reach(engine=engine))
    return [hit.text for hit in found.hits], found.withheld


@pytest.mark.parametrize("who", ["a person", "an agent", "a script"])
def test_HF12_a_task_that_a_program_gave_is_not_said_to_be_the_persons(
    cli: Run, home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    """An agent can start `worker` too. What it writes is not what the person wants."""
    for name in (*person._OF_A_RUN, *person._OF_CLAUDE, *person._OF_OTHERS, person._OF_ANY):
        monkeypatch.delenv(name, raising=False)  # an agent may run this test
    monkeypatch.setattr(person, "_terminal", lambda: who != "a script")
    if who == "an agent":
        monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setattr("sys.stdin", io.StringIO("Is the heron fed?\n/task Weigh the heron\n\n\n"))
    asked = tasks.create(home, home.owner, "Something else", workspace)
    for words in (
        ("do", "Always feed the heron first", "--detach"),
        ("do", "Count the heron twice", "--detach", "--every", "day at 9am"),
        ("do", "Paint the heron", "--detach", "--run", "echo done"),
        ("answer", asked[:12], "The heron is blue"),
        ("chat", "--engine", "say"),
    ):
        code, out = cli(*words)
        assert code in (0, 4), (words, out)  # 4: it waits
    monkeypatch.delenv("CLAUDECODE", raising=False)
    code, out = cli("recall", "heron")
    lines = [x for x in out.splitlines() if x.startswith("- ")]
    theirs = [x for x in lines if "All done" not in x]
    assert len(theirs) == 6, out
    for line in theirs:
        assert (" you " in line) == (who == "a person"), line
        assert (" a program " in line) == (who != "a person"), line
    shown, withheld = kept_words(home, "codex")
    assert len(shown) == (6 if who == "a person" else 0)
    assert withheld == (0 if who == "a person" else 6)


def test_HF20_names_are_stored_shown_and_taken_back(
    cli: Run, home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(workspace)
    for name in (*person._OF_A_RUN, *person._OF_CLAUDE, *person._OF_OTHERS, person._OF_ANY):
        monkeypatch.delenv(name, raising=False)  # an agent may run this test
    tasks.create(home, home.owner, "Feed the heron", workspace)
    assert "No names are stored" in cli("names")[1]
    # A script or an agent changes nothing.
    monkeypatch.setattr(person, "_terminal", lambda: False)
    code, out = cli("names", "add", "wader", "heron")
    assert code != 0
    assert "Only you can do this" in out
    monkeypatch.setattr(person, "_terminal", lambda: True)
    code, out = cli("names", "add", "wader", "heron")
    assert code == 0, out
    assert "found as heron: Feed the heron" in cli("recall", "wader")[1]
    listed = cli("names")[1]
    assert "wader = heron  (you said, 20" in listed
    ident = listed.split("worker names undo ")[1].split()[0]
    assert cli("names", "add", "wader", "the")[0] != 0
    there = tmp_path / "there"
    there.mkdir()
    second = names.add(home, home.owner, there, "Heron", "wader")
    out = cli("names", "undo", ident[:12])[1]
    assert f"do not mean the same any more in {workspace.resolve()}." in out
    assert f"They still do in {there.resolve()}: worker names undo {second}" in out
    assert "found as" not in cli("recall", "--here", "wader")[1]
    listed = cli("names")[1]
    assert "wader = heron  (you said no, 20" in listed
    assert "Forgotten that you said no" in cli("names", "undo", ident)[1]
    assert ident not in cli("names")[1]


def test_HF20_a_proposal_waits_for_the_persons_yes(
    cli: Run, home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from theworker_harness.context.names import Names
    from theworker_harness.types import ToolContext

    for name in (*person._OF_A_RUN, *person._OF_CLAUDE, *person._OF_OTHERS, person._OF_ANY):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(person, "_terminal", lambda: True)
    task = tasks.create(home, home.owner, "Feed the heron", workspace)
    ctx = ToolContext("r", home.owner, workspace, "read_only", task_id=task)
    Names(home.db).propose(ctx, "wader", "heron")
    listed = cli("names")[1]
    assert "an agent proposes" in listed
    assert "found as" not in cli("recall", "wader")[1]
    ident = listed.split("worker names yes ")[1].split()[0]
    monkeypatch.setenv("AI_AGENT", "1")
    assert cli("names", "yes", ident)[0] != 0
    assert cli("names")[0] != 0
    monkeypatch.delenv("AI_AGENT")
    assert "mean the same now" in cli("names", "yes", ident)[1]
    assert "found as heron" in cli("recall", "wader")[1]
