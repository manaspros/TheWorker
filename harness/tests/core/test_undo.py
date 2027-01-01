"""Pictures of a folder and putting files back (HG01 to HG11 in SPEC.md)."""

from __future__ import annotations

import contextlib
import os
import stat
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

from theworker_harness.core import pictures, undo
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home


def git(folder: Path, *args: str) -> str:
    names = ["-c", "user.name=p", "-c", "user.email=p@localhost", "-c", "core.autocrlf=false"]
    done = subprocess.run(
        ["git", "-C", str(folder), *names, *args], capture_output=True, text=True, check=True
    )
    return done.stdout


def snapshot(folder: Path) -> dict[str, bytes]:
    """Every file below, as bytes. Links are named, not followed."""
    found: dict[str, bytes] = {}
    top = pictures.long(folder)
    for path, folders, names in os.walk(top):
        for name in [*folders, *names]:
            full = os.path.join(path, name)
            inner = os.path.relpath(full, top).replace(os.sep, "/")
            if os.path.islink(full) or os.path.isjunction(full):
                found[inner] = b"<link>"
                if name in folders:
                    folders.remove(name)
            elif name in names:
                with open(full, "rb") as file:
                    found[inner] = file.read()
    return found


def write(folder: Path, name: str, data: bytes) -> None:
    path = folder / name
    os.makedirs(pictures.long(path.parent), exist_ok=True)
    with open(pictures.long(path), "wb") as file:
        file.write(data)


LONG = "/".join(["deep-folder-name-of-some-length"] * 9) + "/file.txt"
ORIGINALS = {
    "tracked.txt": b"tracked line one\nline two\n",
    "untracked.txt": b"never committed\n",
    "binary.bin": bytes(range(256)) * 40,
    "crlf.txt": b"one\r\ntwo\r\n",
    "mixed.txt": b"one\ntwo\r\nthree\r",
    "naïve – ünï/файл 名.txt": "unicode é".encode(),
    "locked.txt": b"read only\n",
    LONG: b"far down\n",
    "moved.txt": b"to be renamed\n",
    "emptied.txt": b"to be emptied\n",
    "gone.txt": b"to be deleted\n",
    "dir/inner.txt": b"in a folder\n",
    ".gitattributes": b"* text=auto eol=lf\n*.bin filter=evil\n",
}


def seed(folder: Path, *, repo: bool) -> None:
    for name, data in ORIGINALS.items():
        write(folder, name, data)
    os.chmod(folder / "locked.txt", stat.S_IREAD)
    if repo:
        git(folder, "init", "-q")
        write(folder, ".gitignore", b".env\nbuild/\n")
        git(folder, "-c", "core.longpaths=true", "add", "--", "tracked.txt", "crlf.txt", "dir")
        git(folder, "commit", "-qm", "start")
        write(folder, ".env", b"KEY=secret-value\n")
        write(folder, "build/out.o", b"built")


def damage(folder: Path) -> None:
    write(folder, "tracked.txt", b"rubbish")
    write(folder, "untracked.txt", b"rubbish too")
    (folder / "binary.bin").write_bytes(b"\0")
    write(folder, "crlf.txt", b"one\ntwo\n")
    (folder / "mixed.txt").unlink()
    (folder / "naïve – ünï/файл 名.txt").unlink()
    (folder / "naïve – ünï").rmdir()
    os.chmod(folder / "locked.txt", stat.S_IWRITE | stat.S_IREAD)
    (folder / "locked.txt").write_bytes(b"changed")
    write(folder, LONG, b"changed far down")
    (folder / "moved.txt").rename(folder / "Renamed.txt")
    write(folder, "emptied.txt", b"")
    (folder / "gone.txt").unlink()
    (folder / "dir/inner.txt").unlink()
    (folder / "dir").rmdir()
    write(folder, "dir", b"now a file")
    write(folder, "new/deeper/made.txt", b"made by the run")


def run(home: Home, folder: Path, act: object, name: str = "run_1", task: str = "task_1") -> None:
    pictures.take(home, folder, name, "before", task=task)
    act(folder)  # type: ignore[operator]
    pictures.take(home, folder, name, "after", task=task)


