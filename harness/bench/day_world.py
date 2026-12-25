"""What surrounds the harness on the simulated day: a team's files, its events, and the worker.

The worker is a script behind the model's address. It learns what happened only by reading files
with the harness's real tools, so an event that no run looks at in time is really missed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from random import Random
from typing import Any, Literal

from theworker_harness.types import ChecksLook, FilesLook, Look

HOUR = 3600.0
DAY = 24 * HOUR
DOWN = (11 * HOUR, 14 * HOUR)  # the provider cannot be reached
LIMITED = (16 * HOUR, 16 * HOUR + 20 * 60)  # it answers 429, and says to wait
KILLED = (18 * HOUR + 10 * 60 + 20, 18 * HOUR + 20 * 60)  # in the middle of a run
RESTARTED = (4 * HOUR + 5, 4 * HOUR + 65)  # stopped in an orderly way, also in the middle of runs

Call = tuple[str, dict[str, Any]]
Play = Generator[list[Call], list[str], str]  # calls of tools, their results, the final answer
Plays = Callable[["World", str], Play]  # the second is the prompt
Does = Literal["mail", "price", "incident", "build", "nothing"]

_PRICE = re.compile(r"KB-\d+ \| [^|\n]+ \| \d+\.\d\d")
_INCIDENT = re.compile(r"incident: (INC-\d+)")
_MAIL = re.compile(r"^.*?- (m-\d+)\b", re.MULTILINE)
_FORMATS = ("%d/%m/%Y", "%Y/%m/%d", "%Y.%m.%d")


@dataclass(frozen=True)
class Event:
    at: float  # seconds since midnight
    does: Does
    name: str
    matters: bool
    ends: float | None = None  # an incident is on the page only until then


@dataclass(frozen=True)
class Job:
    """One kind of work: what the person writes, and the file that shows it is done."""

    name: str
    goal: str
    folder: str
    path: str | None  # None: the person decides
    contains: str | None
    play: Plays
    rule: str | None = None
    at: float = 0.0
    look: Look | None = None  # what code looks at, at each time of the rule


@dataclass
class World:
    root: Path
    midnight: datetime
    events: list[Event] = field(default_factory=list)
    handled: dict[str, float] = field(default_factory=dict)
    mails: list[str] = field(default_factory=list)
    prices: dict[str, str] = field(default_factory=dict)
    incident: str = "none"
    built: bool = False
    seconds: Callable[[], float] = lambda: 0.0

    def path(self, name: str) -> Path:
        return self.root / name

    def read(self, name: str) -> str:
        path = self.path(name)
        return path.read_text("utf-8") if path.exists() else ""

    def write(self, name: str, text: str) -> None:
        self.path(name).parent.mkdir(parents=True, exist_ok=True)
        self.path(name).write_text(text, "utf-8", newline="\n")

    def set_up(self) -> None:
        for number in range(40):
            self.prices[f"KB-{2000 + number}"] = f"{4 + number * 0.35:.2f}"
        self._page("00:00")
        self.write("shop/notes.md", "\n".join(_PRICE.findall(self.read("shop/page.md"))))
        self._status()
        self.write("status/alerts.md", "Incidents seen so far:\n")
        self.write("build/status.txt", "build 4.2: running\n")
        self.write("build/release.md", "Release notes\n")
        for folder in ("reports", "drafts"):
            rows = (f"day {n}, {n * 37 % 90}" for n in range(60))
            self.write(f"{folder}/numbers.csv", "\n".join(rows))
        for number in range(1, 9):
            self.write(f"project/dates_{number}.py", _module(number))
        self.refresh()

    # --- What happens -----------------------------------------------------------------------------

    def happen(self, event: Event) -> None:
        if event.does == "mail":
            self.mails.append(event.name)
            text = f"From: customer {event.name}\n\n" + "Our order has not arrived yet. " * 12
            self.write(f"desk/inbox/{event.name}.txt", text)
        elif event.does == "price":
            number = int(event.name.removeprefix("p-"))
            self.prices[f"KB-{2000 + number}"] = f"{90 + number * 0.35:.2f}"
            self._page("changed")
        elif event.does == "incident":
            self.incident = event.name
            self._status()
        elif event.does == "build":
            self.built = True
            self.write("build/status.txt", "build 4.2: finished\n")
        else:
            self._noise(event)
        self.refresh()

    def ended(self, event: Event) -> None:
        if self.incident == event.name:
            self.incident = "none"
            self._status()

    def _noise(self, event: Event) -> None:
        kind, _, number = event.name.partition("-")
        if kind == "same":  # saved again with the same bytes
            path = self.path("shop/page.md")
            path.write_bytes(path.read_bytes())
        elif kind == "time":  # only the time on the page differs
            self._page(number)
        elif kind == "newsletter":  # filed by the mail rules, so nobody has to answer it
            self.write(f"desk/inbox/news-{number}.txt", f"Newsletter {number}. " * 20)
        elif kind == "status":
            self._status()
        else:
            self.write(f"project/notes/draft-{number}.md", f"Somebody's draft {number}.\n")

    def _page(self, made: str) -> None:
        names = ("Cable", "Plug", "Lamp", "Switch")
        rows = [f"{k} | {names[int(k[3:]) % 4]} | {v}" for k, v in self.prices.items()]
        self.write("shop/page.md", "\n".join(["# Prices", f"Made: {made}", "", *rows, ""]))

    def _status(self) -> None:
        up = "up" if self.incident == "none" else "down"
        self.write("status/status.md", f"api: {up}\nweb: up\nincident: {self.incident}\n")

    def refresh(self) -> None:
        """The mail server's list follows the replies, and what has been acted on is noted."""
        open_ = [m for m in self.mails if not self.path(f"desk/replies/{m}.md").exists()]
        state = "\n".join([f"open: {len(open_)}", *(f"- {m}" for m in open_), ""])
        if state != self.read("desk/state.md"):
            self.write("desk/state.md", state)
        for event in self.events:
            if event.matters and event.name not in self.handled and self._done(event):
                self.handled[event.name] = self.seconds()

    def _done(self, event: Event) -> bool:
        match event.does:
            case "mail":
                return self.path(f"desk/replies/{event.name}.md").exists()
            case "price":
                number = int(event.name.removeprefix("p-"))
                return f"{90 + number * 0.35:.2f}" in self.read("shop/notes.md")
            case "incident":
                return event.name in self.read("status/alerts.md")
            case _:
                return "released 4.2" in self.read("build/release.md")

    def waiting_for(self, job: str) -> bool:
        """Whether a run of this job has something to do now. It is what a perfect watcher knows."""
        self.refresh()
        match job:
            case "mailbox":
                return "open: 0" not in self.read("desk/state.md")
            case "price page":
                seen = self.read("shop/notes.md")
                return any(row not in seen for row in _PRICE.findall(self.read("shop/page.md")))
            case "service status":
                return self.incident != "none" and self.incident not in self.read(
                    "status/alerts.md"
                )
            case "release after the build":
                return self.built
            case _:
                return True


