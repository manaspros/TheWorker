"""Programs on this computer as services of a bot (docs/BOT-SETUP.md, 3).

What a person approves is a `Command`: everything that decides what is started. Its digest is the
connection's address, so a changed command is another address, with a new epoch, and its old yes
does not count. `to_run` is the only way from a stored command to something that can be started. It
looks at everything again each time: this is no server, the yes is for this digest, and the files
are still the ones that were approved.

Of a package a person approves the version and the checksum that the registry names. Nothing of it
is here before the yes. `fetch` brings it, and notes the hash of everything that was installed.

A program that runs can do all that the person can. Nothing here is a wall around it.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from ..engines.process import SECRET_KEY_VARS, clean_env, resolve_program
from ..engines.redact import HIDDEN
from ..home import Home
from ..store.db import canonical, new_id, now, parse_time
from . import connections, forms, lookup, packages, paste, person, rows, site, watched
from .model import (
    ConnectError,
    MissingProgram,
    NotFound,
    Refused,
    State,
    Stopped,
)
from .packages import Package
from .paste import Item
from .rows import Link
from .shown import brief, shown_line, shown_text
from .vault import Vault

WORDS = (
    "It can do everything you can do here: open your files and this app's keys, use the internet,"
    " change things. Rules for the bot don't bind the program itself. Add it if you trust who made"
    " it."
)
ON_A_SERVER = "Programs are not possible on a server. They run only on a person's own computer."
_PLACE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
# What any program needs to start here. Nothing in it is the person's own, and the folders that
# usually lead to their files are set to the program's own folder.
_BASE = (
    *("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PROGRAMDATA"),
    *("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES", "OS"),
    *("NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "LANG", "LC_ALL", "LC_CTYPE", "TZ"),
    *("SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS"),
)
_OWN = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME")
_TEMP = ("TEMP", "TMP", "TMPDIR", "XDG_CACHE_HOME")
_BESIDE = (
    "made",
    "publisher",
    "source",
    "reach",
    "python",
    "warnings",
)  # of a command: not part of what is approved


@dataclass(frozen=True)
class Command:
    """Exactly what is approved. Every field is part of the digest, except those at the end."""

    # The full path, then the arguments; ${NAME} stands for a value. Of a package: as it is asked
    # for, with its exact version.
    argv: tuple[str, ...]
    folder: str  # where it starts
    variables: tuple[str, ...]  # names only
    package: str | None  # such as npm:@acme/tickets
    version: str | None  # None: nobody can say which one runs
    fixed: bool  # False: tomorrow it could be another program
    files: Mapping[str, str]  # path -> hash of the files that are the program, see `watched`
    asked: tuple[str, ...]  # as it was given, to prepare it again
    unrun: bool = False  # the package has install scripts, which were not run
    ready: bool = True  # False: it came from a bot's file, and nobody looked what it is here
    # Values that may decide what starts: those that stand in the command, and all but the plain
    # keys, see `paste.judged`. Each value has a random mark, which is new with every new value. ""
    # is one without a value.
    bound: Mapping[str, str] = field(default_factory=dict)
    loose: str = ""  # why `fixed` is false, for the person
    hashes: tuple[str, ...] = ()  # of a package, as the registry gives them; then it is fetched
    brings: str = ""  # of its parts, once a later preparation brought other ones
    # From here on not approved:
    publisher: str | None = None
    source: str = ""  # the host of the registry
    made: packages.Made | None = None  # what is installed; None: nothing of it is here
    reach: tuple[str, ...] = ()  # folders in which a bot could write it, when the yes was given
    python: str = ""  # of a Python package: the program that it is made for here
    warnings: tuple[str, ...] = ()  # what the registry says about it, in sentences

    @property
    def digest(self) -> str:
        approved = {n: v for n, v in asdict(self).items() if n not in _BESIDE}
        return sha256(canonical(approved).encode()).hexdigest()

    @classmethod
    def of(cls, text: str) -> Command:
        raw = json.loads(text)
        for name in ("argv", "variables", "asked", "hashes", "reach", "warnings"):
            raw[name] = tuple(raw.get(name, ()))
        raw["made"] = packages.Made.of(raw["made"]) if raw.get("made") else None
        return cls(**raw)


@dataclass(frozen=True)
class View:
    """What an admin sees before the yes, and later. No value is in it."""

    connection_id: str
    digest: str  # give it back to `approve`
    line: str  # the whole command, never cut
    argv: tuple[str, ...]
    folder: str
    variables: tuple[paste.Variable, ...]  # given: there is a value for it
    plain: tuple[str, ...]  # those whose value may be seen in what the program answers
    package: str | None
    version: str | None
    hashes: tuple[str, ...]  # of the package, from the registry
    publisher: str | None  # who published this version there, if it says so
    fetched: bool | None  # None: there is nothing to fetch. False: nothing of it is here
    parts: tuple[str, ...]  # everything that came with it, once it is fetched
    fixed: bool
    files: tuple[str, ...]
    approved: bool
    approved_by: str | None
    approved_at: datetime | None
    changed: bool  # it was approved once, and is another one now
    ready: bool  # False: `change` has to look what the command is on this computer
    words: str  # what such a program can do
    notes: tuple[str, ...]


@dataclass(frozen=True)
class Start:
    argv: tuple[str, ...] = field(repr=False)
    folder: Path = field(repr=False)
    env: Mapping[str, str] = field(repr=False)
    files: Mapping[str, str] = field(default_factory=dict, repr=False)  # as they were approved
    name: str = "the program"


NOT_FETCHED = "not_prepared"


@dataclass
class _Kept:
    """What the vault has for one program."""

    values: dict[str, str] = field(default_factory=dict)
    marks: dict[str, str] = field(default_factory=dict)
    plain: list[str] = field(default_factory=list)  # a person said that these may be seen

    def give(self, name: str, value: str | None) -> None:
        if value is None:
            self.values.pop(name, None)
            self.marks.pop(name, None)
        elif self.values.get(name) != value:
            self.values[name] = value
            self.marks[name] = secrets.token_hex(8)
        else:
            return
        self.plain = [n for n in self.plain if n != name]  # that was said of the old value


def need_local(home: Home) -> None:
    if site.is_hosted(home):
        raise Refused(ON_A_SERVER)


def _need_change(home: Home, connection_id: str, by: str) -> None:
    """In this order, so that nobody learns on a server which connections there are."""
    rows.link_to_change(home.db.read(), connection_id, by)
    need_local(home)


# --- Preparing ------------------------------------------------------------------------------------


async def add(
    home: Home,
    by: str,
    bot_id: str,
    item: Item,
    *,
    name: str | None = None,
    keep: Collection[str] = (),
    fill: Mapping[str, str] | None = None,
    folder: str | None = None,
    as_written: bool = False,
) -> str:
    """Stores the command, off and without a yes. For a package only the registry is asked, and
    nothing of it is fetched. `keep` names the values from the pasted text for the vault."""
    rows.need_admin(home.db.read(), bot_id, by)
    need_local(home)
    found = item.candidate
    if found.kind != "program":
        raise Refused("This is an address, not a program.")
    if found.problem:
        raise Refused(found.problem)
    connection_id = new_id("conn")
    names = [v.name for v in found.variables]
    asked, hidden, _ = paste.hide(_filled(found.command, found.asks, fill or {}), names)
    kept = _Kept()
    wanted = {n: v for n, v in item.values.items() if n in keep}
    for variable, value in (wanted | {n: v for n, v in hidden.items() if v}).items():
        _need_fitting(asked, variable, value)
        kept.give(variable, value)
    command = await _prepare(
        home,
        connection_id,
        asked,
        names,
        folder or found.folder,
        kept,
        as_written=as_written,
    )
    Vault(home).ready()
    with home.db.tx() as tx:
        rows.need_admin(tx, bot_id, by)
        connections.insert_program(
            tx, bot_id, connection_id, name or found.name, site.PROGRAM + command.digest
        )
        tx.execute(
            "INSERT INTO commands(connection_id, command, digest) VALUES (?,?,?)",
            (connection_id, canonical(asdict(command)), command.digest),
        )
        _keep(tx, home, connection_id, kept)
    return connection_id


async def change(
    home: Home,
    by: str,
    connection_id: str,
    *,
    words: Sequence[str] | None = None,
    variables: Sequence[str] | None = None,
    folder: str | None = None,
    as_written: bool = False,
) -> View:
    """Looks again at what this command is now, with other parts if some are given. If anything
    differs, the old yes does not count any more, and nothing runs until a new one."""
    _need_change(home, connection_id, by)
    conn = home.db.read()
    held, row, command = _stored(conn, connection_id, by)
    own = str(rows.own_folder(home, connection_id))
    kept = _kept(home, conn, connection_id)
    asked, names = list(command.asked), set(command.variables)
    if words is not None:
        # A name that only stood in the old command goes with it, and its value too.
        gone = _placed(command.asked) - _placed(words)
        names -= gone
        for name in gone:
            kept.give(name, None)
        # What looks like a key goes into the vault, and a name stands in the command.
        asked, hidden, _ = paste.hide(words, names)
        for name, value in hidden.items():
            if value:
                _need_fitting(asked, name, value)
                kept.give(name, value)
    new = await _prepare(
        home,
        connection_id,
        asked,
        sorted(names) if variables is None else variables,
        folder or (None if command.folder == own else command.folder),
        kept,
        as_written=as_written or _was_as_written(command, words),
    )
    if new.hashes and _package_of(new) == _package_of(command) and new.hashes == command.hashes:
        new = replace(new, brings=command.brings, made=command.made)
    if new.digest == row["digest"]:
        # The same, so the yes stays, and only what the registry says about it is new. Files that
        # are not the installed ones any more are fetched again.
        with home.db.tx() as tx:
            _, now_row, there = _stored(tx, connection_id, by)
            if now_row["digest"] == new.digest:
                known = replace(new, made=there.made, reach=there.reach)
                tx.execute(
                    "UPDATE commands SET command = ? WHERE connection_id = ?",
                    (canonical(asdict(known)), connection_id),
                )
        if command.made is not None and row["approved"] == row["digest"]:
            await fetch(home, connection_id)
    else:
        with home.db.tx() as tx:
            now_held, now_row, _ = _stored(tx, connection_id, by)
            if now_held.epoch != held.epoch or now_row["digest"] != row["digest"]:
                raise Refused("The program was changed meanwhile. Load the page again.")
            _put(tx, held, new, "The program was changed.")
            _keep(tx, home, connection_id, kept)
        if command.made is not None and new.made is None:
            await _forget(command.made)
    return view(home, by, connection_id)


def _package_of(command: Command) -> Package | None:
    """Without what the program itself gets."""
    package = packages.of(command.asked)
    return replace(package, args=()) if package else None


def _was_as_written(command: Command, words: Sequence[str] | None) -> bool:
    """Whether a person decided before not to have this package installed."""
    package = packages.of(command.asked)
    installs = package is not None and package.kind in ("npm", "pypi")
    return words is None and command.ready and installs and not command.fixed


def _put(tx: sqlite3.Connection, held: Link, command: Command, why: str) -> None:
    """Another command is another address, and the old yes does not count for it."""
    tx.execute(
        "UPDATE commands SET command = ?, digest = ? WHERE connection_id = ?",
        (canonical(asdict(command)), command.digest, held.id),
    )
    tx.execute(
        "UPDATE connections SET url = ?, epoch = epoch + 1 WHERE id = ?",
        (site.PROGRAM + command.digest, held.id),
    )
    rows.changed(tx, held, why)


def add_from_file(
    tx: sqlite3.Connection,
    home: Home,
    bot_id: str,
    name: str,
    words: Sequence[str],
    variables: Sequence[str],
    package: str | None,
) -> str:
    """For a bot that is opened from a file: only the words are kept. What they mean on this
    computer is looked up with `change`, and until then there is nothing that could be approved."""
    need_local(home)
    _check(words, variables)
    connection_id = new_id("conn")
    folder = str(rows.own_folder(home, connection_id))
    command = Command(
        tuple(words), folder, tuple(sorted(variables)), package, None, False, {}, tuple(words),
        ready=False,
    )  # fmt: skip
    connections.insert_program(tx, bot_id, connection_id, name, site.PROGRAM + command.digest)
    tx.execute(
        "INSERT INTO commands(connection_id, command, digest) VALUES (?,?,?)",
        (connection_id, canonical(asdict(command)), command.digest),
    )
    return connection_id


async def _prepare(
    home: Home,
    connection_id: str,
    asked: Sequence[str],
    variables: Sequence[str],
    folder: str | None,
    kept: _Kept,
    *,
    as_written: bool,
) -> Command:
    names = _check(asked, variables)
    if folder is not None and forms.far(folder):  # not even looked at: that signs in there
        raise Refused("The folder it starts in is on another computer. Copy it to this one.")
    start = rows.own_folder(home, connection_id) if folder is None else Path(folder)
    if folder is not None and not (start.is_absolute() and start.is_dir()):
        raise Refused("The folder it starts in has to be a full path to a folder that exists.")
    form = forms.look(asked)
    package = form.package
    installs = package is not None and package.kind in ("npm", "pypi")
    if package is not None and installs and not as_written:
        found = await lookup.look(package)
        # The version of today is what is asked for from now on.
        exact = _with_version(asked, package, found.version)
        command = Command(
            argv=exact,
            folder=str(start),
            variables=tuple(names),
            package=_named(package),
            version=found.version,
            fixed=True,
            files={},
            asked=exact,
            unrun=found.scripts,
            hashes=found.hashes,
            publisher=found.publisher,
            source=found.source,
            python=found.python,
            warnings=found.warnings,
        )
    else:
        program = _program(asked[0], start)
        looked = await asyncio.to_thread(watched.look, form, asked, program, start)
        command = Command(
            argv=(*program, *asked[1:]),
            folder=str(start),
            variables=tuple(names),
            package=_named(package) if package else None,
            version=package.version if package and package.exact else None,
            fixed=form.known and not looked.loose and not installs,
            files=looked.files,
            asked=tuple(asked),
            loose=looked.loose or form.why,
        )
    placed = _placed(asked)
    bound = {n: kept.marks.get(n, "") for n in names if n in placed or _counts(n, kept.values)}
    return replace(command, bound=bound)


def _counts(name: str, values: Mapping[str, str]) -> bool:
    """Whether a value is part of what is approved, wherever it goes. A plain key is not."""
    if name in values:
        return paste.judged(name, values[name]) != "quiet"
    return paste.powerful(name) or not paste.names_a_key(name)


def _named(package: Package) -> str:
    return f"{package.kind}:{package.name}{package.extras}"


def _placed(words: Sequence[str]) -> set[str]:
    return {name for word in words for name in _PLACE.findall(word)}


def _check(asked: Sequence[str], variables: Sequence[str]) -> list[str]:
    """The names of all variables, if the words can be a command."""
    if not asked or len(asked) > paste.MOST_WORDS or sum(map(len, asked)) > paste.MOST_CHARS:
        raise Refused(
            f"A command has 1 to {paste.MOST_WORDS} words, {paste.MOST_CHARS} characters in all."
        )
    if any("\0" in word or paste.looks_open(word) for word in asked):
        raise Refused("Fill in every ${...} in the command first.")
    if any(HIDDEN in word for word in asked):
        raise Refused(paste.KEY_IN_THE_OPEN)
    form = forms.look(asked)
    for at, word in enumerate(asked):
        for place in _PLACE.finditer(word):
            if not forms.may_hide(form, asked, at, place.start()):
                raise Refused(
                    f"{place.group()[:60]} stands where it could decide what is run. Only the value"
                    " of an option, such as a key, can be kept out of sight. Write this part"
                    " openly."
                )
    names = sorted({*variables, *_placed(asked)})
    for name in names:
        if not _VARIABLE.fullmatch(name) or name.upper() in SECRET_KEY_VARS:
            raise Refused(f"A variable cannot be called {name[:40]!r}.")
    return names


def _need_fitting(asked: Sequence[str], name: str, value: str) -> None:
    """The command shows only the name, so the value has to be nothing that a person would want to
    judge: no option, and no file or folder."""
    for word in asked:
        at = word.find(f"${{{name}}}")
        if at < 0:
            continue
        if at == 0 and value.startswith("-"):
            raise Refused(
                f"The value of {name} begins with -, so in the command it could be an option."
            )
        # A key can begin with / too.
        path = forms.is_path(value) or forms.far(value)
        if path and not (forms.SECRET_NAME.search(name) and re.match(r"/[^/]", value)):
            raise Refused(f"The value of {name} is a path. Write it openly in the command.")
        if paste.runs_something(value):
            raise Refused(f"The value of {name} is a command. Write it openly in the command.")


def _with_version(asked: Sequence[str], package: Package, version: str) -> tuple[str, ...]:
    if package.exact:
        return tuple(asked)
    before = package.name + package.extras
    joiner = "==" if package.kind == "pypi" else "@"
    done, out = False, []
    for word in asked:
        if not done and (word == before or re.match(re.escape(before) + r"(==|@)", word)):
            word, done = f"{before}{joiner}{version}", True
        out.append(word)
    return tuple(out)


def _program(program: str, folder: Path) -> tuple[str, ...]:
    """The full path of the program, without a shell and without looking in the current folder."""
    if forms.far(program):
        raise Refused("This program is on another computer. Copy it to this one.")
    shown = re.split(r"[\\/]", program)[-1]
    if re.search(r"[\\/]", program) and not os.path.isabs(program):
        program = str(folder / program)
    try:
        return tuple(resolve_program(program, clean_env()))
    except FileNotFoundError as error:
        raise Refused(
            f"{shown} was not found on this computer. Install it, or give its full path."
        ) from error


def _filled(
    words: Sequence[str], asks: Collection[str], fill: Mapping[str, str]
) -> tuple[str, ...]:
    if missing := [a for a in asks if not fill.get(a, "").strip()]:
        raise Refused(f"Fill in {', '.join(missing)} first.")
    out = []
    for word in words:
        for name in asks:
            word = word.replace(f"${{{name}}}", fill[name])
        out.append(word)
    return tuple(out)


# --- The person's side ----------------------------------------------------------------------------


def _stored(
    conn: sqlite3.Connection, connection_id: str, by: str
) -> tuple[Link, sqlite3.Row, Command]:
    held = rows.link_to_change(conn, connection_id, by)
    row = conn.execute(
        "SELECT * FROM commands WHERE connection_id = ?", (connection_id,)
    ).fetchone()
    if row is None:
        raise NotFound("program")
    return held, row, Command.of(row["command"])


def as_asked(
    home: Home, by: str, connection_id: str
) -> tuple[tuple[str, ...], tuple[str, ...], str | None]:
    """The words, the names of the variables, and the package, for a bot's file."""
    _, _, command = _stored(home.db.read(), connection_id, by)
    return command.asked, command.variables, command.package


