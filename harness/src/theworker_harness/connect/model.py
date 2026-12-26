"""What bots, connections, sign-ins and calls look like from outside. No secret is ever in here."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

Role = Literal["admin", "member"]
Mode = Literal["shared", "per_person"]
AuthKind = Literal["oauth", "key", "none"]
Policy = Literal["allow", "ask", "off"]
StateCode = Literal["on", "off", "look", "not_ready"]
CallStatus = Literal[
    "asked",
    "needs_sign_in",
    "needs_approval",
    "ready",
    "sent",
    "ok",
    "error",
    "unknown",
    "cancelled",
]

UNSAID = "unsaid"  # for a `sign_in_id` that the caller did not say

ACCOUNT_WORDS: Mapping[Mode, str] = {
    "shared": "The bot's account",
    "per_person": "Each person's own account",
}


class ConnectError(Exception):
    """Its text is safe to show to a person."""


class NotFound(ConnectError):
    """It does not exist, or this person may not see it. The two look the same on purpose."""

    def __init__(self, what: str) -> None:
        super().__init__(f"There is no such {what}. Check the id.")


class Refused(ConnectError):
    """The request makes sense, but not now, not by this person, or not with these values."""


NEXT: Mapping[str, str] = {  # what to do, by the reason why a service cannot be used
    "private": "On a server, only public addresses can be used.",
    "unreachable": "Look for a typing error in the address, and check your network.",
    "no_answer": "Try again later. If it stays so, ask those who run the service.",
    "no_service": "Most of these addresses end in /mcp. Trying it changes nothing.",
    "server": "Add a service with an address instead.",
    "not_approved": "Look at the command, and say yes to it if it is right.",
    "changed": "Look at the command again. Say yes only if you know why the file changed.",
    "missing_program": "Install it, then try again.",
    "not_prepared": "Prepare it again. If it stays so, look for another version of the package.",
    "missing_value": "Fill it in, then try again.",
    "not_found": "Look at the command again: the program was moved or removed.",
    "stopped": "Read what it wrote. Often a value is missing or wrong.",
    "service_error": "Read what it says, and change what you filled in.",
    "unknown": "This tool says that it only reads, so you can try it again.",
}


FOR_AN_ADMIN = "An admin of the bot has to look at it."  # the next step, for a member


class Stopped(Refused):
    """A service could not be used, with one word for code. `output` is the end of what a program
    wrote: it may hold anything, so it is cleaned before anybody sees it."""

    def __init__(self, reason: str, text: str, output: str = "", *, next_: str = "") -> None:
        super().__init__(text)
        self.reason = reason
        self.output = output
        self.next = next_ or NEXT.get(reason)


class MissingProgram(Refused):
    """npm, uv or a Python is not on this computer. `next` says what to do."""

    def __init__(self, text: str, next_: str = "") -> None:
        super().__init__(text)
        self.next = next_ or NEXT["missing_program"]


class NeedsApp(Refused):
    """The service lets nobody register by themselves: an admin has to make an app there first."""

    def __init__(self, issuer: str, redirect_uri: str) -> None:
        super().__init__(
            f"{issuer} needs an app that an admin registers there. Register one with the return"
            f" address {redirect_uri}, then give its client id and secret here."
        )
        self.issuer = issuer
        self.redirect_uri = redirect_uri


@dataclass(frozen=True)
class Bot:
    id: str
    name: str
    instructions: str
    engine: str
    model: str | None
    created_by: str
    created_at: datetime
    enabled: bool
    role: Role  # of the person who asked


@dataclass(frozen=True)
class Member:
    person: str
    name: str
    role: Role


@dataclass(frozen=True)
class ClientApp:
    """An app that an admin registered with the service. The secret goes straight to the vault."""

    client_id: str
    client_secret: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Found:
    """What a look at a server address says, before anything is stored."""

    url: str
    auth: AuthKind  # "none" when it lets anybody in; it may still refuse single calls
    issuer: str | None  # where people will sign in: show it and have the admin confirm it
    self_register: bool  # False: an admin must register an app there first
    redirect_uri: str | None  # the return address to register
    scopes: tuple[str, ...]  # what the service suggests; pin fewer if you can


@dataclass(frozen=True)
class State:
    """How a connection stands, in the same words wherever it is shown."""

    code: StateCode
    word: str
    why: str | None = None  # only if it is not ready
    next: str | None = None

    @classmethod
    def of(cls, code: StateCode, why: str | None = None, next_: str | None = None) -> State:
        return cls(code, _STATE_WORDS[code], why, next_)


_STATE_WORDS: Mapping[StateCode, str] = {
    "on": "On",
    "off": "Off",
    "look": "Look at it",  # a program that waits for a yes
    "not_ready": "Not ready",  # it has the yes, and still could not be started now
}


@dataclass(frozen=True)
class Connection:
    id: str
    bot_id: str
    name: str
    url: str
    auth: AuthKind
    mode: Mode
    epoch: int
    scopes: tuple[str, ...]
    client_id: str | None
    issuer: str | None
    enabled: bool
    created_at: datetime
    signed_in: bool  # for the asking person: the bot's account, or their own
    account: str | None  # the service's name for that account, if it gave one
    warnings: tuple[str, ...]  # for admins
    kind: Literal["remote", "program"] = "remote"
    approved: bool = True  # a program: the command as it is now has a person's yes
    key_in: str = "bearer"  # where a key goes: bearer, header:<Name> or address
    state: State = field(default_factory=lambda: State.of("on"))


@dataclass(frozen=True)
class Tool:
    """A tool as an admin sees it. `description` and `read_only` are the server's own claims."""

    tool: str
    engine_name: str  # what the engine calls: <connection>__<tool>
    description: str
    schema: Mapping[str, Any]
    pin: str
    read_only: bool
    policy: Policy
    changed: bool = False  # by the service, and no admin has set its policy since
    wanted: Policy | None = None  # what the bot's file says, until an admin sets it here


