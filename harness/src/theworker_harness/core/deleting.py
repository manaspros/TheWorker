"""Delete a file or folder of ours, and nothing else, also while another process moves things.

Only what stands directly in one of the folders under the home folder, and git's own entry of a work
folder of ours. No git command deletes a folder for us, because on Windows git goes through links. A
folder of ours gets a random name first, so that nobody who knows its path meets us there. Then each
thing in it is opened without going through a link, and it is asked through that very handle where
it is. What is not where it should be is left. It is deleted through the same handle, so between the
look and the delete it cannot be another one. Every folder on the way is held open without the right
to rename it.

A link goes, and what it leads to stays. A file with a second name elsewhere loses the name here
only. Elsewhere than on Windows the same is done with file descriptors (`shutil.rmtree`).
"""

from __future__ import annotations

import os
import secrets
import shutil
import stat
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

PLACES = ("sessions", "worktrees", "programs", "workspaces", "memory", "skills")
_LIST_OF_GIT = "worktrees"  # in the common folder of a repository: one entry for each work folder
# What Windows says of a file that another program has open, and of a folder with such a file.
_IN_USE = (32, 5)
_LOOKS, _MOMENT_S = 10, 0.05
_GONE = ".gone-"  # what is being deleted: `.gone-NAME-1a2b3c4d`


class NotOurs(OSError):
    """It could not be proven that this is ours, so it was left."""


class Replaced(NotOurs):
    """Another stands where the one stood that we had looked at."""


def delete(home: Path, path: Path) -> None:
    """All of it, with what a crash left of an earlier try. Raises `NotOurs`, or another `OSError`
    when something is in use. A folder in use is left whole."""
    place, name = _known(home, path)
    with _held(home, place) as folder:
        if folder is None:
            return  # there is no such folder, so nothing in it
        if _exists(folder, name):
            if _is_folder(folder, name):
                gone = f"{_GONE}{name}-{secrets.token_hex(8)}"
                _rename(folder, name, gone)
            else:
                _delete_file(folder, name)
        _delete_begun(folder, name)


def delete_begun(home: Path, path: Path) -> None:
    """Only what an earlier try had begun to delete. What stands at `path` now is not looked at."""
    place, name = _known(home, path)
    with _held(home, place) as folder:
        if folder is not None:
            _delete_begun(folder, name)


def _delete_begun(folder: Any, name: str) -> None:
    for rest in _begun(folder, name):
        with suppress(FileNotFoundError):  # another process does the same
            _delete_tree(folder, rest)


def mark(path: Path) -> list[int] | None:
    """Which folder stands there, so that another one at the same place is told apart. It keeps
    this through a rename."""
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        return None
    return [found.st_dev, found.st_ino]


def entry_mark(common: Path, name: str) -> list[int]:
    """The same for an entry of git. A new one of the same name has a new `gitdir` file."""
    entry = common / _LIST_OF_GIT / name
    folder, file = os.lstat(entry), os.lstat(entry / "gitdir")
    return [folder.st_ino, file.st_ino, file.st_mtime_ns]


def delete_inside(home: Path, root: Path, name: str) -> None:
    """One file in a folder of ours, and the folders that are empty then. Raises `NotOurs` when
    there is a link on the way to it."""
    place, tree = _known(home, root)
    parts = Path(name).parts
    if not parts or ".." in parts or Path(name).anchor:
        raise NotOurs(f"{name} is not inside {root}.")
    with _held(home, place) as folder:
        if folder is not None and _exists(folder, tree):
            with _inner(folder, tree) as inner:
                _delete_down(inner, parts)


def _delete_down(folder: Any, parts: Sequence[str]) -> None:
    if not _exists(folder, parts[0]):
        return
    if len(parts) == 1:
        _delete_file(folder, parts[0])
        return
    with _inner(folder, parts[0]) as inner:
        _delete_down(inner, parts[1:])
        empty = not os.listdir(inner)
    if empty:
        with suppress(OSError):  # not empty any more, or in use
            _delete_empty(folder, parts[0])