def view(home: Home, by: str, connection_id: str) -> View:
    conn = home.db.read()
    held, row, command = _stored(conn, connection_id, by)
    kept = _kept(home, conn, connection_id)
    made = command.made
    approved = row["approved"] == command.digest and not _newly_near(conn, command)
    return View(
        connection_id=held.id,
        digest=row["digest"],
        line=paste.as_line(command.argv),
        argv=tuple(map(shown_text, command.argv)),
        folder=shown_line(command.folder),
        variables=tuple(paste.Variable(n, n in kept.values) for n in command.variables),
        plain=tuple(kept.plain),
        package=command.package,
        version=command.version,
        hashes=command.hashes,
        publisher=shown_line(command.publisher) if command.publisher else None,
        fetched=None if not command.hashes else made is not None and packages.can_start(made),
        parts=tuple(brief(" ".join(p.split(" ")[:2]), 120) for p in made.parts) if made else (),
        fixed=command.fixed,
        files=tuple(map(shown_line, watched.there(made.files if made else command.files))),
        approved=approved,
        approved_by=rows.name_of(conn, row["approved_by"]) if row["approved_by"] else None,
        approved_at=parse_time(row["approved_at"]) if row["approved_at"] else None,
        changed=row["approved"] is not None and not approved,
        ready=command.ready and row["digest"] == command.digest,
        words=WORDS,
        notes=tuple(map(shown_line, _notes(conn, command, kept))),
    )


