"""A real office process, real Postgres databases, and an agent whose worker runs either in this
process (for logic) or as processes of its own (for kills and races)."""

from __future__ import annotations

import io
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any

import httpx
import psycopg
import pytest
import uvicorn
from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from reportlab.pdfgen.canvas import Canvas  # type: ignore[import-untyped]

from theworker.agent import api, store, worker
from theworker.agent.brain import Brain, RulesBrain
from theworker.agent.settings import Peer, Settings
from theworker.agent.wire import Wire
from theworker.common import clock, db
from theworker.common.signing import Keypair
from theworker.demo.people import PEOPLE

ROOT = Path(__file__).resolve().parents[2]
ADMIN_URL = os.environ.get(
    "TW_ADMIN_URL", "postgresql://postgres:local-dev-only@127.0.0.1:5544/postgres"
)
CITIZENS = [f"citizen{i}" for i in range(200)]
Json = dict[str, Any]
# For tests that wait for a dead worker's lease to run out.
QUICK = {"http_timeout": 1.5, "lease_seconds": 5.0}


def _make_database(schema: Path | None) -> str:
    name = f"tw_test_{secrets.token_hex(6)}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = make_conninfo(ADMIN_URL, dbname=name)
    if schema is not None:
        _migrate(url, schema)
    return url


def _migrate(url: str, schema: Path) -> None:
    with psycopg.connect(url, row_factory=dict_row) as conn:
        db.migrate(conn, schema)


def _drop_database(url: str) -> None:
    name = str(conninfo_to_dict(url)["dbname"])
    assert name.startswith("tw_test_")
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def together[K, T](keys: Sequence[K], make: Callable[[K], T]) -> dict[K, T]:
    """Each agent has its own database schema and connections, so they can be set up at once."""
    with ThreadPoolExecutor(len(keys)) as pool:
        return dict(zip(keys, pool.map(make, keys), strict=True))


def wait_for[T](look: Callable[[], T], seconds: float = 30.0) -> T:
    """The first truthy answer."""
    end = time.monotonic() + seconds
    while True:
        found = look()
        if found:
            return found
        if time.monotonic() > end:
            raise AssertionError("waited too long")
        time.sleep(0.05)


# --- the office --------------------------------------------------------------------------


@dataclass
class Office:
    url: str
    database_url: str
    public_key: str
    officer: str
    agents: dict[str, str]
    free: list[str] = field(default_factory=lambda: list(CITIZENS))
    client: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=30))

    def post(self, path: str, body: Any = None) -> Any:
        reply = self.client.post(
            self.url + path, json=body, headers={"Authorization": f"Bearer {self.officer}"}
        )
        reply.raise_for_status()
        return reply.json()

    def decide(self, filing_id: str, outcome: str | None = None, letter: str | None = None) -> Json:
        """With no arguments, the officer signs what the office's own agent drafted."""
        drafted = self.post(f"/desk/filings/{filing_id}/draft")
        body = {
            "outcome": outcome or drafted["proposed_outcome"],
            "letter_text": letter or drafted["letter_text"],
            "letter_lang": "en-IN" if letter else drafted["letter_lang"],
        }
        return dict(self.post(f"/desk/filings/{filing_id}/decision", body))

    def change_rule(self, text: str | None = None) -> Json:
        """Publish the next edition of the exam form. The default text is the prepared one."""
        edition = self.client.get(self.url + "/public/checklists/EXAM_FORM").json()["edition"]
        body = {
            "task": "EXAM_FORM",
            "new_edition": edition[:-1] + chr(ord(edition[-1]) + 1),
            "text_en": text
            or "SIMULATED NOTICE. Every candidate who claims the fee concession must attach an"
            " income certificate issued on or after 2026-04-01.",
            "text_hi": "सिमुलेटेड सूचना (नमूना)।"
            + (
                ""
                if text
                else " शुल्क में छूट माँगने वाले हर परीक्षार्थी को 2026-04-01 को या उसके बाद जारी"
                " आय प्रमाण पत्र लगाना होगा।"
            ),
            "respond_by": "2027-06-30T00:00:00Z",
        }
        return dict(self.post("/desk/notices", body))

    def fault(self, name: str, times: int = 1) -> None:
        self.post("/lab/fault", {"fault": name, "times": times})

    def records(self, citizen: str) -> list[Json]:
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            return conn.execute(
                "SELECT * FROM sends WHERE citizen = %s ORDER BY received_at", (citizen,)
            ).fetchall()


