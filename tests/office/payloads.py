"""Filings built from the demo people, as their agents would build them."""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Any

from theworker.contracts import (
    Attachment,
    Declaration,
    Desk,
    DocKind,
    FilingPayload,
    Task,
)
from theworker.demo.people import ASHA, RAVI, Person


def _attach(person: Person, *kinds: DocKind, income_year: int = 0) -> list[Attachment]:
    found = []
    for paper in person.papers:
        if paper.kind not in kinds:
            continue
        if paper.kind is DocKind.INCOME_CERTIFICATE and paper.issued_on.year != income_year:
            continue
        digest = hashlib.sha256(person.path(paper).read_bytes()).hexdigest()
        found.append(Attachment(kind=paper.kind, sha256=digest, issued_on=paper.issued_on))
    return found


def _values(person: Person, kind: DocKind, label: str) -> list[str]:
    return [v for p in person.papers if p.kind is kind for k, v in p.lines if k == label]


def _payload(**parts: Any) -> dict[str, Any]:
    return FilingPayload.model_validate({"edition": "2026-A"} | parts).model_dump(mode="json")


def pf(
    person: Person = ASHA,
    *,
    corrected: bool = False,
    declarations: tuple[Declaration, ...] = (),
    claim: int | None = None,
) -> dict[str, Any]:
    periods = []
    for line in _values(person, DocKind.PASSBOOK, "Service period"):
        code, start, _, end = line.split()
        periods.append({"employer_code": code, "start": start, "end": end})
    kinds = [DocKind.PASSBOOK, DocKind.BANK_PROOF]
    if corrected:
        real = _values(person, DocKind.SERVICE_LETTER, "Last working day")[0]
        periods[0]["end"] = date.fromisoformat(real).isoformat()
        kinds.append(DocKind.SERVICE_LETTER)
    balance = int(_values(person, DocKind.PASSBOOK, "Passbook balance")[0])
    return _payload(
        task=Task.PF_WITHDRAWAL,
        desk=Desk.SIM_PF_OFFICE,
        fields={
            "member_name": person.name,
            "account_holder_name": _values(person, DocKind.BANK_PROOF, "Account holder name")[0],
            "service_periods": periods,
            "claim_amount": balance if claim is None else claim,
            "passbook_balance": balance,
        },
        attachments=_attach(person, *kinds),
        declarations=list(declarations),
    )


def exam(person: Person = RAVI, *, income_year: int = 2025) -> dict[str, Any]:
    concession = _values(person, DocKind.MARKSHEET, "Fee concession claimed")[0] == "yes"
    kinds = [DocKind.PHOTO] + ([DocKind.INCOME_CERTIFICATE] if concession else [])
    return _payload(
        task=Task.EXAM_FORM,
        desk=Desk.SIM_EXAM_BOARD,
        fields={
            "candidate_name": person.name,
            "marksheet_name": person.name,
            "exam_code": _values(person, DocKind.MARKSHEET, "Exam code")[0],
            "fee_concession": concession,
        },
        attachments=_attach(person, *kinds, income_year=income_year),
    )