def finish(home: Path, place: str) -> None:
    """What earlier tries have left in this folder. What is in use goes the next time."""
    with suppress(OSError), _held(home, place) as folder:
        if folder is None:
            return
        for name in _begun(folder, None):
            with suppress(OSError):
                _delete_tree(folder, name)


def patiently(delete_it: Callable[[], None]) -> None:
    """A virus scanner, or another forget that looks for ids, has a file open for a moment only."""
    for again in reversed(range(_LOOKS)):
        try:
            return delete_it()
        except OSError as error:
            if not again or getattr(error, "winerror", None) not in _IN_USE:
                raise
        time.sleep(_MOMENT_S)


def entries(common: Path, tree: Path) -> list[str]:
    """The names of what git keeps about the work folder `tree` in this repository. `tree` itself
    may be gone. Raises `NotOurs` when the person has locked it."""
    folder, found = common / _LIST_OF_GIT, []
    for entry in sorted(folder.iterdir()) if folder.is_dir() else ():
        with suppress(FileNotFoundError, NotADirectoryError):
            if _is_of(entry, (entry / "gitdir").read_bytes(), tree):
                if os.path.lexists(entry / "locked"):
                    raise NotOurs(f"{tree} is locked with `git worktree lock`.")
                found.append(entry.name)
    return found


def delete_entry(common: Path, name: str, tree: Path, was: list[int] | None = None) -> None:
    """One of `entries`, and nothing else in the repository. It is looked at once more while it is
    held, also whether it is still the one with the mark `was`. The file that says whose it is goes
    last, so that it is found again after a crash."""
    if name in ("", ".", "..") or Path(name).name != name:
        raise NotOurs(f"{name} is no entry of git.")
    with _held(common, _LIST_OF_GIT) as folder:
        if folder is None or not _exists(folder, name):
            return
        with _emptied(folder, name) as entry:
            if not _is_of(common / _LIST_OF_GIT / name, _bytes(entry, "gitdir"), tree):
                raise NotOurs(f"{name} is the entry of another work folder, so it was left.")
            if was is not None and entry_mark(common, name) != was:
                raise Replaced(f"{name} was made anew, so it was left.")
            if _exists(entry, "locked"):
                raise NotOurs(f"{tree} is locked with `git worktree lock`.")
            first: OSError | None = None
            for inner in _names(entry):
                if inner != "gitdir":
                    try:
                        _delete_tree(entry, inner)
                    except FileNotFoundError:
                        pass
                    except OSError as error:
                        first = first or error
            if first is not None:
                raise first
            _delete_file(entry, "gitdir")


def _is_of(entry: Path, gitdir: bytes, tree: Path) -> bool:
    """Whether this entry of git names the `.git` of `tree`. Links are followed only above `tree`,
    which may have been made anew as one."""
    named = Path(os.path.normpath(entry / os.fsdecode(gitdir).strip()))
    if named.name != ".git" or named.parent == named:
        return False

    def place(folder: Path) -> str:
        return os.path.normcase(os.path.join(os.path.realpath(folder.parent), folder.name))

    return place(named.parent) == place(tree)


def is_there(home: Path, path: Path) -> bool:
    """Whether anything of it is still there, also under the name that it had last."""
    if os.path.lexists(path):
        return True
    try:
        return any(name.startswith(f"{_GONE}{path.name}-") for name in os.listdir(path.parent))
    except OSError:
        return False


