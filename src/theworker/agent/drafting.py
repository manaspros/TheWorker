"""Build a draft from the person's own papers and put right what a check found. Pure functions.

Nothing here invents a value: a field comes from a paper, from what the person said, or it is asked.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

from theworker.contracts import (
    DESK_FOR_TASK,
    AddDeclaration,
    AskUser,
    AtMostField,
    AttachDoc,
    Attachment,
    Check,
    Checklist,
    CheckResult,
    Declaration,
    DocAttached,
    DocIssuedOnOrAfter,
    DocKind,
    DocMaxAgeDays,
    FieldName,
    FieldPresent,
    FieldValue,
    FilingPayload,
    MaxGapDays,
    Move,
    NamesMatch,
    ServicePeriod,
    TakeFieldFromDoc,
    Task,
)

Evaluate = Callable[[Check, FilingPayload], CheckResult]

# Where a field is read first. The claim defaults to the whole balance, which the person sees.
_HOME: dict[FieldName, DocKind] = {
    FieldName.MEMBER_NAME: DocKind.PASSBOOK,
    FieldName.ACCOUNT_HOLDER_NAME: DocKind.BANK_PROOF,
    FieldName.SERVICE_PERIODS: DocKind.PASSBOOK,
    FieldName.CLAIM_AMOUNT: DocKind.PASSBOOK,
    FieldName.PASSBOOK_BALANCE: DocKind.PASSBOOK,
    FieldName.CANDIDATE_NAME: DocKind.MARKSHEET,
    FieldName.MARKSHEET_NAME: DocKind.MARKSHEET,
    FieldName.EXAM_CODE: DocKind.MARKSHEET,
    FieldName.FEE_CONCESSION: DocKind.MARKSHEET,
}


# What the person said when they made a declaration was about these values, and no others.
_ABOUT: dict[Declaration, frozenset[FieldName]] = {
    Declaration.NAME_VARIANT_SAME_PERSON: frozenset(
        {
            FieldName.MEMBER_NAME,
            FieldName.ACCOUNT_HOLDER_NAME,
            FieldName.CANDIDATE_NAME,
            FieldName.MARKSHEET_NAME,
        }
    ),
    Declaration.SERVICE_GAP_EXPLAINED: frozenset({FieldName.SERVICE_PERIODS}),
}


@dataclass(frozen=True)
class Paper:
    kind: DocKind
    sha256: str
    issued_on: date | None
    added_at: datetime
    fields: Mapping[FieldName, FieldValue]

    def attachment(self) -> Attachment:
        return Attachment(kind=self.kind, sha256=self.sha256, issued_on=self.issued_on)


@dataclass(frozen=True)
class Ask:
    """A question as a code and typed slots. The web app words it."""

    code: str
    field: FieldName | None = None
    declaration: Declaration | None = None
    doc: DocKind | None = None

    @property
    def key(self) -> str:
        parts = (self.code, self.field, self.declaration, self.doc)
        return ":".join(str(p) for p in parts if p)


@dataclass(frozen=True)
class Draft:
    payload: FilingPayload
    sources: Mapping[FieldName, DocKind] = field(default_factory=dict)


@dataclass(frozen=True)
class Fault:
    """A check that says FAIL or CANNOT_TELL, and the moves that might answer it."""

    check: Check
    moves: tuple[Move, ...]
    result: CheckResult


@dataclass(frozen=True)
class Repair:
    draft: Draft
    applied: list[Move]
    left: list[Fault]


def change(payload: FilingPayload, **values: Any) -> FilingPayload:
    """A changed copy that has been through validation again, which `model_copy` skips."""
    return FilingPayload.model_validate({**payload.model_dump(), **values})


def _still_true(declaration: Declaration, before: FilingPayload, after: FilingPayload) -> bool:
    return all(before.fields.get(f) == after.fields.get(f) for f in _ABOUT[declaration])


def with_fields(payload: FilingPayload, new: Mapping[FieldName, FieldValue]) -> FilingPayload:
    """The payload with new values, and without the declarations that were about the old ones."""
    changed = change(payload, fields={**payload.fields, **new})
    kept = [d for d in payload.declarations if _still_true(d, payload, changed)]
    return change(changed, declarations=kept)


def carry_over(
    before: Draft | None, rebuilt: Draft, edits: Iterable[Move], papers: Sequence[Paper]
) -> Draft:
    """A rebuilt draft with what the person had changed. A declaration comes along only if the
    values that it is about are still the same."""
    for move in edits:
        if not isinstance(move, AddDeclaration):
            rebuilt = apply_move(rebuilt, move, papers) or rebuilt
    if before is None:
        return rebuilt
    said = before.payload.declarations
    kept = [d for d in said if _still_true(d, before.payload, rebuilt.payload)]
    return replace(rebuilt, payload=change(rebuilt.payload, declarations=kept))


def _newest(papers: Iterable[Paper]) -> Paper | None:
    return max(papers, key=lambda p: (p.issued_on or date.min, p.added_at), default=None)


def choose_paper(
    papers: Sequence[Paper], kind: DocKind, exam_code: FieldValue | None = None
) -> Paper | None:
    """The newest paper of a kind. Mark sheets are chosen by the exam that the form is for."""
    found = [p for p in papers if p.kind is kind]
    if kind is DocKind.MARKSHEET and exam_code is not None:
        found = [p for p in found if p.fields.get(FieldName.EXAM_CODE) == exam_code]
    return _newest(found)


def which_exam(
    papers: Sequence[Paper], said: Mapping[FieldName, FieldValue], heard: str
) -> FieldValue | None:
    """The code the person gave, the only one on the papers, or the one they named by a word."""
    if FieldName.EXAM_CODE in said:
        return said[FieldName.EXAM_CODE]
    codes = {str(p.fields[FieldName.EXAM_CODE]) for p in papers if FieldName.EXAM_CODE in p.fields}
    if len(codes) == 1:
        return codes.pop()
    words = set(heard.casefold().replace("-", " ").split())
    named = {c for c in codes if any(len(w) > 3 and w in words for w in c.casefold().split("-"))}
    return named.pop() if len(named) == 1 else None


def build(
    checklist: Checklist,
    papers: Sequence[Paper],
    said: Mapping[FieldName, FieldValue],
    heard: str = "",
) -> tuple[Draft, list[Ask]]:
    """Exactly what the checklist asks for, and a question for each thing that is not there."""
    fields: dict[FieldName, FieldValue] = {}
    sources: dict[FieldName, DocKind] = {}
    exam = which_exam(papers, said, heard) if checklist.task is Task.EXAM_FORM else None
    for name in checklist.required_fields:
        if name in said:
            fields[name] = said[name]
            continue
        if checklist.task is Task.EXAM_FORM and exam is None:
            continue  # which exam decides which mark sheet, so ask that first
        value = _field_on(choose_paper(papers, _HOME[name], exam), name)
        if value is not None:
            fields[name] = value
            sources[name] = _HOME[name]
    asks = [Ask("NEED_FIELD", field=n) for n in checklist.required_fields if n not in fields]
    if FieldName.EXAM_CODE in {a.field for a in asks}:
        asks = [Ask("NEED_FIELD", field=FieldName.EXAM_CODE)]
    attachments: list[Attachment] = []
    for kind in checklist.required_docs:
        paper = choose_paper(papers, kind, exam)
        if paper is None:
            asks.append(Ask("NEED_PAPER", doc=kind))
        else:
            attachments.append(paper.attachment())
    missing = {a.doc for a in asks}
    # A missing paper explains its missing fields. One question is enough.
    asks = [a for a in asks if a.field is None or _HOME[a.field] not in missing]
    payload = FilingPayload(
        task=checklist.task,
        desk=DESK_FOR_TASK[checklist.task],
        edition=checklist.edition,
        fields=fields,
        attachments=attachments,
    )
    return Draft(payload, sources), asks


def _field_on(paper: Paper | None, name: FieldName) -> FieldValue | None:
    if paper is None:
        return None
    if name is FieldName.CLAIM_AMOUNT:
        name = FieldName.PASSBOOK_BALANCE
    return paper.fields.get(name)


# --- moves -------------------------------------------------------------------------------


def apply_move(draft: Draft, move: Move, papers: Sequence[Paper]) -> Draft | None:
    """The draft after the move, or None when the person's papers cannot support it.

    The caller must have the person's word before it passes an ADD_DECLARATION.
    """
    payload = draft.payload
    exam = payload.fields.get(FieldName.EXAM_CODE)
    match move:
        case TakeFieldFromDoc():
            paper = choose_paper(papers, move.doc, exam)
            value = _field_on(paper, move.field)
            if paper is None or value is None:
                return None
            if isinstance(value, list):
                value = _with_dates_from(payload.fields.get(move.field), value)
            # The office is shown the paper that the new value came from.
            changed = change(
                with_fields(payload, {move.field: value}), attachments=_attach(payload, paper)
            )
            return Draft(changed, {**draft.sources, move.field: move.doc})
        case AttachDoc():
            paper = choose_paper(papers, move.doc, exam)
            if paper is None:
                return None
            return replace(draft, payload=change(payload, attachments=_attach(payload, paper)))
        case AddDeclaration():
            if move.declaration in payload.declarations:
                return draft
            declared = [*payload.declarations, move.declaration]
            return replace(draft, payload=change(payload, declarations=declared))
        case AskUser():
            return None


def _attach(payload: FilingPayload, paper: Paper) -> list[Attachment]:
    kept = [a for a in payload.attachments if a.kind is not paper.kind]
    return [*kept, paper.attachment()]


def _with_dates_from(
    current: FieldValue | None, letter: Sequence[ServicePeriod]
) -> list[ServicePeriod]:
    """The employer's letter outranks the passbook for that employer's dates, and only for them."""
    periods = list(current) if isinstance(current, list) else []
    for stated in letter:
        same = [p for p in periods if p.employer_code == stated.employer_code]
        if same:
            old = min(same, key=lambda p: abs((p.start - stated.start).days))
            periods[periods.index(old)] = stated
        else:
            periods.append(stated)
    return sorted(periods, key=lambda p: (p.start, p.end))


# --- faults ------------------------------------------------------------------------------


def concerns(move: Move, check: Check) -> bool:
    """Whether a move can answer this check at all."""
    match check:
        case NamesMatch() | AtMostField():
            touched: set[object] = {check.field, check.other}
        case DocAttached() | DocMaxAgeDays() | DocIssuedOnOrAfter():
            touched = {check.doc}
        case _:
            touched = {check.field}
    if isinstance(check, MaxGapDays | NamesMatch):
        touched.add(check.waived_by)
    match move:
        case TakeFieldFromDoc() | AskUser():
            return move.field in touched
        case AttachDoc():
            return move.doc in touched
        case AddDeclaration():
            return move.declaration in touched


def repair(
    draft: Draft,
    wanted: Sequence[tuple[Check, Sequence[Move]]],
    papers: Sequence[Paper],
    evaluate: Evaluate,
) -> Repair:
    """Try each fix that needs only the person's papers. Keep one if it makes the check PASS and
    does not break a check that passed. Declarations are never made here."""
    applied: list[Move] = []
    checks = [c for c, _ in wanted]
    for check, moves in wanted:
        if evaluate(check, draft.payload) is CheckResult.PASS:
            continue
        passing = [c for c in checks if evaluate(c, draft.payload) is CheckResult.PASS]
        for move in moves:
            if isinstance(move, AddDeclaration | AskUser) or not concerns(move, check):
                continue
            tried = apply_move(draft, move, papers)
            if tried is not None and all(
                evaluate(c, tried.payload) is CheckResult.PASS for c in (check, *passing)
            ):
                draft = tried
                applied.append(move)
                break
    left = [
        Fault(c, tuple(m for m in moves if concerns(m, c)), result)
        for c, moves in wanted
        if (result := evaluate(c, draft.payload)) is not CheckResult.PASS
    ]
    return Repair(draft, applied, left)


def ask_about(
    fault: Fault, payload: FilingPayload, declined: Iterable[str], papers: Sequence[Paper]
) -> Ask:
    """The one question that could settle a fault the papers do not. Never a guess."""
    check = fault.check
    match check:
        case MaxGapDays():
            return _paper_or_statement(
                check, check.field, DocKind.SERVICE_LETTER, payload, declined, papers
            )
        case NamesMatch():
            return _paper_or_statement(
                check, check.other, _HOME[check.other], payload, declined, papers
            )
        case AtMostField() | FieldPresent():
            return Ask("NEED_FIELD", field=check.field)
        case DocAttached() | DocMaxAgeDays() | DocIssuedOnOrAfter():
            condition = check.when_true
            if condition is not None and condition not in payload.fields:
                return Ask("NEED_FIELD", field=condition)
            return Ask("NEED_PAPER", doc=check.doc)
        case _:
            return Ask("NEED_PAPER", doc=DocKind.SERVICE_LETTER)


def _paper_or_statement(
    check: MaxGapDays | NamesMatch,
    name: FieldName,
    doc: DocKind,
    payload: FilingPayload,
    declined: Iterable[str],
    papers: Sequence[Paper],
) -> Ask:
    """Nobody should state something that a paper they have not shown yet could correct. A paper
    that is there and settles nothing is asked for again only after a no to the statement."""
    paper = Ask("NEED_PAPER", doc=doc)
    if check.waived_by is None or _missing(check, payload):
        return paper
    statement = Ask("CONFIRM_DECLARATION", declaration=check.waived_by)
    shown = _field_on(choose_paper(papers, doc, payload.fields.get(FieldName.EXAM_CODE)), name)
    order = (paper, statement) if shown is None else (statement, paper)
    refused = set(declined)
    return next((ask for ask in order if ask.key not in refused), paper)


def _missing(check: MaxGapDays | NamesMatch, payload: FilingPayload) -> bool:
    names = {check.field, check.other} if isinstance(check, NamesMatch) else {check.field}
    return not names <= set(payload.fields)


_MARKS = ("available", "needs_doc")
_LETTER_DATES = TakeFieldFromDoc(
    move="TAKE_FIELD_FROM_DOC", field=FieldName.SERVICE_PERIODS, doc=DocKind.SERVICE_LETTER
)


def offers(
    check: Check, moves: Iterable[Move], draft: Draft, papers: Sequence[Paper]
) -> list[dict[str, Any]]:
    """The moves of a warning, papers first and statements last, each marked with what it takes:
    `available` now, or `needs_doc`. A statement has no mark, only its `declaration`."""
    wanted = [*moves]
    if isinstance(check, MaxGapDays):
        wanted.insert(0, _LETTER_DATES)
    wanted.sort(key=lambda m: 2 if isinstance(m, AddDeclaration) else isinstance(m, AskUser))
    found: list[dict[str, Any]] = []
    for move in wanted:
        marked: dict[str, Any] = move.model_dump(mode="json")
        if isinstance(move, TakeFieldFromDoc | AttachDoc):
            after = apply_move(draft, move, papers)
            too_old = isinstance(check, DocMaxAgeDays | DocIssuedOnOrAfter)
            if after == draft and not too_old:
                continue  # the paper is there and changes nothing
            # A paper that is too old and already attached helps only as a newer one.
            missing = after is None or after == draft
            marked |= {"needs_doc": move.doc.value} if missing else {"available": True}
        elif isinstance(move, AskUser):
            marked |= {"available": True}
        if marked not in found:
            found.append(marked)
    return found


def unmarked(move: Mapping[str, Any]) -> dict[str, Any]:
    """An offered move as the person sends it back."""
    return {k: v for k, v in move.items() if k not in _MARKS}


def refresh(draft: Draft, kind: DocKind, papers: Sequence[Paper]) -> Draft:
    """The draft with the newest paper of a kind that it already uses, and that paper's values."""
    payload = draft.payload
    paper = choose_paper(papers, kind, payload.fields.get(FieldName.EXAM_CODE))
    if paper is None:
        return draft
    new: dict[FieldName, FieldValue] = {}
    for name, source in draft.sources.items():
        value = _field_on(paper, name) if source is kind else None
        if isinstance(value, list) and kind is DocKind.SERVICE_LETTER:
            value = _with_dates_from(payload.fields.get(name), value)
        if value is not None:
            new[name] = value
    attachments = [paper.attachment() if a.kind is kind else a for a in payload.attachments]
    return replace(draft, payload=change(with_fields(payload, new), attachments=attachments))
