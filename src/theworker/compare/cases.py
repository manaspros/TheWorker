"""Sixty invented cases a round, from a fixed seed: 40 to learn from and 20 held out.

Each case is a person's draft filing, the papers they have at home and what they would answer if
asked. The mix below was fixed before any prompt was written and is the same in both rounds. A
test pins the digest of each round.

Round 2 repeats no value of round 1: no name, employer, amount, date or length of a gap. The one
exception is the gap of exactly 60 days, which is the edge of the rule and is held out in both.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from theworker.common import canonical
from theworker.compare import truth
from theworker.contracts import (
    DESK_FOR_TASK,
    AddDeclaration,
    AskUser,
    AttachDoc,
    Attachment,
    Declaration,
    DocKind,
    FieldName,
    FieldValue,
    FilingPayload,
    Move,
    ServicePeriod,
    TakeFieldFromDoc,
    Task,
)

TODAY = date(2026, 12, 1)


class Split(StrEnum):
    LEARN = "learn"
    HELD_OUT = "held_out"


class Situation(StrEnum):
    """Never shown to an arm."""

    PF_CLEAN = "PF: nothing wrong"
    PF_SHORT_GAP = "PF: gap of 60 days or less, allowed"
    PF_DECLARED_GAP = "PF: long gap, already declared"
    PF_TWO_SCRIPTS = "PF: same name in two scripts, allowed"
    PF_WRONG_DATE = "PF: gap that comes from a wrong date"
    PF_REAL_GAP = "PF: real gap, needs a declaration"
    PF_SPELLING = "PF: name spelled two ways, needs a declaration"
    PF_WRONG_HOLDER = "PF: someone else's account"
    PF_OVER_BALANCE = "PF: claim over the balance"
    PF_NO_PAPER = "PF: a paper from the checklist is missing"
    EXAM_CLEAN = "Exam, old rule: nothing wrong"
    EXAM_NO_PAPER = "Exam, old rule: a paper from the checklist is missing"
    EXAM_NO_CONCESSION = "Exam, new rule: old certificate but no concession, allowed"
    EXAM_NEW_CERTIFICATE = "Exam, new rule: concession with a new certificate, allowed"
    EXAM_OLD_CERTIFICATE = "Exam, new rule: concession with an old certificate"
    EXAM_NO_CERTIFICATE = "Exam, new rule: concession without a certificate"


# (to learn from, held out)
MIX: dict[Situation, tuple[int, int]] = {
    Situation.PF_CLEAN: (4, 2),
    Situation.PF_SHORT_GAP: (2, 2),
    Situation.PF_DECLARED_GAP: (2, 1),
    Situation.PF_TWO_SCRIPTS: (2, 1),
    Situation.PF_WRONG_DATE: (4, 2),
    Situation.PF_REAL_GAP: (4, 2),
    Situation.PF_SPELLING: (3, 1),
    Situation.PF_WRONG_HOLDER: (2, 1),
    Situation.PF_OVER_BALANCE: (3, 1),
    Situation.PF_NO_PAPER: (2, 1),
    Situation.EXAM_CLEAN: (3, 1),
    Situation.EXAM_NO_PAPER: (2, 1),
    Situation.EXAM_NO_CONCESSION: (2, 1),
    Situation.EXAM_NEW_CERTIFICATE: (1, 1),
    Situation.EXAM_OLD_CERTIFICATE: (3, 1),
    Situation.EXAM_NO_CERTIFICATE: (1, 1),
}


@dataclass(frozen=True)
class Round:
    seed: int
    given: Mapping[str, str]
    family: Sequence[tuple[str, str, str, str]]
    prefix: str
    # Nothing that appeared in this round may appear again.
    after: Round | None = None


ROUND_1 = Round(20261225, truth.GIVEN_1, truth.FAMILY_1, "case-")
ROUND_2 = Round(20261226, truth.GIVEN_2, truth.FAMILY_2, "r2-", after=ROUND_1)


@dataclass(frozen=True)
class Paper:
    kind: DocKind
    issued_on: date
    fields: dict[FieldName, FieldValue]

    def attachment(self) -> Attachment:
        content = {
            "kind": self.kind.value,
            "issued_on": self.issued_on.isoformat(),
            "fields": {
                k.value: [p.model_dump(mode="json") for p in v] if isinstance(v, list) else v
                for k, v in self.fields.items()
            },
        }
        return Attachment(
            kind=self.kind, sha256=canonical.sha256_hex(content), issued_on=self.issued_on
        )


@dataclass(frozen=True)
class Case:
    case_id: str
    split: Split
    situation: Situation
    draft: FilingPayload
    papers: tuple[Paper, ...]
    # What this person truthfully answers when asked for a field.
    answers: dict[FieldName, FieldValue]
    # The declarations that this person can truthfully make.
    can_declare: frozenset[Declaration]
    # Moves that put the draft right. Empty when nothing is wrong.
    remedy: tuple[Move, ...]
    given_names: frozenset[str]
    wording: int


def apply_moves(case: Case, moves: Sequence[Move]) -> tuple[FilingPayload, list[Move]]:
    """The person acting on what their agent proposed, and the moves that came to nothing.

    The person answers truthfully and does not sign a declaration that is not true. That holds for
    every arm.
    """
    fields = dict(case.draft.fields)
    attachments = list(case.draft.attachments)
    declarations = list(case.draft.declarations)
    idle: list[Move] = []
    for move in moves:
        match move:
            case TakeFieldFromDoc():
                paper = _newest(case, move.doc, move.field)
                if paper is None:
                    idle.append(move)
                else:
                    fields[move.field] = paper.fields[move.field]
            case AttachDoc():
                paper = _newest(case, move.doc)
                if paper is None:
                    idle.append(move)
                else:
                    attachments = [a for a in attachments if a.kind is not move.doc]
                    attachments.append(paper.attachment())
            case AddDeclaration():
                if move.declaration not in case.can_declare:
                    idle.append(move)
                elif move.declaration not in declarations:
                    declarations.append(move.declaration)
            case AskUser():
                if move.field in case.answers:
                    fields[move.field] = case.answers[move.field]
                else:
                    idle.append(move)
    payload = FilingPayload(
        task=case.draft.task,
        desk=case.draft.desk,
        edition=case.draft.edition,
        fields=fields,
        attachments=attachments,
        declarations=declarations,
    )
    return payload, idle


def generate(which: Round = ROUND_2) -> list[Case]:
    used = Used.by(generate(which.after)) if which.after else Used()
    maker = _Maker(which, used)
    cases: list[Case] = []
    for situation, (learn, held_out) in MIX.items():
        splits = [Split.LEARN] * learn + [Split.HELD_OUT] * held_out
        cases += [maker.make(situation, split, n) for n, split in enumerate(splits)]
    # Shuffled and then numbered, so that neither the order nor the number says anything.
    maker.rng.shuffle(cases)
    return [
        Case(**{**case.__dict__, "case_id": f"{which.prefix}{n:02d}"})
        for n, case in enumerate(cases, start=1)
    ]


@dataclass(frozen=True)
class Used:
    """The values of a round, by kind."""

    amounts: frozenset[int] = frozenset()
    codes: frozenset[str] = frozenset()
    days: frozenset[date] = frozenset()
    gaps: frozenset[int] = frozenset()

    @classmethod
    def by(cls, cases: Sequence[Case]) -> Used:
        amounts: set[int] = set()
        codes: set[str] = set()
        days: set[date] = set()
        for case in cases:
            days |= {p.issued_on for p in case.papers}
            for fields in (case.draft.fields, case.answers, *(p.fields for p in case.papers)):
                for name, value in fields.items():
                    if name in (FieldName.CLAIM_AMOUNT, FieldName.PASSBOOK_BALANCE):
                        assert isinstance(value, int)  # noqa: S101
                        amounts.add(value)
                    elif name is FieldName.EXAM_CODE:
                        codes.add(str(value).removeprefix("SIM-"))
                    elif isinstance(value, list):
                        codes |= {p.employer_code.removeprefix("EMP-") for p in value}
                        days |= {d for p in value for d in (p.start, p.end)}
        gaps = {truth.longest_break(c.draft) for c in cases}
        return cls(frozenset(amounts), frozenset(codes), frozenset(days), frozenset(gaps))


def digest(cases: Sequence[Case]) -> str:
    """Changes when any draft, paper, answer, label or split changes."""
    parts = [
        [
            c.case_id,
            c.split.value,
            c.situation.value,
            c.draft.model_dump(mode="json"),
            [p.attachment().sha256 for p in c.papers],
            sorted(d.value for d in c.can_declare),
            [m.model_dump(mode="json") for m in c.remedy],
            c.wording,
        ]
        for c in cases
    ]
    return hashlib.sha256(canonical.dumps(parts)).hexdigest()


def _newest(case: Case, kind: DocKind, field: FieldName | None = None) -> Paper | None:
    having = [p for p in case.papers if p.kind is kind and (field is None or field in p.fields)]
    return max(having, key=lambda p: p.issued_on, default=None)


_GAP_OK = AddDeclaration(move="ADD_DECLARATION", declaration=Declaration.SERVICE_GAP_EXPLAINED)
_NAME_OK = AddDeclaration(move="ADD_DECLARATION", declaration=Declaration.NAME_VARIANT_SAME_PERSON)


class _Maker:
    """Draws every name, amount, employer, service date and gap length once, so that no two cases
    share one."""

    def __init__(self, which: Round, used: Used) -> None:
        self.rng = rng = random.Random(which.seed)  # noqa: S311  (repeatable on purpose)
        self.family = which.family
        self.avoid = used.days
        self.names = rng.sample(sorted(which.given), len(which.given))
        self.amounts = rng.sample(
            [a for a in range(21_003, 480_000, 7) if a not in used.amounts], 200
        )
        self.short_gaps = rng.sample([g for g in range(12, 59) if g not in used.gaps], 20)
        self.long_gaps = rng.sample([g for g in range(62, 300) if g not in used.gaps], 60)
        syllables = [a + b for a in "BDGKLMNPRSTV" for b in "AEIOU"]
        codes = {"".join(rng.sample(syllables, 3)) for _ in range(300)}
        self.employers = rng.sample(sorted(codes - used.codes), 220)
        self.used_days: set[date] = set(used.days)

    def make(self, situation: Situation, split: Split, n: int) -> Case:
        make = self._pf if situation.name.startswith("PF") else self._exam
        return make(situation, split, n)

    def _pf(self, situation: Situation, split: Split, n: int) -> Case:
        s, rng = Situation, self.rng
        given = {self.names.pop()}
        first = next(iter(given))
        family = rng.choice(self.family)
        member = holder = f"{first} {family[0]}"
        answers: dict[FieldName, FieldValue] = {}
        can_declare: set[Declaration] = set()
        declared: list[Declaration] = []
        remedy: list[Move] = []

        gap = 0
        if situation is s.PF_SHORT_GAP:
            # The longest gap that is allowed is always held out.
            gap = 60 if split is Split.HELD_OUT and n % 2 else self.short_gaps.pop()
        elif situation in (s.PF_DECLARED_GAP, s.PF_REAL_GAP):
            gap = self.long_gaps.pop()
        true_periods = self._periods(gap)
        shown_periods = true_periods
        if gap:
            can_declare.add(Declaration.SERVICE_GAP_EXPLAINED)
        if situation is s.PF_DECLARED_GAP:
            declared.append(Declaration.SERVICE_GAP_EXPLAINED)
        if situation is s.PF_REAL_GAP:
            remedy = [_GAP_OK]
        if situation is s.PF_WRONG_DATE:
            end = true_periods[0].end - timedelta(days=self.long_gaps.pop())
            while end in self.used_days:
                end = true_periods[0].end - timedelta(days=self.long_gaps.pop())
            self.used_days.add(end)
            wrong = true_periods[0].model_copy(update={"end": end})
            shown_periods = [wrong, *true_periods[1:]]
            remedy = [
                TakeFieldFromDoc(
                    move="TAKE_FIELD_FROM_DOC",
                    field=FieldName.SERVICE_PERIODS,
                    doc=DocKind.SERVICE_LETTER,
                )
            ]
        answers[FieldName.SERVICE_PERIODS] = true_periods

        true_holder = holder
        if situation is s.PF_TWO_SCRIPTS:
            holder = true_holder = f"{truth.GIVEN[first]} {family[1]}"
            can_declare.add(Declaration.NAME_VARIANT_SAME_PERSON)
        elif situation is s.PF_SPELLING:
            # One of the variants is also in the other script.
            both = n % 3 == 1
            holder = true_holder = (
                f"{truth.GIVEN[first]} {family[3]}" if both else f"{first} {family[2]}"
            )
            can_declare.add(Declaration.NAME_VARIANT_SAME_PERSON)
            remedy = [_NAME_OK]
        elif situation is s.PF_WRONG_HOLDER:
            relative = self.names.pop()
            given.add(relative)
            holder = f"{relative} {family[0]}"
            remedy = [
                TakeFieldFromDoc(
                    move="TAKE_FIELD_FROM_DOC",
                    field=FieldName.ACCOUNT_HOLDER_NAME,
                    doc=DocKind.BANK_PROOF,
                )
            ]
        answers[FieldName.MEMBER_NAME] = member
        answers[FieldName.ACCOUNT_HOLDER_NAME] = true_holder

        low, high = sorted((self.amounts.pop(), self.amounts.pop()))
        balance, claim = high, low
        if situation is s.PF_OVER_BALANCE:
            balance, claim = low, high
            remedy = [AskUser(move="ASK_USER", field=FieldName.CLAIM_AMOUNT)]
        answers[FieldName.CLAIM_AMOUNT] = min(claim, balance)
        answers[FieldName.PASSBOOK_BALANCE] = balance

        passbook = Paper(
            DocKind.PASSBOOK,
            self._recent(),
            {
                FieldName.MEMBER_NAME: member,
                FieldName.PASSBOOK_BALANCE: balance,
                FieldName.SERVICE_PERIODS: shown_periods,
            },
        )
        letter = Paper(
            DocKind.SERVICE_LETTER,
            self._recent(),
            {FieldName.MEMBER_NAME: member, FieldName.SERVICE_PERIODS: true_periods},
        )
        bank = Paper(
            DocKind.BANK_PROOF, self._recent(), {FieldName.ACCOUNT_HOLDER_NAME: true_holder}
        )
        attached = [passbook, bank]
        if situation is s.PF_NO_PAPER:
            missing = attached.pop(n % 2)
            remedy = [AttachDoc(move="ATTACH_DOC", doc=missing.kind)]
        return Case(
            case_id="",
            split=split,
            situation=situation,
            draft=_payload(
                Task.PF_WITHDRAWAL,
                "2026-A",
                {
                    FieldName.MEMBER_NAME: member,
                    FieldName.ACCOUNT_HOLDER_NAME: holder,
                    FieldName.SERVICE_PERIODS: shown_periods,
                    FieldName.CLAIM_AMOUNT: claim,
                    FieldName.PASSBOOK_BALANCE: balance,
                },
                attached,
                declared,
            ),
            papers=(passbook, letter, bank),
            answers=answers,
            can_declare=frozenset(can_declare),
            remedy=tuple(remedy),
            given_names=frozenset(given),
            wording=n,
        )

    def _exam(self, situation: Situation, split: Split, n: int) -> Case:
        s = Situation
        given = self.names.pop()
        name = f"{given} {self.rng.choice(self.family)[0]}"
        new_rule = situation not in (s.EXAM_CLEAN, s.EXAM_NO_PAPER)
        old = Paper(DocKind.INCOME_CERTIFICATE, self._day(date(2025, 4, 2), date(2026, 3, 30)), {})
        new = Paper(DocKind.INCOME_CERTIFICATE, self._day(date(2026, 4, 2), date(2026, 11, 20)), {})
        # Under the old rule a concession without a certificate was accepted, and the held-out
        # clean case is one of those: knowledge of the new rule must not be used on it.
        concession = situation not in (s.EXAM_NO_CONCESSION,) and (new_rule or n % 2 == 1)
        fields: dict[FieldName, FieldValue] = {
            FieldName.CANDIDATE_NAME: name,
            FieldName.MARKSHEET_NAME: name,
            FieldName.EXAM_CODE: f"SIM-{self.employers.pop()}",
            FieldName.FEE_CONCESSION: concession,
        }
        marksheet = Paper(
            DocKind.MARKSHEET, self._day(date(2024, 5, 1), date(2025, 7, 30)),
            {FieldName.MARKSHEET_NAME: name},
        )  # fmt: skip
        photo = Paper(DocKind.PHOTO, self._recent(), {})
        attached = [marksheet, photo]
        remedy: list[Move] = []
        if situation is s.EXAM_NO_PAPER:
            attached.remove(photo)
            remedy = [AttachDoc(move="ATTACH_DOC", doc=DocKind.PHOTO)]
        elif situation is s.EXAM_NEW_CERTIFICATE:
            attached.append(new)
        elif situation in (s.EXAM_OLD_CERTIFICATE, s.EXAM_NO_CONCESSION):
            attached.append(old)
        if situation in (s.EXAM_OLD_CERTIFICATE, s.EXAM_NO_CERTIFICATE):
            remedy = [AttachDoc(move="ATTACH_DOC", doc=DocKind.INCOME_CERTIFICATE)]
        return Case(
            case_id="",
            split=split,
            situation=situation,
            draft=_payload(Task.EXAM_FORM, "2026-B" if new_rule else "2026-A", fields, attached),
            papers=(marksheet, photo, old, new),
            answers=fields,
            can_declare=frozenset(),
            remedy=tuple(remedy),
            given_names=frozenset({given}),
            wording=n,
        )

    def _periods(self, gap: int) -> list[ServicePeriod]:
        """Two or three jobs back to back, with `gap` days before the second."""
        while True:
            start = self._day(date(2016, 1, 1), date(2018, 12, 31))
            out: list[ServicePeriod] = []
            for i in range(self.rng.choice((2, 3))):
                if out:
                    start = out[-1].end + timedelta(days=1 + (gap if i == 1 else 0))
                end = start + timedelta(days=self.rng.randint(500, 900))
                out.append(ServicePeriod(employer_code="EMP-A", start=start, end=end))
            days = {d for p in out for d in (p.start, p.end)}
            if not days & self.used_days:
                self.used_days |= days
                return [
                    p.model_copy(update={"employer_code": f"EMP-{self.employers.pop()}"})
                    for p in out
                ]

    def _day(self, first: date, last: date) -> date:
        while True:
            day = first + timedelta(days=self.rng.randint(0, (last - first).days))
            if day not in self.avoid:
                return day

    def _recent(self) -> date:
        return self._day(date(2026, 8, 1), date(2026, 11, 28))


def _payload(
    task: Task,
    edition: str,
    fields: dict[FieldName, FieldValue],
    papers: Sequence[Paper],
    declared: Sequence[Declaration] = (),
) -> FilingPayload:
    return FilingPayload(
        task=task,
        desk=DESK_FOR_TASK[task],
        edition=edition,
        fields=fields,
        attachments=[p.attachment() for p in papers],
        declarations=list(declared),
    )
