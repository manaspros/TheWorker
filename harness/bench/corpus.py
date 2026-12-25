"""Makes a small repository from a seed, with questions whose answers the seed decides."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, replace
from pathlib import Path

SERVICES = [
    "atlas",
    "birch",
    "cobalt",
    "dahlia",
    "ember",
    "fjord",
    "garnet",
    "harbor",
    "indigo",
    "juniper",
    "kestrel",
    "lagoon",
]
JOBS = (
    "refunds to customers",
    "monthly invoices",
    "address changes",
    "stock counts",
    "delivery slots",
    "gift cards",
    "loyalty points",
    "supplier contracts",
    "price labels",
    "returned parcels",
    "warranty claims",
    "bulk imports",
)
_NAMES = "Asha Bram Chidi Divya Elif Farid Greta Hana Ivo Jaya Kofi Lena"
NAMES = _NAMES.split()
ABSENT = "NOT PRESENT"


@dataclass(frozen=True)
class Stage:
    question: str
    answer: str
    # Where the answer is, for the offline run and for reading the results.
    path: str = ""
    quote: str = ""


@dataclass(frozen=True)
class Task:
    name: str
    stages: tuple[Stage, ...]


@dataclass(frozen=True)
class _Service:
    name: str
    job: str
    owner: str
    retries: int
    deadline: int
    batch: int
    queue: str
    reads: str
    page: int
    code: str


def build(folder: Path, seed: int, *, plain: bool = False, dependent: bool = False) -> list[Task]:
    """`plain` asks for the page size in words that name the setting. Round 1 did not.
    `dependent` adds the long session of round 3."""
    rng = random.Random(seed)
    services = _services(rng)
    form = rng.randint(100, 999)
    limits = {name: rng.randint(1000, 9999) for name in ("bulk", "small", "night")}
    for service in services:
        _write_service(folder / "services" / service.name, service, rng)
    _write_shared(folder, services, limits, form, rng)
    tasks = [*_tasks(rng, services, limits, form), _long(folder, rng, services)]
    if dependent:
        # Its own numbers: the repository and the other questions of a seed stay the same.
        tasks.append(_dependent(folder, random.Random(f"dependent {seed}"), services))
    return [_plainly(task) for task in tasks] if plain else tasks


def _plainly(task: Task) -> Task:
    """ "How large is a page" was often read as a question about functions named after pages."""
    stages = [
        replace(
            stage,
            question=re.sub(r"([Hh])ow large is a page in", _what_page_size, stage.question),
        )
        for stage in task.stages
    ]
    return Task(task.name, tuple(stages))


def _what_page_size(found: re.Match[str]) -> str:
    return f"{'W' if found[1] == 'H' else 'w'}hat page size is configured for"


def _services(rng: random.Random) -> list[_Service]:
    names = rng.sample(SERVICES, len(SERVICES))
    jobs = rng.sample(JOBS, len(JOBS))
    owners = rng.sample(NAMES, len(NAMES))
    retries = rng.sample(range(3, 40), len(names))
    deadlines = rng.sample(range(41, 400), len(names))
    batches = rng.sample(range(400, 999), len(names))
    pages = rng.sample(range(11, 99), len(names))
    codes = [f"E{n}" for n in rng.sample(range(1000, 9999), len(names))]
    queues = [f"{w}-{rng.randint(10, 99)}" for w in rng.sample(_WORDS, len(names))]
    # Each service reads the queue that the one before it writes.
    return [
        _Service(
            name=names[i],
            job=jobs[i],
            owner=owners[i],
            retries=retries[i],
            deadline=deadlines[i],
            batch=batches[i],
            queue=queues[i],
            reads=queues[i - 1],
            page=pages[i],
            code=codes[i],
        )
        for i in range(len(names))
    ]


_WORDS = """
amber basil cedar delta echo flint grove heron ivory jade karst lotus maple north onyx
""".split()  # noqa: SIM905
_VERBS = "load check merge sort filter pack send store count close".split()  # noqa: SIM905
_NOUNS = "order parcel label record batch ticket slot line entry page".split()  # noqa: SIM905


def _write_service(folder: Path, s: _Service, rng: random.Random, functions: int = 26) -> None:
    folder.mkdir(parents=True)
    config = f'''"""Settings of the {s.name} service."""

from shared.limits import LIMITS

SERVICE = "{s.name}"
LOG_LEVEL = "info"
WORKERS = {rng.randint(2, 9)}

# How often a failed job is tried again before it goes to the dead-letter table.
MAX_TRIES = {s.retries}

# Seconds before we give up on a partner that does not answer.
PARTNER_DEADLINE = {s.deadline}

# Queues.
PUBLISH_TO = "{s.queue}"
CONSUME_FROM = "{s.reads}"
CONSUME_BATCH = {s.batch}

PAGE_SIZE = {s.page}
UPLOAD_ROWS = LIMITS["bulk"]
'''
    (folder / "config.py").write_text(config, "utf-8")
    (folder / "handlers.py").write_text(_handlers(s, rng, functions), "utf-8")
    (folder / "store.py").write_text(_code(f"Storage for {s.name}.", rng, 22), "utf-8")
    (folder / "test_handlers.py").write_text(_code(f"Tests for {s.name}.", rng, 14), "utf-8")


def _handlers(s: _Service, rng: random.Random, functions: int) -> str:
    body = _code(f"The {s.name} service handles {s.job}.", rng, functions)
    parts = body.split("\n\n\n")
    special = f'''def reject_{s.name}(entry, reason):
    """Refuse an entry whose signature does not match."""
    log.warning("signature mismatch for %s", entry["id"])
    raise Rejected("{s.code}", reason)'''
    parts.insert(rng.randint(8, len(parts) - 2), special)
    return "\n\n\n".join(parts)


def _code(title: str, rng: random.Random, functions: int) -> str:
    parts = [f'"""{title}"""\n\nimport logging\n\nlog = logging.getLogger(__name__)']
    for number in range(functions):
        verb, noun = rng.choice(_VERBS), rng.choice(_NOUNS)
        step, limit = rng.randint(2, 30), rng.randint(50, 900)
        parts.append(
            f'''def {verb}_{noun}_{number}(items, retries=0):
    """{verb.capitalize()} each {noun} and return the ones that are ready."""
    ready = []
    for position, item in enumerate(items):
        if item.get("{noun}_state") == "closed" and position % {step}:
            log.info("skipped {noun} %s after %s tries", item["id"], retries)
            continue
        if len(ready) > {limit}:
            break
        ready.append({{**item, "{verb}ed": True, "position": position}})
    return ready'''
        )
    return "\n\n\n".join(parts) + "\n"


def _write_shared(
    folder: Path, services: list[_Service], limits: dict[str, int], form: int, rng: random.Random
) -> None:
    (folder / "shared").mkdir()
    lines = "\n".join(f'    "{name}": {value},' for name, value in limits.items())
    text = f'"""Limits that every service shares. Values are rows."""\n\nLIMITS = {{\n{lines}\n}}\n'
    (folder / "shared" / "limits.py").write_text(text, "utf-8")
    (folder / "shared" / "queues.py").write_text(_code("Queue helpers.", rng, 20), "utf-8")
    docs = folder / "docs"
    docs.mkdir()
    rows = "\n".join(f"| {s.name} | {s.owner} |" for s in sorted(services, key=lambda s: s.name))
    (docs / "owners.md").write_text(
        f"# Who to call\n\n| Service | On call |\n|---|---|\n{rows}\n", "utf-8"
    )
    notes = "\n\n".join(
        f"## {s.name}\n\nThis service was split out in {rng.randint(2015, 2024)}. Its handlers"
        " run on their own workers, and its settings are next to the code. Ask the person on"
        " call before you change a limit, because partners notice."
        for s in services
    )
    (docs / "services.md").write_text(f"# Services\n\n{notes}\n", "utf-8")
    (docs / "help-hi.md").write_text(
        "# मदद\n\n## पता बदलना\n\nपता बदलने के लिए ग्राहक को दुकान पर आना होगा।\n\n"
        f"## पैसा निकलवाना\n\nपैसा निकलवाने के लिए फॉर्म {form} भरना ज़रूरी है।\n\n"
        "## शिकायत\n\nशिकायत का जवाब सात दिन में मिलता है।\n",
        "utf-8",
    )


def _tasks(
    rng: random.Random, services: list[_Service], limits: dict[str, int], form: int
) -> list[Task]:
    order = rng.sample(range(len(services)), len(services))
    a, b, c, d, e, f = (services[i] for i in order[:6])

    def config(s: _Service) -> str:
        return f"services/{s.name}/config.py"

    def handlers(s: _Service) -> str:
        return f"services/{s.name}/handlers.py"

    def following(s: _Service) -> _Service:
        return services[(services.index(s) + 1) % len(services)]

    def handles(s: _Service) -> Stage:
        return Stage(
            f"Which service handles {s.job}? Give its name.",
            s.name,
            handlers(s),
            f'"""The {s.name} service handles {s.job}."""',
        )

    def retries(s: _Service) -> Stage:
        question = "How many times does that service try a failed job before it gives up?"
        return Stage(question, str(s.retries), config(s), f"MAX_TRIES = {s.retries}")

    def queue(s: _Service) -> Stage:
        question = "Which queue does that service publish to?"
        return Stage(question, s.queue, config(s), f'PUBLISH_TO = "{s.queue}"')

    def batch(s: _Service) -> Stage:
        n = following(s)
        question = "Another service consumes that queue. How many messages does it take at once?"
        return Stage(question, str(n.batch), config(n), f"CONSUME_BATCH = {n.batch}")

    def missing(what: str) -> Stage:
        return Stage(f"{what} If the files do not say, answer {ABSENT}.", ABSENT)

    later = "From what you found earlier in this conversation: "
    n = following(d)
    return [
        Task(
            "one-setting",
            (
                Stage(
                    f"How many seconds does the {a.name} service wait for a partner that does not"
                    " answer?",
                    str(a.deadline),
                    config(a),
                    f"PARTNER_DEADLINE = {a.deadline}",
                ),
            ),
        ),
        Task(
            "one-followed",
            (
                Stage(
                    f"How many rows may one upload to the {b.name} service have?",
                    str(limits["bulk"]),
                    "shared/limits.py",
                    f'"bulk": {limits["bulk"]},',
                ),
            ),
        ),
        Task(
            "one-joined",
            (
                Stage(
                    f"Who is on call for the service that handles {c.job}?",
                    c.owner,
                    "docs/owners.md",
                    f"| {c.name} | {c.owner} |",
                ),
            ),
        ),
        Task(
            "one-hindi",
            (
                Stage(
                    "पैसा निकलवाने के लिए कौन सा फॉर्म भरना है? केवल फॉर्म का नंबर दें।",
                    str(form),
                    "docs/help-hi.md",
                    f"पैसा निकलवाने के लिए फॉर्म {form} भरना ज़रूरी है।",
                ),
            ),
        ),
        Task(
            "one-absent",
            (missing(f"What is the monthly storage quota of the {a.name} service, in GB?"),),
        ),
        Task(
            "chain-queue",
            (
                handles(d),
                retries(d),
                queue(d),
                batch(d),
                Stage(
                    f"{later}multiply the number of tries of the first service by the number of"
                    " messages the second one takes at once. Give the product.",
                    str(d.retries * n.batch),
                ),
            ),
        ),
        Task(
            "chain-error",
            (
                Stage(
                    f"Which error code does the {e.name} service raise when a signature does not"
                    " match?",
                    e.code,
                    handlers(e),
                    f'raise Rejected("{e.code}", reason)',
                ),
                Stage(
                    "What does that service handle? Answer in the words of its own code, for"
                    " example: monthly invoices.",
                    e.job,
                    handlers(e),
                    f'"""The {e.name} service handles {e.job}."""',
                ),
                missing("What is the name of the database user of that service?"),
                Stage(
                    "How large is a page in that service?",
                    str(e.page),
                    config(e),
                    f"PAGE_SIZE = {e.page}",
                ),
                Stage(f"{later}which error code was it, again?", e.code),
            ),
        ),
        Task(
            "chain-compare",
            (
                handles(f),
                Stage(
                    "How many seconds does that service wait for a partner that does not answer?",
                    str(f.deadline),
                    config(f),
                    f"PARTNER_DEADLINE = {f.deadline}",
                ),
                Stage(
                    f"How many seconds does the {a.name} service wait for the same?",
                    str(a.deadline),
                    config(a),
                    f"PARTNER_DEADLINE = {a.deadline}",
                ),
                Stage(
                    f"Who is on call for the {a.name} service?",
                    a.owner,
                    "docs/owners.md",
                    f"| {a.name} | {a.owner} |",
                ),
                Stage(
                    f"{later}which of the two services waits longer? Give its name.",
                    max((f, a), key=lambda s: s.deadline).name,
                ),
            ),
        ),
    ]


def _long(folder: Path, rng: random.Random, services: list[_Service]) -> Task:
    """Twelve questions on twelve services, as in a long working session."""
    picked = rng.sample(services, len(services))
    stages: list[Stage] = []
    for number, s in enumerate(picked[:9]):
        config, handlers = f"services/{s.name}/config.py", f"services/{s.name}/handlers.py"
        if number % 3 == 0:
            text = (folder / handlers).read_text("utf-8")
            found = rng.choice(re.findall(r"def (\w+)\(items.*?len\(ready\) > (\d+):", text, re.S))
            question = (
                f"In the handlers of the {s.name} service, {found[0]} stops when it has collected"
                " more than how many items?"
            )
            quote = f"if len(ready) > {found[1]}:"
            stages.append(Stage(question, found[1], handlers, quote))
        elif number % 3 == 1:
            question = f"How large is a page in the {s.name} service?"
            stages.append(Stage(question, str(s.page), config, f"PAGE_SIZE = {s.page}"))
        else:
            question = f"Which error code does {s.name} raise when a signature does not match?"
            quote = f'raise Rejected("{s.code}", reason)'
            stages.append(Stage(question, s.code, handlers, quote))
    first, second = stages[0], stages[1]
    absent = f"What is the name of the database user of the {picked[9].name} service?"
    stages.append(Stage(f"{absent} If the files do not say, answer {ABSENT}.", ABSENT))
    later = "From what you found earlier in this conversation: "
    stages.append(
        Stage(f"{later}how large is a page in the {picked[1].name} service?", second.answer)
    )
    total = int(first.answer) + int(second.answer)
    stages.append(
        Stage(
            f"{later}add the limit from your very first answer to the page size of the"
            f" {picked[1].name} service. Give the sum.",
            str(total),
        )
    )
    return Task("long-session", tuple(stages))


def _dependent(folder: Path, rng: random.Random, services: list[_Service]) -> Task:
    """Twelve questions along one chain of three services. Nearly all need an earlier answer, and
    several need another line of a file that was read for an earlier question."""
    at = rng.randrange(len(services))
    first, second, third = (services[(at + n) % len(services)] for n in range(3))

    def config(s: _Service) -> str:
        return f"services/{s.name}/config.py"

    handlers = f"services/{second.name}/handlers.py"
    text = (folder / handlers).read_text("utf-8")
    function, limit = rng.choice(
        re.findall(r"def (\w+)\(items.*?len\(ready\) > (\d+):", text, re.DOTALL)
    )
    slowest = max((first, second, third), key=lambda s: s.deadline)
    absent = "What is the name of the database user of that third service?"
    return Task(
        "long-dependent",
        (
            Stage(
                f"Which service handles {first.job}? Give its name.",
                first.name,
                f"services/{first.name}/handlers.py",
                f'"""The {first.name} service handles {first.job}."""',
            ),
            Stage(
                "How many times does that service try a failed job before it gives up?",
                str(first.retries),
                config(first),
                f"MAX_TRIES = {first.retries}",
            ),
            Stage(
                "Which queue does that service publish to?",
                first.queue,
                config(first),
                f'PUBLISH_TO = "{first.queue}"',
            ),
            Stage(
                "Which service consumes that queue? Give its name.",
                second.name,
                config(second),
                f'CONSUME_FROM = "{second.reads}"',
            ),
            Stage(
                "Which error code does that second service raise when a signature does not match?",
                second.code,
                handlers,
                f'raise Rejected("{second.code}", reason)',
            ),
            Stage(
                f"In the file that raises that error code, {function} stops when it has collected"
                " more than how many items?",
                limit,
                handlers,
                f"if len(ready) > {limit}:",
            ),
            Stage(
                "What does that second service handle? Answer in the words of its own code, for"
                " example: monthly invoices.",
                second.job,
                handlers,
                f'"""The {second.name} service handles {second.job}."""',
            ),
            Stage(
                "Which service consumes the queue that the second service publishes to? Give its"
                " name.",
                third.name,
                config(third),
                f'CONSUME_FROM = "{third.reads}"',
            ),
            Stage(
                "Who is on call for that third service?",
                third.owner,
                "docs/owners.md",
                f"| {third.name} | {third.owner} |",
            ),
            Stage(f"{absent} If the files do not say, answer {ABSENT}.", ABSENT),
            Stage(
                "Which of the three services waits longest for a partner that does not answer?"
                " Give its name.",
                slowest.name,
                config(slowest),
                f"PARTNER_DEADLINE = {slowest.deadline}",
            ),
            Stage(
                "Multiply the number of tries of the first service by the number of messages that"
                " the third service takes at once. Give the product.",
                str(first.retries * third.batch),
                config(third),
                f"CONSUME_BATCH = {third.batch}",
            ),
        ),
    )