def _notes(conn: sqlite3.Connection, command: Command, kept: _Kept) -> Iterator[str]:
    package = packages.of(command.asked)
    if command.hashes:
        yield from _of_a_package(command)
    if command.loose and not command.fixed:
        yield command.loose
    elif package is not None and not command.fixed:
        yield "It is fetched again at each start, and may run scripts of its makers."
    if package is not None and package.kind == "image":
        yield (
            "A container is not a child of this app. If it does not stop by itself, it goes on"
            " after the bot's work has ended."
        )
    for path in watched.missing(command.files):
        yield (
            f"{path} is not there, so there is nothing to say yes to. When it is there, look at the"
            " command again."
        )
    placed = _placed(command.argv)
    yield from _of_the_values(command, kept, placed)
    if placed:
        yield (
            f"A value from the vault stands in place of {', '.join(sorted(placed))}. Another value"
            " needs a new yes. While the program runs, other programs on this computer can see it"
            " in the list of processes. A variable is the better place, if the program can take"
            " one."
        )
    if near := _near(conn, command):
        yield (
            f"A bot can write in {', '.join(near)}, where this program lies. So a bot could change"
            " what it runs. Move the program to another folder."
        )
    if command.hashes:
        return
    if seen := watched.there(command.files):
        yield (
            f"Checked at each start: {', '.join(Path(p).name for p in seen)}. What it loads from"
            " other files is not checked."
        )
    else:
        yield "No file of it is checked at the start."