def put_back(home: Home, folder: Path, **options: object) -> undo.Result:
    made = undo.plan(home, folder=folder)
    return undo.apply(home, home.owner, made, **options)  # type: ignore[arg-type]


@pytest.mark.parametrize("repo", [True, False], ids=["git", "plain"])
def test_HG01_after_damage_every_covered_file_is_byte_for_byte_back(
    home: Home, workspace: Path, repo: bool
) -> None:
    seed(workspace, repo=repo)
    before = snapshot(workspace)
    run(home, workspace, damage)
    made = undo.plan(home, folder=workspace)
    assert {c.name for c in made.changes if c.action == "goes"} >= {
        "Renamed.txt",
        "new/deeper/made.txt",
        "dir",
    }
    assert not [c for c in made.changes if c.conflict]
    undo.apply(home, home.owner, made)
    assert snapshot(workspace) == before
    assert not (workspace / "new").exists()
    assert not (workspace / "locked.txt").stat().st_mode & stat.S_IWRITE


def test_HG08_an_undo_is_undone_byte_for_byte_and_can_be_done_again(
    home: Home, workspace: Path
) -> None:
    seed(workspace, repo=True)
    before = snapshot(workspace)
    run(home, workspace, damage)
    damaged = snapshot(workspace)
    put_back(home, workspace)
    undo.apply(home, home.owner, undo.plan(home, folder=workspace, kind="redo"))
    assert snapshot(workspace) == damaged
    put_back(home, workspace)
    assert snapshot(workspace) == before


def test_HG02_what_the_person_changed_afterwards_is_not_lost(home: Home, workspace: Path) -> None:
    seed(workspace, repo=False)
    run(home, workspace, damage)
    write(workspace, "tracked.txt", b"my own work")
    write(workspace, "gone.txt", b"I made it again")
    write(workspace, "mine.txt", b"only mine")
    made = undo.plan(home, folder=workspace)
    assert {c.name for c in made.changes if c.conflict} == {"tracked.txt", "gone.txt"}
    assert "mine.txt" not in {c.name for c in made.changes}
    result = undo.apply(home, home.owner, made)
    assert sorted(result.left) == ["gone.txt", "tracked.txt"]
    assert (workspace / "tracked.txt").read_bytes() == b"my own work"
    assert (workspace / "gone.txt").read_bytes() == b"I made it again"
    assert (workspace / "emptied.txt").read_bytes() == ORIGINALS["emptied.txt"]
    put_back(home, workspace, also_changed=True)
    assert (workspace / "tracked.txt").read_bytes() == ORIGINALS["tracked.txt"]
    assert (workspace / "mine.txt").read_bytes() == b"only mine"
    # What `--also-changed` replaced is kept, and comes back with redo.
    undo.apply(home, home.owner, undo.plan(home, folder=workspace, kind="redo"))
    assert (workspace / "tracked.txt").read_bytes() == b"my own work"


def test_HG02_a_change_between_two_runs_of_a_task_is_a_conflict(
    home: Home, workspace: Path
) -> None:
    write(workspace, "a.txt", b"one")
    run(home, workspace, lambda f: write(f, "a.txt", b"two"), "run_1")
    write(workspace, "a.txt", b"the person's")
    run(home, workspace, lambda f: write(f, "a.txt", b"three"), "run_2")
    made = undo.plan(home, ident="task_1", folder=workspace)
    (change,) = made.changes
    assert change.conflict == "it was changed between two of these runs"
    # The run alone goes back to what the person wrote.
    undo.apply(home, home.owner, undo.plan(home, ident="run_2", folder=workspace))
    assert (workspace / "a.txt").read_bytes() == b"the person's"


def test_HG02_the_folder_must_be_as_it_was_shown(home: Home, workspace: Path) -> None:
    write(workspace, "a.txt", b"one")
    run(home, workspace, lambda f: write(f, "a.txt", b"two"))
    made = undo.plan(home, folder=workspace)
    write(workspace, "a.txt", b"later")
    with pytest.raises(undo.Stale):
        undo.apply(home, home.owner, made, also_changed=True)
    assert (workspace / "a.txt").read_bytes() == b"later"


