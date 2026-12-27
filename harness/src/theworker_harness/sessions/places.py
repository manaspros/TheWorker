"""Which sessions there are, and which of them worked in the same folder or repository."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from . import claude, codex
from .form import BROKEN, CannotRead, Found, parsed, whole_lines

_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_AGENT = re.compile(r"agent-([\w-]+)\.jsonl")
_NEWEST = 400  # files that are looked at, so that a long history does not make a list slow
_HEAD = 60  # records in which the folder has to stand


@dataclass(frozen=True)
class Session:
    of: Literal["claude", "codex"]
    id: str
    path: Path
    folder: str  # where it began
    at: datetime  # of the last change of its file
    agent: str | None = None  # one that this session started
    name: str = ""
    busy: bool | None = None  # None: not known

    @property
    def key(self) -> str:
        return f"{self.of}:{self.id}" + (f"/{self.agent}" if self.agent else "")

    @property
    def provider(self) -> str:
        return {"claude": "anthropic", "codex": "openai"}[self.of]


@dataclass(frozen=True)
class Talk(Found):
    began: str

    def all_in(self, folder: Path) -> bool:
        """Whether it worked in this place only, or below the folder of it where it began."""
        return same(Path(self.began), folder) and all(
            _below(f, self.began) or same(Path(f), folder) for f in self.folders
        )


@dataclass(frozen=True)
class Sessions:
    claude: Path
    codex: Path

    @staticmethod
    def of_this_user() -> Sessions:
        env = os.environ
        return Sessions(
            Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"),
            Path(env.get("CODEX_HOME") or Path.home() / ".codex"),
        )

    def near(self, folder: Path) -> list[Session]:
        """Those that began in this folder or repository, with their agents. Newest first."""
        found: list[Session] = []
        places: dict[str, bool] = {}
        for session in self._all():
            if session.folder not in places:
                places[session.folder] = same(Path(session.folder), folder)
            if places[session.folder]:
                found += [session, *self._agents(session)]
        return sorted(found, key=lambda s: s.at, reverse=True)

    def agents_of(self, id_: str) -> list[Session]:
        return [a for s in self._named(id_) if s.id == id_ for a in self._agents(s)]

    def look(self, wanted: str, agent: str | None, folder: Path) -> Session | None:
        """By its whole id, wherever it is; or in this place, by its name or the start of its id."""
        wanted = wanted.strip()
        near = [s for s in self.near(folder) if s.agent is None]
        found = _one(near, wanted, lambda s: s.id)
        if found is None and _ID.fullmatch(wanted):
            found = next((s for s in self._named(wanted) if s.id == wanted), None)
        if found is None or agent is None:
            return found
        return _one(self._agents(found), agent.strip(), lambda s: s.agent or "")

    def read(self, session: Session) -> Talk:
        """Raises CannotRead. What one agent of a session got from a service, the others may have
        been told, so one that used it counts for all."""
        try:
            return self._read(session)
        except BROKEN as error:
            whose = codex.WHOSE if session.of == "codex" else claude.WHOSE
            raise CannotRead(whose) from error

    def _read(self, session: Session) -> Talk:
        if session.of == "codex":
            found = codex.read(session.path)
        else:
            found = claude.read(session.path)
            family, whole = self._family(session)
            agents = {path.stem.removeprefix("agent-") for path in family[1:]}
            services = claude.Services(self._plugins(), agents)
            for path in family:
                services.look(path)
            used = services.used or not whole
            found = replace(found, record=replace(found.record, connections=used))
        return Talk(found.record, found.folders, found.version, session.folder)

    def _plugins(self) -> set[str]:
        """The names of the plugins of Claude Code that the person installed."""
        known = (_json(self.claude / "plugins" / "installed_plugins.json") or {}).get("plugins")
        return {name.partition("@")[0] for name in known} if isinstance(known, dict) else set()

    # --- Files ------------------------------------------------------------------------------------

    def _all(self) -> Iterator[Session]:
        live = self._live()
        for path, _ in sorted(_dated(self._files()), key=lambda p: -p[1])[:_NEWEST]:
            if session := self._session(path, live):
                yield session

    def _named(self, id_: str) -> Iterator[Session]:
        live = self._live()
        for path in self._files():
            if path.stem.endswith(id_) and (session := self._session(path, live)):
                yield session

    def _files(self) -> list[Path]:
        ours = [p for p in _below_it(self.claude / "projects", 1, 1) if p.suffix == ".jsonl"]
        theirs = _below_it(self.codex / "sessions", 3, 3)
        return ours + [p for p in theirs if p.match("rollout-*.jsonl")]

    def _session(self, path: Path, live: dict[str, dict[str, Any]]) -> Session | None:
        """None for a file that is broken, so that it spoils no other."""
        try:
            return self._opened(path, live)
        except BROKEN:
            return None

    @staticmethod
    def _opened(path: Path, live: dict[str, dict[str, Any]]) -> Session | None:
        id_ = _ID.search(path.stem)
        if id_ is None:
            return None
        head = _head(path)
        at = datetime.fromtimestamp(path.stat().st_mtime, UTC)
        if path.name.startswith("rollout-"):
            meta: Any = next(
                (h.get("payload") for h in head if h.get("type") == "session_meta"), {}
            )
            name = meta.get("agent_nickname") if isinstance(meta, dict) else None
            folder = meta.get("cwd") if isinstance(meta, dict) else None
            of: Literal["claude", "codex"] = "codex"
            busy = None
        else:
            folder = next((h["cwd"] for h in head if isinstance(h.get("cwd"), str)), None)
            state = live.get(id_[0], {})
            name, of = state.get("name"), "claude"
            busy = state["status"] == "busy" if isinstance(state.get("status"), str) else None
        if not isinstance(folder, str):
            return None
        return Session(of, id_[0], path, folder, at, name=str(name or ""), busy=busy)

    def _live(self) -> dict[str, dict[str, Any]]:
        """What Claude Code says about the sessions that are open. The files beside these hold
        keys and are not opened."""
        found = {}
        for path in _below_it(self.claude / "sessions", 0, 0):
            state = _json(path) if path.suffix == ".json" and path.stem.isdigit() else None
            if state and isinstance(state.get("sessionId"), str):
                found[state["sessionId"]] = state
        return found

    def _agents(self, session: Session) -> list[Session]:
        if session.of != "claude" or session.agent is not None:
            return []
        found = []
        for path, at in _dated(self._family(session)[0][1:]):
            name = _AGENT.fullmatch(path.name)
            if name is None:
                continue
            meta = _json(path.with_suffix(".meta.json")) or {}
            said = str(meta.get("description") or meta.get("agentType") or "")
            when = datetime.fromtimestamp(at, UTC)
            found.append(replace(session, path=path, at=when, agent=name[1], name=said, busy=None))
        return found

    @staticmethod
    def _family(session: Session) -> tuple[list[Path], bool]:
        """The file of the session, and those of all its agents; and whether that is all of them. Of
        an agent behind a link it is not known what it used."""
        folder = session.path.parent
        if session.agent is not None:
            folder = next(p for p in session.path.parents if p.name == "subagents").parent.parent
        below = folder / session.id / "subagents"
        unseen = [p for p in (below.parent, below) if _is_link(p)]
        agents = [] if unseen else [*_below_it(below, 0, 9, unseen)]
        return [
            folder / f"{session.id}.jsonl",
            *(p for p in agents if p.match("agent-*.jsonl")),
        ], not unseen


def _one(those: list[Session], wanted: str, id_of: Any) -> Session | None:
    for match in (
        [s for s in those if id_of(s) == wanted],
        [s for s in those if wanted and s.name == wanted],
        [s for s in those if len(wanted) >= 4 and id_of(s).startswith(wanted)],
    ):
        if match:
            return match[0] if len(match) == 1 else None
    return None


def _below_it(
    folder: Path, first: int, last: int, unseen: list[Path] | None = None
) -> Iterator[Path]:
    """Files that stand between `first` and `last` folders deeper. A link or junction below the
    folder is passed over and not looked at: it can lead anywhere, also to another computer. The
    folder itself may be one, because the person put it there. What was not looked at goes into
    `unseen`."""
    passed = [] if unseen is None else unseen
    try:
        with os.scandir(folder) as found:
            inside = list(found)
    except FileNotFoundError:
        return
    except OSError:
        passed.append(folder)
        return
    for entry in inside:
        if entry.is_symlink() or entry.is_junction():
            passed.append(Path(entry.path))
        elif not entry.is_dir(follow_symlinks=False):
            if first <= 0:
                yield Path(entry.path)
        elif last > 0:
            yield from _below_it(Path(entry.path), first - 1, last - 1, passed)
        else:
            passed.append(Path(entry.path))


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _dated(paths: list[Path]) -> list[tuple[Path, float]]:
    found = []
    for path in paths:
        try:
            found.append((path, path.stat().st_mtime))
        except OSError:  # it was removed meanwhile
            continue
    return found


def _head(path: Path) -> list[dict[str, Any]]:
    found = []
    for number, line in enumerate(whole_lines(path)):
        record = parsed(line)
        if record is not None:
            found.append(record)
        if number >= _HEAD or "cwd" in (record or {}) or path.name.startswith("rollout-"):
            break
    return found


def _json(path: Path) -> dict[str, Any] | None:
    if _is_link(path):
        return None
    try:
        with path.open("rb") as file:
            found = parsed(file.read(1_000_000))
    except OSError:
        return None
    return found


# --- Folders --------------------------------------------------------------------------------------


def same(one: Path, other: Path) -> bool:
    """The same folder, or two folders of one repository, its worktrees included."""
    a, b = _root(one), _root(other)
    return a is not None and a == b


def _below(folder: str, above: str) -> bool:
    """Where links lead, and not where they stand. A folder that is gone is taken by its name."""
    if any(_far(Path(f)) for f in (folder, above)):
        return False
    return Path(_plain(Path(folder))).is_relative_to(_plain(Path(above)))


def _root(folder: Path) -> str | None:
    """What a folder belongs to: the repository's own data, or else the folder itself. Git is not
    started, because a repository can make it run programs."""
    if _far(folder) or not folder.is_absolute():
        return None
    try:
        folder = folder.resolve()
        for above in (folder, *folder.parents):
            mark = above / ".git"
            if mark.is_dir():
                return _plain(mark)
            if mark.is_file():
                inner = _line(mark).removeprefix("gitdir:").strip()
                kept = Path(os.path.normpath(above / inner))
                if _far(kept):
                    return None
                common = kept / "commondir"
                if common.is_file():
                    kept = Path(os.path.normpath(kept / _line(common)))
                if _far(kept):
                    return None
                return _plain(kept)
    except (OSError, ValueError):
        return None
    return _plain(folder)


def _far(path: Path) -> bool:
    """On the network. To look at such a path signs this user in there."""
    return str(path).startswith(("\\\\", "//"))


def _line(path: Path) -> str:
    with path.open("r", encoding="utf-8", errors="replace") as file:
        return file.readline(4096).strip()


def _plain(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))
