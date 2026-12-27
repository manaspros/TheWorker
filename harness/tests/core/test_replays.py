"""Which ended tasks could be done again, and why not the others."""

from __future__ import annotations

from pathlib import Path
from typing import NoReturn

import pytest
from core_support import Clock, git_in, has, start_repo
from model_support import CONFIG, Cast, give, opus_and_haiku, work

from theworker_harness.connect import bots
from theworker_harness.core import choices, orchestrate, replays, tasks
from theworker_harness.core.orchestrate import Part
from theworker_harness.home import Home
from theworker_harness.types import Contract, FileCheck, PersonCheck

pytest_plugins = ("core_fixtures",)


@pytest.fixture(autouse=True)
def config(home: Home) -> None:
    home.config_file.write_text(CONFIG, "utf-8")


async def ended(home: Home, folder: Path, number: int, cast: Cast, **options: object) -> str:
    task_id = give(home, folder, number, **options)
    await work(home, cast)
    if tasks.get(home, "local", task_id).open:
        tasks.cancel(home, "local", task_id)
    return task_id


async def test_HF06_counted_and_left_out_are_all_ended_tasks(
    home: Home, workspace: Path, clock: Clock, tmp_path: Path
) -> None:
    ignore = "\n".join(f"{n}.txt" for n in range(1, 20))
    repo = start_repo(tmp_path / "repo", {"base.txt": "x", ".gitignore": ignore})
    cast = opus_and_haiku()
    good = await ended(home, repo, 1, cast)
    await ended(home, workspace, 2, cast)  # no git
    await ended(home, repo, 3, cast, access="full")
    judged = Contract(checks=[FileCheck(path="4.txt"), PersonCheck()])
    await ended(home, repo, 4, cast, contract=judged)
    bot = bots.create(home, home.owner, "Helper")
    await ended(home, repo, 5, cast, bot_id=bot)
    cast.parts["opus"].does = lambda n: False
    await ended(home, repo, 6, cast)
    cast.parts["opus"].does = lambda n: True
    tasks.cancel(home, "local", give(home, repo, 7))  # no run
    parent = give(home, repo, 8, contract=has("9.txt"))
    (part,) = orchestrate.split(home, "local", parent, [Part("9", "9", has("9.txt"))])
    await work(home, cast)
    for task_id in (part, parent):
        if tasks.get(home, "local", task_id).open:
            tasks.cancel(home, "local", task_id)
    (repo / "mine.txt").write_text("not committed", "utf-8")
    await ended(home, repo, 10, cast)
    give(home, repo, 11, contract=Contract(checks=[PersonCheck()]))  # still open: not counted
    old = await ended(home, repo, 12, cast)
    with home.db.tx() as tx:  # it began before this was written down
        tx.execute("DELETE FROM task_starts WHERE task_id = ?", (old,))

    found = replays.count(home, "local")
    ended_ = [t for t in tasks.list_(home, "local") if not t.open]
    assert found.ended == len(ended_)
    assert found.possible + sum(found.left_out.values()) == found.ended
    assert found.possible == 1
    said = " | ".join(found.left_out)
    for part in (
        "not in a git repository",
        "full access",
        "did not decide alone",
        "belongs to a bot",
        "never proven",
        "no model worked on it",
        "not committed when it began",
        "is not known",
        "part of another task",
    ):
        assert part in said
    row = (
        home.db.read()
        .execute("SELECT commit_id FROM task_starts WHERE task_id = ?", (good,))
        .fetchone()
    )
    assert row["commit_id"] == git_in(repo, "rev-parse", "HEAD")


async def test_looking_changes_nothing_in_the_folder(
    home: Home, clock: Clock, tmp_path: Path
) -> None:
    repo = start_repo(tmp_path / "repo", {"base.txt": "x"})
    git_in(repo, "status")
    index = (repo / ".git" / "index").read_bytes()
    (repo / "base.txt").touch()
    assert replays._commit(repo)[0] is not None
    assert (repo / ".git" / "index").read_bytes() == index


async def test_the_numbers_for_later(
    home: Home, workspace: Path, clock: Clock, tmp_path: Path
) -> None:
    repo = start_repo(tmp_path / "repo", {"base.txt": "x", ".gitignore": "*.txt"})
    cast = opus_and_haiku()
    for number in (1, 2):
        await ended(home, repo, number, cast)
    clock.move(days=40)
    await ended(home, repo, 3, cast)
    cast.parts["opus"].does = lambda n: False
    task_id = give(home, workspace, 4)
    for _ in range(2):
        await work(home, cast)
        clock.move(days=1)
    tasks.cancel(home, "local", task_id)
    _, later = replays.numbers(home, "local")
    assert [(x.now, x.wanted) for x in later] == [(1, 10), (3, 20), (1, 10), (0, 20)]


@pytest.mark.parametrize("kind", ["broken config", "repository that moved"])
async def test_a_repository_that_git_cannot_read_stops_no_run(
    home: Home, workspace: Path, tmp_path: Path, clock: Clock, kind: str
) -> None:
    """Nobody here uses any of this. The task starts as it would without it."""
    main = start_repo(tmp_path / "main", {"base.txt": "x"})
    folder = main
    if kind == "broken config":
        (main / ".git" / "config").write_text("[broken\n", "utf-8")
    else:
        folder = tmp_path / "linked"
        git_in(main, "worktree", "add", "-q", str(folder))
        main.rename(tmp_path / "moved")
    cast = opus_and_haiku()
    task_id = give(home, folder, 1)
    await work(home, cast)
    assert cast.asked == ["opus"]
    assert tasks.get(home, "local", task_id).status == "done"
    row = home.db.read().execute("SELECT commit_id, why_not FROM task_starts").fetchone()
    assert tuple(row) == (None, "git could not look at its folder")


@pytest.mark.parametrize("broken", ["_note_start", "_picks", "_counted"])
async def test_a_fault_in_what_is_counted_or_chosen_stops_no_run(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    def fails(*_: object) -> NoReturn:
        raise ValueError("a fault of ours")

    monkeypatch.setattr(choices, "drawn", lambda task_id, every: False)
    limit = choices.Limit("money", 1_000_000)
    seen = choices.terms(home, "local", "claude", "haiku", "code", workspace, ["claude"], limit)
    choices.begin(home, "local", seen, ["claude"])
    monkeypatch.setattr(replays if broken == "_note_start" else choices, broken, fails)
    cast = opus_and_haiku()
    task_id = give(home, workspace, 1)
    await work(home, cast)
    assert cast.asked == ["opus" if broken == "_picks" else "haiku"]
    assert tasks.get(home, "local", task_id).status == "done"