def _of_a_package(command: Command) -> Iterator[str]:
    try:
        _need_programs(command)
    except MissingProgram as error:
        yield f"Warning: {error} Nothing of it runs until then, also after your yes."
    yield from command.warnings
    name = f"{(command.package or '').partition(':')[2]} {command.version}"
    if command.made is None:
        yield (
            f"{name} and what it needs are fetched after your yes. Then they can do everything you"
            f" can do. Until then nothing of them is here: {command.source} names the version and"
            " its checksum, and only what has this checksum is taken."
        )
    else:
        more = len(command.made.parts) - 1
        and_more = f" with {more} other package{'s' if more > 1 else ''} it needs" if more else ""
        yield f"It is here{and_more}. Every file is checked at each start."
        if command.made.differs:
            yield (
                "It brings other parts than those you said yes to. "
                + "; ".join(command.made.differs[:30])
                + (f"; and {more} more" if (more := len(command.made.differs) - 30) > 0 else "")
                + "."
            )
    if command.unrun:
        yield (
            "It wants to run scripts while it is installed. They are not run. If it does not start,"
            " that may be why."
        )


def _of_the_values(command: Command, kept: _Kept, placed: set[str]) -> Iterator[str]:
    """Every value is shown, or it is said that it is hidden. Only for a plain key its name is
    enough."""
    simple = []
    for name in command.variables:
        value = kept.values.get(name)
        if value is None:
            if paste.decides(name):
                yield f"The value of {name} decides what is run. It has none yet."
            continue
        how = paste.judged(name, value)
        if how == "doubt":
            yield (
                f"The value of {name} is hidden, because it may be a key. It could also be"
                " something that is run, so say yes only if you know what it is. Another value"
                " needs a new yes."
            )
        elif how == "shown" and paste.harmless(value):
            simple.append(f"{name}={shown_line(value)}")
        elif how == "shown" and name not in placed:
            then = " decides what is run. It" if paste.decides(name) else ""
            yield f"The value of {name}{then} is: {paste.opened(name, value)}"
    if simple:
        yield f"Values: {', '.join(simple)}"


