"""The Agent API. The owner's token is the only thing here that can approve anything."""

from __future__ import annotations

import hmac
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Form, Header, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, field_validator
from starlette.exceptions import HTTPException

from theworker.agent import actions, drafting, reading, registry, speech, store
from theworker.agent.brain import (
    Answered,
    Brain,
    BrainUnavailable,
    Lang,
    brain_for,
    listening,
)
from theworker.agent.lab import KillPoint
from theworker.agent.settings import MAX_UPLOAD, Settings
from theworker.agent.worker import keep_peers, quiet_logs
from theworker.common import canonical, clock, db, errors, ids
from theworker.common.db import Conn, Pool, Row
from theworker.common.errors import ApiError
from theworker.contracts import (
    DocKind,
    Move,
    PublicProfile,
    SendKind,
    SkillRequest,
    SkillResponse,
    Task,
)
from theworker.skills import parse, sign

log = logging.getLogger("theworker.agent")

# Counted for each peer that the person knows, and once for all strangers together.
PEER_ANSWERS_PER_HOUR = 60
_MAGIC = {
    b"%PDF-": "application/pdf",
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
}


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TellIn(_Body):
    text: Annotated[str, Field(min_length=1, max_length=2000)]


class AnswerIn(_Body):
    question_id: str
    value: JsonValue


class MoveIn(_Body):
    move: Move

    @field_validator("move", mode="before")
    @classmethod
    def _as_offered(cls, value: Any) -> Any:
        """A move may come back with the marks that it was offered with."""
        return drafting.unmarked(value) if isinstance(value, dict) else value


class GrantIn(_Body):
    payload_hash: str


class PeerIn(_Body):
    peer: Annotated[str, Field(max_length=60)]
    task: Task


class ConsentIn(_Body):
    phone: Annotated[str, Field(pattern=r"^\+[1-9][0-9]{7,14}$")]
    expires_at: AwareDatetime


class ClockIn(_Body):
    advance_seconds: Annotated[int, Field(ge=0, le=315_360_000)]


class KillIn(_Body):
    point: KillPoint
    kind: SendKind | None = None


# --- views -------------------------------------------------------------------------------


def _approval_view(conn: Conn, row: Row) -> dict[str, Any]:
    view = {
        "approval_id": row["approval_id"],
        "action": row["action"],
        "payload_hash": row["payload_hash"],
        "preview": json.loads(row["payload"]),
        "status": row["status"],
        "expires_at": row["expires_at"],
        # The lab can move this agent's clock, so the reader cannot use its own.
        "now": clock.now(conn),
    }
    view |= {k: row[k] for k in ("case_id", "skill_id") if row[k] is not None}
    return view


def _case_view(conn: Conn, case: Row) -> dict[str, Any]:
    case_id = case["case_id"]
    questions = conn.execute(
        "SELECT * FROM questions WHERE case_id = %s AND status = 'OPEN' ORDER BY asked_at,"
        " question_id",
        (case_id,),
    ).fetchall()
    approval = store.live_approval(conn, case_id)
    timeline = conn.execute(
        "SELECT at, code, data FROM events WHERE case_id = %s ORDER BY seq", (case_id,)
    ).fetchall()
    wake = conn.execute(
        "SELECT due_at FROM timers WHERE case_id = %s AND kind = 'FOLLOW_UP'"
        " AND status = 'PENDING'",
        (case_id,),
    ).fetchone()
    receipt = conn.execute(
        "SELECT signed FROM decisions WHERE decision_id = %s", (case["receipt_decision_id"],)
    ).fetchone()
    return {
        **_case_line(case),
        "heard": case["heard"],
        "draft": case["draft"],
        "warnings": case["warnings"],
        "field_sources": case["field_sources"],
        "questions": [_question_view(q) for q in questions],
        "approval": _approval_view(conn, approval) if approval else None,
        "timeline": timeline,
        "next_wake_at": wake["due_at"] if wake else None,
        "receipt": receipt["signed"] if receipt else None,
        "letter": _letter_view(conn, case),
    }