def _run_office(folder: Path) -> Iterator[Office]:
    database_url = _make_database(ROOT / "src/theworker/office/schema.sql")
    key, port = Keypair.generate(), _free_port()
    office = Office(
        f"http://127.0.0.1:{port}",
        database_url,
        key.public_key,
        secrets.token_urlsafe(16),
        {c: secrets.token_urlsafe(16) for c in CITIZENS},
    )
    local = folder / "local.json"
    tokens = {"officer": office.officer, "clerk": "clerk-token", "agents": office.agents}
    local.write_text(json.dumps({"office": {"secret_key": key.secret(), "tokens": tokens}}))
    env = os.environ | {"TW_LOCAL": str(local), "TW_DATABASE_URL": database_url, "TW_LAB": "1"}
    target = "theworker.office.app:app_from_env"
    with (folder / "office.log").open("wb") as out:
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", target, "--factory", "--port", str(port)],
            env=env,
            stdout=out,
            stderr=out,
        )
    try:
        wait_for(lambda: _up(office))
        yield office
    finally:
        proc.kill()
        proc.wait(10)
        _drop_database(database_url)


def _up(office: Office) -> bool:
    try:
        return office.client.get(office.url + "/public/info").status_code == 200
    except httpx.HTTPError:
        return False


@pytest.fixture(scope="session")
def office(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Office]:
    yield from _run_office(tmp_path_factory.mktemp("office"))


@pytest.fixture(scope="module")
def rules_office(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Office]:
    """For tests that change a rule, which every citizen of an office sees."""
    yield from _run_office(tmp_path_factory.mktemp("rules-office"))


@pytest.fixture
def faultless(office: Office) -> Iterator[Office]:
    yield office
    office.fault("NONE")


# --- the agent ---------------------------------------------------------------------------