def _near(conn: sqlite3.Connection, command: Command) -> list[str]:
    """Folders in which a bot works, and in which something lies that this command starts."""
    program = command.argv[0] if os.path.isabs(command.argv[0]) else ""
    own = command.made.folder if command.made else ""
    places = [program, own, *watched.there(command.files), command.folder]
    places = [p for p in places if p and not forms.far(p) and os.path.exists(p)]
    return sorted({folder for _, folder in watched.within_reach(conn, places)})


def _newly_near(conn: sqlite3.Connection, command: Command) -> list[str]:
    return [folder for folder in _near(conn, command) if folder not in command.reach]


def approve(
    home: Home, by: str, connection_id: str, digest: str, *, any_version: bool = False
) -> None:
    """`digest` is that of the `View` they saw. `any_version` is the extra yes for a command whose
    version cannot be fixed."""
    _need_change(home, connection_id, by)
    _need_person()
    with home.db.tx() as tx:
        held, row, command = _stored(tx, connection_id, by)
        if row["digest"] != digest:
            raise Refused("The command is another one now. Look at it again.")
        if not command.ready:
            raise Refused("It came with a file. Let it be prepared on this computer first.")
        if command.digest != digest:
            raise Refused("It is from an older version of this app. Look at the command again.")
        if not command.fixed and not any_version:
            raise Refused(
                "Nothing fixes what this command runs, so tomorrow it could be another one. Say yes"
                " to that too, or name an exact version or file."
            )
        known = replace(command, reach=tuple(_near(tx, command)))
        tx.execute(
            "UPDATE commands SET command = ?, approved = ?, approved_by = ?, approved_at = ?"
            " WHERE connection_id = ?",
            (canonical(asdict(known)), digest, by, now(), held.id),
        )
        tx.execute("UPDATE connections SET status = 'on' WHERE id = ?", (held.id,))
        _tell(tx, held, by, command)


