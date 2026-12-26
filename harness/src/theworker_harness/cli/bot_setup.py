"""Setting up a bot at the command line: finding services, programs, tests, skills and bot files.

No value that may be a secret is an argument or is printed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .context import load_engines, open_home
from .output import (
    ERROR,
    NEEDS_YOU,
    OK,
    USAGE,
    CliError,
    clean,
    one_line,
    print_json,
    say,
    style,
    table,
)
from .parse import Commands, add
from .signin import handle, hidden, interactive, print_tools, yes

if TYPE_CHECKING:
    from ..connect.adding import From
    from ..connect.commands import View
    from ..connect.paste import Candidate
    from ..connect.trying import Trial
    from ..home import Home


def register_connections(sub: Commands) -> None:
    def command(name: str, help_: str, example: str, handler: str) -> argparse.ArgumentParser:
        return add(sub, name, help_, f"worker connections {example}", f"bot_setup:{handler}")

    find = command("find", "Look a service up in the official registry.", "find notes", "find")
    find.add_argument("words", nargs="+")
    find.add_argument("--refresh", action="store_true", help="get the newest list before")
    command("others", "What Claude Code, Codex and others have here.", "others", "others")
    bring = command(
        "bring",
        "Add a service from another program, the registry, or a text you copied.",
        "bring helper claude-code files",
        "bring",
    )
    bring.add_argument("bot")
    bring.add_argument(
        "source", help="a program from `others`, an id from `find`, a file, or - for stdin"
    )
    bring.add_argument("service", nargs="?", help="which one, when there are several")
    bring.add_argument("--name", help="what the tools are named after")
    bring.add_argument(
        "--keep", action="append", default=[], metavar="NAME", help="copy this value to the vault"
    )
    bring.add_argument(
        "--fill",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="fill in a part that is not secret",
    )
    bring.add_argument("--per-person", action="store_true", help="each person has their own key")
    bring.add_argument(
        "--as-written", action="store_true", help="do not fix the version of the package"
    )
    shown = command(
        "command", "The command of a program, to look at or change.", "command files", "command"
    )
    shown.add_argument("connection")
    shown.add_argument("--look", action="store_true", help="look again at what it is now")
    shown.add_argument("--folder", help="where it starts")
    shown.add_argument("--as-written", action="store_true")
    shown.add_argument("words", nargs="*", help="after --: the new command")
    approve = command(
        "approve", "Let a program run on this computer.", "approve helper/files", "approve"
    )
    approve.add_argument("connection")
    approve.add_argument(
        "--any-version", action="store_true", help="also when tomorrow it could be another program"
    )
    value = command(
        "value", "Give a program one of its values, hidden.", "value files NOTES_KEY", "value"
    )
    value.add_argument("connection")
    value.add_argument("variable")
    value.add_argument("--remove", action="store_true")
    value.add_argument(
        "--plain", action="store_true", help="it is no secret: do not hide it in the answers"
    )
    check = command("check", "Test whether a service answers.", "check helper/linear", "check")
    check.add_argument("connection")
    use = command(
        "try", "Use one tool that only reads.", "try helper/linear list_issues '{}'", "use"
    )
    use.add_argument("connection")
    use.add_argument("tool")
    use.add_argument("arguments", nargs="?", default="{}", help="as JSON")
    tests = command("tests", "The kept tests of a service.", "tests helper/linear", "tests")
    tests.add_argument("connection")


def register_bots(sub: Commands) -> None:
    def command(name: str, help_: str, example: str, handler: str) -> argparse.ArgumentParser:
        return add(sub, name, help_, f"worker bots {example}", f"bot_setup:{handler}")

    listed = command("skills", "The skills a bot can use.", "skills helper", "skills")
    listed.add_argument("bot")
    listed.add_argument("--json", action="store_true")
    skill = command(
        "skill",
        "Add, read, use or remove a skill of one bot.",
        "skill helper add https://github.com/anthropics/skills/tree/main/skills/pdf",
        "skill",
    )
    skill.add_argument("bot")
    skill.add_argument("do", choices=["add", "show", "use", "refuse", "fetch", "remove"])
    skill.add_argument("what", help="add: a folder, zip or GitHub address. Else a name or digest")
    save = command("save", "Write a bot to a file, without keys.", "save helper", "save")
    save.add_argument("bot")
    save.add_argument("file", type=Path, nargs="?")
    opened = command("open", "Make a bot from a file.", "open helper.bot.json", "open_")
    opened.add_argument("file", type=Path)


def _run(args: argparse.Namespace, work: Any) -> int:
    from ..connect.model import ConnectError
    from ..skills.package import SkillError

    try:
        return int(work(open_home(args)))
    except (ConnectError, SkillError) as error:
        raise CliError(str(error)) from error


# --- Finding a service ----------------------------------------------------------------------------


def _describe(found: Candidate) -> None:
    say(style(clean(found.name), "bold") + (f"  {clean(found.title)}" if found.title else ""))
    say(f"  {clean(found.url or found.line)}")
    if found.kind == "program":
        say("  a program that would run on this computer")
        if not found.exact and not found.notes:
            say("  No version is named, so tomorrow it could be another program. Adding it here")
            say("  keeps the version of today.")
    for variable in found.variables:
        given = "has a value there" if variable.given else "has no value yet"
        say(f"  needs {clean(variable.name)}: {given}")
    for ask in found.asks:
        say(f"  fill in: --fill {clean(ask)}=...")
    if found.proved:
        say(f"  {clean(found.proved)}")
    for note in found.notes:
        say(f"  {clean(note)}")
    if found.problem:
        say(style(f"  {clean(found.problem)}", "yellow"))


def find(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        import asyncio

        from ..connect import adding, registry
        from ..connect.model import ConnectError

        words = " ".join(args.words)
        found = adding.search(home, words)
        if args.refresh or found.updated_at is None:
            say(
                "Getting the list of the official registry. The first time takes about ten minutes."
            )
            try:
                asyncio.run(registry.refresh(home))
            except ConnectError as error:
                found = adding.search(home, words)
                if not found.hits:
                    raise
                say(str(error))
            found = adding.search(home, words)
        elif found.old:
            say("This list is more than a day old. --refresh gets the newest.")
        if not found.hits:
            say("Nothing there matches. An address works too: worker connections add BOT ADDRESS")
        for hit in found.hits:
            say(style(clean(hit.id), "bold") + f"  {one_line(hit.description, 80)}")
            for candidate in hit.candidates:
                say(f"  {candidate.name}: {clean(candidate.url or candidate.line)}")
        return OK

    return _run(args, work)


def others(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..connect import bring

        for program in bring.look(home):
            say(style(program.id, "bold") + ("" if program.found else "  not found here"))
            for candidate in program.candidates:
                say(f"  {candidate.name}: {clean(candidate.url or candidate.line)}")
            for line in program.unread:
                say(f"  {clean(line)}")
        say("Each keeps its own. Nothing there is changed.")
        return OK

    return _run(args, work)


def _source(home: Home, given: str) -> tuple[From, str, tuple[Candidate, ...]]:
    from ..connect import adding, bring, registry

    path = Path(given)
    if given == "-" or path.is_file():
        try:
            text = sys.stdin.read() if given == "-" else path.read_text("utf-8-sig")
        except (OSError, UnicodeDecodeError) as error:
            raise CliError("That is not a text file that can be read.") from error
        read = adding.read(home, text)
        for line in read.unread:
            say(clean(line))
        return "text", text, read.candidates
    if "/" in given:
        return "registry", given, tuple(i.candidate for i in registry.items(home, given))
    return "settings", given, tuple(i.candidate for i in bring.items(home, given))


def _filled(pairs: list[str]) -> dict[str, str]:
    if any("=" not in p for p in pairs):
        raise CliError("Write --fill NAME=VALUE.", USAGE)
    return {name: value for name, _, value in (p.partition("=") for p in pairs)}


def bring(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        import asyncio

        from ..connect import adding, commands, connections, trying
        from .bots import find_bot

        bot = find_bot(home, args.bot)
        source, what, candidates = _source(home, args.source)
        chosen = [c for c in candidates if args.service in (None, c.name)]
        if len(chosen) != 1:
            for candidate in candidates:
                _describe(candidate)
            raise CliError(
                "Say which one: worker connections bring BOT SOURCE NAME"
                if candidates
                else "There is no service in that.",
                USAGE,
            )
        (found,) = chosen
        _describe(found)
        if unknown := [n for n in args.keep if n not in {v.name for v in found.variables}]:
            raise CliError(f"It has no value called {', '.join(unknown)}.", USAGE)
        if found.kind == "remote" and found.key_in is None and not found.problem:
            say(f"Add it with: worker connections add {bot.name} {found.url} --name {found.name}")
            return NEEDS_YOU
        added = asyncio.run(
            adding.add(
                home,
                home.owner,
                bot.id,
                source,
                what,
                found.mark,
                name=args.name,
                keep=args.keep,
                fill=_filled(args.fill),
                mode="per_person" if args.per_person else "shared",
                as_written=args.as_written,
            )
        )
        name = f"{bot.name}/{connections.get(home, home.owner, added.connection_id).name}"
        say("")
        say(f"Added {name}.")
        if added.next == "check":
            return _tell(asyncio.run(trying.check(home, home.owner, added.connection_id)))
        if added.card is not None:
            return OK if handle(home, added.card) else NEEDS_YOU
        say("It does not run before you approve its command:")
        _command(commands.view(home, home.owner, added.connection_id))
        say(f"Next: worker connections approve {name}")
        return NEEDS_YOU

    return _run(args, work)


# --- Programs -------------------------------------------------------------------------------------


def _command(seen: View) -> None:
    say(f"  command    {clean(seen.line)}")
    if seen.package:
        fixed = "" if seen.fixed else ", not fixed"
        say(f"  package    {clean(seen.package)} {clean(seen.version or '')}{fixed}")
    if seen.publisher:
        say(f"  published  by {clean(seen.publisher)}")
    for checksum in seen.hashes[:3]:
        say(f"  checksum   {clean(checksum)}")
    if len(seen.hashes) > 3:
        say(f"             and {len(seen.hashes) - 3} more, for other computers")
    say(f"  starts in  {clean(seen.folder)}")
    for variable in seen.variables:
        state = "given" if variable.given else "missing"
        state += ", may be seen" if variable.name in seen.plain else ""
        say(f"  value      {variable.name}: {state}")
    for path in seen.files:
        say(f"  file       {clean(path)}")
    for note in seen.notes:
        say(f"  {clean(note)}")
    say(f"  {seen.words}")
    if seen.approved:
        say(f"  approved by {clean(seen.approved_by or 'someone')}")
    elif seen.changed:
        say(style("  It is another command than the approved one, so it does not run.", "yellow"))
    else:
        say(style("  Not approved: it does not run.", "yellow"))
    say(f"  digest     {seen.digest}")


def command(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        import asyncio

        from ..connect import commands
        from .bots import find_connection

        found = find_connection(home, args.connection)
        if args.look or args.words or args.folder:
            seen = asyncio.run(
                commands.change(
                    home,
                    home.owner,
                    found.id,
                    words=args.words or None,
                    folder=args.folder,
                    as_written=args.as_written,
                )
            )
        else:
            seen = commands.view(home, home.owner, found.id)
        _command(seen)
        return OK

    return _run(args, work)


def approve(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        import asyncio

        from ..connect import commands
        from ..connect.model import MissingProgram
        from .bots import find_connection

        found = find_connection(home, args.connection)
        seen = commands.view(home, home.owner, found.id)
        _command(seen)
        if not interactive():
            raise CliError(
                "Only a person can approve a program. Read the command, then run this in a"
                " terminal.",
                USAGE,
            )
        if not yes("Let this program run on this computer?"):
            say("Nothing was changed.")
            return NEEDS_YOU
        commands.approve(home, home.owner, found.id, seen.digest, any_version=args.any_version)
        if seen.fetched is False:
            say("Approved. Now the package and what it needs are fetched. This can take minutes.")
            try:
                seen = asyncio.run(commands.prepare(home, home.owner, found.id))
            except MissingProgram as error:
                say(style(f"Not ready. {error} {error.next}", "yellow"))
                say(f"To try again: worker connections check {args.connection}")
                return NEEDS_YOU
            if not seen.approved:
                say(f"It needs a new yes: worker connections approve {args.connection}")
                return NEEDS_YOU
            say("It is here.")
        say(f"Approved. Test it: worker connections check {args.connection}")
        return OK

    return _run(args, work)


def value(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..connect import commands
        from .bots import find_connection

        found = find_connection(home, args.connection)
        given = None if args.remove else hidden(f"{args.variable} (hidden): ")
        commands.give(home, home.owner, found.id, args.variable, given, plain=args.plain)
        say("Removed." if given is None else "Kept in the vault.")
        seen = commands.view(home, home.owner, found.id)
        if seen.changed and not seen.approved:
            say(f"It needs a new yes: worker connections approve {args.connection}")
        return OK

    return _run(args, work)


# --- Tests ----------------------------------------------------------------------------------------


def _tell(trial: Trial) -> int:
    say(style(clean(trial.said), "green" if trial.passed else "red"))
    if trial.next:
        say(clean(trial.next))
    if trial.result:
        say(clean(trial.result))
    return OK if trial.passed else ERROR


def check(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        import asyncio

        from ..connect import connections, trying
        from .bots import find_connection

        found = find_connection(home, args.connection)
        code = _tell(asyncio.run(trying.check(home, home.owner, found.id)))
        if code == OK:
            print_tools(connections.tools(home, home.owner, found.id))
        return code

    return _run(args, work)


def use(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        import asyncio
        import json

        from ..connect import trying
        from .bots import find_connection

        try:
            given = json.loads(args.arguments)
        except ValueError as error:
            raise CliError("The arguments are not JSON.", USAGE) from error
        if not isinstance(given, dict):
            raise CliError('The arguments are JSON such as {"limit": 3}.', USAGE)
        found = find_connection(home, args.connection)
        return _tell(asyncio.run(trying.use(home, home.owner, found.id, args.tool, given)))

    return _run(args, work)


def tests(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..connect import trying
        from . import render
        from .bots import find_connection

        found = trying.list_(home, home.owner, find_connection(home, args.connection).id)
        if not found:
            say("No tests yet.")
            return OK
        rows = [
            [
                render.clock(t.at),
                "passed" if t.passed else "failed",
                clean(t.tool or "answers"),
                clean(t.person_name),
                one_line(t.said, 70) + ("" if t.current else " (before a change)"),
            ]
            for t in found
        ]
        table(rows, ["WHEN", "TEST", "OF", "BY", "WHAT HAPPENED"])
        return OK

    return _run(args, work)


# --- Skills ---------------------------------------------------------------------------------------


def skills(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from dataclasses import asdict

        from ..skills import for_bots
        from .bots import find_bot

        found = for_bots.list_(home, home.owner, find_bot(home, args.bot).id)
        if args.json:
            print_json([asdict(s) for s in found])
        elif not found:
            say("No skills yet. Add one: worker bots skill BOT add FOLDER")
        else:
            rows = [
                [
                    clean(s.name),
                    clean(s.version or "?"),
                    s.digest[:8],
                    ("on" if s.state == "on" else "waits for you")
                    + (", for all bots" if s.everywhere else ""),
                    one_line(s.problem or "", 60),
                ]
                for s in found
            ]
            table(rows, ["NAME", "VERSION", "DIGEST", "STATE", "PROBLEM"])
        return OK

    return _run(args, work)


def _read_skill(home: Home, bot_id: str, digest: str) -> None:
    from ..skills import for_bots

    seen = for_bots.detail(home, home.owner, bot_id, digest)
    say(style(f"{seen.name} {clean(seen.version)}", "bold") + f"  {seen.digest}")
    say(f"from   {clean(seen.origin)}")
    for file in seen.files:
        say(f"file   {clean(file.path)} ({file.size} bytes{', a script' if file.script else ''})")
    for finding in seen.findings:
        say(
            style(f"look   {clean(finding.path)}:{finding.line} {clean(finding.message)}", "yellow")
        )
    for grant in seen.grants:
        say(style(f"wants  {clean(grant)}", "yellow"))
    say(seen.words)
    say("")
    if seen.compared_to is None:
        say(clean(seen.text))
        return
    say(f"What differs from {clean(seen.compared_version or '')}, which is on:")
    for change in seen.differences:
        say(style(f"{change.kind}: {clean(change.path)}", "bold"))
        for line in change.lines:
            say(clean(line))


def skill(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import for_bots, source
        from .bots import find_bot

        bot, given = find_bot(home, args.bot), args.what
        if args.do == "add":
            path = Path(given)

            def get() -> str:
                if given.startswith("https://"):
                    return source.add_github(home, given)
                if path.is_file():
                    return source.add_zip(home, path.read_bytes(), path.name)
                return source.add_folder(home, path)

            digest, name = for_bots.add(home, home.owner, bot.id, get)
            _read_skill(home, bot.id, digest)
            say("")
            say(f"It waits for you: worker bots skill {bot.name} use {name}")
            return NEEDS_YOU
        found = [
            s
            for s in for_bots.list_(home, home.owner, bot.id)
            if given == s.name or (len(given) >= 8 and s.digest.startswith(given))
        ]
        if args.do in ("use", "refuse"):
            found = [s for s in found if s.state == "waits"]
        elif args.do != "remove":
            found = sorted(found, key=lambda s: s.state == "on")[:1]  # the one that waits
        if not found:
            raise CliError(f"'{clean(given)}' is not there. `worker bots skills` lists them.")
        one = found[0]
        if args.do == "show":
            _read_skill(home, bot.id, one.digest)
        elif args.do == "fetch":
            for_bots.fetch(home, home.owner, bot.id, one.digest)
            say(f"Its files are here. Read them: worker bots skill {bot.name} show {one.name}")
        elif args.do == "remove":
            for_bots.take_away(home, home.owner, bot.id, one.name)
            say(f"'{one.name}' is not on this bot's list any more.")
        else:
            return _decide(home, args, bot.id, one.name, one.digest)
        return OK

    return _run(args, work)


def _decide(home: Home, args: argparse.Namespace, bot_id: str, name: str, digest: str) -> int:
    from ..skills import for_bots

    use = args.do == "use"
    if use:
        _read_skill(home, bot_id, digest)
        if not interactive():
            raise CliError(
                "Only a person can let a bot use a skill. Read it, then run this in a terminal.",
                USAGE,
            )
        if not yes("Let this bot use it?"):
            say("Nothing was changed.")
            return NEEDS_YOU
    for_bots.decide(home, home.owner, bot_id, name, digest, use)
    say(f"'{name}' is on." if use else f"'{name}' was refused.")
    return OK


# --- A bot as a file ------------------------------------------------------------------------------


def save(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..connect import botfile
        from .bots import find_bot

        saved = botfile.save(home, home.owner, find_bot(home, args.bot).id)
        path = args.file or Path(saved.name)
        try:
            with path.open("x", encoding="utf-8", newline="\n") as file:
                file.write(saved.text)
        except FileExistsError as error:
            raise CliError(f"{path} is there already. Give another name.") from error
        say(f"Saved to {path}. No key and no sign-in is in it.")
        for line in saved.left_out:
            say(clean(line))
        return OK

    return _run(args, work)


def open_(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..connect import botfile

        try:
            if args.file.stat().st_size > botfile.LONGEST:
                raise CliError("That file is too large for a bot.")
            text = args.file.read_text("utf-8-sig")
        except (OSError, UnicodeDecodeError) as error:
            raise CliError("That is not a text file that can be read.") from error
        opened = botfile.open_(home, home.owner, text, engines=load_engines(home))
        say(f"Made the bot '{clean(opened.name)}'. It is off until you turn it on.")
        for line in opened.left_out:
            say(f"  left out: {clean(line)}")
        for line in opened.next:
            say(f"  next: {clean(line)}")
        return OK

    return _run(args, work)
