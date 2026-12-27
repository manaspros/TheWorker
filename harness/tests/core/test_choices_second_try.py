"""What the usual model finds after a cheaper one tried first and failed."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest
from core_support import Clock, check_rules, git_in, has, start_repo
from model_support import CONFIG, Cast, give, opus_and_haiku, work

from theworker_harness.core import choices, deleting, git, orchestrate, tasks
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
    said = "Another model tried first; work from before is still in the folder."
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
    assert orchestrate._put_aside(home, root, repo, "run_1")
    assert not (root / "wrong.txt").exists()
    assert orchestrate._put_aside(home, root, repo, "run_1")
    # The usual model began and was cut off. What it has must not be taken for the failed work, and
    # nobody may say that the folder is clean.
    (root / "good.txt").write_text("a", "utf-8")
    assert not orchestrate._put_aside(home, root, repo, "run_1")
    assert (root / "good.txt").exists()


@pytest.mark.parametrize("wrote", [True, False])
@pytest.mark.parametrize("parent", ["the same", "went on", "was amended"])
@pytest.mark.parametrize("half", ["new", "changed", "committed"])
def test_half_done_work_of_the_usual_model_is_never_deleted(
    home: Home, repo: Path, wrote: bool, parent: str, half: str
) -> None:
    root = own(home, repo)
    if wrote:
        (root / "wrong.txt").write_text("b", "utf-8")
    assert orchestrate._put_aside(home, root, repo, "run_1")
    name = "base.txt" if half == "changed" else "good.txt"
    (root / name).write_text("by the usual one", "utf-8")
    if half == "committed":
        git_in(root, "add", "-A")
        git_in(root, "commit", "-qm", "half")
    if parent == "went on":
        (repo / "new.txt").write_text("x", "utf-8")
        git_in(repo, "add", "-A")
        git_in(repo, "commit", "-qm", "the parent went on")
    elif parent == "was amended":
        git_in(repo, "commit", "-q", "--amend", "-m", "in other words")
    assert not orchestrate._put_aside(home, root, repo, "run_1")
    assert (root / name).read_text("utf-8") == "by the usual one"


def test_the_folder_is_as_the_parent_has_it_now(home: Home, repo: Path) -> None:
    """Changed, deleted, renamed and new files, a file in place of a folder and the reverse."""
    (repo / "docs").mkdir()
    for name in ("docs/read.txt", "gone.txt", "Name.txt", "plain"):
        (repo / name).write_text(name, "utf-8")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "more")
    root = own(home, repo)
    before = everything(root)
    (root / "base.txt").write_text("b", "utf-8")
    (root / "gone.txt").unlink()
    (root / "Name.txt").rename(root / "other name.txt")
    (root / "docs" / "read.txt").unlink()
    (root / "docs").rmdir()
    (root / "docs").write_text("now a file", "utf-8")
    (root / "plain").unlink()
    (root / "plain" / "deep").mkdir(parents=True)
    (root / "plain" / "deep" / "x.txt").write_text("x", "utf-8")
    (root / "read only.txt").write_text("x", "utf-8")
    (root / "read only.txt").chmod(0o444)
    (root / "cache").write_text("ignored", "utf-8")
    assert orchestrate._put_aside(home, root, repo, "run_1")
    assert everything(root) == {**before, "cache": b"ignored"}
    assert git_in(root, "status", "--porcelain") == ""
    assert git_in(root, "rev-parse", "HEAD") == git_in(repo, "rev-parse", "HEAD")


def test_a_file_that_is_in_use_leaves_the_failed_work_as_it_was(
    home: Home, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = own(home, repo)
    for name in ("a.txt", "b.txt"):
        (root / name).write_text(name, "utf-8")
    real = deleting._delete_file

    def busy(folder: Any, name: str) -> None:
        if name == "b.txt":
            raise PermissionError("in use")
        real(folder, name)

    monkeypatch.setattr(deleting, "_delete_file", busy)
    before = everything(root)
    assert not orchestrate._put_aside(home, root, repo, "run_1")
    assert everything(root) == before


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
        orchestrate._put_aside(home, root, repo, "run_1")
    monkeypatch.setattr(git, "must", real)
    assert orchestrate._put_aside(home, root, repo, "run_1")
    assert not (root / "wrong.txt").exists()


def test_what_cannot_be_kept_is_not_thrown_away(home: Home, repo: Path) -> None:
    root = own(home, repo)
    inner = root / "inner"
    inner.mkdir()
    git_in(inner, "init", "-q")
    (root / "wrong.txt").write_text("b", "utf-8")
    assert not orchestrate._put_aside(home, root, repo, "run_1")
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


# --- `reset --hard` and `clean` never run anywhere else -------------------------------------------


def everything(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(folder).parts
    }


def link(at: Path, to: Path) -> None:
    """A junction on Windows, which anybody may make; elsewhere a symbolic link."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(to), str(at))
    else:
        at.symlink_to(to, target_is_directory=True)