def _need_person() -> None:
    if person.is_a_run():
        raise Refused("A process of a run cannot do this. Only a person approves a program.")


def _tell(tx: sqlite3.Connection, held: Link, by: str, command: Command) -> None:
    bot = tx.execute("SELECT name FROM bots WHERE id = ?", (held.bot_id,)).fetchone()["name"]
    line = paste.as_line(command.argv)
    text = (
        f"{rows.name_of(tx, by)} approved a program for {bot}: {held.name}. It may run on this"
        f" computer from now on: {line[:1000]}{'…' if len(line) > 1000 else ''}"
    )
    person.tell(tx, (*rows.admins(tx, held.bot_id), by), "program", text)


@dataclass(frozen=True)
class Told:
    seq: int  # of its event
    at: datetime
    about: str  # program, skill or model
    text: str


def told(home: Home, who: str, limit: int = 20) -> list[Told]:
    """The last programs, skills and models that this person was told about, newest first: also
    what came while no page was open."""
    found = home.db.read().execute(
        "SELECT seq, at, data FROM events WHERE owner = ? AND type = 'notice'"
        " AND json_extract(data, '$.about') IN ('program', 'skill', 'model')"
        " ORDER BY seq DESC LIMIT ?",
        (who, limit),
    )
    out = []
    for r in found:
        data = json.loads(r["data"])
        out.append(Told(r["seq"], parse_time(r["at"]), data["about"], data["text"]))
    return out


def give(
    home: Home,
    by: str,
    connection_id: str,
    name: str,
    value: str | None,
    *,
    plain: bool = False,
) -> None:
    """The value of one of its names, straight into the vault. None takes it away. `plain` says
    that it may be seen in what the program answers; every other value is hidden there. If the value
    decides what starts, a new one needs a new yes."""
    _need_change(home, connection_id, by)
    _need_person()
    Vault(home).ready()
    with home.db.tx() as tx:
        held, row, command = _stored(tx, connection_id, by)
        if name not in command.variables:
            raise Refused(f"This program has no variable {name[:40]!r}. Add its name first.")
        if value is not None and ("\0" in value or len(value) > paste.MOST_CHARS):
            raise Refused("This value is too long, or has a character that is not possible.")
        if value is not None:
            _need_fitting(command.asked, name, value)
        kept = _kept(home, tx, held.id)
        kept.give(name, value)
        kept.plain = sorted({*kept.plain} - {name} | ({name} if plain and value else set()))
        _keep(tx, home, held.id, kept)
        bound = {n: mark for n, mark in command.bound.items() if n != name}
        if name in _placed(command.asked) or _counts(name, kept.values):
            bound[name] = kept.marks.get(name, "")
        if bound != command.bound:
            new = replace(command, bound=bound)
            _put(tx, held, new, f"The value of {name} was changed.")
            harmless = value is not None and (
                paste.judged(name, value) == "quiet"
                or (paste.harmless(value) and not paste.powerful(name))
            )
            if (
                command.bound.get(name) == ""
                and harmless
                and row["approved"] == row["digest"] == command.digest
            ):
                # The yes was for a command whose value was still missing, and said so. Who gives
                # it now is an admin too, so the yes goes on with this one value, and no other.
                tx.execute(
                    "UPDATE commands SET approved = ? WHERE connection_id = ?",
                    (new.digest, held.id),
                )
                _tell(tx, held, by, new)


def may_be_seen(home: Home, by: str, connection_id: str, name: str, plain: bool) -> None:
    """The same mark for a value that is there already."""
    _need_change(home, connection_id, by)
    with home.db.tx() as tx:
        held, _, _ = _stored(tx, connection_id, by)
        kept = _kept(home, tx, held.id)
        if name not in kept.values:
            raise Refused(f"There is no value for {name[:40]!r}.")
        kept.plain = sorted({*kept.plain} - {name} | ({name} if plain else set()))
        _keep(tx, home, held.id, kept)


