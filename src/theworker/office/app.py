"""The simulated office. Filings, a desk for its staff, and a lab for tests.

Everything it says is marked simulated: an `X-Simulated` header on every response, the
`simulated` field of the wire types, and a line at the top of every letter.

No postponed annotations here: FastAPI could not resolve the dependency aliases local to
`create_app`.
"""

import hashlib
import hmac
import json
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import rfc8785
from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from theworker.common import canonical, clock, db, errors, ids, pii
from theworker.common.errors import ApiError
from theworker.common.signing import Keypair
from theworker.contracts import (
    DESK_FOR_TASK,
    Ack,
    Checklist,
    Decision,
    FilingPayload,
    FilingStatus,
    FilingView,
    Notice,
    Outcome,
    SendKind,
    SignedDecision,
    SignedNotice,
    Task,
)
from theworker.office import draft as drafting

_MAX_KEY = 200


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Empty(_Body):
    pass


class DraftIn(_Body):
    letter_lang: drafting.Lang = "hi-IN"


class DecisionIn(_Body):
    outcome: Outcome
    letter_text: Annotated[str, Field(min_length=1, max_length=5000)]
    letter_lang: drafting.Lang
    internal_note: Annotated[str, Field(max_length=2000)] | None = None


class NoticeIn(_Body):
    task: Task
    new_edition: Annotated[str, Field(pattern=r"^[0-9]{4}-[A-Z]$")]
    text_en: Annotated[str, Field(min_length=1, max_length=5000)]
    text_hi: Annotated[str, Field(min_length=1, max_length=5000)]
    respond_by: AwareDatetime


class ClockIn(_Body):
    advance_seconds: Annotated[int, Field(ge=0, le=315_360_000)]


class FaultIn(_Body):
    fault: Literal["NONE", "DROP_REPLY_AFTER_COMMIT", "LOOKUP_500"]
    times: Annotated[int, Field(ge=0, le=1000)] = 1


class Principal(BaseModel):
    role: Literal["agent", "clerk", "officer"]
    citizen: str = ""


class _Simulated:
    """A plain ASGI wrapper, so that the lab can still cut a reply off half way."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def marked(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Simulated"] = "true"
            await send(message)

        await self.app(scope, receive, marked if scope["type"] == "http" else send)


class _LostReply(Response):
    """Promises one byte and never sends it, so the server drops the connection."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = [(b"content-length", b"1")]
        await send({"type": "http.response.start", "status": 201, "headers": headers})


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _refuse_pii(*texts: str) -> None:
    if any(pii.scan(t) for t in texts):
        raise ApiError(422, "PII_REFUSED", "Aadhaar-like numbers and OTPs are not accepted")


def _one(row: db.Row | None) -> db.Row:
    """For rows that must exist: their absence is a bug, not a client's mistake."""
    if row is None:
        raise RuntimeError("expected a row")
    return row


