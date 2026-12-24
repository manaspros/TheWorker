"""One private copy of everything, with a recording proxy in front of each service.

The parts are the real ones, started by `theworker.stack.Stack` as separate processes. Only their
addresses are changed, so that the traffic between them passes the proxies. Everything is driven
over HTTP; the databases are opened read-only, to confirm.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from theworker.common import db
from theworker.common.db import Row
from theworker.contracts import DocKind
from theworker.demo.people import PEOPLE
from theworker.stack import (
    ADMIN_URL,
    CITIZENS,
    OPS,
    ROOT,
    Stack,
    drop_database,
    ensure_database,
)
from theworker.verify.procs import Watched
from theworker.verify.proxy import VERIFIER, Proxy, Tape

Json = dict[str, Any]
PerCitizen = Callable[[str], Mapping[str, str]]  # more environment for one citizen's processes
DAY = 86_400
TAG = "TW_VERIFY_TAG"  # begins the name of every database of one run, so that none is left behind
LEASE_SECONDS = 15.0  # the shipped default; a killed worker's case is free after this long
HINDI_PF = "मेरा पीएफ निकलवा दो"
ENGLISH_PF = "Please withdraw my provident fund"
ENGLISH_EXAM = "Please fill in my exam form"
HINDI_EXAM = "मेरा परीक्षा फ़ॉर्म भर दो"
MEENA_EXAM = f"{HINDI_EXAM} SIM-CLERK-A"  # she has papers for four exams and is asked otherwise


class Timeout(TimeoutError):
    pass


def until[T](look: Callable[[], T | None], what: str, seconds: float = 45, every: float = 0.1) -> T:
    """The first truthy answer. The error says what never happened."""
    deadline = time.monotonic() + seconds
    while True:
        if found := look():
            return found
        if time.monotonic() > deadline:
            raise Timeout(f"waited {seconds:.0f}s for: {what}")
        time.sleep(every)


def read_only(database: str) -> psycopg.Connection[Row]:
    url = make_conninfo(ADMIN_URL, dbname=database)
    ends = time.monotonic() + 20
    while True:
        try:
            conn = psycopg.connect(url, row_factory=dict_row, autocommit=True)
            break
        except psycopg.OperationalError as error:
            # The server is shared with other work. That it is full says nothing about the product.
            if "too many clients" not in str(error) or time.monotonic() > ends:
                raise
            time.sleep(0.5)
    conn.execute("SET default_transaction_read_only = on")
    return conn


class LeftBehind(RuntimeError):
    """A database that a run made is still there after it was dropped."""


def databases(start: str = "") -> set[str]:
    with read_only("postgres") as conn:
        found = {str(r["datname"]) for r in conn.execute("SELECT datname FROM pg_database")}
    return {name for name in found if name.startswith(start)}


def discard(names: Iterable[str]) -> None:
    """Every drop waits for a checkpoint, and drops that wait together share one."""
    wanted = set(names)
    if not wanted:
        return
    with ThreadPoolExecutor(min(24, len(wanted))) as pool:
        drops = [pool.submit(drop_database, ADMIN_URL, name) for name in sorted(wanted)]
    errors = [e for drop in drops if (e := drop.exception())]
    # Looked up again, because a drop passes over a database that lacks the stack's mark.
    if left := wanted & databases():
        raise LeftBehind(f"left behind: {', '.join(sorted(left))}") from next(iter(errors), None)
    if errors:
        raise errors[0]


def clear_away(stack: Stack, *more: str) -> None:
    """After `stop`: this private copy's databases, keys and logs. Never the shared ledger."""
    if not stack.prefix or stack.var.name != stack.prefix:
        raise ValueError("only a private copy may be cleared away")
    urls = stack.config.get("databases", {}).values()
    names = {*more, *(str(conninfo_to_dict(url)["dbname"]) for url in urls)} - {OPS}
    if TAG in os.environ:  # scripts/verify.py drops those of all its parts at its end
        names = {n for n in names if not n.startswith(os.environ[TAG])}
        discard(names)
        shutil.rmtree(stack.var, ignore_errors=True)
        return
    discard(names)
    stack.drop()


class _WiredStack(Stack):
    """The real stack, told that each service lives at its proxy."""

    def __init__(self, proxies: Mapping[str, Proxy], extra: PerCitizen, **kw: Any) -> None:
        super().__init__(**kw)
        self._proxies = proxies
        self._extra = extra

    def _configure(self) -> None:
        super()._configure()
        for part, proxy in self._proxies.items():
            proxy.forward_to(self.url(part))
        self.config["office"]["url"] = self._proxies["office"].url
        for citizen in CITIZENS:
            self.config["agents"][citizen]["url"] = self._proxies[citizen].url
        self.local_file.write_text(json.dumps(self.config, indent=2), "utf-8")

    def _env(self, role: str, **extra: str) -> dict[str, str]:
        more = self._extra(extra.get("TW_CITIZEN", ""))
        return super()._env(role, **extra) | dict(more)


