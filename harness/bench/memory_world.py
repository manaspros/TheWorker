"""A made-up year of messages about 60 services, and questions whose answers are known.

It writes messages and not facts: decisions said in passing, talk around them, changes, and changes
that name nothing ("it is 4117 now"). Fixed by its hash in PROTOCOL-MEMORY.md before anything was
tuned. Nothing here knows how the search or the notebook works.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

START = datetime(2026, 1, 1, 8, tzinfo=UTC)
MONTHS, DAYS = 12, 30
PER_MONTH = 1_200  # messages
CHAT = 20  # messages in one chat

# A name as it is used in the messages, and other words for the same thing.
NAMES = {
    "billing": "invoices", "search": "lookup", "login": "sign-on", "gateway": "front door",
    "archive": "cold storage", "mailer": "newsletter sender", "scheduler": "timetable",
    "warehouse": "analytics store", "checkout": "basket", "inventory": "stock list",
    "uploader": "file intake", "thumbnails": "small pictures", "transcoder": "video converter",
    "webhooks": "callbacks", "ledger": "account book", "referrals": "invitations",
    "support": "help desk", "survey": "questionnaire", "payroll": "salaries",
    "maps": "directions", "translator": "language tool", "recorder": "call capture",
    "alerts": "alarms", "backup": "safety copy", "catalogue": "product list",
    "coupons": "discounts", "crawler": "page fetcher", "dashboard": "overview screen",
    "exporter": "download maker", "importer": "data loader", "forum": "discussion board",
    "glossary": "word list", "hosting": "site server", "identity": "user directory",
    "journal": "diary", "kiosk": "terminal", "library": "book room", "loyalty": "bonus points",
    "metrics": "measurements", "notifier": "push messages", "onboarding": "welcome flow",
    "parking": "car spaces", "printing": "paper output", "quotas": "allowances",
    "registry": "package shelf", "returns": "send-backs", "sandbox": "play area",
    "shipping": "parcel service", "signage": "wall screens", "sitemap": "page index",
    "staging": "rehearsal copy", "subtitles": "captions", "taxes": "duty sums",
    "telemetry": "device signals", "tickets": "requests", "tokens": "access chips",
    "vouchers": "gift cards", "waitlist": "queue", "weather": "forecast", "wiki": "handbook",
}  # fmt: skip

# An attribute: how it is said without its own word.
ATTRIBUTES = {
    "port": "{name} listens on {value}",
    "region": "{name} runs in {value}",
    "team": "{value} looks after {name}",
    "branch": "{name} is built from {value}",
    "deadline": "{name} has to be ready by {value}",
    "timeout": "{name} gives up after {value}",
    "database": "{name} keeps its data in {value}",
    "colour": "{name} is painted {value}",
}

_SAID = (
    "The {attribute} of {name} is {value}.",
    "For {name} we take {value} as the {attribute}.",
    "{name}: the {attribute} is {value}.",
    "Let us settle on {value} for the {attribute} of {name}.",
)
_CHANGED = (
    "The {attribute} of {name} is {value} from today, no longer {old}.",
    "Please change the {attribute} of {name} to {value}.",
    "{name} gets a new {attribute}: {value}.",
    "We talked about it, and the {attribute} of {name} becomes {value}.",
)
_WEAK = 0.3  # of the statements use the sentence of the attribute, without its word
_IMPLIED = (
    ("Let us look at {name} once more.", "The old one gave trouble, so it is {value} now."),
    ("Anything left to do for {name}?", "Yes, take {value} from now on."),
    ("{name} is slow again.", "Right. I would rather have {value} there."),
)
_REPEATED = (
    "Checked {name} with {value} again, all fine.",
    "Somebody asked for the {attribute} of {name}, I told them {value}.",
    "{name} still has {value}, as before.",
)
_ABOUT = (
    "The {attribute} of {name} came up in the meeting, nothing decided.",
    "Is the {attribute} of {name} written down anywhere?",
    "I had to explain what the {attribute} of {name} is for.",
)
_NAMED = (
    "{name} was slow this morning.",
    "Please run the tests for {name} again.",
    "The readme of {name} needs an example.",
    "Who wants to review the change in {name}?",
    "{name} is green again after the restart.",
)
_REPLY = ("Done, {name} has {value} now.", "Noted: {attribute} of {name}, {value}.")
_NOTHING = (
    "I looked through the logs and found nothing strange.",
    "Lunch is at noon today.",
    "The tests pass on my side.",
    "Can you make the summary shorter?",
    "We should write fewer lines and more examples.",
    "The office will be closed on Friday.",
    "I would rather wait until the review is done.",
    "That was the third try, and it worked.",
    "Please keep the old file until next week.",
    "The build took nine minutes, which is too long.",
    "Thanks, that is what I needed.",
    "Let me know when you are back.",
    "The picture on the first page is too large.",
    "Somebody left the window open in the server room.",
    "I will read the rest tomorrow.",
    "Try it with a smaller list first.",
)
_ASKED = ("What is the {attribute} of {name}?", "Which {attribute} does {name} have now?")


@dataclass(frozen=True)
class Message:
    at: datetime
    role: str  # person or agent
    text: str


@dataclass(frozen=True)
class Statement:
    """A value that somebody decided. `luck` says from which door share on it is also written into
    the notebook, or remembered as a dated note: when it is below the share."""

    at: datetime
    value: str
    luck: float


@dataclass
class Fact:
    kind: str  # changed, unchanged, implied
    name: str
    attribute: str
    statements: list[Statement] = field(default_factory=list)

    def present(self, at: datetime) -> str | None:
        known = [s.value for s in self.statements if s.at <= at]
        return known[-1] if known else None


@dataclass(frozen=True)
class Question:
    kind: str  # changed, unchanged, implied, unanswerable
    fact: int  # the same number for two wordings of one fact
    text: str
    other_words: bool
    name: str
    attribute: str


@dataclass
class World:
    messages: list[Message]
    facts: list[Fact]
    questions: list[Question]
    values: dict[tuple[str, str], list[str]]


def month_end(month: int) -> datetime:
    return START + timedelta(days=DAYS * month)


def make(
    seed: int, *, changed: int = 40, unchanged: int = 30, implied: int = 30, unknown: int = 30
) -> World:
    """200 questions: changed and unchanged facts are asked for twice, in the words of the messages
    and with another name for the thing."""
    rng = random.Random(seed)
    names = list(NAMES)
    rng.shuffle(names)
    weights = [1 / (rank + 3) for rank in range(len(names))]
    pairs = [(n, a) for n in names for a in ATTRIBUTES]
    rng.shuffle(pairs)
    kinds = ["changed"] * changed + ["unchanged"] * unchanged + ["implied"] * implied
    new_value = _values(rng)
    facts: list[Fact] = []
    said: list[Message] = []
    for kind, (name, attribute) in zip(kinds, pairs, strict=False):
        fact = Fact(kind, name, attribute)
        _live(rng, fact, new_value, said)
        facts.append(fact)
    more = pairs[len(kinds) : len(kinds) + unknown]
    said += _talk(rng, names, weights, facts, PER_MONTH * MONTHS - len(said))
    said.sort(key=lambda m: m.at)
    return World(
        said,
        facts,
        _questions(rng, facts, more),
        {(f.name, f.attribute): [s.value for s in f.statements] for f in facts},
    )


def _live(rng: random.Random, fact: Fact, new_value: _Values, said: list[Message]) -> None:
    """The first statement in month 1. A changed fact changes one to three times after it."""
    times = [START + timedelta(hours=rng.uniform(1, 24 * (DAYS - 2)))]
    if fact.kind != "unchanged":
        for _ in range(rng.randint(1, 3) if fact.kind == "changed" else 1):
            times.append(START + timedelta(days=rng.uniform(DAYS, DAYS * MONTHS - 5)))
    times.sort()
    old = ""
    for number, at in enumerate(times):
        value = new_value(fact.attribute)
        fact.statements.append(Statement(at, value, rng.random()))
        parts = {"name": fact.name, "attribute": fact.attribute, "value": value, "old": old}
        if number and fact.kind == "implied":
            first, then = rng.choice(_IMPLIED)
            said.append(Message(at - timedelta(minutes=2), "agent", first.format(**parts)))
            said.append(Message(at, "person", then.format(**parts)))
        else:
            if rng.random() < _WEAK:
                text = ATTRIBUTES[fact.attribute].format(**parts) + "."
            else:
                text = rng.choice(_CHANGED if number else _SAID).format(**parts)
            said.append(Message(at, "person", _around(rng, text)))
            if rng.random() < 0.5:
                reply = rng.choice(_REPLY).format(**parts)
                said.append(Message(at + timedelta(minutes=3), "agent", _around(rng, reply)))
        old = value


def _talk(
    rng: random.Random,
    names: Sequence[str],
    weights: Sequence[float],
    facts: Sequence[Fact],
    count: int,
) -> list[Message]:
    """Everything else: a third names a service, a part of it repeats a value that holds then."""
    of: dict[str, list[Fact]] = {}
    for fact in facts:
        of.setdefault(fact.name, []).append(fact)
    found = []
    for _ in range(count):
        at = START + timedelta(minutes=rng.uniform(0, MONTHS * DAYS * 24 * 60))
        role = rng.choice(("person", "agent"))
        text = rng.choice(_NOTHING)
        if rng.random() < 0.35:
            name = rng.choices(names, weights)[0]
            kind = rng.random()
            told = rng.choice(of[name]) if name in of else None
            value = told.present(at) if told else None
            if kind < 0.15 and told and value:
                parts = {"name": name, "attribute": told.attribute, "value": value}
                text = rng.choice(_REPEATED).format(**parts)
            elif kind < 0.45:
                attribute = rng.choice(list(ATTRIBUTES))
                text = rng.choice(_ABOUT).format(name=name, attribute=attribute)
            else:
                text = rng.choice(_NAMED).format(name=name)
        found.append(Message(at, role, _around(rng, text)))
    return found


def _around(rng: random.Random, text: str) -> str:
    """Half of the messages say other things too."""
    if rng.random() < 0.5:
        return text
    more = rng.sample(_NOTHING, rng.randint(1, 3))
    more.insert(rng.randrange(len(more) + 1), text)
    return " ".join(more)


def _questions(
    rng: random.Random, facts: Sequence[Fact], unknown: Sequence[tuple[str, str]]
) -> list[Question]:
    found = []
    for number, fact in enumerate(facts):
        for other in (False, True) if fact.kind != "implied" else (False,):
            name = NAMES[fact.name] if other else fact.name
            text = rng.choice(_ASKED).format(name=name, attribute=fact.attribute)
            found.append(Question(fact.kind, number, text, other, fact.name, fact.attribute))
    for number, (name, attribute) in enumerate(unknown, len(facts)):
        text = rng.choice(_ASKED).format(name=name, attribute=attribute)
        found.append(Question("unanswerable", number, text, False, name, attribute))
    return found


class _Values:
    """Every value stands for one fact at one time, so finding it in a text means one thing."""

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self._used: set[str] = set()

    def __call__(self, attribute: str) -> str:
        while (value := self._one(attribute)) in self._used:
            pass
        self._used.add(value)
        return value

    def _one(self, attribute: str) -> str:
        rng = self._rng
        word = "".join(rng.choice("bdfgklmnprstvz") + rng.choice("aeiou") for _ in range(3))
        return {
            "port": str(rng.randrange(4_000, 10_000)),
            "timeout": f"{rng.randrange(1_000, 4_000)} ms",
            "deadline": f"day {rng.randrange(400, 1_000)}",
            "region": f"zone-{word}",
            "team": f"team {word.capitalize()}",
            "branch": f"release/{word}",
            "database": f"{word}-db",
            "colour": f"{word} blue",
        }[attribute]


def _values(rng: random.Random) -> _Values:
    return _Values(rng)