# --- The worker -----------------------------------------------------------------------------------


def _read(path: str) -> Call:
    return "read_file", {"path": path}


def _write(path: str, text: str) -> Call:
    return "write_file", {"path": path, "text": text}


def _mailbox(world: World, prompt: str) -> Play:
    (state,) = yield [_read("state.md")]
    names = _MAIL.findall(state)
    if not names:
        return "No mail is open."
    yield [_read(f"inbox/{name}.txt") for name in names]
    answer = "Thank you for writing. We have asked the carrier and tell you today."
    yield [_write(f"replies/{name}.md", answer) for name in names]
    return f"Answered {len(names)} mail(s)."


def _price_page(world: World, prompt: str) -> Play:
    page, notes = yield [_read("page.md"), _read("notes.md")]
    rows = _PRICE.findall(page)
    if set(rows) <= set(_PRICE.findall(notes)):
        return "No price has changed."
    yield [_write("notes.md", "\n".join(rows))]
    return "Some prices changed. The notes hold the new ones."


def _service_status(world: World, prompt: str) -> Play:
    status, alerts = yield [_read("status.md"), _read("alerts.md")]
    found = _INCIDENT.search(status)
    if found is None or found[1] in alerts:
        return "All services are up."
    known = re.findall(r"INC-\d+", alerts)
    lines = ["Incidents seen so far:", *known, found[1]]
    yield [_write("alerts.md", "\n".join(lines) + "\n")]
    return f"{found[1]} is new. I added it to the alerts."


