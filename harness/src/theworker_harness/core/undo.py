"""Put back the files that a run changed, and only those (docs/UNDO.md).

It goes by the two pictures of the run (`pictures.py`). A file that has changed since is left alone
unless the person says otherwise. What is there now is stored before anything is written, so an
undo can be undone. A journal is written before the first file changes: a crash in the middle is
finished, or reversed, at the next start, and the person is told which.

Only a person calls this. No tool offers it to an engine.
"""

from __future__ import annotations

import contextlib
import difflib
import errno
import hashlib
import json
import logging
import os
import shutil
import stat
import sys
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from ..connect.person import is_a_run
from ..context import clean
from ..home import Home
from ..store.events import emit
from . import notices, pictures
from .errors import NotFound, Refused
from .locks import held
from .pictures import Entry, long
from .workspace import same_place

_log = logging.getLogger(__name__)

Kind = Literal["undo", "redo"]
Action = Literal["back", "goes", "changes"]
# (mode, object), "link", "folder", "outside", "unreadable" or nothing
State = tuple[str, str] | str | None

RESTORED = "files.restored"
_DIFF_LINES = 40
_DIFF_BYTES = 200_000
_EXEC = sys.platform != "win32"  # Windows has no bit for a program


class Locked(PermissionError):
    """Another program holds a file, so what it holds cannot be known or moved."""


class Stale(Refused):
    """The folder is not as the person was shown it."""


@dataclass(frozen=True)
class Change:
    name: str
    action: Action
    to: tuple[str, str] | None  # what it will be
    now: State
    readonly: bool = False
    conflict: str | None = None  # why it is left alone
    forced: bool = True  # whether `--also-changed` takes it all the same


@dataclass(frozen=True)
class Plan:
    kind: Kind
    repo: Path
    folder: Path
    entries: tuple[str, ...]
    task: str | None
    chat: str | None
    changes: tuple[Change, ...]
    folders_back: tuple[str, ...] = ()  # empty folders that were there
    folders_gone: tuple[str, ...] = ()  # empty folders that the run made
    notes: tuple[str, ...] = ()
    at: float = 0
    keep: tuple[str, ...] = ()  # folders that were there before, which stay

    @property
    def digest(self) -> str:
        said = [[c.name, c.action, c.to, c.now, c.readonly, c.conflict] for c in self.changes]
        whole = [self.kind, self.entries, said, self.folders_back, self.folders_gone]
        return hashlib.sha256(json.dumps(whole).encode()).hexdigest()[:24]

    def chosen(self, also_changed: bool) -> list[Change]:
        return [c for c in self.changes if c.conflict is None or (also_changed and c.forced)]


@dataclass
class Result:
    changed: int
    left: list[str] = field(default_factory=list)  # names that were left alone


def _step(name: str) -> None:
    """Where a test ends the process."""


# --- What is there now ----------------------------------------------------------------------------


def _linked(folder: Path, name: str) -> bool:
    return pictures.leads_out(folder, name)


def _state(folder: Path, name: str) -> State:
    if _linked(folder, name):
        return "outside"
    path = folder / name
    try:
        info = os.lstat(long(path))
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not pictures.there(folder, name):
        return None
    if stat.S_ISLNK(info.st_mode) or os.path.isjunction(long(path)):
        return "link"
    if stat.S_ISDIR(info.st_mode):
        return "folder"
    try:
        ident = _blob_of(path)
    except PermissionError:
        return "unreadable"
    mode = "100755" if _EXEC and info.st_mode & stat.S_IXUSR else "100644"
    return (mode, ident)


def _blob_of(path: Path) -> str:
    """The name git gives these bytes."""
    with open(long(path), "rb") as file:
        total = hashlib.sha1(b"blob %d\0" % os.fstat(file.fileno()).st_size, usedforsecurity=False)
        while piece := file.read(1 << 20):
            total.update(piece)
    return total.hexdigest()


def _same(one: State, other: State) -> bool:
    if isinstance(one, tuple) and isinstance(other, tuple):
        return one[1] == other[1] and (not _EXEC or one[0] == other[0])
    return one == other


# --- Which pictures -------------------------------------------------------------------------------