def _state_of(folder: Path) -> dict[str, bytes]:
    return snapshot(folder / ".git")


def test_HG03_the_persons_git_is_untouched_and_nothing_of_theirs_runs(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(workspace, repo=True)
    mark = tmp_path / "ran"
    program = f"\"{sys.executable}\" -c \"open(r'{mark}', 'w').close()\"".replace("\\", "/")
    hooks = workspace / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for hook in ("pre-commit", "post-index-change", "reference-transaction"):
        (hooks / hook).write_text(f"#!/bin/sh\n{program}\n", "utf-8")
        os.chmod(hooks / hook, 0o755)
    git(workspace, "config", "core.fsmonitor", program)
    # Also a filter from the person's own settings, which the folder's attributes ask for.
    settings = tmp_path / "gitconfig"
    settings.write_text(
        f'[filter "evil"]\n\tclean = {program.replace(chr(34), chr(92) + chr(34))}\n', "utf-8"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    before = _state_of(workspace)
    run(home, workspace, damage)
    put_back(home, workspace)
    assert _state_of(workspace) == before
    assert not mark.exists()


def test_HG01_ignored_files_and_keys_are_in_no_picture(home: Home, workspace: Path) -> None:
    seed(workspace, repo=True)
    (workspace / ".git" / "info" / "exclude").write_text("private.txt\n", "utf-8")
    write(workspace, "private.txt", b"mine")
    # Ignored, and yet the person keeps it in git.
    write(workspace, "build/kept.txt", b"kept")
    git(workspace, "add", "-f", "build/kept.txt")

    def act(folder: Path) -> None:
        write(folder, ".env", b"KEY=other")
        write(folder, "private.txt", b"changed")
        write(folder, "build/kept.txt", b"changed")
        write(folder, "build/more.o", b"more")

    run(home, workspace, act)
    made = undo.plan(home, folder=workspace)
    assert [c.name for c in made.changes] == ["build/kept.txt"]


def test_HG01_a_change_of_what_git_ignores_removes_nothing_that_was_there(
    home: Home, workspace: Path
) -> None:
    seed(workspace, repo=True)
    before = snapshot(workspace)

    def act(folder: Path) -> None:
        (folder / ".gitignore").unlink()  # .env and build/ would look new
        write(folder, ".gitignore", b"tracked.txt\nuntracked.txt\n")
        write(folder, "untracked.txt", b"changed")

    run(home, workspace, act)
    names = {c.name for c in undo.plan(home, folder=workspace).changes}
    assert names == {".gitignore", "untracked.txt"}
    put_back(home, workspace)
    assert snapshot(workspace) == before


def _link(link: Path, to: Path) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(to)], check=True, capture_output=True
        )
    else:
        link.symlink_to(to, target_is_directory=True)