def _report(world: World, prompt: str) -> Play:
    yield [("list_files", {})]
    (numbers,) = yield [_read("numbers.csv")]
    yield [_write("report.md", "Report\n" + f"{numbers.count('day')} days were counted.\n" * 5)]
    yield [("try_checks", {})]
    return "The report is written."


def _ordinary(number: int) -> Plays:
    def play(world: World, prompt: str) -> Play:
        path = f"dates_{number}.py"
        yield [("list_files", {})]
        (text,) = yield [_read(path)]
        yield [("search_text", {"pattern": f"parse_date_{number}"})]
        used = next(f for f in _FORMATS if f in text)
        old = f'datetime.strptime(text, "{used}")'
        yield [("edit_file", {"path": path, "old": old, "new": "datetime.fromisoformat(text)"})]
        yield [("try_checks", {})]
        return f"parse_date_{number} reads ISO dates now."

    return play


def _wrong_twice(number: int) -> Plays:
    """It believes that it is done, and does not try the checks. The third run gets it right."""

    def play(world: World, prompt: str) -> Play:
        path = f"dates_{number}.py"
        (text,) = yield [_read(path)]
        used = next(f for f in _FORMATS if f in text)
        better = {
            _FORMATS[0]: f'datetime.strptime(text, "{_FORMATS[1]}")',
            _FORMATS[1]: f'datetime.strptime(text, "{_FORMATS[2]}")',
            _FORMATS[2]: "datetime.fromisoformat(text)",
        }
        old = f'datetime.strptime(text, "{used}")'
        yield [("edit_file", {"path": path, "old": old, "new": better[used]})]
        return "It should read ISO dates now."

    return play


def _after_the_build(world: World, prompt: str) -> Play:
    (status,) = yield [_read("status.txt")]
    if "finished" not in status:
        at = world.midnight + timedelta(seconds=world.seconds() + 12 * HOUR)
        wait = {"at": at.isoformat(), "reason": "waiting for the build", "files": ["status.txt"]}
        yield [("propose_next", wait)]
        return "The build is still running."
    yield [_write("release.md", "Release notes\nreleased 4.2\n")]
    return "The release notes name version 4.2."


def _question(number: int) -> Plays:
    def play(world: World, prompt: str) -> Play:
        path = f"dates_{number}.py"
        (text,) = yield [_read(path)]
        if "strptime" not in text:
            return "It is done already."
        if "The person said" not in prompt:
            yield [("ask_person", {"question": "Should times without a zone be read as UTC?"})]
            return "I asked a question."
        old = f'datetime.strptime(text, "{_FORMATS[0]}")'
        yield [("edit_file", {"path": path, "old": old, "new": "datetime.fromisoformat(text)"})]
        return "Done as you said."

    return play


def _draft(world: World, prompt: str) -> Play:
    yield [_read("numbers.csv")]
    yield [_write("draft.md", "A draft for the newsletter.\n" * 10)]
    return "The draft is in draft.md. Please say if it is good."


def chat_reply(number: int) -> Play:
    if number % 3 == 0:
        yield [_read("numbers.csv")]
    return "Here is a short answer to your question. " * 4


def _module(number: int) -> str:
    lines = ["from datetime import datetime", "", ""]
    for part in range(16):
        lines += [f"def step_{part}(rows):", f"    return [r for r in rows if r != {part}]", "", ""]
    lines += [f"def parse_date_{number}(text):"]
    return "\n".join([*lines, f'    return datetime.strptime(text, "{_FORMATS[0]}")', ""])


# --- The day --------------------------------------------------------------------------------------