@dataclass
class Agent:
    settings: Settings
    office: Office
    pool: db.Pool
    brain: Brain
    wire: Wire
    http: TestClient
    log: Path
    procs: list[subprocess.Popen[bytes]] = field(default_factory=list)

    @property
    def citizen(self) -> str:
        return self.settings.citizen

    def call(self, method: str, path: str, status: int = 0, **kwargs: Any) -> Any:
        reply = self.http.request(method, path, **kwargs)
        assert reply.status_code == status or (not status and reply.is_success), reply.text
        return reply.json()

    def get(self, path: str) -> Any:
        return self.call("GET", path)

    def post(self, path: str, body: Any = None, status: int = 0) -> Any:
        return self.call("POST", path, status, json=body)

    def code(self, path: str, body: Any, status: int) -> str:
        """The error code of a call that must fail."""
        return str(self.post(path, body, status)["error"]["code"])

    # -- the person ---------------------------------------------------------------------

    def add_paper(self, kind: str, data: bytes, status: int = 0) -> Any:
        return self.call(
            "POST", "/papers", status, files={"file": ("p", data)}, data={"kind": kind}
        )

    def add_papers_of(self, person: str, *kinds: str) -> None:
        who = PEOPLE[person]
        for paper in who.papers:
            if not kinds or paper.kind in kinds:
                self.add_paper(paper.kind, who.path(paper).read_bytes())

    def tell(self, text: str) -> str:
        return str(self.post("/tell", {"text": text})["case_id"])

    def case(self, case_id: str) -> Json:
        return dict(self.get(f"/cases/{case_id}"))

    def codes(self, case_id: str) -> list[str]:
        return [e["code"] for e in self.case(case_id)["timeline"]]

    def event(self, case_id: str, code: str) -> Json:
        return dict(next(e["data"] for e in self.case(case_id)["timeline"] if e["code"] == code))

    def grant(self, case_id: str) -> Json:
        approval = self.case(case_id)["approval"]
        assert approval is not None, self.case(case_id)["state"]
        return self.approve(approval)

    def approve(self, approval: Json, status: int = 0) -> Json:
        body = {"payload_hash": approval["payload_hash"]}
        return dict(self.post(f"/approvals/{approval['approval_id']}/grant", body, status))

    def pending(self, action: str) -> list[Json]:
        rows = self.get("/approvals")
        return [a for a in rows if a["action"] == action and a["status"] == "PENDING"]

    def move(self, case_id: str, move: Json) -> None:
        self.post(f"/cases/{case_id}/moves", {"move": move})

    def ask_for(self, case_id: str, name: str) -> None:
        """Bring the case to a question about one field."""
        self.move(case_id, {"move": "ASK_USER", "field": name})

    def answer(self, case_id: str, value: Any, status: int = 0) -> Any:
        question = self.case(case_id)["questions"][0]
        body = {"question_id": question["question_id"], "value": value}
        return self.post(f"/cases/{case_id}/answers", body, status)

    # -- time and work --------------------------------------------------------------------

    def advance(self, **time_: float) -> None:
        self.post("/lab/clock", {"advance_seconds": int(timedelta(**time_).total_seconds())})

    def drain(self) -> None:
        """Run the worker's own loop body here until only future work is left."""
        end = time.monotonic() + 60  # only a guard against a hang; a busy machine is slow
        while time.monotonic() < end:
            self.run(
                "UPDATE timers SET due_at = '2000-01-01Z' WHERE status = 'PENDING'"
                " AND kind IN ('POLL', 'NOTICES')"
            )
            while self.once() and time.monotonic() < end:
                pass
            assert not self.rows("SELECT * FROM timers WHERE failures > 0"), "a step crashed"
            if not self.busy():
                return
            time.sleep(0.02)
        raise AssertionError("the agent never settled\n" + self.what_is_left())

    def what_is_left(self) -> str:
        shown = {
            "clock": "SELECT now() + make_interval(secs => offset_seconds) AS now FROM lab_clock",
            "cases": "SELECT case_id, state, next_action FROM cases",
            "sends": "SELECT case_id, kind, state FROM sends",
            "timers": "SELECT kind, resource, due_at, failures, data FROM timers"
            " WHERE status = 'PENDING' ORDER BY due_at",
            "leases": "SELECT resource, fence, until, clock_timestamp() AS now FROM leases",
            "events": "SELECT at, code FROM events ORDER BY seq DESC LIMIT 15",
        }
        return "\n".join(f"{k}: {row}" for k, query in shown.items() for row in self.rows(query))

    def busy(self) -> bool:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT count(*) AS n FROM timers WHERE status = 'PENDING'"
                " AND split_part(kind, ':', 1)"
                " NOT IN ('POLL', 'NOTICES', 'FOLLOW_UP', 'EXPIRY', 'MIRROR', 'CALL')"
            ).fetchone()
            due = conn.execute(
                "SELECT count(*) AS n FROM timers, lab_clock WHERE status = 'PENDING'"
                " AND split_part(kind, ':', 1) IN ('FOLLOW_UP', 'EXPIRY', 'MIRROR', 'CALL')"
                " AND due_at <= now() + make_interval(secs => offset_seconds)"
            ).fetchone()
        assert row is not None
        assert due is not None
        return bool(row["n"] or due["n"])

    def once(self) -> bool:
        return worker.run_once(self.settings, self.pool, self.brain, self.wire, "test")

    def rows(self, query: str, *args: Any) -> list[Json]:
        with self.pool.connection() as conn:
            return list(conn.execute(query, args).fetchall())

    def run(self, query: str, *args: Any) -> None:
        with self.pool.connection() as conn:
            conn.execute(query, args)

    # -- processes --------------------------------------------------------------------------

    def env(self) -> dict[str, str]:
        s = self.settings
        return os.environ | {
            "TW_DATABASE_URL": s.database_url,
            "TW_CITIZEN": s.citizen,
            "TW_OWNER_TOKEN": s.owner_token,
            "TW_SIGNING_SECRET": s.key.secret(),
            "TW_OFFICE_URL": s.office_url,
            "TW_OFFICE_TOKEN": s.office_token,
            "TW_OFFICE_PUBLIC_KEY": s.office_public_key,
            "TW_PEERS": json.dumps(
                {n: {"url": p.url, "public_key": p.public_key} for n, p in s.peers.items()}
            ),
            "TW_BRAIN": "rules",
            "TW_LAB": "1",
            "TW_HTTP_TIMEOUT": str(s.http_timeout),
            "TW_LEASE_SECONDS": str(s.lease_seconds),
            "TW_POLL_SECONDS": str(s.poll_seconds),
            "TW_RETRY_SECONDS": str(s.retry_seconds),
            "PYTHONUTF8": "1",
        }

    def start_worker(self) -> subprocess.Popen[bytes]:
        with self.log.open("ab") as out:
            proc = subprocess.Popen(
                [sys.executable, "-m", "theworker.agent.worker"],
                env=self.env(),
                stdout=out,
                stderr=out,
            )
        self.procs.append(proc)
        return proc

    def wait_state(self, case_id: str, *states: str) -> Json:
        def look() -> Json | None:
            case = self.case(case_id)
            return case if case["state"] in states else None

        try:
            return wait_for(look) or {}
        except AssertionError:
            log = self.log.read_text("utf-8")[-3000:] if self.log.exists() else ""
            raise AssertionError(f"{self.case(case_id)['state']}, not {states}\n{log}") from None