def _all(home: Home) -> list[Entry]:
    found = [e for repo, _ in pictures.repos(home) for e in pictures.entries(repo)]
    return sorted(found, key=lambda e: e.meta["n"])


def _family(home: Home, task: str) -> set[str]:
    rows = home.db.read().execute(
        "WITH RECURSIVE below(id) AS (VALUES(?) UNION SELECT t.id FROM tasks t, below"
        " WHERE t.parent_id = below.id) SELECT id FROM below",
        (task,),
    )
    return {r["id"] for r in rows}


def _named(found: Sequence[Entry], ident: str) -> tuple[str, str]:
    """The task, chat or run that starts with `ident`."""
    names = {
        (key, value)
        for e in found
        for key in ("task", "chat", "run")
        if (value := e.meta.get(key))
        and (value == ident or value.split("_", 1)[-1].startswith(ident.split("_", 1)[-1]))
    }
    exact = {pair for pair in names if pair[1] == ident}
    names = exact or names
    if not names:
        raise NotFound("task, chat or run with a picture")
    if len({value for _, value in names}) > 1:
        raise Refused(f"More than one starts with {ident}. Give more of the id.")
    # A run id stands for one run; a task or chat id for all of theirs.
    return sorted(names, key=lambda pair: ("task", "chat", "run").index(pair[0]))[0]


def _changed_any(entry: Entry) -> bool:
    return entry.after is None or entry.before.tree != entry.after.tree


def plan(
    home: Home,
    *,
    ident: str | None = None,
    folder: Path | None = None,
    kind: Kind = "undo",
) -> Plan:
    """What `undo` or `redo` would do. Without `ident`, for the last run that changed something in
    `folder` and is not undone yet."""
    found = _all(home)
    wanted = "run" if kind == "undo" else "undo"
    if ident is not None:
        key, value = _named(found, ident)
        family = _family(home, value) if key == "task" else {value}
        found_here = [e for e in found if e.meta.get(key) in family]
    else:
        key = ""
        here = folder or Path.cwd()
        found_here = [e for e in found if same_place(e.folder, here)]
    redone = {name for e in found if e.meta["kind"] == "redo" for name in e.meta["of"]}
    candidates = [
        e for e in found_here if e.meta["kind"] == wanted and _changed_any(e) and e.id not in redone
    ]
    # All runs of a task together, else one run.
    groups = [candidates] if kind == "undo" and key == "task" else [[e] for e in candidates[::-1]]
    for group in groups:
        if not group:
            continue
        last = group[-1].repo
        made = _plan(home, kind, [e for e in group if e.repo == last])
        if made.changes or made.folders_back or made.folders_gone:
            return made
    if ident is None and (note := pictures.last_none(home, folder or Path.cwd())):
        raise Refused(f"The last run here has no picture. {note['why']}")
    nothing = "to put back" if kind == "undo" else "to do again"
    raise Refused(f"There is nothing {nothing}.")