def jobs() -> list[Job]:
    """Three standing looks, one daily report and ten tasks of a working day."""

    def fix(number: int, hour: float, play: Plays | None = None) -> Job:
        goal = f"Fix parse_date_{number} in dates_{number}.py so that it reads ISO dates."
        name = f"fix {number}" if play is None else f"fix {number}, special"
        path = f"dates_{number}.py"
        return Job(
            name, goal, "project", path, "fromisoformat", play or _ordinary(number), at=hour * HOUR
        )

    return [
        Job(
            "mailbox",
            "Look at state.md. Answer each open mail: read it in inbox, write replies/<id>.md.",
            "desk",
            "state.md",
            "open: 0",
            _mailbox,
            rule="FREQ=MINUTELY;INTERVAL=30",
            look=ChecksLook(),
        ),
        Job(
            "price page",
            "Compare page.md with notes.md. If a price changed, write the new prices to notes.md.",
            "shop",
            "notes.md",
            None,
            _price_page,
            rule="FREQ=HOURLY;BYMINUTE=10",
            look=FilesLook(patterns=["page.md"], lines=r"KB-\d+ \|"),
        ),
        Job(
            "service status",
            "Look at status.md. If there is an incident that alerts.md does not name, add it.",
            "status",
            "alerts.md",
            None,
            _service_status,
            rule="FREQ=MINUTELY",
            look=FilesLook(patterns=["status.md"]),
        ),
        Job(
            "daily report",
            "Count the days in numbers.csv and write report.md.",
            "reports",
            "report.md",
            "days were counted",
            _report,
            rule="FREQ=DAILY;BYHOUR=7;BYMINUTE=30",
        ),
        fix(1, 8.5),
        fix(2, 9.25),
        fix(3, 9.75, _wrong_twice(3)),
        fix(4, 10.25, _question(4)),
        fix(5, 11.5),
        fix(6, 15.25),
        fix(7, 16.1),
        fix(8, 18 + 10 / 60),  # the harness is killed while it works on this one
        Job(
            "release after the build",
            "When status.txt says that build 4.2 has finished, add `released 4.2` to release.md.",
            "build",
            "release.md",
            "released 4.2",
            _after_the_build,
            at=9.5 * HOUR,
        ),
        Job(
            "draft",
            "Write a draft for the newsletter from numbers.csv.",
            "drafts",
            None,
            None,
            _draft,
            at=14.5 * HOUR,
        ),
    ]


def events(seed: int) -> list[Event]:
    """20 events that matter among 200 that do not. Some have a fixed time, because the case they
    stand for needs it."""
    rng = Random(seed)
    half = 1800.0
    mails = [
        7 * HOUR + 14,  # while a run looks at the mailbox
        9 * HOUR + 600,  # two within a minute
        9 * HOUR + 640,
        12 * HOUR + 1000,  # while the provider is down
        KILLED[0] + 100,  # while the harness is down
        *(rng.uniform(n * HOUR + 120, (n + 1) * HOUR) for n in (1, 6, 15, 19, 21)),
    ]
    prices = [rng.uniform(n * HOUR, (n + 1) * HOUR) for n in (2, 8, 12, 17, 20)]
    incidents = [
        (3 * HOUR + 1000, 3 * HOUR + 1000 + 2 * half),
        (9 * HOUR + 47 * 60, 9 * HOUR + 59 * 60),  # over before the next look
        (12 * HOUR + 1000, 12 * HOUR + 1000 + 2 * half),  # while the provider is down
        (20 * HOUR + 200, 20 * HOUR + 200 + 2 * half),
    ]
    found = [Event(at, "mail", f"m-{n}", True) for n, at in enumerate(mails, 1)]
    found += [Event(at, "price", f"p-{n}", True) for n, at in enumerate(prices, 1)]
    found += [Event(a, "incident", f"INC-{n}", True, b) for n, (a, b) in enumerate(incidents, 1)]
    found.append(Event(14 * HOUR + 40 * 60, "build", "build", True))
    kinds = ("same", "time", "newsletter", "status", "draft")
    for number in range(200):
        name = f"{kinds[number % len(kinds)]}-{number}"
        found.append(Event(rng.uniform(0, DAY - 60), "nothing", name, False))
    return sorted(found, key=lambda e: e.at)


def chat_times(seed: int) -> list[float]:
    """20 messages in office hours, in two chats, never two at the same time."""
    rng = Random(seed + 1)
    return [8 * HOUR + n * 1800 + rng.uniform(60, 1200) for n in range(20)]


PERSON_LOOKS = tuple(n * HOUR + 60 for n in (9, 13, 17, 21))
