"""`worker skills`: what is installed, who approved it and what proofs say about it."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from . import skill_places
from .context import load_engines, open_home
from .output import NEEDS_YOU, OK, USAGE, CliError, clean, one_line, print_json, say, style, table
from .parse import Commands, add
from .signin import interactive, yes

if TYPE_CHECKING:
    from datetime import datetime

    from ..home import Home
    from ..skills.registry import Skill


def register(commands: Commands) -> None:
    group = add(commands, "skills", "Manage skills.", "worker skills list", "skills:listing")
    group.set_defaults(json=False)
    sub = group.add_subparsers(dest="action", metavar="ACTION")

    def command(name: str, help_: str, example: str, handler: str) -> argparse.ArgumentParser:
        return add(sub, name, help_, example, f"skills:{handler}")

    listing_ = command("list", "Installed skills.", "worker skills list", "listing")
    listing_.add_argument("--json", action="store_true")
    search = command(
        "search", "Find skills here or in an index.", "worker skills search tax", "search"
    )
    search.add_argument("query")
    search.add_argument("--from", dest="source", help="a folder, git repository or https index")
    search.add_argument("--trust", help="the publisher's key mark, the first time you use them")
    search.add_argument("--json", action="store_true")
    adding = command("add", "Store a skill folder.", "worker skills add ./my-skill", "add_folder")
    adding.add_argument("folder", type=Path, nargs="?")
    adding.add_argument("--starters", action="store_true", help="the skills shipped with worker")
    showing = command("show", "One skill, its text and findings.", "worker skills show tax", "show")
    showing.add_argument("ref")
    showing.add_argument("--json", action="store_true")
    approving = command(
        "approve", "Approve these exact bytes for use.", "worker skills approve 3f9a1c2b", "approve"
    )
    approving.add_argument("ref", help="digest (or its first 8 characters), from `skills list`")
    approving.add_argument(
        "--allow-scripts", action="store_true", help="scripts run with your own rights"
    )
    approving.add_argument("--yes", action="store_true", help="do not ask")
    suspending = command("suspend", "Stop using a skill.", "worker skills suspend tax", "suspend")
    suspending.add_argument("ref")
    suspending.add_argument("--reason", default="suspended by you")
    back = command("rollback", "Go back a version.", "worker skills rollback tax", "rollback")
    back.add_argument("name")
    running = command(
        "run", "Run the command of an approved skill.", "worker skills run tax", "run_"
    )
    running.add_argument("ref")
    running.add_argument("--input", action="append", default=[], metavar="NAME=VALUE")
    running.add_argument("--dir", type=Path, default=Path("."), help="the folder to work in")
    restoring = command(
        "restore", "Use a suspended skill again.", "worker skills restore tax", "restore"
    )
    restoring.add_argument("ref")
    restoring.add_argument("--reason", default="restored by you")
    expiring = command(
        "expire", "Set when it must not be used any more.", "worker skills expire tax 30d", "expire"
    )
    expiring.add_argument("ref")
    expiring.add_argument("when", help="for example 30d, 'in 2w', a date, or never")
    revoking = command(
        "revoke", "Ban these bytes for good.", 'worker skills revoke tax --reason "bad"', "revoke"
    )
    revoking.add_argument("ref")
    revoking.add_argument("--reason", required=True)
    publishing = command(
        "publish",
        "Sign and publish a skill.",
        "worker skills publish tax ../index --as me",
        "publish",
    )
    publishing.add_argument("ref")
    publishing.add_argument("location", help="a folder or git repository, or your own place")
    publishing.add_argument("--as", dest="publisher", help="your publisher name")
    publishing.add_argument("--yes", action="store_true", help="do not ask")
    installing = command(
        "install",
        "Get a skill from an index.",
        "worker skills install tax --from ../index",
        "install",
    )
    installing.add_argument("name")
    installing.add_argument("--from", dest="source", required=True)
    installing.add_argument("--version")
    installing.add_argument("--trust", help="the publisher's key mark, the first time you use them")
    for name, help_, handler in (
        ("place", "Put a skill where Claude Code or Codex reads it.", "place"),
        ("unplace", "Take a placed skill away.", "unplace"),
    ):
        placing = command(name, help_, f"worker skills {name} tax --for claude", handler)
        placing.add_argument("ref")
        placing.add_argument("--for", dest="target", choices=["claude", "codex"])
        placing.add_argument(
            "--user", action="store_true", help="your user folder instead of this project"
        )
    logging_ = command("log", "What happened to skills.", "worker skills log tax", "log")
    logging_.add_argument("ref", nargs="?")
    skill_places.register(sub)


def _run(args: argparse.Namespace, work: Any, *, reads: bool = False) -> int:
    """A command stores something unless it says that it only `reads`, so a new one is refused to a
    process of a run without anybody remembering to."""
    from ..skills import registry
    from ..skills.package import SkillError

    home = open_home(args)
    try:
        if not reads:
            registry.need_person()
        return int(work(home))
    except SkillError as error:
        raise CliError(str(error)) from error


def _wake_users(home: Home, digests: list[str], reason: str) -> None:
    """Open tasks that used a skill that may no longer run look at their work again."""
    from ..core import tasks

    for digest in digests:
        for task_id in tasks.wake_tasks_using(home, digest, reason):
            say(f"Task {task_id} used it and will check its work again.")


def _row(skill: Skill) -> list[str]:
    counts = skill.counts
    status = skill.status if skill.approved else f"{skill.status}, not approved"
    return [
        skill.name,
        skill.version,
        skill.digest[:8],
        status + ("" if skill.active or not skill.approved else " (not in use)"),
        f"{counts.passed} passed, {counts.failed} failed",
    ]


def _plain(skill: Skill) -> dict[str, Any]:
    from dataclasses import asdict

    return asdict(skill)


def _print_skills(skills: list[Skill], as_json: bool, empty: str) -> int:
    if as_json:
        print_json([_plain(s) for s in skills])
    elif not skills:
        say(empty)
    else:
        table([_row(s) for s in skills], ["NAME", "VERSION", "DIGEST", "STATUS", "PROOFS HERE"])
    return OK


def listing(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        return _print_skills(
            registry.list_(home),
            args.json,
            "No skills yet. `worker skills add --starters` adds the ones that ship with worker.",
        )

    return _run(args, work, reads=True)


def search(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import index, registry

        if not args.source:
            _print_skills(registry.search(home, args.query), args.json, "Nothing here matches.")
            if not args.json:
                _offers(home, args.query)
            return OK
        location, _ = skill_places.location_of(home, args.source)
        offered = index.browse(home, location, trust_key=args.trust)
        words = args.query.lower().split()
        found = [
            e
            for e in offered.packages
            if any(w in f"{e.name} {e.description}".lower() for w in words)
        ]
        if args.json:
            print_json([e.model_dump() for e in found])
        elif not found:
            say("Nothing in that index matches.")
        else:
            say(f"Publisher: {clean(offered.publisher)}")
            table(
                [[e.name, clean(e.version), one_line(e.description, 70)] for e in found],
                ["NAME", "VERSION", "DESCRIPTION"],
            )
        return OK

    # Reading a place stores what was seen there, and can pin a key.
    return _run(args, work, reads=not args.source)


def _offers(home: Home, query: str) -> None:
    """What the places that the person added have that is not here."""
    from ..connect.person import is_a_run
    from ..connect.shown import brief
    from ..skills import places

    if is_a_run():
        return
    offers, problems = places.search(home, query)
    for problem in problems:
        say(f"Not read: {brief(problem)}")
    if new := [o for o in offers if not o.here]:
        say("")
        table(
            [
                [o.name, brief(o.version, 32), o.place.publisher, brief(o.description, 70)]
                for o in new
            ],
            ["NAME", "VERSION", "PUBLISHER", "DESCRIPTION"],
        )
        say("Install one: worker skills install NAME --from PUBLISHER")


def add_folder(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        if args.starters:
            digests = registry.add_starters(home)
        elif args.folder:
            digests = [registry.add(home, args.folder)]
        else:
            raise CliError("Name a skill folder, or use --starters.", 2)
        for digest in digests:
            skill = registry.show(home, digest)
            say(f"Added {skill.name} {skill.version} ({digest[:8]}). Scan: {skill.scan_summary}")
            say(f"  Read it: worker skills show {digest[:8]}")
            say(f"  Then:    worker skills approve {digest[:8]}")
        return OK

    return _run(args, work)


def show(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        skill = registry.show(home, args.ref)
        if args.json:
            print_json(_plain(skill))
            return OK
        say(style(f"{skill.name} {skill.version}", "bold"))
        say(f"digest     {skill.digest}")
        say(f"from       {clean(skill.origin)}")
        say(f"status     {_row(skill)[3]}")
        if skill.status_reason:
            say(f"           {clean(skill.status_reason)}")
        say(f"proofs     {_row(skill)[4]} on this computer")
        say(f"scripts    {'allowed' if skill.scripts_allowed else 'off'}")
        say(f"scan       {skill.scan_summary}")
        for finding in skill.findings:
            say(f"  {finding.severity} {finding.path}:{finding.line} {clean(finding.message)}")
        if registry.intact(home, skill.digest):
            package = registry.stored(home, skill.digest)
            say("")
            say(clean(package.text))
            # Every file is part of what a yes is for.
            for path, data in package.files.items():
                if path == "SKILL.md":
                    continue
                say("")
                say(style(f"--- {clean(path)} ({len(data)} bytes)", "bold"))
                try:
                    say(clean(data.decode("utf-8")))
                except UnicodeDecodeError:
                    say("(not text)")
        else:
            say(style("The stored bytes have changed. This skill cannot be used.", "red"))
        return OK

    return _run(args, work, reads=True)


def approve(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        digest = registry.resolve(home, args.ref, by_name=False)
        if not args.yes:
            if not interactive():
                raise CliError(
                    "Read the skill, then run this in a terminal, or add --yes.",
                    USAGE,
                )
            skill = registry.show(home, digest)
            say(f"{skill.name} {skill.version} ({digest[:8]}). Scan: {skill.scan_summary}")
            say("Every later run here can follow it.")
            if args.allow_scripts:
                say("Its scripts may run too. They can do everything you can do.")
            if not yes("Approve it?"):
                say("Nothing was changed.")
                return NEEDS_YOU
        skill = registry.approve(home, digest)
        if args.allow_scripts:
            skill = registry.allow_scripts(home, digest)
        say(f"Approved {skill.name} {skill.version} ({digest[:8]}). It is the version in use.")
        say(f"Scan: {skill.scan_summary}")
        say("Approval says you accept these bytes. Only proofs can mark the skill supported.")
        return OK

    return _run(args, work)


def run_(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        import asyncio

        from ..core import saved
        from .tasks import input_values

        folder = args.dir.expanduser().resolve()
        if not folder.is_dir():
            raise CliError(f"{folder} is not a folder.", USAGE)
        ok, said = asyncio.run(saved.run_skill(home, args.ref, folder, input_values(args.input)))
        say(clean(said))
        return OK if ok else 1

    # A run is told to use this (core/piece.py). It runs only what the person approved.
    return _run(args, work, reads=True)


def restore(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        skill = registry.restore(home, registry.resolve(home, args.ref, by_name=True), args.reason)
        say(f"{skill.name} may be used again.")
        return OK

    return _run(args, work)


def _until(words: str) -> datetime | None:
    if words.strip().lower() == "never":
        return None
    from ..core import when

    words = f"in {words}" if words.strip()[:1].isdigit() and "-" not in words else words
    return when.parse_at(words, when.local_zone())


def expire(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        skill = registry.set_expiry(home, args.ref, _until(args.when))
        say(
            f"{skill.name} is not used after {skill.expires_at}."
            if skill.expires_at
            else f"{skill.name} does not expire."
        )
        return OK

    return _run(args, work)


def suspend(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        changed = registry.suspend(home, args.ref, args.reason)
        _wake_users(home, changed, args.reason)
        say(f"Suspended {args.ref}." if changed else f"{args.ref} was not in use. Nothing changed.")
        return OK

    return _run(args, work)


def rollback(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        result = registry.rollback(home, args.name)
        _wake_users(home, result.suspended, "A skill this task used was rolled back.")
        say(f"{args.name} is back at {result.active.version} ({result.active.digest[:8]}).")
        return OK

    return _run(args, work)


def revoke(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        gone = registry.revoke(home, args.ref, args.reason)
        _wake_users(home, gone, args.reason)
        say(f"Revoked: {', '.join(d[:8] for d in gone) or 'nothing'}. This cannot be undone.")
        return OK

    return _run(args, work)


def publish(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import publishing, sign

        location, own = skill_places.location_of(home, args.location)
        who = skill_places.publisher_of(args.publisher, own)
        found = publishing.preview(home, args.ref, location, who)
        say(
            f"Others will see the publisher name {who}, {found.claims['passed_tasks']} passed and"
            f" {found.claims['failed_tasks']} failed tasks, and these files:"
        )
        for name, text in found.files.items():
            say(f"  {clean(name)} ({len(text.encode())} bytes)")
        if not args.yes and not found.leaks:
            if not interactive():
                raise CliError(
                    "Nothing was published. Run this in a terminal, or add --yes.", USAGE
                )
            say(f"Whoever can read {found.location} sees them, and it cannot be unread.")
            if not yes("Publish?"):
                say("Nothing was published.")
                return NEEDS_YOU
        serial = publishing.publish(home, found.digest, location, who, seen=found.mark)
        mark = sign.fingerprint(sign.public_text(sign.private_key(home)))
        say(f"Published to {found.location} (serial {serial}).")
        say(f"Tell people your key mark, so they can check it is you: {mark}")
        return OK

    return _run(args, work)


def install(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import index, registry

        location, _ = skill_places.location_of(home, args.source)
        digest = index.fetch(home, location, args.name, args.version, trust_key=args.trust)
        skill = registry.show(home, digest)
        say(f"Installed {skill.name} {skill.version} ({digest[:8]}) as a candidate, not approved.")
        say(f"Scan: {skill.scan_summary}")
        say(f"Read it with `worker skills show {digest[:8]}`, then approve it to use it.")
        return OK

    return _run(args, work)


def _where(args: argparse.Namespace) -> dict[str, Path | None]:
    return {
        "project": None if args.user else Path.cwd(),
        "user_folder": Path.home() if args.user else None,
    }


def _target(home: Home, args: argparse.Namespace) -> Literal["claude", "codex"]:
    """What --for says, or the one of Claude Code and Codex that can be used here."""
    if args.target:
        return "claude" if args.target == "claude" else "codex"
    engines = load_engines(home)
    ready = [n for n in ("claude", "codex") if n in engines and engines[n].probe().available]
    if len(ready) == 1:
        say(f"For {ready[0]}, which is the one of claude and codex that can run here.")
        return "claude" if ready[0] == "claude" else "codex"
    raise CliError("Say which tool it is for: --for claude or --for codex.", USAGE)


def place(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import place as placing

        result = placing.place(home, args.ref, _target(home, args), **_where(args))
        say(f"Placed in {result.path}")
        if result.withheld:
            say(f"Left out (scripts are off): {', '.join(result.withheld)}")
        return OK

    return _run(args, work)


def unplace(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import place as placing

        result = placing.remove(home, args.ref, _target(home, args), **_where(args))
        say(f"Removed {len(result.removed)} file(s).")
        for kept in result.kept:
            say(f"Kept, because it changed or is yours: {kept}")
        return OK

    return _run(args, work)


def log(args: argparse.Namespace) -> int:
    def work(home: Home) -> int:
        from ..skills import registry

        entries = registry.verify_log(home)
        chosen = [registry.show(home, args.ref)] if args.ref else registry.list_(home)
        for skill in chosen:
            say(style(f"{skill.name} {skill.version} ({skill.digest[:8]})", "bold"))
            for entry in registry.history(home, skill.digest):
                rest = {k: v for k, v in entry.items() if k not in ("digest", "at", "action")}
                detail = ", ".join(f"{k}={v}" for k, v in rest.items() if v not in (None, ""))
                say(f"  {entry.get('at', '')[:19]}  {entry.get('action', '')}  {one_line(detail)}")
        say(f"The log's {entries} entries are intact.")
        return OK

    return _run(args, work, reads=True)