def _plan(home: Home, kind: Kind, group: list[Entry]) -> Plan:
    repo, folder = group[0].repo, group[0].folder
    first: dict[str, tuple[str, str] | None] = {}  # before any of them
    last: dict[str, State] = {}  # after the last of them that touched it
    mixed: set[str] = set()
    cut: set[str] = set()
    links: set[str] = set()
    readonly: set[str] = set()
    empty_before: set[str] = set()
    empty_after: set[str] = set()
    trees_before: set[str] = set()
    notes: list[str] = []
    unsure: set[str] = set()  # what a picture could not see for certain; folders end with "/"
    secret: set[str] = set()
    for entry in group:
        before = pictures.tree(repo, entry.before.tree)
        if entry.after is not None:
            after: dict[str, Any] = pictures.tree(repo, entry.after.tree)
            links |= set(entry.after.meta.get("links", ()))
        else:
            after = _as_now(home, entry, before)
            cut |= {n for n in {*before, *after} if not _same(before.get(n), after.get(n))}
            notes.append(
                "A run was cut off and has no second picture. Every change since it began is"
                " listed, and some may be yours, so none is put back without --also-changed."
            )
        for name in {*before, *after}:
            one, two = before.get(name), after.get(name)
            if name in last and not _same(last[name], one):
                mixed.add(name)  # somebody changed it between two runs
            if _same(one, two):
                continue
            first.setdefault(name, one)
            last[name] = two
            if name in entry.meta["readonly"]:
                readonly.add(name)
        empty_before |= set(entry.meta.get("empty", ()))
        if entry.after is not None:
            empty_after |= set(entry.after.meta.get("empty", ()))
        trees_before |= {above for name in before for above in _above(name)}
        for picture in (entry.before, entry.after):
            if picture is not None:
                unsure |= set(picture.meta.get("unseen", ()))
                unsure |= {f"{name}/" for name in picture.meta.get("nested", ())}
                secret |= set(picture.meta.get("secret", ()))
    unsure |= {f"{name}/" for name in _repositories(folder, first)}
    if secret:
        notes.append(f"Not covered, as it may hold keys: {_few(secret)}.")
    if unsure:
        notes.append(
            "Not covered and left as it is, as it could not be read or is a repository of its"
            f" own: {_few(unsure)}."
        )
    changes = []
    folders = tuple(n for n in unsure if n.endswith("/"))
    for name in sorted(first):
        if name in unsure or name.startswith(folders):
            continue
        to, after_state = first[name], last[name]
        now = _state(folder, name)
        if now == "folder" and to is None:
            now = None if last[name] is None else now
        if _same(now, to):
            continue
        conflict, forced = None, True
        if now == "outside":
            conflict, forced = "a folder on the way to it is a link now", False
        elif now == "unreadable":
            conflict, forced = "it cannot be read now", False
        elif now == "folder" and not _emptied(folder, name, first, last):
            conflict, forced = "a folder stands there now", False
        elif name in mixed:
            conflict = "it was changed between two of these runs"
        elif name in cut:
            conflict = "the run was cut off, so it may be your change"
        elif not (_same(now, after_state) or now == "folder" or (now == "link" and name in links)):
            conflict = "changed since that run"
        action: Action = "goes" if to is None else "back" if after_state is None else "changes"
        changes.append(Change(name, action, to, now, name in readonly, conflict, forced))
    changes = _other_capitals(folder, changes)
    head = group[0].meta.get("head")
    tail = group[-1].after.meta.get("head") if group[-1].after else None
    if kind == "undo" and head and tail and head != tail:
        notes.append(
            "Commits made during the run stay; only the files go back. To see them:"
            f' git -C "{folder}" log {head[:12]}..{tail[:12]}'
        )
    back = tuple(sorted(n for n in empty_before - empty_after if not pictures.there(folder, n)))
    keep = trees_before | empty_before
    keep |= {above for name in empty_before for above in _above(name)}
    gone = tuple(
        sorted(
            n
            for n in empty_after - empty_before - trees_before
            if os.path.isdir(long(folder / n)) and not _linked(folder, n + "/x")
        )
    )
    meta = group[-1].meta
    return Plan(
        kind,
        repo,
        folder,
        tuple(e.id for e in group),
        meta.get("task"),
        meta.get("chat"),
        tuple(changes),
        back,
        gone,
        tuple(dict.fromkeys(notes)),
        meta["at"],
        tuple(sorted(keep)),
    )


def _few(names: set[str]) -> str:
    listed = sorted(names)
    more = f" and {len(listed) - 10} more" if len(listed) > 10 else ""
    return ", ".join(listed[:10]) + more


def _repositories(folder: Path, names: Iterable[str]) -> set[str]:
    """Folders on the way to these files that are repositories of their own now."""
    above = {part for name in names for part in _above(name)}
    return {part for part in above if os.path.lexists(long(folder / part / ".git"))}


def _other_capitals(folder: Path, changes: list[Change]) -> list[Change]:
    """A file that comes back where one stands whose name differs only in capitals would overwrite
    it. That one has to go first, as part of the same undo."""
    going = {c.name: c for c in changes if c.to is None}
    found = []
    for change in changes:
        if change.to is not None and change.now is None:
            there = pictures.real_name(folder, change.name)
            if there is not None and there != change.name:
                other = going.get(there)
                if other is None or other.conflict:
                    why = f"{there} is there, which has the same name in other capitals"
                    change = replace(change, conflict=why, forced=bool(other and other.forced))
        found.append(change)
    return found


