"""Wire contract shared by citizen agents and the simulated office.

These are the only types that cross an HTTP boundary. Every enum is closed and every model
forbids unknown keys, so a peer or an office cannot smuggle free text into a typed slot.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Task(StrEnum):
    PF_WITHDRAWAL = "PF_WITHDRAWAL"
    EXAM_FORM = "EXAM_FORM"


class Desk(StrEnum):
    SIM_PF_OFFICE = "SIM_PF_OFFICE"
    SIM_EXAM_BOARD = "SIM_EXAM_BOARD"


DESK_FOR_TASK: dict[Task, Desk] = {
    Task.PF_WITHDRAWAL: Desk.SIM_PF_OFFICE,
    Task.EXAM_FORM: Desk.SIM_EXAM_BOARD,
}


class DocKind(StrEnum):
    PASSBOOK = "PASSBOOK"
    SERVICE_LETTER = "SERVICE_LETTER"
    BANK_PROOF = "BANK_PROOF"
    PHOTO = "PHOTO"
    MARKSHEET = "MARKSHEET"
    INCOME_CERTIFICATE = "INCOME_CERTIFICATE"


class FieldName(StrEnum):
    # PF_WITHDRAWAL
    MEMBER_NAME = "member_name"
    ACCOUNT_HOLDER_NAME = "account_holder_name"
    SERVICE_PERIODS = "service_periods"
    CLAIM_AMOUNT = "claim_amount"
    PASSBOOK_BALANCE = "passbook_balance"
    # EXAM_FORM
    CANDIDATE_NAME = "candidate_name"
    MARKSHEET_NAME = "marksheet_name"
    EXAM_CODE = "exam_code"
    FEE_CONCESSION = "fee_concession"


class FieldType(StrEnum):
    NAME = "NAME"
    INTEGER = "INTEGER"
    BOOLEAN = "BOOLEAN"
    CODE = "CODE"
    PERIODS = "PERIODS"


FIELD_TYPES: dict[FieldName, FieldType] = {
    FieldName.MEMBER_NAME: FieldType.NAME,
    FieldName.ACCOUNT_HOLDER_NAME: FieldType.NAME,
    FieldName.SERVICE_PERIODS: FieldType.PERIODS,
    FieldName.CLAIM_AMOUNT: FieldType.INTEGER,
    FieldName.PASSBOOK_BALANCE: FieldType.INTEGER,
    FieldName.CANDIDATE_NAME: FieldType.NAME,
    FieldName.MARKSHEET_NAME: FieldType.NAME,
    FieldName.EXAM_CODE: FieldType.CODE,
    FieldName.FEE_CONCESSION: FieldType.BOOLEAN,
}

TASK_FIELDS: dict[Task, frozenset[FieldName]] = {
    Task.PF_WITHDRAWAL: frozenset(
        {
            FieldName.MEMBER_NAME,
            FieldName.ACCOUNT_HOLDER_NAME,
            FieldName.SERVICE_PERIODS,
            FieldName.CLAIM_AMOUNT,
            FieldName.PASSBOOK_BALANCE,
        }
    ),
    Task.EXAM_FORM: frozenset(
        {
            FieldName.CANDIDATE_NAME,
            FieldName.MARKSHEET_NAME,
            FieldName.EXAM_CODE,
            FieldName.FEE_CONCESSION,
        }
    ),
}


class Declaration(StrEnum):
    SERVICE_GAP_EXPLAINED = "SERVICE_GAP_EXPLAINED"
    NAME_VARIANT_SAME_PERSON = "NAME_VARIANT_SAME_PERSON"


# --- filings -----------------------------------------------------------------------------


class ServicePeriod(Strict):
    employer_code: Annotated[str, Field(pattern=r"^EMP-[A-Z]{1,8}$")]
    start: date
    end: date

    @model_validator(mode="after")
    def _ordered(self) -> ServicePeriod:
        if self.end < self.start:
            raise ValueError("service period ends before it starts")
        return self


# Canonical JSON carries integers exactly only up to 2^53 - 1, and no field here can be negative.
Whole = Annotated[int, Field(ge=0, le=2**53 - 1)]
FieldValue = bool | Whole | str | list[ServicePeriod]


class Attachment(Strict):
    kind: DocKind
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    issued_on: date | None = None


class FilingPayload(Strict):
    """What the citizen approves, byte for byte, and what the office receives."""

    task: Task
    desk: Desk
    edition: Annotated[str, Field(pattern=r"^[0-9]{4}-[A-Z]$")]
    fields: dict[FieldName, FieldValue]
    attachments: list[Attachment]
    declarations: list[Declaration] = []

    @model_validator(mode="after")
    def _consistent(self) -> FilingPayload:
        if DESK_FOR_TASK[self.task] is not self.desk:
            raise ValueError("desk does not handle this task")
        if stray := set(self.fields) - TASK_FIELDS[self.task]:
            raise ValueError(f"fields not valid for this task: {sorted(stray)}")
        for name, value in self.fields.items():
            if not _value_fits(FIELD_TYPES[name], value):
                raise ValueError(f"wrong type for {name}")
        return self


def _value_fits(kind: FieldType, value: FieldValue) -> bool:
    match kind:
        case FieldType.BOOLEAN:
            return isinstance(value, bool)
        case FieldType.INTEGER:
            return isinstance(value, int) and not isinstance(value, bool)
        case FieldType.PERIODS:
            return isinstance(value, list)
        case FieldType.NAME | FieldType.CODE:
            return isinstance(value, str) and 0 < len(value) <= 120


class SendKind(StrEnum):
    FILE = "FILE"
    REFILE = "REFILE"
    AMEND = "AMEND"
    REMIND = "REMIND"
    SKILL_REQUEST = "SKILL_REQUEST"


class Ack(Strict):
    """The office has the papers. It is not a decision."""

    filing_id: str
    idempotency_key: str
    payload_hash: str
    received_at: datetime
    simulated: Literal[True] = True


class Outcome(StrEnum):
    ACCEPTED = "ACCEPTED"
    REFUSED = "REFUSED"


class Decision(Strict):
    """Signed by the office. An ACCEPTED decision is the only thing that can make a case done."""

    decision_id: str
    filing_id: str
    idempotency_key: str
    payload_hash: str
    desk: Desk
    outcome: Outcome
    letter_text: str
    letter_lang: Literal["en-IN", "hi-IN"]
    decided_at: datetime
    simulated: Literal[True] = True


class SignedDecision(Strict):
    decision: Decision
    signature: str


class FilingStatus(StrEnum):
    RECEIVED = "RECEIVED"
    ACCEPTED = "ACCEPTED"
    REFUSED = "REFUSED"


class FilingView(Strict):
    filing_id: str
    idempotency_key: str
    payload_hash: str
    status: FilingStatus
    decision: SignedDecision | None = None


class Checklist(Strict):
    """The official, incomplete public checklist."""

    task: Task
    edition: str
    required_fields: list[FieldName]
    required_docs: list[DocKind]


class Notice(Strict):
    notice_id: str
    desk: Desk
    task: Task
    old_edition: str
    new_edition: str
    published_at: datetime
    respond_by: datetime
    text_en: str
    text_hi: str
    simulated: Literal[True] = True


class SignedNotice(Strict):
    notice: Notice
    signature: str


# --- skills ------------------------------------------------------------------------------


class CheckResult(StrEnum):
    PASS = "PASS"  # noqa: S105
    FAIL = "FAIL"
    CANNOT_TELL = "CANNOT_TELL"


Days = Annotated[int, Field(ge=0, le=3650)]


class MaxGapDays(Strict):
    op: Literal["MAX_GAP_DAYS"]
    field: Literal[FieldName.SERVICE_PERIODS]
    max_days: Days
    waived_by: Declaration | None = None


class NoOverlap(Strict):
    op: Literal["NO_OVERLAP"]
    field: Literal[FieldName.SERVICE_PERIODS]


class NamesMatch(Strict):
    """Same person across spellings and scripts."""

    op: Literal["NAMES_MATCH"]
    field: FieldName
    other: FieldName
    waived_by: Declaration | None = None


class FieldPresent(Strict):
    op: Literal["FIELD_PRESENT"]
    field: FieldName


class AtMostField(Strict):
    op: Literal["AT_MOST_FIELD"]
    field: FieldName
    other: FieldName


class DocAttached(Strict):
    op: Literal["DOC_ATTACHED"]
    doc: DocKind
    when_true: FieldName | None = None


class DocMaxAgeDays(Strict):
    """Age is measured against the evaluation date the caller passes in."""

    op: Literal["DOC_MAX_AGE_DAYS"]
    doc: DocKind
    max_days: Days
    when_true: FieldName | None = None


class DocIssuedOnOrAfter(Strict):
    op: Literal["DOC_ISSUED_ON_OR_AFTER"]
    doc: DocKind
    on_or_after: date
    when_true: FieldName | None = None


Check = Annotated[
    MaxGapDays
    | NoOverlap
    | NamesMatch
    | FieldPresent
    | AtMostField
    | DocAttached
    | DocMaxAgeDays
    | DocIssuedOnOrAfter,
    Field(discriminator="op"),
]


class TakeFieldFromDoc(Strict):
    move: Literal["TAKE_FIELD_FROM_DOC"]
    field: FieldName
    doc: DocKind


class AttachDoc(Strict):
    move: Literal["ATTACH_DOC"]
    doc: DocKind


class AddDeclaration(Strict):
    """Always needs the citizen to confirm that the declaration is true."""

    move: Literal["ADD_DECLARATION"]
    declaration: Declaration


class AskUser(Strict):
    move: Literal["ASK_USER"]
    field: FieldName


Move = Annotated[
    TakeFieldFromDoc | AttachDoc | AddDeclaration | AskUser, Field(discriminator="move")
]


# Ids use letters a-p only (one per nibble), so an id can never spell a phone number.
SkillId = Annotated[str, Field(pattern=r"^sk_[a-p]{16}$")]


class SkillBody(Strict):
    schema_version: Literal["theworker.skill/1"] = "theworker.skill/1"
    skill_id: SkillId
    version: Annotated[int, Field(ge=1, le=999)]
    task: Task
    desk: Desk
    edition: Annotated[str, Field(pattern=r"^[0-9]{4}-[A-Z]$")]
    checks: Annotated[list[Check], Field(min_length=1, max_length=5)]
    on_fail: Annotated[list[Move], Field(max_length=5)] = []
    expires_on: date


class SkillStatus(StrEnum):
    DRAFT = "draft"
    CANDIDATE = "candidate"
    SUPPORTED = "supported"
    EXPIRED = "expired"
    SUSPENDED = "suspended"
    REVOKED = "revoked"


class EvidenceCounts(Strict):
    accepted_after_pass: Annotated[int, Field(ge=0, le=100_000)] = 0
    caught_before_filing: Annotated[int, Field(ge=0, le=100_000)] = 0
    contradicted: Annotated[int, Field(ge=0, le=100_000)] = 0


class SignedSkill(Strict):
    """`signature` is Ed25519 over the canonical JSON of {skill, status, evidence, public_key}."""

    skill: SkillBody
    status: SkillStatus
    evidence: EvidenceCounts
    public_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]
    signature: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{86}$")]


class PublicProfile(Strict):
    """Everything a stranger can see about an agent. It never names the citizen."""

    agent_handle: Annotated[str, Field(pattern=r"^agent-[a-p]{8}$")]
    public_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]
    skills: list[SignedSkill]
    simulated: Literal[True] = True


class SkillRequest(Strict):
    """Peer to peer. Says which task, never why or for whom."""

    request_id: Annotated[str, Field(pattern=r"^rq_[a-p]{16}$")]
    task: Task
    requester_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]
    sent_at: datetime
    signature: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{86}$")]


class SkillResponse(Strict):
    request_id: str
    skills: list[SignedSkill]