def _letter_view(conn: Conn, case: Row) -> dict[str, Any] | None:
    """The newest thing that the office wrote about this case, in its own words."""
    row = conn.execute(
        "SELECT d.signed -> 'decision' AS decision, n.signed -> 'notice' AS notice,"
        " t.text, t.lang, t.translated_by FROM events e"
        " LEFT JOIN decisions d ON d.decision_id = e.data ->> 'decision_id'"
        " LEFT JOIN translations t ON t.decision_id = d.decision_id"
        " LEFT JOIN notices n ON n.notice_id = e.data ->> 'notice_id'"
        " WHERE e.case_id = %s"
        " AND e.code IN ('REFUSED', 'ACCEPTED', 'RULE_CHANGED', 'NOTHING_TO_DO')"
        " ORDER BY e.seq DESC LIMIT 1",
        (case["case_id"],),
    ).fetchone()
    if row is None:
        return None
    if row["decision"] is None:
        text = row["notice"]["text_hi" if case["lang"] == "hi-IN" else "text_en"]
        return {"text": text, "lang": case["lang"]}
    letter = {"text": row["decision"]["letter_text"], "lang": row["decision"]["letter_lang"]}
    if row["text"] is None:
        return letter
    translation = {"text": row["text"], "lang": row["lang"], "by": row["translated_by"]}
    return {**letter, "translation": translation}


def _question_view(row: Row) -> dict[str, Any]:
    view = {"question_id": row["question_id"], "code": row["code"]}
    view |= {k: row[k] for k in ("field", "declaration", "doc") if row[k] is not None}
    if row["code"] in actions.CHOICES:
        view["choices"] = actions.CHOICES[row["code"]]
    return view


def _case_line(case: Row) -> dict[str, Any]:
    return {k: case[k] for k in ("case_id", "task", "state", "lang", "filing_id", "created_at")}


def _paper_view(row: Row) -> dict[str, Any]:
    names = ("paper_id", "kind", "mime", "sha256", "issued_on", "fields", "read_by", "added_at")
    return {k: row[k] for k in names}


def _sniff(data: bytes) -> str:
    for magic, mime in _MAGIC.items():
        if data.startswith(magic):
            return mime
    raise ApiError(415, "UNSUPPORTED_FILE", "send a PDF, a JPEG or a PNG")


def _upload(file: UploadFile) -> bytes:
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise ApiError(413, "TOO_LARGE", "the file is larger than 10 MB")
    if not data:
        raise ApiError(422, "EMPTY_FILE", "the file is empty")
    return data


# --- the app -----------------------------------------------------------------------------