def _as_now(home: Home, entry: Entry, before: dict[str, tuple[str, str]]) -> dict[str, Any]:
    """The files as they are, for a run that has no second picture."""
    folder = entry.folder
    names = set(before)
    with contextlib.suppress(pictures.NoPicture):
        hidden = entry.meta.get("ignored", ())
        limits = pictures.settings(home)
        names |= set(pictures.find(home, folder, limits, hidden=hidden).files)
    found = {name: _state(folder, name) for name in names}
    return {name: state for name, state in found.items() if state is not None}


def _above(name: str) -> Iterable[str]:
    parts = name.split("/")
    return ("/".join(parts[:i]) for i in range(1, len(parts)))


def _emptied(folder: Path, name: str, first: dict[str, Any], last: dict[str, Any]) -> bool:
    """Whether the folder that stands at `name` goes, as all in it was made by the run."""
    going = {n for n, to in first.items() if to is None}
    for path, _, names in os.walk(long(folder / name)):
        inner = os.path.relpath(path, long(folder)).replace(os.sep, "/")
        if any(f"{inner}/{n}" not in going for n in names):
            return False
    return True


def diff(made: Plan, name: str) -> str:
    """What putting one file back would change in it: from how it is now to how it will be."""
    change = next((c for c in made.changes if c.name == name), None)
    if change is None:
        raise NotFound("file in this undo")
    now = _bytes(made.folder / name) if isinstance(change.now, tuple) else b""
    then = b"" if change.to is None else pictures.blob(made.repo, change.to[1])
    if len(now) > _DIFF_BYTES or len(then) > _DIFF_BYTES:
        return f"Too large to show: {len(now):,} bytes now, {len(then):,} bytes then."
    if b"\0" in now or b"\0" in then:
        return f"Not text: {len(now):,} bytes now, {len(then):,} bytes then."
    lines = list(
        difflib.unified_diff(
            now.decode("utf-8", "replace").splitlines(),
            then.decode("utf-8", "replace").splitlines(),
            "now",
            "after undo",
            lineterm="",
        )
    )
    if len(lines) > _DIFF_LINES:
        lines = [*lines[:_DIFF_LINES], f"... {len(lines) - _DIFF_LINES} more lines"]
    return clean.text("\n".join(lines)) or "Only the line endings, or nothing, differ."


def _bytes(path: Path) -> bytes:
    with open(long(path), "rb") as file:
        return file.read(_DIFF_BYTES + 1)


# --- Doing it -------------------------------------------------------------------------------------


def busy(home: Home, folder: Path) -> bool:
    """Whether a run works in this folder, in one that holds it, or in one inside."""
    rows = home.db.read().execute(
        "SELECT coalesce(t.workspace, c.workspace) AS folder FROM runs r"
        " LEFT JOIN tasks t ON t.id = r.task_id LEFT JOIN chats c ON c.id = r.chat_id"
        " WHERE r.status = 'running'"
    )
    return any(same_place(Path(r["folder"]), folder) for r in rows if r["folder"])


def need_person(home: Home, owner: str) -> None:
    if owner != home.owner:
        raise Refused("Undo works on your own computer only.")
    if is_a_run():
        raise Refused("A process of a run or a job cannot do this. Only a person can undo.")


