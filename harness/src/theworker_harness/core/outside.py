"""Ask about the person's own Claude Code and Codex sessions, which TheWorker did not start.

Only for programs of this computer's user: the commands `worker ask` and `worker ask-server`. The
page and our own runs have no way here. The person may ask about any session. An agent may ask about
those that worked only in its own folder or repository, and about the agents it started itself.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ..home import Home
from ..sessions.form import CannotRead
from ..sessions.places import Session, Sessions, Talk
from .asking import Asker, Other, ago, crossing, its_work, named, one_line, where_it_is
from .errors import NotFound, Refused
from .forget import session_hash

_LISTED = 12
_NAMES = {"claude": "Claude Code", "codex": "Codex"}
_SERVICES = "It used an account at another service, and what it saw there stays there."


def listing(home: Home, asker: Asker, sessions: Sessions) -> str:
    """Those that one may ask about, newest first. No model."""
    ours = _ours(home)
    near = [s for s in sessions.near(_folder(asker)) if not ours(s.id)]
    if asker.session is not None:  # its own agents, wherever it works
        there = {s.key for s in near}
        near += [s for s in sessions.agents_of(asker.session) if s.key not in there]
    lines: list[str] = []
    for session in near:
        if len(lines) == _LISTED:
            lines.append("There are older ones. Name one by its id.")
            break
        name = _name(home, asker, sessions, session)
        if name is not None:
            lines.append(f"{session.key} {name}{_busy(session)}, last written {ago(session.at)}")
    return "\n".join(lines) or "There is no session of this folder or repository."


def is_session(wanted: str) -> bool:
    return wanted.strip().startswith(("claude:", "codex:"))


def open_session(
    home: Home, asker: Asker, sessions: Sessions, wanted: str, agent: str | None = None
) -> Other:
    """By its id or name, or as the list writes it: claude:ID/AGENT."""
    if is_session(wanted):
        wanted = wanted.strip().partition(":")[2]
        wanted, _, below = wanted.partition("/")
        agent = agent or below or None
    session = sessions.look(wanted, agent, _folder(asker))
    if session is None and agent is None and asker.session is not None:
        session = sessions.look(asker.session, wanted, _folder(asker))  # one that it started
    if session is None or _ours(home)(session.id):
        raise NotFound("session here")
    try:
        talk = sessions.read(session)
    except CannotRead as error:
        if not _may_know(asker, session, None):
            raise NotFound("session here") from None
        raise Refused(str(error)) from None
    if not _may_know(asker, session, talk):
        raise NotFound("session here")
    record, folder = talk.record, Path(session.folder)
    withheld = None
    if asker.by == "agent":
        withheld = _SERVICES if record.connections else None
        withheld = withheld or crossing(home, asker, [session.provider])
    if withheld and not _its_own(asker, session) and not _by_id(session, wanted, agent):
        raise NotFound("session here")  # that the name is right would tell it
    title = named(session.name, 80) or session.key

    def stands(full: bool) -> str:
        name = f" {title!r}" if full and session.name else ""
        first = f"{session.key}{name}: a session of {_NAMES[session.of]}{_busy(session)}."
        lines = [first, *where_it_is(record, full)]
        if full:
            goal = next((line.text for line in record.lines if line.kind == "told"), "")
            lines += [f"First it was told: {one_line(goal, 300)}"] if goal else []
            lines += its_work(record, folder)
        return "\n".join(lines)

    return Other(
        title=title,
        record=record,
        folder=folder,
        providers=(session.provider,),
        models=(),
        withheld=withheld,
        stands=stands,
        about=session.key,
    )


def _its_own(asker: Asker, session: Session) -> bool:
    """An agent that the asker started, and named."""
    return session.agent is not None and session.id == asker.session


def _by_id(session: Session, wanted: str, agent: str | None) -> bool:
    return session.id.startswith(wanted.strip()) and (
        session.agent is None or session.agent.startswith((agent or "").strip())
    )


def _may_know(asker: Asker, session: Session, talk: Talk | None) -> bool:
    """That it exists, and what its state is."""
    if asker.by == "person" or _its_own(asker, session):
        return True
    folder = _folder(asker)
    return talk is not None and talk.all_in(folder)


def _name(home: Home, asker: Asker, sessions: Sessions, session: Session) -> str | None:
    """How the list calls it; None leaves it out. A name is made from what was said, so an agent
    sees it only where it may see the words."""
    name = repr(named(session.name, 80)) if session.name else "without a name"
    if asker.by == "person" or _its_own(asker, session):
        return name
    try:
        talk = sessions.read(session)
    except (CannotRead, OSError):
        return None
    if not talk.all_in(_folder(asker)):
        return None
    if talk.record.connections or crossing(home, asker, [session.provider]):
        return "(its name is not shown)"
    return name


def _busy(session: Session) -> str:
    return {True: ", at work", False: ", waits", None: ""}[session.busy]


def _folder(asker: Asker) -> Path:
    return asker.folder or Path.cwd()


def _ours(home: Home) -> Callable[[str], bool]:
    """Sessions of our own runs: one asks about their task, where our rules hold. And those whose
    work was forgotten, which nobody is shown."""
    conn = home.db.read()
    rows = conn.execute("SELECT DISTINCT engine_session FROM runs WHERE engine_session IS NOT NULL")
    running = {r["engine_session"] for r in rows}
    forgotten = {r["hash"] for r in conn.execute("SELECT hash FROM unlisted_sessions")}
    return lambda id_: id_ in running or session_hash(id_) in forgotten