def create_app(settings: Settings, pool: Pool, brain: Brain) -> FastAPI:
    """The database must already hold `agent/schema.sql`."""

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        pool.close()

    app = FastAPI(title="Citizen's agent (simulated offices only)", lifespan=lifespan)
    errors.install(app)
    with pool.connection() as conn:
        keep_peers(conn, settings)

    @app.exception_handler(RequestValidationError)
    def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Say where, never what: the value may be private.
        where = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        body = {"error": {"code": "INVALID_REQUEST", "message": "; ".join(where)}}
        return JSONResponse(body, status_code=422)

    @app.exception_handler(HTTPException)
    def _http(_: Request, exc: HTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        body = {"error": {"code": code, "message": str(exc.detail)}}
        return JSONResponse(body, status_code=exc.status_code)

    @app.exception_handler(BrainUnavailable)
    def _no_brain(_: Request, exc: BrainUnavailable) -> JSONResponse:
        body = {"error": {"code": exc.code, "message": "this needs a service that is not there"}}
        return JSONResponse(body, status_code=503)

    @app.middleware("http")
    async def _no_leaks(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # The default handler would log a traceback, and a database error quotes the row.
        try:
            return await call_next(request)
        except Exception as error:
            log.error("code=UNHANDLED error=%s", type(error).__name__)
            body = {"error": {"code": "INTERNAL", "message": "something went wrong"}}
            return JSONResponse(body, status_code=500)

    def owner(authorization: Annotated[str, Header()] = "") -> None:
        scheme, _, token = authorization.partition(" ")
        good = hmac.compare_digest(token.encode(), settings.owner_token.encode())
        if scheme.lower() != "bearer" or not good:
            raise ApiError(401, "UNAUTHORIZED", "the owner's token is required")

    mine = APIRouter(dependencies=[Depends(owner)])

    # --- telling and reading ---------------------------------------------------------------

    def start_case(text: str, answers: list[Answered]) -> dict[str, Any]:
        actions.refuse_pii(text)
        plan = brain.plan(text)
        with pool.connection() as conn:
            case_id = actions.open_case(conn, plan, text)
            store.brain_answers(conn, case_id, answers)
        log.info("code=CASE_OPENED case=%s brain=%s", case_id, plan.by)
        return {
            "case_id": case_id,
            "heard": text,
            "lang": plan.lang,
            "task": plan.task,
            "brain": plan.by,
        }

    @mine.post("/tell", status_code=201)
    def tell(body: TellIn) -> dict[str, Any]:
        with listening() as answers:
            return start_case(body.text, answers)

    @mine.post("/tell/voice", status_code=201)
    def tell_voice(audio: UploadFile) -> dict[str, Any]:
        with listening() as answers:
            return start_case(brain.hear(_upload(audio)).text, answers)

    @mine.get("/cases")
    def cases() -> list[dict[str, Any]]:
        with pool.connection() as conn:
            rows = conn.execute("SELECT * FROM cases ORDER BY created_at DESC, case_id").fetchall()
        return [_case_line(r) for r in rows]

    def view_of(case_id: str) -> dict[str, Any]:
        with pool.connection() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            row = conn.execute("SELECT * FROM cases WHERE case_id = %s", (case_id,)).fetchone()
            if row is None:
                raise ApiError(404, "NOT_FOUND", "no such case")
            return _case_view(conn, row)

    @mine.get("/cases/{case_id}")
    def case(case_id: str) -> dict[str, Any]:
        return view_of(case_id)

    @mine.post("/cases/{case_id}/answers")
    def answer(case_id: str, body: AnswerIn) -> dict[str, Any]:
        with pool.connection() as conn:
            actions.answer(conn, case_id, body.question_id, body.value)
        return view_of(case_id)

    @mine.post("/cases/{case_id}/moves")
    def move(case_id: str, body: MoveIn) -> dict[str, Any]:
        with pool.connection() as conn:
            actions.edit(conn, case_id, body.move)
        return view_of(case_id)

    @mine.post("/cases/{case_id}/cancel")
    def cancel(case_id: str) -> dict[str, Any]:
        with pool.connection() as conn:
            actions.cancel(conn, case_id)
        return view_of(case_id)

    @mine.get("/cases/{case_id}/speech")
    def say(case_id: str, lang: Lang = "hi-IN") -> Response:
        view = view_of(case_id)
        text = speech.about(
            view["task"], view["state"], view["questions"], len(view["warnings"]), lang
        )
        return Response(brain.speak(text, lang), media_type="audio/wav")

    @mine.get("/papers")
    def papers() -> list[dict[str, Any]]:
        with pool.connection() as conn:
            rows = conn.execute("SELECT * FROM papers ORDER BY added_at, paper_id").fetchall()
        return [_paper_view(r) for r in rows]

    @mine.post("/papers", status_code=201)
    def add_paper(file: UploadFile, kind: Annotated[DocKind, Form()]) -> dict[str, Any]:
        data = _upload(file)
        mime = _sniff(data)
        if mime == "application/pdf":
            # Before any brain sees it: the paper may not leave this machine with such a number.
            try:
                actions.refuse_pii(reading.pdf_text(data) or "")
            except reading.TooManyPages:
                raise ApiError(
                    422, "TOO_MANY_PAGES", f"at most {reading.MAX_PAGES} pages, please"
                ) from None
        try:
            read = brain.read_paper(kind, data, mime)
        except BrainUnavailable as error:
            # What cannot be read cannot be checked for forbidden numbers, so it is not kept.
            raise ApiError(422, error.code, "this paper could not be read") from None
        actions.refuse_pii(read.text, *(v for v in read.fields.values() if isinstance(v, str)))
        with pool.connection() as conn:
            row = actions.add_paper(conn, kind, mime, data, read)
        log.info("code=PAPER_ADDED paper=%s kind=%s by=%s", row["paper_id"], kind, read.by)
        return _paper_view(row)

    # --- approvals -------------------------------------------------------------------------

    def approval_of(conn: Conn, approval_id: str) -> dict[str, Any]:
        row = conn.execute(
            "SELECT * FROM approvals WHERE approval_id = %s", (approval_id,)
        ).fetchone()
        return _approval_view(conn, store.only(row))

    @mine.get("/approvals")
    def approvals() -> list[dict[str, Any]]:
        with pool.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM approvals ORDER BY status <> 'PENDING', created_at DESC, approval_id"
            ).fetchall()
            return [_approval_view(conn, r) for r in rows]

    @mine.post("/approvals/{approval_id}/grant")
    def grant(approval_id: str, body: GrantIn) -> dict[str, Any]:
        with pool.connection() as conn:
            actions.grant(conn, approval_id, body.payload_hash)
            return approval_of(conn, approval_id)

    @mine.post("/approvals/{approval_id}/deny")
    def deny(approval_id: str) -> dict[str, Any]:
        with pool.connection() as conn:
            actions.deny(conn, approval_id)
            return approval_of(conn, approval_id)

    # --- skills and peers --------------------------------------------------------------------

    def skill_views() -> list[dict[str, Any]]:
        with pool.connection() as conn:
            registry.expire(conn)
            return registry.views(conn)

    def skill_view(skill_id: str) -> dict[str, Any]:
        return next(v for v in skill_views() if v["skill"]["skill_id"] == skill_id)

    @mine.get("/skills")
    def skills() -> list[dict[str, Any]]:
        return skill_views()

    @mine.post("/skills/{skill_id}/publish", status_code=201)
    def publish(skill_id: str) -> dict[str, Any]:
        with pool.connection() as conn:
            return approval_of(conn, registry.ask_to_publish(conn, skill_id))

    @mine.post("/skills/{skill_id}/unpublish")
    def unpublish(skill_id: str) -> dict[str, Any]:
        with pool.connection() as conn:
            registry.unpublish(conn, skill_id)
        return skill_view(skill_id)

    @mine.post("/skills/{skill_id}/revoke")
    def revoke(skill_id: str) -> dict[str, Any]:
        with pool.connection() as conn:
            registry.revoke(conn, skill_id)
        return skill_view(skill_id)

    @mine.post("/skills/{skill_id}/rollback")
    def rollback(skill_id: str) -> dict[str, Any]:
        with pool.connection() as conn:
            registry.rollback(conn, skill_id)
        return skill_view(skill_id)

    @mine.post("/peers/request-skill", status_code=202)
    def request_skill(body: PeerIn) -> dict[str, Any]:
        # Real time, not lab time: two agents' lab clocks need not agree.
        request = sign.sign_request(settings.key, body.task, datetime.now(UTC))
        with pool.connection() as conn:
            known = conn.execute("SELECT 1 FROM peers WHERE name = %s", (body.peer,)).fetchone()
            if known is None:
                raise ApiError(404, "UNKNOWN_PEER", "no such peer")
            now = clock.now(conn)
            conn.execute(
                "INSERT INTO skill_requests (request_id, peer, task, created_at)"
                " VALUES (%s, %s, %s, %s)",
                (request.request_id, body.peer, body.task, now),
            )
            store.wake(
                conn,
                f"request:{request.request_id}",
                "PEER",
                now,
                data={"body": canonical.dumps(request).decode()},
            )
            return _request_view(conn, request.request_id)

    def _request_view(conn: Conn, request_id: str) -> dict[str, Any]:
        row = conn.execute(
            "SELECT request_id, peer, task, status, outcome, created_at FROM skill_requests"
            " WHERE request_id = %s",
            (request_id,),
        ).fetchone()
        return dict(store.only(row))

    @mine.get("/peers/requests")
    def requests() -> list[dict[str, Any]]:
        with pool.connection() as conn:
            rows = conn.execute(
                "SELECT request_id, peer, task, status, outcome, created_at FROM skill_requests"
                " ORDER BY created_at DESC, request_id"
            ).fetchall()
        return [dict(r) for r in rows]

    @mine.post("/consents", status_code=201)
    def consent(body: ConsentIn) -> dict[str, Any]:
        with pool.connection() as conn:
            now = clock.now(conn)
            if body.expires_at <= now:
                raise ApiError(422, "ALREADY_EXPIRED", "the consent must end in the future")
            conn.execute("UPDATE consents SET withdrawn_at = %s WHERE withdrawn_at IS NULL", (now,))
            consent_id = ids.new("cn")
            conn.execute(
                "INSERT INTO consents (consent_id, phone, given_at, expires_at)"
                " VALUES (%s, %s, %s, %s)",
                (consent_id, body.phone, now, body.expires_at),
            )
        return {"consent_id": consent_id, "expires_at": body.expires_at}

    @mine.delete("/consents")
    def withdraw() -> dict[str, Any]:
        with pool.connection() as conn:
            done = conn.execute(
                "UPDATE consents SET withdrawn_at = %s WHERE withdrawn_at IS NULL",
                (clock.now(conn),),
            )
        return {"withdrawn": done.rowcount}

    # --- lab ---------------------------------------------------------------------------------

    if settings.lab:
        _add_lab(mine, pool)
    app.include_router(mine)

    # --- public --------------------------------------------------------------------------------

    @app.get("/public/profile")
    def profile() -> PublicProfile:
        with pool.connection() as conn:
            return sign.build_profile(settings.key, registry.published(conn, settings.key))

    @app.post("/peer/skill-requests")
    def answer_peer(request: SkillRequest) -> Response:
        # No time window: what comes back is public, and a repeat gets the first answer.
        if not sign.verify_request(request):
            raise ApiError(401, "BAD_SIGNATURE", "the request is not signed by its key")
        digest = canonical.sha256_hex(request)
        logged = "SELECT * FROM peer_log WHERE request_id = %s"
        with pool.connection() as conn:
            row = conn.execute(logged, (request.request_id,)).fetchone()
            if row is None:
                now = clock.now(conn)
                if _answered_enough(conn, request.requester_key, now):
                    raise ApiError(429, "TOO_MANY_REQUESTS", "ask again in an hour")
                reply = SkillResponse(
                    request_id=request.request_id,
                    skills=registry.published(conn, settings.key, request.task),
                )
                conn.execute(
                    "INSERT INTO peer_log (request_id, requester_key, request_hash, response,"
                    " answered_at) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    (
                        request.request_id,
                        request.requester_key,
                        digest,
                        canonical.dumps(reply).decode(),
                        now,
                    ),
                )
                row = store.only(conn.execute(logged, (request.request_id,)).fetchone())
        if row["request_hash"] != digest:
            raise ApiError(409, "REQUEST_ID_REUSED", "this id was used for something else")
        return Response(row["response"], media_type="application/json")

    return app