@pytest.fixture
def destroys(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Where a command that throws work away was started."""
    ran: list[Path] = []
    real = git.run

    def noted(top: Path, *args: str) -> tuple[int, str, str]:
        if args[0] in ("reset", "clean", "add", "commit", "update-ref"):
            ran.append(top)
        return real(top, *args)

    monkeypatch.setattr(git, "run", noted)
    return ran


def dirty(folder: Path) -> dict[str, bytes]:
    """Work of the person that no commit has."""
    (folder / "base.txt").write_text("mine", "utf-8")
    (folder / "mine.txt").write_text("mine", "utf-8")
    return everything(folder)


def test_only_a_folder_directly_under_our_worktrees_is_reset(
    home: Home, repo: Path, tmp_path: Path, destroys: list[Path]
) -> None:
    other = tmp_path / "theirs"  # a worktree that the person made of the same repository
    git_in(repo, "worktree", "add", "-q", "-b", "theirs", str(other))
    deeper = home.path / "worktrees" / "a" / "b"
    deeper.parent.mkdir(parents=True)
    git_in(repo, "worktree", "add", "-q", "-b", "deeper", str(deeper))
    for folder in (repo, other, deeper):
        before = dirty(folder)
        assert not orchestrate._put_aside(home, folder, repo, "run_1")
        assert everything(folder) == before
    dotted = home.path / "worktrees" / "x" / ".." / ".." / ".." / other.name
    assert not orchestrate._put_aside(home, dotted, repo, "run_1")
    assert destroys == []


@pytest.mark.parametrize("target", ["repository", "their worktree", "our other worktree"])
def test_a_link_in_place_of_our_worktree_is_not_followed(
    home: Home, repo: Path, tmp_path: Path, destroys: list[Path], target: str
) -> None:
    folder = repo
    if target != "repository":
        inside = target == "our other worktree"
        folder = home.path / "worktrees" / "o" if inside else tmp_path / "theirs"
        folder.parent.mkdir(parents=True, exist_ok=True)
        git_in(repo, "worktree", "add", "-q", "-b", "worker/o", str(folder))
    before = dirty(folder)
    root = home.path / "worktrees" / "t"
    root.parent.mkdir(parents=True, exist_ok=True)
    link(root, folder)
    assert not orchestrate._put_aside(home, root, repo, "run_1")
    assert everything(folder) == before
    assert destroys == []


def test_linked_worktrees_folder_is_not_followed(
    home: Home, repo: Path, tmp_path: Path, destroys: list[Path]
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    git_in(repo, "worktree", "add", "-q", "-b", "worker/t", str(elsewhere / "t"))
    before = dirty(elsewhere / "t")
    link(home.path / "worktrees", elsewhere)
    assert not orchestrate._put_aside(home, home.path / "worktrees" / "t", repo, "run_1")
    assert everything(elsewhere / "t") == before
    assert destroys == []


def test_without_its_git_file_the_repository_around_is_left_alone(
    repo: Path, destroys: list[Path]
) -> None:
    """The home is inside the person's repository, so git would find that one."""
    with_home = Home.open(repo / "inside" / "home")
    try:
        root = own(with_home, repo)
        assert orchestrate._put_aside(with_home, root, repo, "run_0")  # as it should be, it works
        destroys.clear()
        (root / ".git").unlink()
        (root / "wrong.txt").write_text("b", "utf-8")
        dirty(repo)
        assert not orchestrate._put_aside(with_home, root, repo, "run_1")
        assert (repo / "mine.txt").read_text("utf-8") == "mine"
        assert (repo / "base.txt").read_text("utf-8") == "mine"
        assert (root / "wrong.txt").exists()
        assert destroys == []
    finally:
        with_home.db.close()


def test_a_folder_that_is_not_registered_as_ours_is_left_alone(
    home: Home, repo: Path, destroys: list[Path]
) -> None:
    root = own(home, repo)
    (root / "wrong.txt").write_text("b", "utf-8")
    git_in(root, "checkout", "-q", "-b", "somebody-else")  # not the branch of this task
    assert not orchestrate._put_aside(home, root, repo, "run_1")
    # A repository of its own, under the right name.
    alone = home.path / "worktrees" / "alone"
    start_repo(alone, {"base.txt": "x"})
    before = dirty(alone)
    assert not orchestrate._put_aside(home, alone, repo, "run_1")
    assert everything(alone) == before
    # A copy of ours: its `.git` names the same place, which names another folder.
    copy = home.path / "worktrees" / "copy"
    copy.mkdir()
    (copy / ".git").write_text((root / ".git").read_text("utf-8"), "utf-8")
    (copy / "mine.txt").write_text("mine", "utf-8")
    assert not orchestrate._put_aside(home, copy, repo, "run_1")
    assert (copy / "mine.txt").exists()
    assert destroys == []


@pytest.mark.parametrize("name", ["new", "docs"])
def test_what_a_link_inside_leads_to_is_not_deleted(
    home: Home, workspace: Path, tmp_path: Path, name: str
) -> None:
    """On Windows git walks through a junction as if it were a folder: it would commit the files
    behind it, and then delete them there."""
    repo = start_repo(workspace, {"base.txt": "base"})
    (repo / "docs").mkdir()
    (repo / "docs" / "read.txt").write_text("x", "utf-8")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "docs")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "read.txt").write_text("precious", "utf-8")
    root = own(home, repo)
    if name == "docs":  # in place of a folder that git knows
        (root / "docs" / "read.txt").unlink()
        (root / "docs").rmdir()
    link(root / name, outside)
    done = orchestrate._put_aside(home, root, repo, "run_1")
    assert everything(outside) == {"read.txt": b"precious"}
    assert done == (sys.platform != "win32")  # elsewhere git knows a link when it sees one