def _kept(home: Home, conn: sqlite3.Connection, connection_id: str) -> _Kept:
    stored = Vault(home).get(conn, f"program/{connection_id}")
    return _Kept(**json.loads(stored)) if stored else _Kept()


def _keep(tx: sqlite3.Connection, home: Home, connection_id: str, kept: _Kept) -> None:
    Vault(home).put(tx, f"program/{connection_id}", json.dumps(asdict(kept)))


def secrets_of(home: Home, conn: sqlite3.Connection, connection_id: str) -> set[str]:
    """Values to look for in what the program says: all of them, whatever their names are, except
    those that a person marked, and words such as "eu" or "true". Values of up to three characters
    cannot be hidden, because they are in every text."""
    kept = _kept(home, conn, connection_id)
    private = {v for n, v in kept.values.items() if n not in kept.plain}
    found = private | {part for value in private for part in paste.secret_parts(value)}
    return {value for value in found if not paste.harmless(value)}


# --- Fetching a package, after the yes ------------------------------------------------------------


async def prepare(home: Home, by: str, connection_id: str) -> View:
    """What a person does after the yes: fetches the package, if it is one."""
    _need_change(home, connection_id, by)
    _need_person()
    _, row, command = _stored(home.db.read(), connection_id, by)
    if row["approved"] != command.digest:
        raise Refused("Say yes to the command first. Before that nothing of it is fetched.")
    await fetch(home, connection_id)
    return view(home, by, connection_id)


def unfetched(home: Home, held: Link) -> bool:
    found = home.db.read().execute("SELECT * FROM commands WHERE connection_id = ?", (held.id,))
    row = found.fetchone()
    command = Command.of(row["command"]) if row else None
    return (
        command is not None
        and bool(command.hashes)
        and command.made is None
        and row["approved"] == command.digest
    )


async def fetch(home: Home, connection_id: str) -> None:
    """Installs the approved package, unless all of its files are here as they were. If it brings
    other parts than before, it needs a new yes. If it fails, there is nothing that could start."""
    need_local(home)
    command = _to_fetch(home.db.read(), connection_id)
    if command is None:
        return
    if command.made is not None:
        there = await asyncio.to_thread(packages.intact, command.made)
        if there and packages.can_start(command.made):
            return
    _need_person()
    package = packages.of(command.asked)
    if package is None or command.version is None:
        raise Refused("This is no package any more. Look at the command again.")
    root = home.path / "programs" / "packages"
    made = await packages.install(root, package, command.version, command.hashes, command.python)
    old = None
    try:
        with home.db.tx() as tx:
            now_there = _to_fetch(tx, connection_id)
            if now_there is None or now_there.digest != command.digest:
                raise Refused("The program was changed meanwhile. Load the page again.")
            old = now_there.made
            new = replace(now_there, made=made)
            if old is not None and old.brings != made.brings:  # the yes was for the older ones
                new = replace(
                    new,
                    made=replace(made, differs=made.not_the_same(old.parts)),
                    brings=made.brings,
                )
                _put(tx, rows.link(tx, connection_id), new, "The package brings other parts now.")
            else:
                tx.execute(
                    "UPDATE commands SET command = ? WHERE connection_id = ?",
                    (canonical(asdict(new)), connection_id),
                )
    except BaseException:
        shutil.rmtree(made.folder, ignore_errors=True)
        raise
    if old is not None:
        await _forget(old)


async def _forget(made: packages.Made) -> None:
    await asyncio.to_thread(shutil.rmtree, made.folder, ignore_errors=True)


def _to_fetch(conn: sqlite3.Connection, connection_id: str) -> Command | None:
    """Only what is approved now, and only a package."""
    row = conn.execute(
        "SELECT * FROM commands WHERE connection_id = ?", (connection_id,)
    ).fetchone()
    command = Command.of(row["command"]) if row else None
    if command is None or not command.hashes or row["approved"] != command.digest:
        return None
    return command


# --- Starting -------------------------------------------------------------------------------------


def _need_programs(command: Command) -> None:
    """A package that is here needs only what runs it. Otherwise it has to be fetched first."""
    if command.hashes and not (command.made and packages.can_start(command.made)):
        kind = (command.package or "").partition(":")[0]
        packages.need_installer(kind, command.python)


def state(home: Home, held: Link) -> State:
    """Whether it could be started now, by the same look as the start itself, without reading what
    is in its files. That is compared when it starts."""
    try:
        _ready(home, held, quick=True)
    except Stopped as error:
        if error.reason == "not_approved":
            return State.of("look", next_=error.next)
        if held.status != "on":
            return State.of("off")
        return State.of("not_ready", str(error), error.next)
    except ConnectError as error:  # the vault cannot be opened
        return State.of("not_ready" if held.status == "on" else "off", str(error))
    return State.of("on" if held.status == "on" else "off")