class ApiFailure(Exception):
    def __init__(self, reply: httpx.Response) -> None:
        self.status = reply.status_code
        self.code = code_of(reply)
        super().__init__(self.code)
        self.where = f"{reply.request.method} {reply.request.url.path}"

    def __str__(self) -> str:
        return f"{self.where}: {self.status} {self.code}"


def code_of(reply: httpx.Response) -> str:
    try:
        return str(reply.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return "-"


class Client:
    def __init__(self, url: str, token: str | None) -> None:
        headers = {VERIFIER: "1"} | ({"Authorization": f"Bearer {token}"} if token else {})
        self._http = httpx.Client(base_url=url, headers=headers, timeout=60, trust_env=False)

    def raw(self, method: str, path: str, **kw: Any) -> httpx.Response:
        return self._http.request(method, path, **kw)

    def get(self, path: str, **kw: Any) -> Any:
        return self._ok(self.raw("GET", path, **kw))

    def post(self, path: str, body: Any = None, **kw: Any) -> Any:
        if body is not None:
            kw["json"] = body
        return self._ok(self.raw("POST", path, **kw))

    def close(self) -> None:
        self._http.close()

    @staticmethod
    def _ok(reply: httpx.Response) -> Any:
        if not reply.is_success:
            raise ApiFailure(reply)
        return reply.json()


class Agent(Client):
    """One citizen, holding the owner's token."""

    def __init__(self, world: World, citizen: str) -> None:
        config = world.stack.config["agents"][citizen]
        super().__init__(world.proxies[citizen].url, config["owner_token"])
        self.world = world
        self.citizen = citizen

    # --- papers and cases ----------------------------------------------------------------

    def add_papers(self, kinds: Sequence[DocKind] | None = None, of: str | None = None) -> int:
        person = PEOPLE[of or self.citizen]
        chosen = [p for p in person.papers if kinds is None or p.kind in kinds]
        for paper in chosen:
            self.add_paper(paper.kind, paper.filename, person.path(paper).read_bytes())
        return len(chosen)

    def add_paper(self, kind: DocKind, name: str, data: bytes) -> Json:
        found: Json = self.post("/papers", files={"file": (name, data)}, data={"kind": kind.value})
        return found

    def tell(self, text: str) -> str:
        return str(self.post("/tell", {"text": text})["case_id"])

    def case(self, case_id: str) -> Json:
        found: Json = self.get(f"/cases/{case_id}")
        return found

    def wait(self, case_id: str, *states: str, seconds: float = 45) -> Json:
        last: list[str] = []

        def look() -> Json | None:
            case = self.case(case_id)
            last[:] = [case["state"]]
            return case if case["state"] in states else None

        try:
            return until(look, " or ".join(states), seconds)
        except Timeout as late:
            raise Timeout(f"{self.citizen} {case_id}: {late}; it is {last}") from None

    def wait_event(self, case_id: str, code: str, seconds: float = 45, count: int = 1) -> Json:
        def look() -> Json | None:
            found = [e for e in self.case(case_id)["timeline"] if e["code"] == code]
            return found[count - 1] if len(found) >= count else None

        return until(look, f"{self.citizen} {case_id} event {code} x{count}", seconds)

    def codes(self, case_id: str) -> list[str]:
        return [e["code"] for e in self.case(case_id)["timeline"]]

    # --- approvals -----------------------------------------------------------------------

    def grant(self, approval: Mapping[str, Any]) -> Json:
        found: Json = self.post(
            f"/approvals/{approval['approval_id']}/grant",
            {"payload_hash": approval["payload_hash"]},
        )
        return found

    def approval(self, approval_id: str) -> Json:
        found: list[Json] = self.get("/approvals")
        return next(a for a in found if a["approval_id"] == approval_id)

    def pending(self, action: str) -> list[Json]:
        return [
            a for a in self.get("/approvals") if a["action"] == action and a["status"] == "PENDING"
        ]

    def approve(self, case_id: str) -> Json:
        """Approve what is on the card. If it changed under the person's hand, look again."""
        for _ in range(5):
            case = self.wait(case_id, "AWAITING_APPROVAL")
            try:
                return self.grant(case["approval"])
            except (ApiFailure, TypeError) as changed:
                if isinstance(changed, ApiFailure) and changed.code != "PAYLOAD_CHANGED":
                    raise
        raise Timeout(f"{self.citizen} {case_id}: the draft kept changing")

    def draft(self, text: str) -> Json:
        """Tell, and wait until the draft is ready for the person to look at."""
        return self.wait(self.tell(text), "AWAITING_APPROVAL")

    def file(self, text: str) -> Json:
        case = self.draft(text)
        self.grant(case["approval"])
        return self.wait(case["case_id"], "FILED")

    # --- skills --------------------------------------------------------------------------

    def skill(self, skill_id: str) -> Json | None:
        return next((s for s in self.get("/skills") if s["skill"]["skill_id"] == skill_id), None)

    def wait_skill(self, skill_id: str, *status: str, seconds: float = 30) -> Json:
        def look() -> Json | None:
            found = self.skill(skill_id)
            return found if found and found["status"] in status else None

        return until(look, f"{self.citizen} skill {' or '.join(status)}", seconds)

    def inject(self, raw: bytes) -> Json:
        found: Json = self.post("/lab/inject-skill", content=raw)
        return found

    # --- the worker ----------------------------------------------------------------------

    def worker_pid(self) -> int:
        return int(until(lambda: self.get("/lab/worker")["pid"], "a worker to report its pid"))

    def new_worker(self, old: int, seconds: float = 30) -> int:
        def look() -> int | None:
            pid = self.get("/lab/worker")["pid"]
            return int(pid) if pid and pid != old else None

        return until(look, f"{self.citizen}'s worker to be started again", seconds)


class Office(Client):
    """A member of the office's staff, by default the officer."""

    def draft(self, filing_id: str, lang: str = "hi-IN") -> Json:
        found: Json = self.post(f"/desk/filings/{filing_id}/draft", {"letter_lang": lang})
        return found

    def filing(self, filing_id: str) -> Json:
        found: Json = self.get(f"/desk/filings/{filing_id}")
        return found

    def decide(
        self, filing_id: str, outcome: str, letter: str, lang: str = "hi-IN", note: str = ""
    ) -> Json:
        body = {"outcome": outcome, "letter_text": letter, "letter_lang": lang}
        found: Json = self.post(
            f"/desk/filings/{filing_id}/decision", body | ({"internal_note": note} if note else {})
        )
        return found

    def follow_draft(self, filing_id: str, note: str = "", lang: str = "hi-IN") -> Json:
        """Decide as the office's own agent proposed, which is what a trusting officer does."""
        draft = self.draft(filing_id, lang)
        return self.decide(filing_id, draft["proposed_outcome"], draft["letter_text"], lang, note)

    def accept(self, filing_id: str) -> Json:
        return self.decide(filing_id, "ACCEPTED", "Accepted by the officer.", "en-IN")


@dataclass
class Extra:
    """A second worker for one citizen, started like the stack starts the first."""

    process: subprocess.Popen[bytes]
    pid: int

    def stop(self) -> None:
        self.process.kill()
        # In a Windows venv the launcher's child is the worker itself.
        with_child = Watched(self.pid) if _exists(self.pid) else None
        if with_child is not None:
            with_child.close()
            os.kill(self.pid, 9)
        self.process.wait(10)


def _exists(pid: int) -> bool:
    try:
        with Watched(pid) as one:
            return one.alive()
    except (ProcessLookupError, OSError):
        return False


class World:
    def __init__(
        self,
        name: str,
        *,
        brain: str = "rules",
        extra_env: PerCitizen = lambda _: {},
        shared_ledger: bool = False,
        web: bool = False,
        label: str = "",
    ) -> None:
        self.name = name
        self.brain = label or brain
        self.prefix = f"{os.environ.get(TAG, 'v')}{secrets.token_hex(3)}_{name}"
        self.tape = Tape()
        self.proxies = {part: Proxy(part, self.tape) for part in ("office", *CITIZENS)}
        # A copy with a model gets the shared ledger, except where nothing real can be spent.
        self._own_ledger = brain == "sarvam" and not shared_ledger
        self.stack = _WiredStack(
            self.proxies,
            extra_env,
            prefix=self.prefix,
            brain=brain,
            web=web,
            ops_database_url=self._ledger_url() if self._own_ledger else None,
        )
        self._extras: list[Extra] = []
        self._clients: list[Client] = []

    def _ledger_url(self) -> str:
        """Made by the stack's own code, but under this copy's name."""
        name, password = f"{self.prefix}_ops", secrets.token_urlsafe(24)
        ensure_database(ADMIN_URL, name, password)
        url = make_conninfo(ADMIN_URL, dbname=name, user=name, password=password)
        with psycopg.connect(url, row_factory=dict_row) as conn:
            db.migrate(conn, ROOT / "src" / "theworker" / "sarvam" / "schema.sql")
        parts = conninfo_to_dict(url)
        self.ledger_name = name
        return f"postgresql://{name}:{password}@{parts.get('host')}:{parts.get('port')}/{name}"

    def __enter__(self) -> Self:
        try:
            self.stack.start(timeout=150)
            self.agents = {c: self._keep(Agent(self, c)) for c in CITIZENS}
            tokens = self.stack.config["office"]["tokens"]
            url = self.proxies["office"].url
            self.officer = self._keep(Office(url, tokens["officer"]))
            self.clerk = self._keep(Office(url, tokens["clerk"]))
            self.public = {p: self._keep(Client(x.url, None)) for p, x in self.proxies.items()}
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        for crash in self.crashes():
            print(f"[{self.name}] {crash[:300]}", flush=True)
        for extra in self._extras:
            extra.stop()
        for client in self._clients:
            client.close()
        self.stack.stop()
        for proxy in self.proxies.values():
            proxy.close()
        clear_away(self.stack, *([self.ledger_name] if self._own_ledger else []))

    def _keep[C: Client](self, client: C) -> C:
        self._clients.append(client)
        return client

    # --- people --------------------------------------------------------------------------

    @property
    def asha(self) -> Agent:
        return self.agents["asha"]

    @property
    def ravi(self) -> Agent:
        return self.agents["ravi"]

    @property
    def meena(self) -> Agent:
        return self.agents["meena"]

    def as_agent(self, citizen: str) -> Client:
        """The office's API with the token of a citizen's agent."""
        token = self.stack.config["office"]["tokens"]["agents"][citizen]
        return self._keep(Client(self.proxies["office"].url, token))

    # --- the lab -------------------------------------------------------------------------

    def advance(self, seconds: float) -> None:
        """Everybody's calendar moves together, as real days do. The office's goes first, or it
        would stamp what a quick agent sends with the day before."""
        body = {"advance_seconds": int(seconds)}
        for who in (self.officer, *self.agents.values()):
            who.post("/lab/clock", body)

    def fault(self, name: str, times: int = 1) -> None:
        self.officer.post("/lab/fault", {"fault": name, "times": times})

    def second_worker(self, citizen: str) -> Extra:
        """`TW_*` settings and code are those of the first; only the process is new."""
        agent = self.agents[citizen]
        old = agent.worker_pid()
        child = self.stack._children[f"{citizen}-worker"]
        log = child.log.with_name(f"{citizen}-worker-2.log")
        with log.open("ab") as out:
            process = subprocess.Popen(
                [sys.executable, "-m", "theworker.agent.worker"],
                env=child.env,
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
            )
        extra = Extra(process, agent.new_worker(old))
        self._extras.append(extra)
        return extra

    # --- looking, never touching ---------------------------------------------------------

    def database(self, part: str) -> str:
        """`office`, `agent_asha`, ... or `ops`, by the name it has in this copy."""
        if part == "ops" and self._own_ledger:
            return self.ledger_name
        name = conninfo_to_dict(self.stack.config["databases"][part])["dbname"]
        return str(name)

    def rows(self, part: str, query: str, args: Sequence[Any] = ()) -> list[Row]:
        with self._reader(part) as conn:
            return conn.execute(query.encode(), args).fetchall()

    def one(self, part: str, query: str, args: Sequence[Any] = ()) -> Any:
        """The single value of a query that returns one row and one column."""
        [row] = self.rows(part, query, args)
        [value] = row.values()
        return value

    def dump(self, part: str) -> dict[str, str]:
        """Every row of every table as text, by table."""
        found: dict[str, str] = {}
        with self._reader(part) as conn:
            tables = conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"
            ).fetchall()
            for table in tables:
                name = table["tablename"]
                rows = conn.execute(
                    sql.SQL("SELECT t::text AS line FROM {} t").format(sql.Identifier(name))
                ).fetchall()
                found[name] = "\n".join(r["line"] for r in rows)
        return found

    def _reader(self, part: str) -> psycopg.Connection[Row]:
        return read_only(self.database(part))

    def logs(self) -> dict[str, str]:
        folder: Path = self.stack.var / "log"
        return {p.name: p.read_text("utf-8", "replace") for p in sorted(folder.glob("*.log"))}

    def crashes(self) -> list[str]:
        """The last line of every traceback in a log: a part that fell over by itself."""
        found = []
        for name, text in self.logs().items():
            for block in text.split("Traceback (most recent call last):")[1:]:
                ends = [x for x in block.splitlines() if x and not x.startswith((" ", "\t"))]
                found.append(f"{name}: {ends[0] if ends else 'traceback without an end'}")
        return sorted(set(found))

    def filings_of(self, citizen: str) -> int:
        """Filings and amendments, counted in the office's own table."""
        count = "SELECT count(*) FROM filings WHERE citizen = %s"
        return int(self.one("office", count, (citizen,)))

    def reminders_of(self, citizen: str) -> int:
        count = "SELECT count(*) FROM sends WHERE citizen = %s AND kind = 'REMIND'"
        return int(self.one("office", count, (citizen,)))