def apply(home: Home, owner: str, made: Plan, *, also_changed: bool = False) -> Result:
    """Do what `made` says, if the folder is still as it was then."""
    need_person(home, owner)
    recover(home)
    with pictures.lock(home, made.repo):
        if (made.repo / "journal.json").exists():
            raise Refused("An earlier undo in this folder is not finished. Try again.")
        if busy(home, made.folder):
            raise Refused("A run works in this folder. Wait for it, or stop it.")
        group = [e for e in pictures.entries(made.repo) if e.id in made.entries]
        if len(group) != len(made.entries) or _plan(home, made.kind, group).digest != made.digest:
            raise Stale("The folder has changed since you looked. Look again.")
        chosen = made.chosen(also_changed)
        left = [c.name for c in made.changes if c not in chosen]
        if not chosen and not made.folders_back and not made.folders_gone:
            raise Refused("Every file has changed since. Say --also-changed to put them back.")
        entry = pictures.new_entry()
        ops = _keep(made, chosen, entry)
        journal = {
            "entry": entry,
            "kind": made.kind,
            "folder": str(made.folder),
            "task": made.task,
            "chat": made.chat,
            "ops": ops,
            "keep": list(made.keep),
            "back": list(made.folders_back),
            "gone": list(made.folders_gone),
        }
        _write_journal(made.repo, journal)
        _step("journal")
        try:
            foreign = _carry(made.repo, journal, forward=True)
        except (OSError, pictures.NoPicture) as error:
            raise _take_back(made.repo, journal, error) from error
        _end(made.repo, entry, keep=True)
    done = len(ops) - len(foreign)
    _tell(home, made, done)
    return Result(done, left + foreign)


def _take_back(repo: Path, journal: dict[str, Any], error: Exception) -> Refused:
    """After a failure, and what to say. What was there before is let go only when every file is
    as it was; else it is kept, and put beside each file that is not."""
    why = getattr(error, "strerror", None) or str(error)
    name = Path(str(getattr(error, "filename", "") or "a file")).name
    folder, entry = Path(journal["folder"]), journal["entry"]
    asides: list[str] = []
    try:
        asides = [n for n in _carry(repo, journal, forward=False) if "(" in n]
    except Locked:
        pass  # the rest is back; what is locked is named below
    except (OSError, pictures.NoPicture):
        return Refused(
            f"{name} could not be written ({why}), and what was done could not be taken back."
            " The folder is part old, part new. Close what holds the file, then run `worker undo`"
            " again: it finishes first."
        )
    moved = []
    for op in journal["ops"]:
        before = None if op["from"] is None else tuple(op["from"])
        if not _same(_state(folder, op["name"]), before):
            moved.append(op)
    if not moved and not asides:
        _end(repo, entry, keep=False)
        return Refused(
            f"Nothing was changed: {name} could not be written ({why}). Close what holds it and"
            " try again."
        )
    copies = [made for op in moved if (made := _beside(repo, folder, op))]
    _end(repo, entry, keep=True)
    named = ", ".join([*(op["name"] for op in moved), *asides][:20])
    text = f"{name} could not be written ({why}), and not all of it could be taken back."
    text += f" Not as before: {named}."
    if copies:
        text += f" What was there is beside it, in: {', '.join(copies[:20])}."
    return Refused(text)


def _beside(repo: Path, folder: Path, op: dict[str, Any]) -> str | None:
    """What a file held before, as a new file next to it. Never over one that is there."""
    if op["from"] is None or _linked(folder, op["name"]):
        return None
    try:
        data = pictures.blob(repo, op["from"][1])
        for number in range(1, 100):
            name = f"{op['name']}.before-undo" + (f"-{number}" if number > 1 else "")
            with contextlib.suppress(FileExistsError), open(long(folder / name), "xb") as file:
                file.write(data)
                return name
    except (OSError, pictures.NoPicture) as error:
        _log.warning("could not write what %s held: %s", op["name"], error)
    return None