def allowed(home: Home, held: Link) -> bool:
    """Whether a program that runs may go on: nothing about it changed since it was started."""
    if site.is_hosted(home):
        return False
    row = (
        home.db.read()
        .execute(
            "SELECT 1 FROM commands m JOIN connections c ON c.id = m.connection_id WHERE c.id = ?"
            " AND c.status = 'on' AND c.epoch = ? AND c.url = ? AND m.approved = m.digest",
            (held.id, held.epoch, held.url),
        )
        .fetchone()
    )
    return row is not None


def _ready(home: Home, held: Link, *, quick: bool) -> tuple[Command, _Kept]:
    """What is approved, or `Stopped` with why it cannot be started. `quick` does not read files."""
    if site.is_hosted(home):
        raise Stopped("server", ON_A_SERVER)
    conn = home.db.read()
    row = conn.execute("SELECT * FROM commands WHERE connection_id = ?", (held.id,)).fetchone()
    if row is None:
        raise Stopped("not_approved", f"{held.name} has no command.")
    command = Command.of(row["command"])
    if not (
        row["approved"] == row["digest"] == command.digest == held.url.removeprefix(site.PROGRAM)
    ):
        raise Stopped(
            "not_approved", f"The command of {held.name} waits for the yes of an admin of the bot."
        )
    try:
        _need_programs(command)
    except MissingProgram as error:
        raise Stopped("missing_program", str(error), next_=error.next) from error
    made = command.made
    if command.hashes and made is None:
        raise Stopped(
            NOT_FETCHED,
            f"The package of {held.name} is not fetched yet.",
            next_="Test it: that fetches it.",
        )
    if made and not packages.can_start(made):
        raise Stopped(
            NOT_FETCHED,
            f"What runs {held.name} was moved on this computer, so its package has to be fetched"
            " again.",
            next_="Look at the command again: that fetches it.",
        )
    if not made and os.path.isabs(command.argv[0]) and not os.path.isfile(command.argv[0]):
        raise Stopped("not_found", f"The program of {held.name} is not on this computer any more.")
    if what := watched.changed(made.files if made else command.files, only_names=quick):
        raise Stopped("changed", _not_approved(what, held.name))
    if made and not quick and not packages.intact(made):
        raise Stopped(
            "changed",
            f"A file in the package of {held.name} is not as it was installed. An admin has to look"
            " at it again.",
        )
    if _newly_near(conn, command):  # the view, which only admins see, names the folder
        raise Stopped(
            "changed",
            f"A bot can write in the folder where the program of {held.name} lies now. An admin has"
            " to look at it again.",
        )
    kept = _kept(home, conn, held.id) if command.variables else _Kept()
    if missing := [n for n in command.variables if n not in kept.values]:
        raise Stopped("missing_value", f"{held.name} needs a value for {', '.join(missing)}.")
    if any(kept.marks.get(n, "") != mark for n, mark in command.bound.items()):
        raise Stopped("changed", f"A value in the command of {held.name} is not the approved one.")
    return command, kept


def to_run(home: Home, held: Link) -> Start:
    """What to start for this connection, or `Stopped`. There is no other way to one."""
    command, kept = _ready(home, held, quick=False)
    made, values, argv = command.made, kept.values, command.argv
    if made:
        package = packages.of(command.asked)
        argv = (*made.argv, *(package.args if package else ()))
    in_words = _placed(argv)
    own = rows.own_folder(home, held.id)
    (own / "tmp").mkdir(parents=True, exist_ok=True)
    named = {n: v for n, v in values.items() if n in command.variables and n not in in_words}
    return Start(
        tuple(_PLACE.sub(lambda m: values[m[1]], word) for word in argv),
        Path(command.folder),
        # Python would write beside the files that are checked at the next start.
        _environment(own, named) | ({"PYTHONDONTWRITEBYTECODE": "1"} if made else {}),
        made.files if made else command.files,
        held.name,
    )


def need_unchanged(start: Start) -> None:
    """Again right before it starts, and once it runs. Between the first look and the moment when
    a runtime reads its script, somebody could have put another file in its place."""
    if what := watched.changed(start.files):
        raise Stopped("changed", _not_approved(what, start.name))


def _not_approved(what: watched.Changed, name: str) -> str:
    was = "is not the file that was approved" if what.was_there else "was not there at the yes"
    return f"{what.file} of {name} {was}. An admin has to look at it again."


def _environment(own: Path, named: Mapping[str, str]) -> dict[str, str]:
    """Only what any program needs to start, its own folder, and the named variables."""
    windows = sys.platform == "win32"
    env = {n: v for n, v in os.environ.items() if (n.upper() if windows else n) in _BASE}
    env |= dict.fromkeys(_OWN, str(own)) | dict.fromkeys(_TEMP, str(own / "tmp"))
    if windows:  # its names have no upper and lower case, so one of each
        wanted = {n.upper() for n in named}
        env = {n: v for n, v in env.items() if n.upper() not in wanted}
    return env | dict(named)
