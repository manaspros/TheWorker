"""`worker bots` and `worker connections`."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING, Literal

from . import bot_setup
from .context import open_home
from .output import NEEDS_YOU, OK, USAGE, CliError, clean, one_line, print_json, say, style, table
from .parse import Commands, add
from .signin import base_url, guarded, handle, hidden, interactive, print_tools, yes

if TYPE_CHECKING:
    from ..connect.model import Bot, Connection
    from ..home import Home


def register(commands: Commands) -> None:
    bots = add(
        commands, "bots", "Bots: who they are and who may use them.", "worker bots", "bots:listing"
    )
    bots.set_defaults(json=False)
    sub = bots.add_subparsers(dest="action", metavar="ACTION")
    listing_ = add(sub, "list", "Your bots.", "worker bots list", "bots:listing")
    listing_.add_argument("--json", action="store_true")
    adding = add(
        sub,
        "add",
        "Make a bot.",
        'worker bots add helper --instructions "Be brief."',
        "bots:create",
    )
    adding.add_argument("name")
    adding.add_argument("--instructions", default="")
    adding.add_argument("--engine", default="auto")
    adding.add_argument("--model")
    showing = add(
        sub, "show", "One bot, its members and connections.", "worker bots show helper", "bots:show"
    )
    showing.add_argument("bot")
    for name, help_ in (("off", "Switch a bot off."), ("on", "Switch a bot on again.")):
        turning = add(sub, name, help_, f"worker bots {name} helper", "bots:turn")
        turning.add_argument("bot")
    code = add(
        sub,
        "code-mode",
        "Let a bot write small programs that call its tools.",
        "worker bots code-mode helper on",
        "bots:code_mode",
    )
    code.add_argument("bot")
    code.add_argument("state", choices=["on", "off"])
    members = add(
        sub,
        "members",
        "Add or remove a member.",
        "worker bots members add helper sam",
        "bots:member",
    )
    members.add_argument("change", choices=["add", "remove"])
    members.add_argument("bot")
    members.add_argument("person", help="their name")
    members.add_argument("--admin", action="store_true")
    invite = add(
        sub,
        "invite",
        "Hosted: a signup code for someone new.",
        "worker bots invite helper",
        "bots:invite",
    )
    invite.add_argument("bot")
    bot_setup.register_bots(sub)

    group = add(
        commands,
        "connections",
        "Services a bot can use, and whose account it uses there.",
        "worker connections add helper linear",
        "bots:connections",
    )
    group.set_defaults(json=False, bot=None)
    sub = group.add_subparsers(dest="action", metavar="ACTION")
    listed = add(
        sub,
        "list",
        "Connections, and whose account each uses.",
        "worker connections list",
        "bots:connections",
    )
    listed.add_argument("bot", nargs="?")
    listed.add_argument("--json", action="store_true")
    new = add(
        sub,
        "add",
        "Connect a bot to a preset (such as linear) or to an MCP server address.",
        "worker connections add helper linear --per-person",
        "bots:connect",
    )
    new.add_argument("bot")
    new.add_argument("service", help="a preset name or an https address")
    new.add_argument("--name", help="what the tools are named after (default: from the preset)")
    new.add_argument("--per-person", action="store_true", help="each person uses their own account")
    new.add_argument("--auth", choices=["oauth", "key", "none"], help="default: ask the server")
    new.add_argument("--scope", action="append", default=[])
    new.add_argument(
        "--client-id", help="of an app you registered; its secret is asked for, hidden"
    )
    new.add_argument("--issuer", help="the sign-in address the app is registered at")
    new.add_argument("--yes", action="store_true", help="accept the sign-in address that is found")
    one = add(
        sub,
        "show",
        "One connection and its tools.",
        "worker connections show helper/linear",
        "bots:connection",
    )
    one.add_argument("connection", help="NAME or BOT/NAME")
    mode = add(
        sub,
        "mode",
        "Change whose account is used.",
        "worker connections mode helper/linear per-person",
        "bots:mode",
    )
    mode.add_argument("connection")
    mode.add_argument("mode", choices=["shared", "per-person"])
    mode.add_argument("--yes", action="store_true", help="do not ask")
    tools = add(
        sub,
        "tools",
        "A connection's tools, and which may run without asking.",
        "worker connections tools helper/linear allow list_issues",
        "bots:tools",
    )
    tools.add_argument("connection")
    tools.add_argument("policy", nargs="?", choices=["allow", "ask", "off"])
    tools.add_argument("tool", nargs="*")
    tools.add_argument(
        "--refresh", action="store_true", help="read the list from the service again"
    )
    gone = add(
        sub,
        "remove",
        "Remove a connection.",
        "worker connections remove helper/linear",
        "bots:disconnect",
    )
    gone.add_argument("connection")
    gone.add_argument("--yes", action="store_true", help="do not ask")
    bot_setup.register_connections(sub)


def find_bot(home: Home, wanted: str) -> Bot:
    from ..connect import bots

    found = bots.list_(home, home.owner)
    for bot in found:
        if wanted in (bot.name, bot.id):
            return bot
    matching = [b for b in found if b.id.startswith(wanted) or b.name.lower() == wanted.lower()]
    if len(matching) == 1:
        return matching[0]
    raise CliError(f"No bot is called '{wanted}'. `worker bots` lists them.")


def find_connection(home: Home, wanted: str) -> Connection:
    """NAME, BOT/NAME or an id."""
    from ..connect import bots, connections

    bot_name, _, name = wanted.rpartition("/")
    chosen = [find_bot(home, bot_name)] if bot_name else bots.list_(home, home.owner)
    found = [
        (bot, c)
        for bot in chosen
        for c in connections.list_(home, home.owner, bot.id)
        if name in (c.name, c.id) or c.id.startswith(name)
    ]
    if len(found) == 1:
        return found[0][1]
    if found:
        names = ", ".join(f"{bot.name}/{c.name}" for bot, c in found)
        raise CliError(f"Several connections match '{wanted}': {names}. Name the bot too.", USAGE)
    raise CliError(f"No connection is called '{wanted}'. `worker connections` lists them.")


def _whose(connection: Connection) -> str:
    from ..connect.model import ACCOUNT_WORDS

    return ACCOUNT_WORDS[connection.mode]


def _signed(connection: Connection) -> str:
    if connection.auth == "none":
        return "not needed"
    if not connection.signed_in:
        return "no"
    return f"yes ({clean(connection.account)})" if connection.account else "yes"


def _why_not(connection: Connection) -> None:
    now_is = connection.state
    if now_is.code == "not_ready":
        said = f"{connection.name} is not ready. {now_is.why} {now_is.next or ''}"
        say(style(clean(said.rstrip()), "yellow"))


def _where(connection: Connection) -> str:
    if connection.kind == "program":
        return "a program on this computer" + ("" if connection.approved else ", not approved")
    return clean(connection.url)


# --- Bots -----------------------------------------------------------------------------------------


def listing(args: argparse.Namespace) -> int:
    def work() -> int:
        from dataclasses import asdict

        from ..connect import bots

        home = open_home(args)
        found = bots.list_(home, home.owner)
        if args.json:
            print_json([asdict(b) for b in found])
        elif not found:
            say("No bots yet. Make one: worker bots add helper")
        else:
            rows = [[clean(b.name), "on" if b.enabled else "off", b.role, b.engine] for b in found]
            table(rows, ["NAME", "STATE", "YOU ARE", "ENGINE"])
        return OK

    return guarded(work)


def create(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..connect import bots

        home = open_home(args)
        bots.create(
            home,
            home.owner,
            args.name,
            instructions=args.instructions,
            engine=args.engine,
            model=args.model,
        )
        say(f"Made the bot '{clean(args.name)}'. You are its admin.")
        say(f"Connect it to a service: worker connections add {args.name} linear")
        return OK

    return guarded(work)


def show(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..codemode import switch
        from ..connect import bots, connections

        home = open_home(args)
        bot = find_bot(home, args.bot)
        say(style(clean(bot.name), "bold") + ("" if bot.enabled else " (off)"))
        say(f"engine        {bot.engine}{f' ({bot.model})' if bot.model else ''}")
        say(f"code mode     {'on' if switch.enabled(home, home.owner, bot.id) else 'off'}")
        if bot.instructions:
            say(f"instructions  {one_line(bot.instructions, 200)}")
        for member in bots.members(home, home.owner, bot.id):
            say(f"member        {clean(member.name)} ({member.role})")
        for c in connections.list_(home, home.owner, bot.id):
            say(f"connection    {c.name}: {_whose(c)}, signed in: {_signed(c)}, {c.state.word}")
            _why_not(c)
        return OK

    return guarded(work)


def turn(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..connect import bots

        home = open_home(args)
        bot = find_bot(home, args.bot)
        bots.update(home, home.owner, bot.id, enabled=args.action == "on")
        say(f"'{clean(bot.name)}' is {args.action}.")
        return OK

    return guarded(work)


def code_mode(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..codemode import switch

        home = open_home(args)
        bot = find_bot(home, args.bot)
        switch.set_enabled(home, home.owner, bot.id, args.state == "on")
        say(f"Code mode is {args.state} for '{clean(bot.name)}'. It applies from its next run.")
        return OK

    return guarded(work)


def _person(home: Home, name: str) -> str:
    found = (
        home.db.read()
        .execute("SELECT id FROM people WHERE id = ? OR lower(name) = lower(?)", (name, name))
        .fetchall()
    )
    if len(found) != 1:
        raise CliError(
            f"There is {'no' if not found else 'more than one'} person called '{name}'. "
            "Someone new signs up first: worker bots invite BOT"
        )
    return str(found[0]["id"])


def member(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..connect import bots

        home = open_home(args)
        bot = find_bot(home, args.bot)
        person = _person(home, args.person)
        if args.change == "add":
            role: Literal["admin", "member"] = "admin" if args.admin else "member"
            bots.add_member(home, home.owner, bot.id, person, role)
            say(f"{clean(args.person)} is a {role} of '{clean(bot.name)}'.")
        else:
            bots.remove_member(home, home.owner, bot.id, person)
            say(
                f"{clean(args.person)} is out of '{clean(bot.name)}'. Their sign-ins for it are "
                "deleted and their schedules on it stop."
            )
            _revoke(home)
        return OK

    return guarded(work)


def invite(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..connect import net
        from ..web import auth

        home = open_home(args)
        bot = find_bot(home, args.bot)
        if bot.role != "admin":
            raise CliError("Only an admin of the bot can invite people.")
        if not net.is_hosted(home):
            raise CliError(
                "Invites are for a shared server (`worker web --hosted`). Here you are the "
                "one person."
            )
        code = auth.create_invite(home)
        say(f"Signup code, for one person: {code}")
        say(f"After they signed up: worker bots members add {bot.name} THEIR-NAME")
        return OK

    return guarded(work)


# --- Connections ----------------------------------------------------------------------------------


def _revoke(home: Home) -> None:
    import asyncio

    from ..connect import signin

    asyncio.run(signin.revoke_ended(home))


def connections(args: argparse.Namespace) -> int:
    def work() -> int:
        from dataclasses import asdict

        from ..connect import bots
        from ..connect import connections as core

        home = open_home(args)
        chosen = [find_bot(home, args.bot)] if args.bot else bots.list_(home, home.owner)
        found = [(b, c) for b in chosen for c in core.list_(home, home.owner, b.id)]
        if args.json:
            print_json([asdict(c) for _, c in found])
        elif not found:
            say("No connections yet. Add one: worker connections add BOT linear")
        else:
            rows = [
                [clean(f"{b.name}/{c.name}"), c.state.word, _whose(c), _signed(c), _where(c)]
                for b, c in found
            ]
            table(rows, ["CONNECTION", "STATE", "ACCOUNT USED", "SIGNED IN", "ADDRESS"])
            for _, c in found:
                _why_not(c)
        return OK

    return guarded(work)


def connect(args: argparse.Namespace) -> int:
    import asyncio

    def work() -> int:
        from ..connect import connections as core
        from ..connect.model import ClientApp
        from ..connect.presets import PRESETS

        home = open_home(args)
        bot = find_bot(home, args.bot)
        preset = next((p for p in PRESETS if p.name == args.service), None)
        if preset is None and "://" not in args.service:
            names = ", ".join(p.name for p in PRESETS)
            raise CliError(f"Give an address, or one of: {names}.", USAGE)
        url = preset.url if preset else args.service
        name = args.name or (preset.name if preset else None)
        if not name:
            raise CliError("Name the connection with --name, such as --name tickets.", USAGE)
        scopes = args.scope or list(preset.scopes if preset else ())
        auth, issuer = args.auth, args.issuer
        if preset:
            say(f"{preset.title}: {preset.needs}")
            say(f"Note: {preset.note}")
            if not preset.tried:
                say("This preset was not tried with a real account.")
        if auth in (None, "oauth") and not issuer:
            found = asyncio.run(core.look(home, home.owner, bot.id, url, base_url=base_url()))
            auth = found.auth
            issuer = found.issuer
            if auth == "oauth":
                say(f"People sign in at: {clean(issuer or '')}")
                if not found.self_register and not args.client_id:
                    raise CliError(
                        "This service needs an app that an admin registers there. Register one "
                        f"with the return address {found.redirect_uri}, then run this again with "
                        "--client-id ID."
                    )
                if not args.yes:
                    if not interactive():
                        raise CliError(
                            "Check the sign-in address, then add --yes to accept it.", USAGE
                        )
                    if not yes("Is that the right place?"):
                        say("Nothing was added.")
                        return NEEDS_YOU
        client = None
        if args.client_id:
            secret = hidden("Client secret (hidden, empty if the app has none): ")
            client = ClientApp(args.client_id, secret or None)
        connection_id = core.add(
            home,
            home.owner,
            bot.id,
            name,
            url,
            auth=auth or "oauth",
            mode="per_person" if args.per_person else "shared",
            scopes=scopes,
            issuer=issuer,
            client=client,
        )
        added = core.get(home, home.owner, connection_id)
        say(f"Connected '{clean(bot.name)}' to {name}. Account used: {_whose(added)}.")
        if added.auth == "none":
            asyncio.run(core.refresh_tools(home, home.owner, connection_id))
            print_tools(core.tools(home, home.owner, connection_id))
            return OK
        say(f"Sign in next: worker signin {bot.name}/{name}")
        return OK

    return guarded(work)


def connection(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..connect import connections as core

        home = open_home(args)
        found = find_connection(home, args.connection)
        say(style(found.name, "bold"))
        say(f"state          {found.state.word}")
        _why_not(found)
        say(f"address        {_where(found)}")
        say(f"account used   {_whose(found)}")
        say(f"signed in      {_signed(found)}")
        if found.issuer:
            say(f"signs in at    {clean(found.issuer)}")
        if found.scopes:
            say(f"scopes         {clean(' '.join(found.scopes))}")
        for warning in found.warnings:
            say(style(clean(warning), "yellow"))
        print_tools(core.tools(home, home.owner, found.id))
        return OK

    return guarded(work)


def tools(args: argparse.Namespace) -> int:
    import asyncio

    def work() -> int:
        from ..connect import connections as core

        home = open_home(args)
        found = find_connection(home, args.connection)
        if args.refresh:
            off = asyncio.run(core.refresh_tools(home, home.owner, found.id))
            if off:
                say(f"Off until you look, because new or changed: {clean(', '.join(off))}")
        listed = {t.tool: t for t in core.tools(home, home.owner, found.id)}
        if args.policy:
            if not args.tool:
                raise CliError(f"Name the tools to set to {args.policy}.", USAGE)
            if unknown := [t for t in args.tool if t not in listed]:
                raise CliError(f"{found.name} has no tool called {', '.join(unknown)}.", USAGE)
            for name in args.tool:
                core.set_policy(home, home.owner, found.id, name, args.policy, pin=listed[name].pin)
        print_tools(core.tools(home, home.owner, found.id))
        return OK

    return guarded(work)


def _confirmed(args: argparse.Namespace, question: str) -> bool:
    if args.yes:
        return True
    if not interactive():
        raise CliError("Nothing was changed. Run this in a terminal, or add --yes.", USAGE)
    if yes(question):
        return True
    say("Nothing was changed.")
    return False


def mode(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..connect import connections as core
        from ..connect import signin

        home = open_home(args)
        found = find_connection(home, args.connection)
        wanted = "per_person" if args.mode == "per-person" else "shared"
        if found.mode == wanted:
            say(f"{found.name} uses that already: {_whose(found)}.")
            return OK
        if wanted == "per_person":
            say(f"Changing {found.name} to each person's own account:")
            say("  deleted: the bot's sign-in, revoked at the service if it can be")
        else:
            say(f"Changing {found.name} to the bot's account:")
            say("  first: you sign in the bot's account; until then nothing changes")
            say("  deleted: people's own sign-ins that no other bot uses, revoked if possible")
        say("  cancelled: calls and approvals that wait for this connection")
        say("  restarted: tasks that used it start with a fresh context, chats with a new session")
        if not _confirmed(args, "Change it?"):
            return NEEDS_YOU
        if wanted == "per_person":
            core.use_own_accounts(home, home.owner, found.id)
            say("Changed. Each person signs in the first time they need it.")
        else:
            if not handle(home, signin.ask_shared(home, home.owner, found.id)):
                say("Nothing has changed yet.")
                return NEEDS_YOU
            say("Changed. The bot's account is used for everybody.")
        _revoke(home)
        return OK

    return guarded(work)


def disconnect(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..connect import connections as core

        home = open_home(args)
        found = find_connection(home, args.connection)
        say(f"Removing {found.name} deletes its sign-ins that no other bot uses, cancels waiting")
        say("calls, and restarts the tasks and chats that used it with a fresh context.")
        if not _confirmed(args, "Remove it?"):
            return NEEDS_YOU
        left = core.remove(home, home.owner, found.id)
        _revoke(home)
        say("Removed.")
        if left:
            say(f"Its program or somebody else left files, so this folder stays: {left}")
        return OK

    return guarded(work)