def create_app(
    database_url: str,
    *,
    key: Keypair,
    officer_token: str,
    clerk_token: str,
    agent_tokens: Mapping[str, str],
    lab: bool = False,
) -> FastAPI:
    """The database must already hold `office/schema.sql`."""
    pool = db.pool(database_url)
    principals = [
        (Principal(role="officer"), _digest(officer_token)),
        (Principal(role="clerk"), _digest(clerk_token)),
        *((Principal(role="agent", citizen=c), _digest(t)) for c, t in agent_tokens.items()),
    ]

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        pool.close()

    app = FastAPI(title="Simulated office", lifespan=lifespan)
    errors.install(app)
    app.add_middleware(_Simulated)

    @app.exception_handler(RequestValidationError)
    def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Where it went wrong, never the value: that may be private.
        where = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        body = {"error": {"code": "INVALID_REQUEST", "message": "; ".join(where)}}
        return JSONResponse(body, status_code=422)

    @app.exception_handler(HTTPException)
    def _http(_: Request, exc: HTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        body = {"error": {"code": code, "message": str(exc.detail)}}
        return JSONResponse(body, status_code=exc.status_code)

    # --- who is asking ---------------------------------------------------------------------

    def principal(authorization: Annotated[str, Header()] = "") -> Principal:
        scheme, _, token = authorization.partition(" ")
        digest = _digest(token)
        found = None
        for who, stored in principals:
            if hmac.compare_digest(digest, stored):
                found = who
        if scheme.lower() != "bearer" or found is None:
            raise ApiError(401, "UNAUTHORIZED", "a valid bearer token is required")
        return found

    Who = Annotated[Principal, Depends(principal)]

    def citizen(who: Who) -> str:
        if who.role != "agent":
            raise ApiError(403, "FORBIDDEN", "only a citizen's agent may do this")
        return who.citizen

    def staff(who: Who) -> Principal:
        if who.role == "agent":
            raise ApiError(403, "FORBIDDEN", "desk routes are for office staff")
        return who

    def officer(who: Who) -> Principal:
        if who.role != "officer":
            raise ApiError(403, "FORBIDDEN", "only an officer may do this")
        return who

    Citizen = Annotated[str, Depends(citizen)]

    def idempotency_key(
        value: Annotated[str, Header(alias="Idempotency-Key")] = "",
    ) -> str:
        if not 0 < len(value) <= _MAX_KEY:
            raise ApiError(400, "IDEMPOTENCY_KEY_REQUIRED", "send an Idempotency-Key header")
        return value

    Key = Annotated[str, Depends(idempotency_key)]

    # --- shared reads ----------------------------------------------------------------------

    def take_fault(name: str) -> bool:
        if not lab:
            return False
        with pool.connection() as conn:
            row = conn.execute(
                "UPDATE fault SET times = times - 1 WHERE name = %s AND times > 0 RETURNING 1",
                (name,),
            ).fetchone()
        return row is not None

    def edition_of(conn: db.Conn, task: Task, lock: bool = False) -> str:
        query = "SELECT edition FROM editions WHERE task = %s"
        row = conn.execute(query + (" FOR UPDATE" if lock else ""), (task,)).fetchone()
        return str(_one(row)["edition"])

    def ack_of(row: db.Row) -> Ack:
        return Ack(
            filing_id=row["filing_id"],
            idempotency_key=row["idempotency_key"],
            payload_hash=row["payload_hash"],
            received_at=row["received_at"],
        )

    def filing_row(conn: db.Conn, filing_id: str, lock: bool = False) -> db.Row:
        query = "SELECT * FROM filings WHERE filing_id = %s"
        row = conn.execute(query + (" FOR UPDATE" if lock else ""), (filing_id,)).fetchone()
        if row is None:
            raise ApiError(404, "NOT_FOUND", "no such filing")
        return row

    def own_filing(conn: db.Conn, filing_id: str, who: str) -> db.Row:
        row = filing_row(conn, filing_id)
        if row["citizen"] != who:
            # The same answer as for a filing that does not exist.
            raise ApiError(404, "NOT_FOUND", "no such filing")
        return row

    # --- citizen routes --------------------------------------------------------------------

    def receive_send(
        kind: SendKind,
        who: str,
        key_: str,
        payload: FilingPayload | None,
        target: str | None,
        response: Response,
    ) -> Ack | Response:
        body: Any = payload if payload is not None else {}
        try:
            payload_hash = canonical.sha256_hex(body)
        except rfc8785.CanonicalizationError:
            # An integer beyond 2^53 has no canonical form, so nothing could be signed over it.
            raise ApiError(422, "INVALID_REQUEST", "a number is out of range") from None
        if payload is not None:
            _refuse_pii(*(v for v in payload.fields.values() if isinstance(v, str)))
        with pool.connection() as conn:
            if target is not None:
                own_filing(conn, target, who)
            filing_id = target if payload is None else ids.new("fl")
            now = clock.now(conn)
            # The unique key settles a race: the loser waits for the winner to commit.
            row = conn.execute(
                "INSERT INTO sends (citizen, idempotency_key, kind, payload_hash, filing_id,"
                " target_id, received_at) VALUES (%s, %s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (citizen, idempotency_key) DO NOTHING RETURNING *",
                (who, key_, kind, payload_hash, filing_id, target, now),
            ).fetchone()
            new = row is not None
            if row is None:
                row = _one(
                    conn.execute(
                        "SELECT * FROM sends WHERE citizen = %s AND idempotency_key = %s",
                        (who, key_),
                    ).fetchone()
                )
                if (row["kind"], row["payload_hash"], row["target_id"]) != (
                    kind,
                    payload_hash,
                    target,
                ):
                    raise ApiError(409, "KEY_REUSED", "this key was used for something else")
            elif payload is not None:
                if target is not None:
                    # Locked against a decision made at the same moment. Only a new send is
                    # checked: a repeat of an earlier amendment still gets its acknowledgement.
                    amended = filing_row(conn, target, lock=True)
                    if amended["status"] != FilingStatus.RECEIVED:
                        raise ApiError(409, "ALREADY_DECIDED", "a decided filing cannot change")
                    if payload.task != amended["task"]:
                        raise ApiError(
                            422, "WRONG_TASK", "an amendment keeps the task of its filing"
                        )
                conn.execute(
                    "INSERT INTO filings (filing_id, citizen, idempotency_key, payload_hash, task,"
                    " payload, amends, received_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        filing_id,
                        who,
                        key_,
                        payload_hash,
                        payload.task,
                        Jsonb(payload.model_dump(mode="json")),
                        target,
                        now,
                    ),
                )
            ack = ack_of(row)
        if take_fault("DROP_REPLY_AFTER_COMMIT"):
            return _LostReply()
        response.status_code = 201 if new else 200
        return ack

    @app.post("/filings", status_code=201, response_model=Ack)
    def file(payload: FilingPayload, who: Citizen, key_: Key, response: Response) -> Any:
        return receive_send(SendKind.FILE, who, key_, payload, None, response)

    @app.post("/filings/{filing_id}/amendments", status_code=201, response_model=Ack)
    def amend(
        filing_id: str, payload: FilingPayload, who: Citizen, key_: Key, response: Response
    ) -> Any:
        return receive_send(SendKind.AMEND, who, key_, payload, filing_id, response)

    @app.post("/filings/{filing_id}/reminders", status_code=201, response_model=Ack)
    def remind(filing_id: str, _: Empty, who: Citizen, key_: Key, response: Response) -> Any:
        return receive_send(SendKind.REMIND, who, key_, None, filing_id, response)

    @app.get("/sends/{key_}")
    def lookup(key_: str, who: Citizen) -> Ack:
        if take_fault("LOOKUP_500"):
            raise ApiError(500, "LAB_FAULT", "the lookup failed (lab)")
        with pool.connection() as conn:
            row = conn.execute(
                "SELECT * FROM sends WHERE citizen = %s AND idempotency_key = %s", (who, key_)
            ).fetchone()
        if row is None:
            raise ApiError(404, "NOT_FOUND", "no send with this key")
        return ack_of(row)

    @app.get("/filings/{filing_id}")
    def view(filing_id: str, who: Citizen) -> FilingView:
        with pool.connection() as conn:
            row = own_filing(conn, filing_id, who)
            decided = conn.execute(
                "SELECT signed FROM decisions WHERE filing_id = %s", (filing_id,)
            ).fetchone()
        return FilingView(
            filing_id=filing_id,
            idempotency_key=row["idempotency_key"],
            payload_hash=row["payload_hash"],
            status=FilingStatus(row["status"]),
            decision=SignedDecision.model_validate(decided["signed"]) if decided else None,
        )

    # --- public ----------------------------------------------------------------------------

    @app.get("/public/info")
    def info() -> dict[str, Any]:
        return {"name": "Simulated office", "simulated": True, "public_key": key.public_key}

    @app.get("/public/checklists/{task}")
    def checklist(task: Task) -> Checklist:
        with pool.connection() as conn:
            return drafting.checklist(task, edition_of(conn, task))

    @app.get("/public/notices")
    def notices(task: Task | None = None) -> list[SignedNotice]:
        with pool.connection() as conn:
            rows = conn.execute(
                "SELECT signed FROM notices WHERE %(t)s::text IS NULL OR task = %(t)s"
                " ORDER BY published_at, notice_id",
                {"t": task},
            ).fetchall()
        return [SignedNotice.model_validate(r["signed"]) for r in rows]

    # --- desk ------------------------------------------------------------------------------

    desk = APIRouter(prefix="/desk", dependencies=[Depends(staff)])

    def superseded_by(conn: db.Conn, filing_id: str) -> str | None:
        row = conn.execute(
            "SELECT filing_id FROM filings WHERE amends = %s ORDER BY received_at DESC LIMIT 1",
            (filing_id,),
        ).fetchone()
        return str(row["filing_id"]) if row else None

    def undecided(conn: db.Conn, filing_id: str) -> db.Row:
        row = filing_row(conn, filing_id, lock=True)
        if row["status"] != FilingStatus.RECEIVED:
            raise ApiError(409, "ALREADY_DECIDED", "this filing has a decision")
        if superseded_by(conn, filing_id):
            raise ApiError(409, "SUPERSEDED", "an amendment replaced this filing")
        return row

    @desk.get("/queue")
    def queue() -> list[dict[str, Any]]:
        with pool.connection() as conn:
            rows = conn.execute(
                "SELECT f.filing_id, f.citizen, f.task, f.received_at, f.status, f.amends,"
                " (SELECT count(*) FROM sends s WHERE s.kind = 'REMIND'"
                "   AND s.filing_id = f.filing_id) AS reminders,"
                " EXISTS (SELECT 1 FROM drafts d WHERE d.filing_id = f.filing_id) AS drafted"
                " FROM filings f WHERE f.status = 'RECEIVED'"
                " AND NOT EXISTS (SELECT 1 FROM filings a WHERE a.amends = f.filing_id)"
                " ORDER BY f.received_at, f.filing_id"
            ).fetchall()
        return [{**r, "simulated": True} for r in rows]

    @desk.get("/filings/{filing_id}")
    def desk_view(filing_id: str) -> dict[str, Any]:
        with pool.connection() as conn:
            row = filing_row(conn, filing_id)
            latest = conn.execute(
                "SELECT draft_id, proposed_outcome, letter_text, letter_lang, reasons, drafted_by"
                " FROM drafts WHERE filing_id = %s ORDER BY created_at DESC LIMIT 1",
                (filing_id,),
            ).fetchone()
            decided = conn.execute(
                "SELECT signed, internal_note FROM decisions WHERE filing_id = %s", (filing_id,)
            ).fetchone()
            newer = superseded_by(conn, filing_id)
        return {
            **{
                k: row[k]
                for k in (
                    "filing_id",
                    "citizen",
                    "task",
                    "status",
                    "payload",
                    "payload_hash",
                    "amends",
                    "received_at",
                )
            },
            "superseded_by": newer,
            "draft": latest,
            "decision": decided["signed"] if decided else None,
            "internal_note": decided["internal_note"] if decided else None,
            "simulated": True,
        }

    @desk.post("/filings/{filing_id}/draft")
    def make_draft(filing_id: str, body: DraftIn | None = None) -> dict[str, Any]:
        lang = (body or DraftIn()).letter_lang
        with pool.connection() as conn:
            row = undecided(conn, filing_id)
            payload = FilingPayload.model_validate(row["payload"])
            result = drafting.draft(payload, edition_of(conn, payload.task), lang)
            draft_id = ids.new("dr")
            conn.execute(
                "INSERT INTO drafts VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    draft_id,
                    filing_id,
                    result.proposed_outcome,
                    result.letter_text,
                    result.letter_lang,
                    Jsonb(result.reasons),
                    result.drafted_by,
                    clock.now(conn),
                ),
            )
        return {
            "draft_id": draft_id,
            "proposed_outcome": result.proposed_outcome,
            "letter_text": result.letter_text,
            "letter_lang": result.letter_lang,
            "reasons": result.reasons,
            "drafted_by": result.drafted_by,
            "simulated": True,
        }

    @desk.post("/filings/{filing_id}/decision", dependencies=[Depends(officer)])
    def decide(filing_id: str, body: DecisionIn) -> SignedDecision:
        _refuse_pii(body.letter_text)
        with pool.connection() as conn:
            row = undecided(conn, filing_id)
            decision = Decision(
                decision_id=ids.new("dc"),
                filing_id=filing_id,
                idempotency_key=row["idempotency_key"],
                payload_hash=row["payload_hash"],
                desk=DESK_FOR_TASK[Task(row["task"])],
                outcome=body.outcome,
                letter_text=drafting.mark_simulated(body.letter_text, body.letter_lang),
                letter_lang=body.letter_lang,
                decided_at=clock.now(conn),
            )
            signed = SignedDecision(decision=decision, signature=key.sign(decision))
            conn.execute(
                "INSERT INTO decisions VALUES (%s, %s, %s)",
                (filing_id, Jsonb(signed.model_dump(mode="json")), body.internal_note),
            )
            conn.execute(
                "UPDATE filings SET status = %s WHERE filing_id = %s", (body.outcome, filing_id)
            )
        return signed

    def publish(conn: db.Conn, body: NoticeIn) -> SignedNotice:
        old = edition_of(conn, body.task, lock=True)
        if body.new_edition <= old:
            raise ApiError(409, "EDITION_NOT_NEWER", f"the current edition is {old}")
        notice = Notice(
            notice_id=ids.new("nt"),
            desk=DESK_FOR_TASK[body.task],
            task=body.task,
            old_edition=old,
            new_edition=body.new_edition,
            published_at=clock.now(conn),
            respond_by=body.respond_by,
            text_en=body.text_en,
            text_hi=body.text_hi,
        )
        signed = SignedNotice(notice=notice, signature=key.sign(notice))
        conn.execute(
            "INSERT INTO notices VALUES (%s, %s, %s, %s, %s)",
            (
                notice.notice_id,
                notice.task,
                notice.new_edition,
                notice.published_at,
                Jsonb(signed.model_dump(mode="json")),
            ),
        )
        conn.execute(
            "UPDATE editions SET edition = %s WHERE task = %s", (body.new_edition, body.task)
        )
        return signed

    @desk.post("/notices", dependencies=[Depends(officer)])
    def post_notice(body: NoticeIn) -> SignedNotice:
        _refuse_pii(body.text_en, body.text_hi)
        with pool.connection() as conn:
            return publish(conn, body)

    app.include_router(desk)

    # --- lab -------------------------------------------------------------------------------

    if lab:
        _add_lab(app, pool, publish, edition_of)
    return app