def _known(home: Path, path: Path) -> tuple[str, str]:
    for place in PLACES:
        if path == home / place / path.name and path.name not in ("", ".", ".."):
            return place, path.name
    raise NotOurs(f"{path} is no folder or file of TheWorker.")


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _INVALID = ctypes.c_void_p(-1).value
    _DELETE, _LIST, _LOOK, _WAIT = 0x10000, 0x1, 0x80, 0x100000
    _SHARED = 0x1 | 0x2  # others may read and write, and not rename or delete
    _OPEN, _FOLDERS, _NO_LINK = 3, 0x02000000, 0x00200000
    _RENAME, _ATTRIBUTES, _DISPOSE = 3, 9, 21  # what SetFileInformationByHandle is told
    _AT_ONCE = 0x1 | 0x2 | 0x10  # delete, take the name away now, also a read-only one
    _FOLDER, _REPARSE, _NAMES_ANOTHER = 0x10, 0x400, 0x20000000

    class _Tag(ctypes.Structure):
        _fields_ = (("attributes", wintypes.DWORD), ("tag", wintypes.DWORD))

    _kernel.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        wintypes.DWORD, wintypes.HANDLE,
    ]  # fmt: skip
    _kernel.CreateFileW.restype = wintypes.HANDLE
    _kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel.GetFinalPathNameByHandleW.argtypes = [
        wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD,
    ]  # fmt: skip
    _kernel.GetFileInformationByHandleEx.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]  # fmt: skip
    _kernel.SetFileInformationByHandle.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]  # fmt: skip

    def _error(path: str) -> OSError:
        error = ctypes.WinError(ctypes.get_last_error())
        error.filename = path
        return error

    @contextmanager
    def _opened(path: str, access: int, *, follow: bool = False) -> Iterator[int]:
        flags = _FOLDERS | (0 if follow else _NO_LINK)
        handle = _kernel.CreateFileW(path, access | _WAIT, _SHARED, None, _OPEN, flags, None)
        if handle is None or handle == _INVALID:
            raise _error(path)
        try:
            yield handle
        finally:
            _kernel.CloseHandle(handle)

    def _where(handle: int, path: str) -> str:
        size = 1_024
        while True:
            name = ctypes.create_unicode_buffer(size)
            length = _kernel.GetFinalPathNameByHandleW(handle, name, size, 0)
            if not length:
                raise _error(path)
            if length < size:
                return name.value
            size = length + 1

    def _kind(handle: int, path: str) -> tuple[bool, bool]:
        """Whether it is a folder, and whether it is a link to another place."""
        tag = _Tag()
        if not _kernel.GetFileInformationByHandleEx(
            handle, _ATTRIBUTES, ctypes.byref(tag), ctypes.sizeof(tag)
        ):
            raise _error(path)
        link = bool(tag.attributes & _REPARSE and tag.tag & _NAMES_ANOTHER)
        return bool(tag.attributes & _FOLDER), link

    @contextmanager
    def _ours(folder: str, name: str, access: int) -> Iterator[tuple[int, str]]:
        """Opened by its name, and then asked where it is."""
        path = f"{folder}\\{name}"
        with _opened(path, access | _LOOK) as handle:
            if os.path.normcase(_where(handle, path)) != os.path.normcase(path):
                raise NotOurs(f"{path} is in another place, so it was left.")
            yield handle, path

    def _dispose(handle: int, path: str) -> None:
        flags = wintypes.DWORD(_AT_ONCE)
        if not _kernel.SetFileInformationByHandle(
            handle, _DISPOSE, ctypes.byref(flags), ctypes.sizeof(flags)
        ):
            raise _error(path)

    @contextmanager
    def _held(home: Path, place: str) -> Iterator[str | None]:
        """The real path of this folder, held until the end. The home folder may be behind a link,
        and nothing below it."""
        with _opened(str(home), _LIST | _LOOK, follow=True) as top:
            real = _where(top, str(home))
            if not _exists(real, place):
                yield None
                return
            with _inner(real, place) as folder:
                yield folder

    @contextmanager
    def _inner(folder: str, name: str) -> Iterator[str]:
        """The path of a folder in it, held too."""
        with _ours(folder, name, _LIST) as (handle, path):
            is_folder, link = _kind(handle, path)
            if link or not is_folder:
                raise NotOurs(f"{path} is a link to another place, so nothing there was deleted.")
            yield path

    @contextmanager
    def _emptied(folder: str, name: str) -> Iterator[str]:
        """Like `_inner`. The folder goes at the end, through the same handle."""
        with _ours(folder, name, _DELETE | _LIST) as (handle, path):
            is_folder, link = _kind(handle, path)
            if link or not is_folder:
                raise NotOurs(f"{path} is a link to another place, so nothing there was deleted.")
            yield path
            _dispose(handle, path)

    def _bytes(folder: str, name: str) -> bytes:
        with open(f"{folder}\\{name}", "rb") as file:
            return file.read(65_536)

    def _names(folder: str) -> list[str]:
        return os.listdir(folder)

    def _exists(folder: str, name: str) -> bool:
        return os.path.lexists(f"{folder}\\{name}")

    def _is_folder(folder: str, name: str) -> bool:
        with _ours(folder, name, 0) as (handle, path):
            is_folder, link = _kind(handle, path)
            return is_folder and not link

    def _rename(folder: str, name: str, to: str) -> None:
        """Through the handle too. Fails when something in it is open, and then nothing changed."""
        target = f"{folder}\\{to}"

        class New(ctypes.Structure):
            _fields_ = (
                ("replace", wintypes.DWORD),
                ("root", wintypes.HANDLE),
                ("length", wintypes.DWORD),
                ("name", wintypes.WCHAR * (len(target) + 1)),
            )

        with _ours(folder, name, _DELETE) as (handle, path):
            new = New(0, None, len(target) * 2, target)
            if not _kernel.SetFileInformationByHandle(
                handle, _RENAME, ctypes.byref(new), ctypes.sizeof(new)
            ):
                raise _error(path)

    def _delete_file(folder: str, name: str) -> None:
        with _ours(folder, name, _DELETE) as (handle, path):
            _dispose(handle, path)

    _delete_empty = _delete_file  # it fails for one that is not

    def _delete_tree(folder: str, name: str) -> None:
        with _ours(folder, name, _DELETE | _LIST) as (handle, path):
            is_folder, link = _kind(handle, path)
            first: OSError | None = None
            for inner in _names(path) if is_folder and not link else ():
                try:
                    _delete_tree(path, inner)
                except FileNotFoundError:
                    pass
                except OSError as error:  # the rest goes all the same
                    first = first or error
            if first is not None:
                raise first
            _dispose(handle, path)