def _answered_enough(conn: Conn, key: str, now: datetime) -> bool:
    """Every answer is kept, so new ones are limited. Strangers can make keys freely and share one
    allowance; a peer that the person knows has its own, which strangers cannot use up."""
    row = conn.execute(
        "SELECT count(*) AS n FROM peer_log l WHERE answered_at > %(since)s AND CASE"
        " WHEN EXISTS (SELECT 1 FROM peers WHERE public_key = %(key)s) THEN requester_key = %(key)s"
        " ELSE NOT EXISTS (SELECT 1 FROM peers p WHERE p.public_key = l.requester_key) END",
        {"since": now - timedelta(hours=1), "key": key},
    ).fetchone()
    return bool(store.only(row)["n"] >= PEER_ANSWERS_PER_HOUR)


async def _raw_body(request: Request) -> bytes:
    return await request.body()


def _add_lab(mine: APIRouter, pool: Pool) -> None:
    @mine.post("/lab/clock")
    def advance(body: ClockIn) -> dict[str, Any]:
        with pool.connection() as conn:
            return {"now": clock.advance(conn, body.advance_seconds)}

    @mine.post("/lab/kill")
    def kill(body: KillIn) -> dict[str, Any]:
        with pool.connection() as conn:
            conn.execute(
                "INSERT INTO lab_kills (point, kind) VALUES (%s, %s)", (body.point, body.kind)
            )
        return {"armed": body.point, "kind": body.kind}

    @mine.post("/lab/inject-skill")
    def inject(raw: Annotated[bytes, Depends(_raw_body)]) -> dict[str, Any]:
        """Stands in for a peer's reply. Any well-signed author is let in, as a candidate."""
        return _inject(pool, raw)

    @mine.get("/lab/worker")
    def worker() -> dict[str, Any]:
        with pool.connection() as conn:
            runs = conn.execute(
                "SELECT pid, count(*) OVER () AS n FROM worker_runs ORDER BY started_at DESC"
                " LIMIT 1"
            ).fetchone()
            lease = conn.execute(
                "SELECT resource, fence, until FROM leases WHERE until > clock_timestamp()"
                " ORDER BY fence DESC LIMIT 1"
            ).fetchone()
        return {
            "pid": runs["pid"] if runs else None,
            "lease": lease,
            "restarts": runs["n"] - 1 if runs else 0,
        }


def _inject(pool: Pool, raw: bytes) -> dict[str, Any]:
    with pool.connection() as conn:
        try:
            signed = parse.parse_signed_skill(raw, on=registry.today(conn))
        except parse.SkillRejected as refusal:
            store.event(conn, None, "SKILL_REJECTED", reason=refusal.code.value)
            return {"accepted": False, "code": refusal.code.value}
        code = registry.admit(conn, signed)
        skill = signed.skill
    return {
        "accepted": code == "HELD_AS_CANDIDATE",
        "code": code,
        "skill_id": skill.skill_id,
        "version": skill.version,
    }


def app_from_env() -> FastAPI:
    quiet_logs()
    settings = Settings.from_env()
    return create_app(settings, db.pool(settings.database_url), brain_for(settings.brain))
