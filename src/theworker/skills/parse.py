"""Turn bytes from a stranger into a SignedSkill, or refuse them with a code.

The refusal carries a code and nothing else. What the peer wrote is not in the message, the cause or
the context of the exception, so it cannot reach a log or a model that way.
"""

from __future__ import annotations

import json
import re
from contextlib import suppress
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any, NoReturn

from pydantic import ValidationError

from theworker.common import canonical
from theworker.contracts import (
    DESK_FOR_TASK,
    FIELD_TYPES,
    TASK_FIELDS,
    AddDeclaration,
    AskUser,
    AtMostField,
    AttachDoc,
    Check,
    Declaration,
    DocAttached,
    DocIssuedOnOrAfter,
    DocKind,
    DocMaxAgeDays,
    FieldName,
    FieldPresent,
    FieldType,
    MaxGapDays,
    Move,
    NamesMatch,
    NoOverlap,
    SignedSkill,
    SkillBody,
    TakeFieldFromDoc,
    Task,
)
from theworker.skills import sign

# The largest skill the schema allows is under 3 KB.
MAX_SKILL_BYTES = 8 * 1024
MAX_RESPONSE_BYTES = 128 * 1024
MAX_RESPONSE_SKILLS = 20
# A skill inside a response nests six deep.
MAX_DEPTH = 8

TASK_DOCS: dict[Task, frozenset[DocKind]] = {
    Task.PF_WITHDRAWAL: frozenset(
        {DocKind.PASSBOOK, DocKind.SERVICE_LETTER, DocKind.BANK_PROOF, DocKind.PHOTO}
    ),
    Task.EXAM_FORM: frozenset({DocKind.PHOTO, DocKind.MARKSHEET, DocKind.INCOME_CERTIFICATE}),
}
TASK_DECLARATIONS: dict[Task, frozenset[Declaration]] = {
    Task.PF_WITHDRAWAL: frozenset(Declaration),
    Task.EXAM_FORM: frozenset({Declaration.NAME_VARIANT_SAME_PERSON}),
}


class RejectCode(StrEnum):
    TOO_LARGE = "TOO_LARGE"
    TOO_DEEP = "TOO_DEEP"
    NOT_JSON = "NOT_JSON"
    DUPLICATE_KEY = "DUPLICATE_KEY"
    BAD_NUMBER = "BAD_NUMBER"
    BAD_SCHEMA = "BAD_SCHEMA"
    # Valid values in an unusual spelling, such as "60" for 60 or a default left out.
    NOT_EXACT = "NOT_EXACT"
    DESK_MISMATCH = "DESK_MISMATCH"
    FIELD_MISMATCH = "FIELD_MISMATCH"
    DOC_MISMATCH = "DOC_MISMATCH"
    DECLARATION_MISMATCH = "DECLARATION_MISMATCH"
    POINTLESS_CHECK = "POINTLESS_CHECK"
    WRONG_KEY = "WRONG_KEY"
    BAD_SIGNATURE = "BAD_SIGNATURE"
    EXPIRED = "EXPIRED"
    # Only for a whole peer response.
    WRONG_REQUEST = "WRONG_REQUEST"
    TOO_MANY = "TOO_MANY"


class SkillRejected(Exception):
    def __init__(self, code: RejectCode) -> None:
        super().__init__(code.value)
        self.code = code


def parse_signed_skill(
    raw: bytes, *, on: date | None = None, expected_key: str | None = None
) -> SignedSkill:
    """Raises SkillRejected. Its status and counts are the peer's claims, not evidence.

    Pass `on` from the agent's own clock. It defaults to today only so that expiry is always
    checked. Pass `expected_key` when the peer's key is known, because a skill always matches the
    key that it carries.
    """
    return _signed_skill(_decode(raw, MAX_SKILL_BYTES), on or _today(), expected_key)


def parse_skill_response(
    raw: bytes, *, request_id: str, on: date | None = None, expected_key: str | None = None
) -> tuple[list[SignedSkill], list[RejectCode]]:
    """The skills that hold up and a code for each one that does not.

    One bad skill does not cost the good ones. A bad envelope raises SkillRejected.
    """
    outer = _decode(raw, MAX_RESPONSE_BYTES)
    if not isinstance(outer, dict) or set(outer) != {"request_id", "skills"}:
        raise SkillRejected(RejectCode.BAD_SCHEMA)
    if outer["request_id"] != request_id:
        raise SkillRejected(RejectCode.WRONG_REQUEST)
    items = outer["skills"]
    if not isinstance(items, list):
        raise SkillRejected(RejectCode.BAD_SCHEMA)
    if len(items) > MAX_RESPONSE_SKILLS:
        raise SkillRejected(RejectCode.TOO_MANY)
    good: list[SignedSkill] = []
    bad: list[RejectCode] = []
    for item in items:
        try:
            good.append(_signed_skill(item, on or _today(), expected_key))
        except SkillRejected as refusal:
            bad.append(refusal.code)
    return good, bad


def unfit(body: SkillBody) -> RejectCode | None:
    """Why a well-formed skill makes no sense for its task, or None.

    The schema lets any field, paper and declaration appear in any skill. This says which belong.
    The agent runs its own drafted checks through it as well.
    """
    if DESK_FOR_TASK[body.task] is not body.desk:
        return RejectCode.DESK_MISMATCH
    for part in (*body.checks, *body.on_fail):
        if problem := unfit_part(part, body.task):
            return problem
    return None