AgentMaker = Callable[..., Agent]


@pytest.fixture(scope="session")
def agents_database() -> Iterator[str]:
    """Dropping a database is slow, so agents under test share one and get a schema each."""
    url = _make_database(None)
    yield url
    _drop_database(url)


def _make_schema(database: str) -> str:
    name = f"agent_{secrets.token_hex(6)}"
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
    url = make_conninfo(database, options=f"-c search_path={name}")
    _migrate(url, ROOT / "src/theworker/agent/schema.sql")
    return url


@pytest.fixture
def make_agent(tmp_path: Path, office: Office, agents_database: str) -> Iterator[AgentMaker]:
    made: list[Agent] = []

    def make(
        at: Office | None = None,
        *,
        brain: Brain | None = None,
        peers: dict[str, Peer] | None = None,
        **changes: Any,
    ) -> Agent:
        where = at or office
        citizen = where.free.pop()
        settings = Settings(
            database_url=_make_schema(agents_database),
            citizen=citizen,
            owner_token=secrets.token_urlsafe(16),
            key=Keypair.generate(),
            office_url=where.url,
            office_token=where.agents[citizen],
            office_public_key=where.public_key,
            peers=peers or {},
            lab=True,
            poll_seconds=0.2,
            retry_seconds=0.1,
        )
        settings = replace(settings, **changes)
        pool = db.pool(settings.database_url)
        brain = brain or RulesBrain()
        app = api.create_app(settings, pool, brain)
        http = TestClient(app, headers={"Authorization": f"Bearer {settings.owner_token}"})
        log = tmp_path / f"{citizen}-worker.log"
        agent = Agent(settings, where, pool, brain, Wire(settings), http, log)
        with pool.connection() as conn:
            store.wake(conn, "notices", "NOTICES", clock.now(conn))
        made.append(agent)
        return agent

    yield make
    for agent in made:
        for proc in agent.procs:
            proc.kill()
            proc.wait(10)
        agent.wire.close()
        agent.pool.close(timeout=0.1)


@pytest.fixture
def agent(make_agent: AgentMaker) -> Agent:
    return make_agent()


@pytest.fixture
def exam_agent(make_agent: AgentMaker, rules_office: Office) -> Agent:
    # Another test's rule would already apply to a first filing here. Start from one without any.
    rules_office.change_rule("SIMULATED NOTICE. The board has a new edition of the form.")
    return make_agent(rules_office)


@pytest.fixture
def serve() -> Iterator[Callable[[FastAPI], str]]:
    """Puts an app on a real port, for agents that talk to each other."""
    running: list[tuple[uvicorn.Server, threading.Thread]] = []

    def start(app: FastAPI) -> str:
        port = _free_port()
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", lifespan="off")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        running.append((server, thread))
        wait_for(lambda: server.started)
        return f"http://127.0.0.1:{port}"

    yield start
    for server, thread in running:
        server.should_exit = True
        thread.join(10)


@dataclass
class Tamperer:
    """Sits between an agent and the real office, and may change what the office answers."""

    office: Office
    url: str = ""
    rewrite: Callable[[str, Any], Any] = lambda _path, body: body

    def app(self) -> FastAPI:
        app = FastAPI()

        @app.api_route("/{path:path}", methods=["GET", "POST"])
        def forward(path: str, request: Request, body: Annotated[bytes, Depends(_raw)]) -> Response:
            kept = ("authorization", "content-type", "idempotency-key")
            reply = self.office.client.request(
                request.method,
                f"{self.office.url}/{path}",
                params=dict(request.query_params),
                content=body,
                headers={k: v for k, v in request.headers.items() if k in kept},
            )
            if request.method == "GET" and reply.status_code == 200:
                return JSONResponse(self.rewrite(path, reply.json()))
            return Response(reply.content, reply.status_code, media_type="application/json")

        return app


async def _raw(request: Request) -> bytes:
    return await request.body()


@pytest.fixture
def tamperer(office: Office, serve: Callable[[FastAPI], str]) -> Tamperer:
    made = Tamperer(office)
    made.url = serve(made.app())
    return made


def pdf(lines: Sequence[str]) -> bytes:
    """A paper with a text layer. Latin only, which is all that the built-in font can draw."""
    out = io.BytesIO()
    canvas = Canvas(out)
    for i, line in enumerate(["SIMULATED - not a real document", *lines]):
        canvas.drawString(40, 800 - 20 * i, line)
    canvas.save()
    return out.getvalue()