def _add_lab(app: FastAPI, pool: db.Pool, publish: Any, edition_of: Any) -> None:
    @app.post("/lab/clock")
    def advance(body: ClockIn) -> dict[str, Any]:
        with pool.connection() as conn:
            return {"now": clock.advance(conn, body.advance_seconds), "simulated": True}

    @app.post("/lab/fault")
    def fault(body: FaultIn) -> dict[str, Any]:
        with pool.connection() as conn:
            if body.fault == "NONE":
                conn.execute("DELETE FROM fault")
            else:
                conn.execute(
                    "INSERT INTO fault VALUES (%s, %s)"
                    " ON CONFLICT (name) DO UPDATE SET times = EXCLUDED.times",
                    (body.fault, body.times),
                )
        return {"fault": body.fault, "times": body.times, "simulated": True}

    @app.post("/lab/rule-change")
    def rule_change() -> SignedNotice:
        new = drafting.RULE_CHANGE_EDITION
        with pool.connection() as conn:
            if edition_of(conn, Task.EXAM_FORM, lock=True) >= new:
                row = conn.execute(
                    "SELECT signed FROM notices WHERE task = %s AND new_edition = %s",
                    (Task.EXAM_FORM, new),
                ).fetchone()
                if row is None:
                    raise ApiError(409, "EDITION_NOT_NEWER", "the rule has already moved on")
                return SignedNotice.model_validate(row["signed"])
            cutoff = drafting.CERTIFICATE_CUTOFF.isoformat()
            body = NoticeIn(
                task=Task.EXAM_FORM,
                new_edition=new,
                text_en=(
                    f"SIMULATED NOTICE. From edition {new}, every candidate who claims the fee "
                    "concession must attach an income certificate issued on or after "
                    f"{cutoff}."
                ),
                text_hi=(
                    f"सिमुलेटेड सूचना (नमूना)। संस्करण {new} से, शुल्क में छूट माँगने वाले हर "
                    f"परीक्षार्थी को {cutoff} को या उसके बाद जारी आय प्रमाण पत्र लगाना होगा।"
                ),
                respond_by=clock.now(conn) + timedelta(days=14),
            )
            signed: SignedNotice = publish(conn, body)
            return signed

    @app.get("/lab/counts")
    def counts() -> dict[str, int]:
        with pool.connection() as conn:
            rows = conn.execute("SELECT kind, count(*) AS n FROM sends GROUP BY kind").fetchall()
        found = {r["kind"]: r["n"] for r in rows}
        return {
            k.value: found.get(k.value, 0) for k in (SendKind.FILE, SendKind.AMEND, SendKind.REMIND)
        }


def app_from_env() -> FastAPI:
    """`TW_DATABASE_URL`, `TW_LAB`, and the tokens and key that setup wrote to `TW_LOCAL`."""
    local = json.loads(Path(os.environ.get("TW_LOCAL", "var/local.json")).read_text("utf-8"))
    office = local["office"]
    return create_app(
        os.environ["TW_DATABASE_URL"],
        key=Keypair.from_secret(office["secret_key"]),
        officer_token=office["tokens"]["officer"],
        clerk_token=office["tokens"]["clerk"],
        agent_tokens=office["tokens"]["agents"],
        lab=os.environ.get("TW_LAB") == "1",
    )