def _keep(made: Plan, chosen: list[Change], entry: str) -> list[dict[str, Any]]:
    """Store what is there now, as the pictures of this undo, and say each step."""
    repo, folder = made.repo, made.folder
    files = [c for c in chosen if isinstance(c.now, tuple)]
    plain = [c.name for c in files if "\n" not in c.name]
    if plain:
        pictures.run(
            repo,
            "hash-object",
            "-w",
            "--no-filters",
            "--stdin-paths",
            work=folder,
            given="".join(f"{name}\n" for name in plain).encode("utf-8", "surrogateescape"),
        )
    for change in files:
        if "\n" in change.name:
            with open(long(folder / change.name), "rb") as file:
                pictures.run(repo, "hash-object", "-w", "--stdin", given=file.read())
    if files:
        idents = sorted({change.now[1] for change in files if isinstance(change.now, tuple)})
        said = pictures.run(repo, "cat-file", "--batch-check", given=_lines(idents))
        if b" missing" in said:
            raise Stale("The folder has changed since you looked. Look again.")
    ops: list[dict[str, Any]] = []
    for change in chosen:
        was = list(change.now) if isinstance(change.now, tuple) else None
        readonly = was is not None and not os.stat(long(folder / change.name)).st_mode & 0o200
        ops.append(
            {
                "name": change.name,
                "from": was,
                "from_readonly": readonly,
                "to": None if change.to is None else list(change.to),
                "to_readonly": change.readonly,
            }
        )
    meta: dict[str, Any] = {
        "entry": entry,
        "kind": made.kind,
        "of": list(made.entries),
        "task": made.task,
        "chat": made.chat,
        "run": entry,
        "at": time.time(),
        "n": time.time_ns(),
        "folder": str(folder),
        "head": None,
        "empty": list(made.folders_gone),
        "links": [],
        "nested": [],
        "ignored": [],
    }
    for phase, side in (("before", "from"), ("after", "to")):
        index = repo / f"index-{entry}"
        lines = b"".join(
            f"{op[side][0]} {op[side][1]}\t".encode() + os.fsencode(op["name"]) + b"\0"
            for op in ops
            if op[side] is not None
        )
        pictures.run(repo, "read-tree", "--empty", index=index)
        pictures.run(repo, "update-index", "-z", "--index-info", index=index, given=lines)
        tree = pictures.run(repo, "write-tree", index=index).decode().strip()
        index.unlink()
        own = {
            "phase": phase,
            "readonly": [op["name"] for op in ops if op[f"{side}_readonly"]],
            "empty": list(made.folders_gone if phase == "before" else made.folders_back),
        }
        pictures.commit(repo, tree, meta | own, f"{entry}/{phase}")
    return ops


def _lines(words: Iterable[str]) -> bytes:
    return "".join(f"{word}\n" for word in words).encode()