@dataclass(frozen=True)
class SignIn:
    id: str
    shared: bool  # the bot's account, or the person's own
    url: str
    account: str | None
    scopes: tuple[str, ...]
    made_by: str
    made_at: datetime
    used_by: tuple[str, ...]  # "<bot> / <connection>"


CardKind = Literal["sign_in", "allow", "key", "approve"]


@dataclass(frozen=True)
class Card:
    """Something one person must do. `id` goes into /connect/{id}.

    sign_in   a browser sign-in: `signin.start`
    allow     they are signed in already, for another bot: `signin.allow`
    key       type a key: `signin.give_key`
    approve   say yes or no to exactly this call: `broker.decide`
    """

    id: str
    kind: CardKind
    bot_id: str
    bot: str
    connection_id: str
    connection: str
    mode: Mode
    account_words: str  # whose account, in words
    account: str | None  # the one that will be used; None if there is none, or it has no name
    sign_in_id: str | None  # that sign-in: give it back to `broker.decide` and `signin.allow`
    server: str  # host of the service
    issuer: str | None  # host where the sign-in happens
    scopes: tuple[str, ...]
    tool: str | None  # None: nothing waits, the person only signs in
    arguments: str | None  # exactly what will run, as JSON text
    hidden: bool  # part of the arguments looked like a key and is not shown
    asked_by: str | None  # name of the person whose chat or task wants it
    task_id: str | None
    chat_id: str | None
    why: str  # one plain sentence
    expires_at: datetime
    program: str | None = None  # code mode: the program and what it has called so far


@dataclass(frozen=True)
class OtherAccount:
    """Someone signed in with another account than the one in use. Nothing has changed yet: show
    both names, and give the answer to `signin.confirm`."""

    id: str
    before: str | None  # None: the service gave no name for it
    now: str | None


@dataclass(frozen=True)
class Done:
    """After a sign-in: where to send the person back to."""

    connection_id: str
    task_id: str | None
    chat_id: str | None
    repeated: bool  # the same callback was loaded before
    other: OtherAccount | None = None  # not done yet: this has to be confirmed


@dataclass(frozen=True)
class CallRecord:
    """One entry of the record of calls. Never the result."""

    id: str
    at: datetime
    bot: str
    connection: str
    mode: Mode
    actor: str
    actor_name: str
    account: str | None
    tool: str
    arguments: str
    status: CallStatus
    detail: str | None
    decided_by: str | None
    task_id: str | None
    chat_id: str | None
    sent_at: datetime | None
    ended_at: datetime | None
    test: bool = False  # a person tried it, no run asked