def _today() -> date:
    return datetime.now(UTC).date()


def _signed_skill(obj: Any, on: date, expected_key: str | None) -> SignedSkill:
    signed = _typed(obj)
    if problem := unfit(signed.skill):
        raise SkillRejected(problem)
    if expected_key is not None and signed.public_key != expected_key:
        raise SkillRejected(RejectCode.WRONG_KEY)
    if not sign.verify_skill(signed):
        raise SkillRejected(RejectCode.BAD_SIGNATURE)
    if on > signed.skill.expires_on:
        raise SkillRejected(RejectCode.EXPIRED)
    return signed


def _typed(obj: Any) -> SignedSkill:
    signed: SignedSkill | None = None
    # Raising outside the except block keeps pydantic's error, which quotes its input, out of
    # the refusal's __context__.
    with suppress(ValidationError):
        signed = SignedSkill.model_validate(obj)
    # Every legal value is ASCII. The check is needed because `\d` in the contract's edition
    # pattern also accepts digits of other scripts.
    if signed is None or not canonical.dumps(signed).isascii():
        raise SkillRejected(RejectCode.BAD_SCHEMA)
    # The signature is checked over the typed value. Requiring the typed value to be exactly what
    # arrived means that there is one spelling of a skill, and that it is the one that was signed.
    if canonical.dumps(signed) != canonical.dumps(obj):
        raise SkillRejected(RejectCode.NOT_EXACT)
    return signed


def _decode(raw: bytes, limit: int) -> Any:
    if len(raw) > limit:
        raise SkillRejected(RejectCode.TOO_LARGE)
    text: str | None = None
    with suppress(UnicodeDecodeError):
        text = raw.decode("utf-8")
    if text is None:
        raise SkillRejected(RejectCode.NOT_JSON)
    if _depth(text) > MAX_DEPTH:
        raise SkillRejected(RejectCode.TOO_DEEP)
    code = RejectCode.NOT_JSON
    try:
        return json.loads(
            text,
            object_pairs_hook=_unique,
            parse_float=_no_number,
            parse_constant=_no_number,
            parse_int=_small_int,
        )
    except SkillRejected as refusal:
        code = refusal.code
    except (ValueError, RecursionError):
        pass
    raise SkillRejected(code)


_STRING = re.compile(r'"(?:[^"\\]|\\.)*"', re.S)


def _depth(text: str) -> int:
    """Bracket depth outside strings, found before the parser gets to recurse on it."""
    deepest = depth = 0
    for char in _STRING.sub("", text):
        if char in "[{":
            depth += 1
            deepest = max(deepest, depth)
        elif char in "]}":
            depth -= 1
    return deepest


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({key for key, _ in pairs}) != len(pairs):
        raise SkillRejected(RejectCode.DUPLICATE_KEY)
    return dict(pairs)


def _no_number(_: str) -> NoReturn:
    """No slot in a skill takes a fraction, an exponent, NaN or Infinity."""
    raise SkillRejected(RejectCode.BAD_NUMBER)


def _small_int(digits: str) -> int:
    if len(digits) > 9:
        raise SkillRejected(RejectCode.BAD_NUMBER)
    return int(digits)


def unfit_part(part: Check | Move, task: Task) -> RejectCode | None:
    """The same question as `unfit`, for one check or move."""
    fields: list[tuple[FieldName | None, FieldType | None]] = []
    doc: DocKind | None = None
    declaration: Declaration | None = None
    match part:
        case MaxGapDays():
            fields, declaration = [(part.field, FieldType.PERIODS)], part.waived_by
            if declaration not in (None, Declaration.SERVICE_GAP_EXPLAINED):
                return RejectCode.DECLARATION_MISMATCH
        case NoOverlap():
            fields = [(part.field, FieldType.PERIODS)]
        case NamesMatch():
            fields = [(part.field, FieldType.NAME), (part.other, FieldType.NAME)]
            declaration = part.waived_by
            if declaration not in (None, Declaration.NAME_VARIANT_SAME_PERSON):
                return RejectCode.DECLARATION_MISMATCH
        case AtMostField():
            fields = [(part.field, FieldType.INTEGER), (part.other, FieldType.INTEGER)]
        case FieldPresent() | AskUser():
            fields = [(part.field, None)]
        case DocAttached() | DocMaxAgeDays() | DocIssuedOnOrAfter():
            fields, doc = [(part.when_true, FieldType.BOOLEAN)], part.doc
        case TakeFieldFromDoc():
            fields, doc = [(part.field, None)], part.doc
        case AttachDoc():
            doc = part.doc
        case AddDeclaration():
            declaration = part.declaration
    for name, kind in fields:
        if name is None:
            continue
        if name not in TASK_FIELDS[task] or (kind is not None and FIELD_TYPES[name] is not kind):
            return RejectCode.FIELD_MISMATCH
    if doc is not None and doc not in TASK_DOCS[task]:
        return RejectCode.DOC_MISMATCH
    if declaration is not None and declaration not in TASK_DECLARATIONS[task]:
        return RejectCode.DECLARATION_MISMATCH
    if isinstance(part, NamesMatch | AtMostField) and part.field is part.other:
        return RejectCode.POINTLESS_CHECK
    return None