def _write_journal(repo: Path, journal: dict[str, Any]) -> None:
    new = repo / "journal.new"
    with new.open("w", encoding="utf-8") as file:
        json.dump(journal, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(new, repo / "journal.json")


def _end(repo: Path, entry: str, *, keep: bool) -> None:
    (repo / "journal.json").unlink(missing_ok=True)
    shutil.rmtree(long(repo / "staging"), ignore_errors=True)
    if not keep:
        pictures.drop(repo, [entry])


def _stage(repo: Path, idents: Sequence[str]) -> dict[str, Path]:
    """Every file that will be written, whole, before the first one is. One git reads them all."""
    staging = repo / "staging"
    staging.mkdir(exist_ok=True)
    wanted = list(dict.fromkeys(idents))
    said = pictures.run(repo, "cat-file", "--batch", given=_lines(wanted)) if wanted else b""
    found, at = {}, 0
    for ident in wanted:
        end = said.index(b"\n", at)
        head = said[at:end].split()
        if len(head) != 3:
            raise pictures.NoPicture("A file of the picture is not in the store any more.")
        size = int(head[2])
        path = staging / ident
        path.write_bytes(said[end + 1 : end + 1 + size])
        found[ident] = path
        at = end + size + 2
    return found


def _carry(repo: Path, journal: dict[str, Any], *, forward: bool) -> list[str]:
    """Take the folder to the new state, or back to the old one.

    No byte leaves the folder that the store does not hold: a file is first moved aside, then read,
    and only thrown away when it is what was expected. What somebody else changed meanwhile is left
    or put back, and its name returned. Doing it again does nothing more."""
    folder, entry = Path(journal["folder"]), journal["entry"]
    want, other = ("to", "from") if forward else ("from", "to")
    keep = set(journal.get("keep", ()))
    todo: list[tuple[int, dict[str, Any], State]] = []
    foreign: list[str] = []
    locked: list[str] = []
    for number, op in enumerate(journal["ops"]):
        _temp(folder / op["name"], entry, number).unlink(missing_ok=True)
        if left := _settle_aside(folder, entry, number, op):
            foreign.append(left)
        now = _state(folder, op["name"])
        target = None if op[want] is None else tuple(op[want])
        source = None if op[other] is None else tuple(op[other])
        if now == "unreadable":
            locked.append(op["name"])  # the others are done all the same
        elif _same(now, target):
            if target is not None:
                _readonly(folder / op["name"], op[f"{want}_readonly"])
        elif _same(now, source) or now in ("link", "folder") or (now is None and target):
            # Removed and not yet written is a state of our own work.
            todo.append((number, op, source))
        else:
            foreign.append(op["name"])
    staged = _stage(repo, [op[want][1] for _, op, _ in todo if op[want] is not None])
    taken: list[tuple[Path, str, str]] = []  # where it is now, what it held, its name
    removals = sorted((t for t in todo if t[1][want] is None), key=lambda t: -len(t[1]["name"]))
    for number, op, was in removals:
        name = op["name"]
        _step(f"remove {name}")
        now = _state(folder, name)
        if now == "link":
            _remove(folder / name)
        elif now is not None:
            aside = _aside(folder, entry, number)
            if not isinstance(was, tuple) or not _take(folder / name, aside, was[1]):
                foreign.append(name)
                continue
            taken.append((aside, was[1], name))
        _prune(folder, name, keep)
    for name in journal["gone" if forward else "back"]:
        with contextlib.suppress(OSError):
            os.rmdir(long(folder / name))
            _prune(folder, name, keep)
    for number, op, was in todo:
        if op[want] is None:
            continue
        name = op["name"]
        _step(f"write {name}")
        if _state(folder, name) not in (None, "link", "folder"):
            aside = _aside(folder, entry, number)
            if not isinstance(was, tuple) or not _take(folder / name, aside, was[1]):
                foreign.append(name)
                continue
            taken.append((aside, was[1], name))
        try:
            mode, readonly = op[want][0], op[f"{want}_readonly"]
            _write(folder, name, staged[op[want][1]], entry, number, mode, readonly)
        except FileExistsError:  # made by somebody else just now: theirs stays
            foreign.append(name)
    for name in journal["back" if forward else "gone"]:
        if not _linked(folder, name + "/x"):
            os.makedirs(long(folder / name), exist_ok=True)
    for aside, ident, name in taken:
        # Looked at once more: a program that had it open may have written to it since.
        if _blob_of(aside) == ident:
            _remove(aside)
        else:
            foreign.append(f"{name} (what was saved there is in {aside.name})")
    if locked:
        raise Locked(errno.EACCES, "it is locked by another program", locked[0])
    return foreign


def _aside(folder: Path, entry: str, number: int) -> Path:
    """In the folder itself, so that a folder that empties can go."""
    return folder / f".worker-{entry}-{number}.old"


def _place(source: Path, target: Path) -> None:
    """Move, and never over something: `FileExistsError` instead."""
    if sys.platform == "win32":
        os.rename(long(source), long(target))
        return
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:  # a file system without hard links
        if os.path.lexists(target):
            raise FileExistsError(str(target)) from None
        os.rename(source, target)
    else:
        os.unlink(source)


def _take(path: Path, aside: Path, ident: str) -> bool:
    """Move the file aside and say whether it holds what was expected. If not, it goes back."""
    try:
        os.rename(long(path), long(aside))
    except FileNotFoundError:
        return False
    if _blob_of(aside) == ident:
        return True
    with contextlib.suppress(FileExistsError):  # then it stays aside, and is named
        _place(aside, path)
    return False


def _settle_aside(folder: Path, entry: str, number: int, op: dict[str, Any]) -> str | None:
    """A file that a cut-off undo had moved aside. It goes back where nothing is; else it is thrown
    away only if the store holds it."""
    aside = _aside(folder, entry, number)
    if not os.path.lexists(long(aside)):
        return None
    path = folder / op["name"]
    if pictures.real_name(folder, op["name"]) is None:
        os.makedirs(long(path.parent), exist_ok=True)
        _place(aside, path)
        return None
    if _blob_of(aside) in {op[side][1] for side in ("from", "to") if op[side] is not None}:
        _remove(aside)
        return None
    return f"{op['name']} (what was there is in {aside.name})"


def _temp(path: Path, entry: str, number: int) -> Path:
    return Path(long(path.parent / f".worker-{entry}-{number}"))


def _readonly(path: Path, readonly: bool) -> None:
    mode = os.stat(long(path)).st_mode
    new = mode & ~0o222 if readonly else mode | stat.S_IWUSR
    if new != mode:
        os.chmod(long(path), new)


def _remove(path: Path) -> None:
    name = long(path)
    if os.path.isjunction(name):
        os.rmdir(name)
        return
    if not os.path.islink(name):
        with contextlib.suppress(FileNotFoundError):
            os.chmod(name, os.stat(name).st_mode | stat.S_IWUSR)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(name)


def _prune(folder: Path, name: str, keep: set[str]) -> None:
    """Folders that this left empty, and that were made for what has gone."""
    parts = name.split("/")[:-1]
    while parts and "/".join(parts) not in keep:
        try:
            os.rmdir(long(folder.joinpath(*parts)))
        except OSError:
            return
        parts.pop()


def _write(
    folder: Path, name: str, source: Path, entry: str, number: int, mode: str, readonly: bool
) -> None:
    if _linked(folder, name):
        raise OSError(0, "a folder on the way to it is a link now", name)
    path = folder / name
    os.makedirs(long(path.parent), exist_ok=True)
    now = _state(folder, name)
    if now == "folder":
        for inner, _, _ in sorted(os.walk(long(path)), reverse=True):
            os.rmdir(inner)
    elif now == "link":
        _remove(path)
    temp = _temp(path, entry, number)
    shutil.copyfile(source, temp)
    if _EXEC:
        os.chmod(temp, 0o755 if mode == "100755" else 0o644)
    try:
        _place(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    if readonly:
        _readonly(path, True)


def _tell(home: Home, made: Plan, files: int) -> None:
    done = "were put back" if made.kind == "undo" else "were changed again, as the run left them"
    text = f"{files} files in {made.folder} {done}."
    with home.db.tx() as tx:
        table = "tasks" if made.task else "chats"
        ident = made.task or made.chat
        row = tx.execute(f"SELECT owner FROM {table} WHERE id = ?", (ident,)).fetchone()  # noqa: S608
        if row is not None:
            data = {"text": text, "kind": made.kind, "files": files}
            emit(tx, row["owner"], RESTORED, data, task_id=made.task, chat_id=made.chat)


# --- After a crash --------------------------------------------------------------------------------


def recover(home: Home) -> list[str]:
    """Finish or reverse what was cut off, and say which. A process that still works at one holds
    the lock of its folder, and is left alone."""
    said = []
    for repo, folder in list(pictures.repos(home)):
        if not (repo / "journal.json").exists():
            continue
        try:
            with held(home.path / "locks" / f"pictures-{repo.name}", 0):
                text = _recover(repo, folder)
        except TimeoutError:
            continue
        if text:
            said.append(text)
            with home.db.tx() as tx:  # once, though it is tried at every sweep
                notices.tell_once(tx, home.owner, "undo", repo.name, text, text)
    return said


def settle(repo: Path, folder: Path) -> None:
    """For `forget`: finish or take back a cut-off undo, and drop its journal either way, as the
    person asked for nothing to stay. The caller holds the lock."""
    _recover(repo, folder)
    (repo / "journal.json").unlink(missing_ok=True)
    shutil.rmtree(long(repo / "staging"), ignore_errors=True)


def _recover(repo: Path, folder: Path) -> str | None:
    try:
        journal = json.loads((repo / "journal.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    word = journal.get("kind", "undo")
    for forward, done in ((True, "was finished"), (False, "was taken back")):
        try:
            foreign = _carry(repo, journal, forward=forward)
        except Locked as error:
            return (
                f"An {word} in {folder} was cut off and is not finished: {error.filename} is locked"
                " by another program. It is tried again."
            )
        except (OSError, pictures.NoPicture) as error:
            _log.warning("could not recover %s: %s", folder, error)
            continue
        _end(repo, journal["entry"], keep=True)
        text = f"An {word} in {folder} was cut off. It {done}."
        if foreign:
            text += (
                f" These were changed since and are left as they are: {', '.join(foreign[:20])}."
            )
        return text
    return (
        f"An {word} in {folder} was cut off and can be neither finished nor taken back, so the"
        " folder is part old, part new. Close what holds its files; it is tried again."
    )