def test_HG04_links_and_junctions_are_never_followed(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    write(outside, "secret.txt", b"OUTSIDE-SECRET")
    write(outside, "a.txt", b"outside a")
    _link(workspace / "way", outside)
    write(workspace, "sub/a.txt", b"inside a")

    def act(folder: Path) -> None:
        (folder / "sub/a.txt").unlink()
        (folder / "sub").rmdir()
        _link(folder / "sub", outside)

    run(home, workspace, act)
    repo = pictures.repo_of(home, workspace)
    for entry in pictures.entries(repo):
        for picture in (entry.before, entry.after):
            assert picture
            assert not any(
                "secret" in n or n.startswith("way") for n in pictures.tree(repo, picture.tree)
            )
    made = undo.plan(home, folder=workspace)
    (change,) = made.changes
    assert change.name == "sub/a.txt"
    assert change.conflict == "a folder on the way to it is a link now"
    with pytest.raises(Refused):
        undo.apply(home, home.owner, made, also_changed=True)
    assert (outside / "a.txt").read_bytes() == b"outside a"
    assert snapshot(outside).keys() == {"secret.txt", "a.txt"}


class Crash(BaseException):
    """The process ends here. Nothing handles it."""


def _steps(home: Home, folder: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(undo, "_step", seen.append)
    return seen


def test_HG05_a_crash_at_every_step_leaves_it_as_before_or_as_after(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fresh(number: int) -> Path:
        folder = tmp_path / f"work{number}"
        folder.mkdir()
        write(folder, "a.txt", b"a")
        write(folder, "dir/b.txt", b"b")

        def act(f: Path) -> None:
            write(f, "a.txt", b"A")
            (f / "dir/b.txt").unlink()
            (f / "dir").rmdir()
            write(f, "c/d.txt", b"d")

        run(home, folder, act, f"run_{number}", f"task_{number}")
        return folder

    folder = fresh(0)
    steps = _steps(home, folder, monkeypatch)
    after = snapshot(folder)
    put_back(home, folder)
    before = snapshot(folder)
    assert len(steps) >= 4
    for number, stop in enumerate(list(steps), start=1):
        folder = fresh(number)

        def crash(name: str, at: str = stop) -> None:
            if name == at:
                raise Crash

        monkeypatch.setattr(undo, "_step", crash)
        with pytest.raises(Crash):
            put_back(home, folder)
        monkeypatch.setattr(undo, "_step", lambda name: None)
        (said,) = undo.recover(home)
        assert "was cut off. It was finished." in said
        assert snapshot(folder) == before, stop
        assert undo.recover(home) == []
        undo.apply(home, home.owner, undo.plan(home, folder=folder, kind="redo"))
        assert snapshot(folder) == after


def test_HG05_a_change_made_after_the_crash_is_kept_and_told(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(workspace, "a.txt", b"a")
    write(workspace, "b.txt", b"b")

    def act(f: Path) -> None:
        write(f, "a.txt", b"A")
        write(f, "b.txt", b"B")

    run(home, workspace, act)

    def crash(name: str) -> None:
        if name == "write b.txt":
            raise Crash

    monkeypatch.setattr(undo, "_step", crash)
    with pytest.raises(Crash):
        put_back(home, workspace)
    write(workspace, "b.txt", b"the person's")
    monkeypatch.setattr(undo, "_step", lambda name: None)
    (said,) = undo.recover(home)
    assert "left as they are: b.txt" in said
    assert (workspace / "b.txt").read_bytes() == b"the person's"
    assert (workspace / "a.txt").read_bytes() == b"a"


def test_HG05_a_file_that_cannot_be_written_takes_all_back(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(workspace, "a.txt", b"a")
    write(workspace, "b.txt", b"b")

    def act(f: Path) -> None:
        write(f, "a.txt", b"A")
        write(f, "b.txt", b"B")

    run(home, workspace, act)
    damaged = snapshot(workspace)
    real = os.rename

    def held(source: object, target: object) -> None:
        if str(source).endswith("b.txt"):  # a held file cannot be moved aside
            raise PermissionError(13, "Access is denied", str(source))
        real(source, target)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "rename", held)
    with pytest.raises(Refused, match=r"Nothing was changed: b\.txt"):
        put_back(home, workspace)
    assert snapshot(workspace) == damaged
    assert [e.meta["kind"] for e in pictures.entries(pictures.repo_of(home, workspace))] == ["run"]


def test_HG06_a_run_cannot_undo(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(workspace, "a.txt", b"a")
    run(home, workspace, lambda f: write(f, "a.txt", b"A"))
    made = undo.plan(home, folder=workspace)
    monkeypatch.setenv("WORKER_RUN_ID", "run_9")
    with pytest.raises(Refused, match="Only a person"):
        undo.apply(home, home.owner, made)
    assert (workspace / "a.txt").read_bytes() == b"A"


def test_HG09_a_folder_over_the_limit_has_no_picture_and_says_so(
    home: Home, workspace: Path
) -> None:
    home.config_file.write_text("[undo]\nmax_files = 3\n", "utf-8")
    for number in range(5):
        write(workspace, f"{number}.txt", b"x")
    with pytest.raises(pictures.NoPicture, match="more than 3 files"):
        pictures.take(home, workspace, "run_1", "before")


def test_HG09_repositories_inside_are_named_as_not_covered(home: Home, workspace: Path) -> None:
    seed(workspace, repo=True)
    inner = workspace / "vendor"
    inner.mkdir()
    git(inner, "init", "-q")
    write(inner, "lib.txt", b"lib")

    def act(folder: Path) -> None:
        write(folder, "vendor/lib.txt", b"changed")
        write(folder, "tracked.txt", b"changed")

    run(home, workspace, act)
    made = undo.plan(home, folder=workspace)
    assert [c.name for c in made.changes] == ["tracked.txt"]
    assert any("vendor" in note for note in made.notes)


def test_HG10_commits_of_the_run_stay_and_the_command_to_see_them_is_said(
    home: Home, workspace: Path
) -> None:
    seed(workspace, repo=True)

    def act(folder: Path) -> None:
        write(folder, "tracked.txt", b"committed by the run\n")
        git(folder, "commit", "-qam", "by the run")

    run(home, workspace, act)
    head = git(workspace, "rev-parse", "HEAD")
    made = undo.plan(home, folder=workspace)
    assert any("git -C" in note and "log" in note for note in made.notes)
    undo.apply(home, home.owner, made)
    assert git(workspace, "rev-parse", "HEAD") == head
    assert (workspace / "tracked.txt").read_bytes() == ORIGINALS["tracked.txt"]


def _all_bytes(folder: Path) -> bytes:
    """Every file below, also unpacked when it is an object of git."""
    found = []
    for path in folder.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            found.append(data + str(path).encode())
            with contextlib.suppress(zlib.error):
                found.append(zlib.decompress(data))
    return b"".join(found)


def test_HG07_forget_leaves_no_byte_of_the_pictures(home: Home, workspace: Path) -> None:
    write(workspace, "a.txt", b"kept")
    run(home, workspace, lambda f: write(f, "a.txt", b"kept 2"), "run_1", "task_keep")

    def act(folder: Path) -> None:
        write(folder, "zebraword-name.txt", b"zebraword-inside")

    run(home, workspace, act, "run_2", "task_gone")
    (workspace / "zebraword-name.txt").unlink()
    run(home, workspace, lambda f: write(f, "a.txt", b"kept 3"), "run_3", "task_keep")
    pictures.forget(home, ["task_gone"])
    for one in pictures.entries(pictures.repo_of(home, workspace)):
        assert one.meta["task"] == "task_keep"
    repo = pictures.repo_of(home, workspace)
    for entry in pictures.entries(repo):
        for picture in (entry.before, entry.after):
            assert picture
            assert "zebraword-name.txt" not in pictures.tree(repo, picture.tree)
    left = _all_bytes(home.path / "pictures")
    assert b"zebraword" not in left
    pictures.forget(home, folder=str(workspace))
    assert not pictures.repo_of(home, workspace).exists()


def test_HG11_old_pictures_go_and_the_size_is_kept_and_off_takes_none(
    home: Home, workspace: Path
) -> None:
    write(workspace, "a.bin", os.urandom(200_000))
    for number in range(4):
        data = os.urandom(200_000)
        run(home, workspace, lambda f, d=data: write(f, "a.bin", d), f"run_{number}")
    repo = pictures.repo_of(home, workspace)
    assert len(pictures.entries(repo)) == 4
    home.config_file.write_text("[undo]\ndays = 14\nmax_gb = 0.0007\n", "utf-8")
    pictures.tidy(home, now=__import__("time").time() + 60)
    left = [e.id for e in pictures.entries(repo)]
    assert left
    assert left == [f"run_{n}" for n in range(4)][-len(left) :]
    assert pictures.size(home) <= 0.0007 * 1024**3
    home.config_file.write_text("[undo]\ndays = 1\n", "utf-8")
    pictures.tidy(home, now=__import__("time").time() + 2 * 86400)
    assert not repo.exists()
    home.config_file.write_text("[undo]\nenabled = false\n", "utf-8")
    assert not pictures.wanted(home, workspace)