else:

    @contextmanager
    def _held(home: Path, place: str) -> Iterator[int | None]:
        top = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
        try:
            if not _exists(top, place):
                yield None
                return
            with _inner(top, place) as folder:
                yield folder
        finally:
            os.close(top)

    @contextmanager
    def _inner(folder: int, name: str) -> Iterator[int]:
        try:
            how = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            handle = os.open(name, how, dir_fd=folder)
        except OSError as error:
            raise NotOurs(f"{name} is a link to another place, or cannot be read.") from error
        try:
            yield handle
        finally:
            os.close(handle)

    @contextmanager
    def _emptied(folder: int, name: str) -> Iterator[int]:
        with _inner(folder, name) as inner:
            yield inner
        os.rmdir(name, dir_fd=folder)

    def _bytes(folder: int, name: str) -> bytes:
        with open(os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder), "rb") as file:
            return file.read(65_536)

    def _names(folder: int) -> list[str]:
        return os.listdir(folder)

    def _exists(folder: int, name: str) -> bool:
        try:
            os.lstat(name, dir_fd=folder)
        except FileNotFoundError:
            return False
        return True

    def _is_folder(folder: int, name: str) -> bool:
        return stat.S_ISDIR(os.lstat(name, dir_fd=folder).st_mode)

    def _rename(folder: int, name: str, to: str) -> None:
        os.rename(name, to, src_dir_fd=folder, dst_dir_fd=folder)

    def _delete_file(folder: int, name: str) -> None:
        os.unlink(name, dir_fd=folder)

    def _delete_empty(folder: int, name: str) -> None:
        os.rmdir(name, dir_fd=folder)

    def _delete_tree(folder: int, name: str) -> None:
        if not _is_folder(folder, name):
            os.unlink(name, dir_fd=folder)
        elif shutil.rmtree.avoids_symlink_attacks:
            shutil.rmtree(name, dir_fd=folder)
        else:
            raise NotOurs("This computer cannot delete a folder without following a link.")


def _begun(folder: str | int, name: str | None) -> list[str]:
    start = _GONE if name is None else f"{_GONE}{name}-"
    return [n for n in os.listdir(folder) if n.startswith(start)]