@pytest.mark.parametrize("name", ["new", "docs"])
@pytest.mark.parametrize("look", range(6))
@pytest.mark.parametrize("what", ["put aside", "bring up to date", "remove"])
def test_a_link_that_comes_right_after_a_look_deletes_and_changes_nothing_outside(
    home: Home,
    workspace: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    what: str,
    look: int,
    name: str,
) -> None:
    repo = start_repo(workspace, {"base.txt": "base"})
    (repo / "docs").mkdir()
    (repo / "docs" / "read.txt").write_text("x", "utf-8")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "docs")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "read.txt").write_text("private", "utf-8")
    (outside / "other.txt").write_text("private", "utf-8")
    root = own(home, repo)
    if what != "remove":
        (root / "wrong.txt").write_text("b", "utf-8")
        (root / "docs" / "read.txt").write_text("b", "utf-8")
    real, looks = orchestrate.leads_out, 0

    def then_a_link(folder: Path) -> list[Path]:
        nonlocal looks
        found = real(folder)
        if looks == look and not (root / name).is_junction():
            if (root / name).exists():
                (root / name / "read.txt").unlink(missing_ok=True)
                (root / name).rmdir()
            link(root / name, outside)
        looks += 1
        return found

    monkeypatch.setattr(orchestrate, "leads_out", then_a_link)
    if what == "put aside":
        orchestrate._put_aside(home, root, repo, "run_1")
    elif what == "remove":
        orchestrate._remove(root, repo, "worker/t")
    else:
        orchestrate._up_to_date(root, repo, "Part")
    assert everything(outside) == {"read.txt": b"private", "other.txt": b"private"}
    if sys.platform == "win32":
        assert "private" not in git_in(repo, "log", "-p", "--all")


