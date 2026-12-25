"""The conversations of round 4. Each is long enough to pass the limit, more than once."""

from __future__ import annotations

import ast
import random
import re
from dataclasses import dataclass
from pathlib import Path

from .corpus import ABSENT, Stage, Task, _Service, _services, _write_service, _write_shared

INDEPENDENT, DEPENDENT, EDIT = "independent", "dependent", "edit"
KINDS = (INDEPENDENT, DEPENDENT, EDIT)
EDITED = 6  # services in the edit task
_FUNCTIONS = 12  # in each handlers.py: about 2,200 tokens


@dataclass(frozen=True)
class Job:
    """The edit task: one message, and what must be true afterwards."""

    prompt: str
    expected: dict[str, dict[str, str | int]]
    total: int


def build(folder: Path, seed: int) -> tuple[dict[str, Task], Job]:
    rng = random.Random(f"round 4, {seed}")
    services = _services(rng)
    limits = {name: rng.randint(1000, 9999) for name in ("bulk", "small", "night")}
    for service in services:
        _write_service(folder / "services" / service.name, service, rng, _FUNCTIONS)
    _write_shared(folder, services, limits, rng.randint(100, 999), rng)
    tasks = (_independent(folder, rng, services), _dependent(folder, rng, services))
    return {task.name: task for task in tasks}, _edit(folder, rng, services)


def _limits(folder: Path, s: _Service) -> list[tuple[str, str]]:
    """Each function of the service's handlers, with the number of items it stops after."""
    text = (folder / "services" / s.name / "handlers.py").read_text("utf-8")
    return re.findall(r"def (\w+)\(items.*?len\(ready\) > (\d+):", text, re.DOTALL)


def _collects(question: str, s: _Service, found: tuple[str, str]) -> Stage:
    name, limit = found
    return Stage(
        f"{question}, {name} stops when it has collected more than how many items?",
        limit,
        f"services/{s.name}/handlers.py",
        f"        if len(ready) > {limit}:",
    )


def _code(question: str, s: _Service) -> Stage:
    return Stage(
        question, s.code, f"services/{s.name}/handlers.py", f'raise Rejected("{s.code}", reason)'
    )


def _reads(question: str, s: _Service) -> Stage:
    return Stage(question, s.name, f"services/{s.name}/config.py", f'CONSUME_FROM = "{s.reads}"')


def _missing(where: str) -> Stage:
    question = f"What is the name of the database user of {where}?"
    return Stage(f"{question} If the files do not say, answer {ABSENT}.", ABSENT)


_EARLIER = "From what you found earlier in this conversation: "


def _independent(folder: Path, rng: random.Random, services: list[_Service]) -> Task:
    """Sixteen questions. Twelve are about twelve services, one each."""
    picked = rng.sample(services, len(services))
    stages: list[Stage] = []
    for number, s in enumerate(picked):
        if number % 4 in (0, 2):
            found = rng.choice(_limits(folder, s))
            stages.append(_collects(f"In the handlers of the {s.name} service", s, found))
        elif number % 4 == 1:
            question = f"What page size is configured for the {s.name} service?"
            path, quote = f"services/{s.name}/config.py", f"PAGE_SIZE = {s.page}"
            stages.append(Stage(question, str(s.page), path, quote))
        else:
            question = f"Which error code does {s.name} raise when a signature does not match?"
            stages.append(_code(question, s))
    first, second, fourth = stages[0], stages[1], stages[3]
    total = int(first.answer) + int(second.answer)
    stages += [
        _missing(f"the {picked[4].name} service"),
        Stage(
            f"{_EARLIER}which error code does {picked[3].name} raise when a signature does not"
            " match?",
            fourth.answer,
        ),
        Stage(
            f"{_EARLIER}what page size is configured for the {picked[1].name} service?",
            second.answer,
        ),
        Stage(
            f"{_EARLIER}add your very first answer to the page size of the {picked[1].name}"
            " service. Give the sum.",
            str(total),
        ),
    ]
    return Task(INDEPENDENT, tuple(stages))


