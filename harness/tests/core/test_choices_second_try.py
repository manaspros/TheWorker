"""What the usual model finds after a cheaper one tried first and failed."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from core_support import Clock, check_rules, git_in, has, start_repo
from model_support import CONFIG, Cast, give, opus_and_haiku, work

from theworker_harness.core import choices, git, orchestrate, tasks
from theworker_harness.core.choices import Limit
from theworker_harness.core.orchestrate import Part
from theworker_harness.home import Home
from theworker_harness.types import Finished, RunRequest

pytest_plugins = ("core_fixtures",)


@pytest.fixture(autouse=True)
def config(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    home.config_file.write_text(CONFIG, "utf-8")
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: False)


@pytest.fixture
def repo(workspace: Path) -> Path:
    return start_repo(workspace, {"base.txt": "base", ".gitignore": "cache\n"})


def begin(home: Home, folder: Path) -> str:
    limit = Limit("money", 10_000_000)
    seen = choices.terms(home, "local", "claude", "haiku", "code", folder, ["claude"], limit)
    return choices.begin(home, "local", seen, ["claude"])


def leaves(cast: Cast, found: list[dict[str, bool]]) -> None:
    """The cheaper one leaves files. What the usual one finds is noted."""

    def act(request: RunRequest) -> None:
        if request.model == "haiku":
            (request.cwd / "base.txt").write_text("by haiku", "utf-8")
            (request.cwd / "wrong.txt").write_text("by haiku", "utf-8")
            (request.cwd / "cache").write_text("by haiku", "utf-8")
        else:
            found.append(
                {n: (request.cwd / n).exists() for n in ("wrong.txt", "cache")}
                | {"base": (request.cwd / "base.txt").read_text("utf-8") == "base"}
            )

    cast.finish = act


def subtask(home: Home, repo: Path) -> str:
    # The parent is no work of this kind, so only its part takes part in the trial.
    parent = give(home, repo, 9, task_class="other", contract=has("1.txt"))
    (part,) = orchestrate.split(home, "local", parent, [Part("1", "1", has("1.txt"))])
    with home.db.tx() as tx:
        tx.execute("UPDATE tasks SET task_class = 'code' WHERE id = ?", (part,))
    return part


async def test_in_our_own_worktree_the_usual_model_starts_clean(
    home: Home, repo: Path, clock: Clock
) -> None:
    begin(home, repo)
    cast = opus_and_haiku(does=lambda n: False)
    found: list[dict[str, bool]] = []
    leaves(cast, found)
    part = subtask(home, repo)
    await work(home, cast)
    await work(home, cast)
    assert cast.asked[:2] == ["haiku", "opus"]
    # What git ignores stays: a build that took an hour is nobody's mistake.
    assert found[0] == {"wrong.txt": False, "cache": True, "base": True}
    assert "its work was put aside" in cast.requests[1].prompt
    assert tasks.get(home, "local", part).status == "done"
    assert not (repo / "wrong.txt").exists()
    # Nothing is lost: the failed work is kept under a name of its own.
    (ref,) = git_in(repo, "for-each-ref", "--format=%(refname)", "refs/worker/failed").splitlines()
    assert git_in(repo, "show", f"{ref}:wrong.txt") == "by haiku"
    check_rules(home)


async def test_in_the_persons_folder_nothing_is_reset_and_the_prompt_says_so(
    home: Home, repo: Path, clock: Clock
) -> None:
    begin(home, repo)
    cast = opus_and_haiku(does=lambda n: False)
    found: list[dict[str, bool]] = []
    leaves(cast, found)
    give(home, repo, 1)
    await work(home, cast)
    await work(home, cast)
    assert cast.asked == ["haiku", "opus"]
    assert found == [{"wrong.txt": True, "cache": True, "base": False}]
    said = "Another model tried first; its changes are still in the folder."
    assert said in cast.requests[1].prompt
    assert said not in cast.requests[0].prompt
    assert git_in(repo, "for-each-ref", "refs/worker") == ""


async def test_the_rescue_does_not_wait(home: Home, workspace: Path, clock: Clock) -> None:
    begin(home, workspace)
    give(home, workspace, 1)
    cast = opus_and_haiku(does=lambda n: False)
    await work(home, cast)
    assert cast.asked == ["haiku", "opus"]


def own(home: Home, repo: Path) -> Path:
    root = home.path / "worktrees" / "t"
    root.parent.mkdir(parents=True, exist_ok=True)
    git_in(repo, "worktree", "add", "-q", "-b", "worker/t", str(root))
    return root


def test_work_is_put_aside_once(home: Home, repo: Path) -> None:
    root = own(home, repo)
    (root / "wrong.txt").write_text("b", "utf-8")
    assert orchestrate._put_aside(root, repo, "run_1")
    assert not (root / "wrong.txt").exists()
    # The usual model began and was cut off. What it has must not be taken for the failed work.
    (root / "good.txt").write_text("a", "utf-8")
    assert orchestrate._put_aside(root, repo, "run_1")
    assert (root / "good.txt").exists()


def test_a_first_try_that_changed_nothing_leaves_nothing_to_put_aside(
    home: Home, repo: Path
) -> None:
    root = own(home, repo)
    assert orchestrate._put_aside(root, repo, "run_1")
    (root / "good.txt").write_text("a", "utf-8")
    (repo / "new.txt").write_text("x", "utf-8")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "the parent went on")
    assert orchestrate._put_aside(root, repo, "run_1")
    assert (root / "good.txt").exists()


def test_a_crash_before_the_reset_is_made_good(
    home: Home, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = own(home, repo)
    (root / "wrong.txt").write_text("b", "utf-8")
    real = git.must

    def dies(top: Path, *args: str) -> str:
        if args[0] == "reset":
            raise KeyboardInterrupt
        return real(top, *args)

    monkeypatch.setattr(git, "must", dies)
    with pytest.raises(KeyboardInterrupt):
        orchestrate._put_aside(root, repo, "run_1")
    monkeypatch.setattr(git, "must", real)
    assert orchestrate._put_aside(root, repo, "run_1")
    assert not (root / "wrong.txt").exists()


def test_what_cannot_be_kept_is_not_thrown_away(home: Home, repo: Path) -> None:
    root = own(home, repo)
    inner = root / "inner"
    inner.mkdir()
    git_in(inner, "init", "-q")
    (root / "wrong.txt").write_text("b", "utf-8")
    assert not orchestrate._put_aside(root, repo, "run_1")
    assert (root / "wrong.txt").exists()
    assert os.path.lexists(inner / ".git")


async def test_a_run_that_did_not_finish_is_not_followed_at_once(
    home: Home, workspace: Path, clock: Clock
) -> None:
    begin(home, workspace)
    cast = opus_and_haiku()
    cast.finish = lambda r: Finished("error", "", cost_microusd=5, error="broke")
    task_id = give(home, workspace, 1)
    await work(home, cast)
    wake = tasks.get(home, "local", task_id).wake
    assert wake is not None
    assert wake.due_at > clock.now