def test_a_work_folder_with_a_link_to_another_folder_is_kept(
    home: Home, repo: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "read.txt").write_text("precious", "utf-8")
    root = own(home, repo)
    link(root / "new", outside)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "with a link")
    kept = orchestrate._remove(root, repo, "worker/t")
    assert everything(outside) == {"read.txt": b"precious"}
    assert (kept is not None) == (sys.platform == "win32")


def test_a_work_folder_with_a_read_only_folder_is_left_whole(home: Home, repo: Path) -> None:
    (repo / "docs").mkdir()
    (repo / "docs" / "read.txt").write_text("x", "utf-8")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "docs")
    root = own(home, repo)
    before = everything(root)
    (root / "docs").chmod(0o555)
    try:
        kept = orchestrate._remove(root, repo, "worker/t")
        assert everything(root) == before
        assert kept == f"The folder {root / 'docs'} is read-only."
    finally:
        (root / "docs").chmod(0o755)
    assert orchestrate._remove(root, repo, "worker/t") is None
    assert not root.exists()


@pytest.mark.parametrize("way", ["put aside", "remove"])
def test_a_read_only_file_with_a_second_name_stays_read_only(
    home: Home, repo: Path, tmp_path: Path, way: str
) -> None:
    """Both names are one file, so what is changed here is changed there."""
    root = own(home, repo)
    outside = tmp_path / "store.txt"
    outside.write_text("kept", "utf-8")
    os.link(outside, root / "linked.txt")
    outside.chmod(0o444)
    if way == "put aside":
        (root / "base.txt").write_text("by haiku", "utf-8")
        assert not orchestrate._put_aside(home, root, repo, "run_1")
        assert (root / "base.txt").read_text("utf-8") == "by haiku"
    else:
        git_in(root, "add", "-A")
        git_in(root, "commit", "-qm", "with a second name")
        kept = orchestrate._remove(root, repo, "worker/t")
        assert (root / "base.txt").exists() == (sys.platform == "win32")
        if sys.platform == "win32":  # elsewhere a read-only file can be deleted as it is
            assert kept is not None
            assert "linked.txt is read-only and has another name in another place" in kept
    assert not outside.stat().st_mode & 0o200
    assert outside.read_text("utf-8") == "kept"
    outside.chmod(0o644)


@pytest.mark.parametrize("name", ["new", "docs", "cache"])
def test_what_a_link_inside_leads_to_is_not_committed(
    home: Home, repo: Path, tmp_path: Path, name: str
) -> None:
    (repo / "docs").mkdir()
    (repo / "docs" / "read.txt").write_text("x", "utf-8")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "docs")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "read.txt").write_text("private", "utf-8")
    root = own(home, repo)
    if name == "docs":
        (root / "docs" / "read.txt").unlink()
        (root / "docs").rmdir()
    link(root / name, outside)
    before = git_in(root, "rev-parse", "HEAD")
    done = orchestrate._up_to_date(root, repo, "Part")
    if sys.platform == "win32" and name != "cache":  # git ignores the cache, so it is not added
        assert isinstance(done, orchestrate.Blocked)
        assert "is a link to another folder" in done.text
        assert git_in(root, "rev-parse", "HEAD") == before
        assert git_in(root, "diff", "--cached", "--name-only") == ""
    else:
        assert isinstance(done, str)
        assert "private" not in git_in(root, "log", "-p", "HEAD")
    assert everything(outside) == {"read.txt": b"private"}