def _dependent(folder: Path, rng: random.Random, services: list[_Service]) -> Task:
    """Sixteen questions along a chain of four services. Most need an earlier answer, and two go
    back to other lines of a file that was read long before."""
    at = rng.randrange(len(services))
    one, two, three, four = (services[(at + n) % len(services)] for n in range(4))
    first, again = rng.sample(_limits(folder, one), 2)
    second, back = rng.sample(_limits(folder, two), 2)
    third, fourth = (rng.choice(_limits(folder, s)) for s in (three, four))
    refuses = "raise when a signature does not match?"
    consumes = "Which service consumes the queue that the {} service publishes to? Give its name."
    return Task(
        DEPENDENT,
        (
            Stage(
                f"Which service handles {one.job}? Give its name. Below it is called the first"
                " service.",
                one.name,
                f"services/{one.name}/handlers.py",
                f'"""The {one.name} service handles {one.job}."""',
            ),
            _collects("In the handlers of the first service", one, first),
            _code(f"Which error code does the first service {refuses}", one),
            _reads(f"{consumes.format('first')} Below it is called the second service.", two),
            _code(f"Which error code does the second service {refuses}", two),
            _collects("In the handlers of the second service", two, second),
            _reads(f"{consumes.format('second')} Below it is called the third service.", three),
            _collects("In the handlers of the third service", three, third),
            _collects("In the handlers of the first service", one, again),
            _reads(f"{consumes.format('third')} Below it is called the fourth service.", four),
            _code(f"Which error code does the fourth service {refuses}", four),
            _collects("In the handlers of the fourth service", four, fourth),
            _collects("In the handlers of the second service", two, back),
            _missing("the third service"),
            Stage(
                f"{_EARLIER}add the limits of {first[0]} in the first service and {third[0]} in"
                " the third service. Give the sum.",
                str(int(first[1]) + int(third[1])),
            ),
            Stage(f"{_EARLIER}which error code does the second service {refuses}", two.code),
        ),
    )


def _edit(folder: Path, rng: random.Random, services: list[_Service]) -> Job:
    """Which service comes next is known only from the settings of the one before, so the work
    cannot be done in a few large steps."""
    at = rng.randrange(len(services))
    picked = [services[(at + n) % len(services)] for n in range(EDITED)]
    limits = {s.name: rng.choice(_limits(folder, s)) for s in picked}
    endings = ", ".join("_" + limits[s.name][0].rsplit("_", 1)[1] for s in picked)
    prompt = f"""Move two values of {EDITED} services from their code into their settings, one \
service after the other.

Begin with the service that handles {picked[0].job}. When a service is done, go on to the service
that consumes the queue which it publishes to, until {EDITED} services are done.

For each service, read services/<service>/handlers.py and find
1. the error code that it raises when a signature does not match, and
2. the number of items after which one of its functions stops collecting. The name of that
   function ends in, from the first service to the last: {endings}.
Then add these two lines at the end of services/<service>/config.py and change nothing else there:
REJECT_CODE = "<the error code>"
COLLECT_LIMIT = <the number>

Work without asking. When all {EDITED} are done, write docs/moved.md with one line for each
service, in the order you did them, in this form:
<service>: <error code>, <number>, <its PAGE_SIZE>
and a last line with the sum of the {EDITED} numbers, in this form:
total: <sum>"""
    expected: dict[str, dict[str, str | int]] = {
        s.name: {
            "SERVICE": s.name,
            "MAX_TRIES": s.retries,
            "PARTNER_DEADLINE": s.deadline,
            "PUBLISH_TO": s.queue,
            "CONSUME_FROM": s.reads,
            "CONSUME_BATCH": s.batch,
            "PAGE_SIZE": s.page,
            "REJECT_CODE": s.code,
            "COLLECT_LIMIT": int(limits[s.name][1]),
        }
        for s in picked
    }
    return Job(prompt, expected, sum(int(limits[s.name][1]) for s in picked))


POINTS = 2 * EDITED + 1


def check(folder: Path, job: Job) -> dict[str, bool]:
    """Every point of the edit task, by what is in the files. Nothing the model wrote is run."""
    out = {}
    for name, wanted in job.expected.items():
        try:
            got = _settings((folder / "services" / name / "config.py").read_text("utf-8"))
        except (OSError, ValueError, SyntaxError):
            got = {}
        out[f"settings of {name}"] = {k: got.get(k) for k in wanted} == wanted
    try:
        text = (folder / "docs" / "moved.md").read_text("utf-8")
    except (OSError, ValueError):
        text = ""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    for at, (name, w) in enumerate(job.expected.items()):
        line = f"{name}: {w['REJECT_CODE']}, {w['COLLECT_LIMIT']}, {w['PAGE_SIZE']}"
        out[f"line of {name}"] = lines[at : at + 1] == [line]
    out["total"] = lines[len(job.expected) :] == [f"total: {job.total}"]
    return out


def _settings(source: str) -> dict[str, object]:
    return {
        target.id: node.value.value
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
