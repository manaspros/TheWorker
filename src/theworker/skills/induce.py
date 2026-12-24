"""Propose a skill from what happened, and refuse one that the evidence does not support.

A check is kept only if it would have made a difference: it FAILs on the filing as it was before
and PASSes on the one that worked. A check that passes on both proves nothing and is dropped.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from theworker.common import canonical, ids
from theworker.contracts import (
    AddDeclaration,
    AskUser,
    AtMostField,
    AttachDoc,
    Check,
    CheckResult,
    Declaration,
    DocAttached,
    DocIssuedOnOrAfter,
    DocKind,
    DocMaxAgeDays,
    FieldName,
    FieldPresent,
    FilingPayload,
    MaxGapDays,
    Move,
    NamesMatch,
    NoOverlap,
    ServicePeriod,
    SkillBody,
    TakeFieldFromDoc,
    Task,
)
from theworker.skills.checks import NameMatcher, evaluate, gaps
from theworker.skills.parse import unfit_part

MIN_SUCCESSES = 3
DEFAULT_LIFE_DAYS = 180
_MAX_CHECKS = 5
_MAX_MOVES = 5
# Offices set limits in round numbers of days. See `_customary`.
_ROUND_LIMITS = (365, 180, 120, 90, 60, 45, 30, 15, 7, 0)


@dataclass(frozen=True)
class SuccessTrace:
    """One accepted filing, with the agent's own first draft of it.

    The first draft matters: what the person had to change every time is what there is to learn.
    `moves` are the changes that were made, if they are known.
    """

    first_draft: FilingPayload
    accepted: FilingPayload
    accepted_on: date
    moves: tuple[Move, ...] = ()


@dataclass(frozen=True)
class Replay:
    before: tuple[CheckResult, ...]
    after: tuple[CheckResult, ...]

    @property
    def catches(self) -> bool:
        """Every check would have warned about the filing that went wrong."""
        return bool(self.before) and all(r is CheckResult.FAIL for r in self.before)

    @property
    def clears(self) -> bool:
        """Every check is content with the filing that was put right."""
        return bool(self.after) and all(r is CheckResult.PASS for r in self.after)

    @property
    def proves(self) -> bool:
        return self.catches and self.clears


def same_spelling(a: str, b: str) -> CheckResult:
    """The matcher for callers with no better one. It never says that two names differ."""
    same = _plain(a) == _plain(b)
    return CheckResult.PASS if same else CheckResult.CANNOT_TELL


def replay(
    checks: Sequence[Check],
    before: FilingPayload,
    after: FilingPayload,
    on: date,
    match_names: NameMatcher,
) -> Replay:
    """`proves` is what draft to candidate asks for when the skill came from a refusal."""
    return Replay(
        tuple(evaluate(c, before, on, match_names) for c in checks),
        tuple(evaluate(c, after, on, match_names) for c in checks),
    )


def from_refusal(
    refused: FilingPayload,
    checks: Sequence[Check],
    on_fail: Sequence[Move] = (),
    *,
    on: date,
    match_names: NameMatcher = same_spelling,
    fixed: FilingPayload | None = None,
    skill_id: str | None = None,
    version: int = 1,
    expires_on: date | None = None,
) -> SkillBody | None:
    """A draft skill from checks that someone (a model, or `checks_from_change`) proposed.

    Checks that do not FAIL on the refused payload are dropped, and so are those that do not PASS
    on `fixed` when it is known, do not belong to the task, or set a limit that may be a value of
    this person's. None means that nothing was left.
    """
    kept = [
        c
        for c in _distinct(checks)
        if evaluate(c, refused, on, match_names) is CheckResult.FAIL
        and (fixed is None or evaluate(c, fixed, on, match_names) is CheckResult.PASS)
    ]
    return _body(
        refused,
        kept,
        on_fail,
        skill_id=skill_id,
        version=version,
        expires_on=expires_on or on + timedelta(days=DEFAULT_LIFE_DAYS),
    )


def from_successes(
    traces: Sequence[SuccessTrace],
    *,
    match_names: NameMatcher = same_spelling,
    skill_id: str | None = None,
    version: int = 1,
    expires_on: date | None = None,
) -> SkillBody | None:
    """A draft skill from three or more successes that needed the same correction.

    Similar means the same task and edition, and a check that FAILs on the first draft and PASSes
    on the accepted filing in at least three of them. A check that says FAIL about any accepted
    filing is dropped, because the office has already shown it to be wrong.
    """
    if len(traces) < MIN_SUCCESSES:
        return None
    newest = max(traces, key=lambda t: t.accepted_on)
    form = (newest.accepted.task, newest.accepted.edition)
    alike = [
        t
        for t in traces
        if (t.accepted.task, t.accepted.edition) == form
        and (t.first_draft.task, t.first_draft.edition) == form
    ]

    def needed(check: Check, trace: SuccessTrace) -> bool:
        return replay(
            [check], trace.first_draft, trace.accepted, trace.accepted_on, match_names
        ).proves

    def refuted(check: Check) -> bool:
        return any(
            evaluate(check, t.accepted, t.accepted_on, match_names) is CheckResult.FAIL
            for t in alike
        )

    proposed = _distinct(c for t in alike for c in checks_from_change(t.first_draft, t.accepted))
    kept = [
        c for c in proposed if sum(needed(c, t) for t in alike) >= MIN_SUCCESSES and not refuted(c)
    ]
    kept = _loosest_gap_only(kept)[:_MAX_CHECKS]
    supporting = [t for t in alike if any(needed(c, t) for c in kept)]
    shared = (
        [m for m in supporting[0].moves if all(m in t.moves for t in supporting)]
        if (supporting)
        else []
    )
    return _body(
        newest.accepted,
        kept,
        shared,
        skill_id=skill_id,
        version=version,
        expires_on=expires_on or newest.accepted_on + timedelta(days=DEFAULT_LIFE_DAYS),
    )


def checks_from_change(before: FilingPayload, after: FilingPayload) -> list[Check]:
    """Checks that could explain why `after` was needed. They are guesses until replayed."""
    found: list[Check] = []
    for field in sorted(set(after.fields) - set(before.fields)):
        found.append(FieldPresent(op="FIELD_PRESENT", field=field))
    had = {a.kind for a in before.attachments}
    for doc in sorted({a.kind for a in after.attachments} - had):
        found.append(DocAttached(op="DOC_ATTACHED", doc=doc))
    if after.task is Task.PF_WITHDRAWAL:
        found += _gap_checks(before, after)
        found.append(NoOverlap(op="NO_OVERLAP", field=FieldName.SERVICE_PERIODS))
        found.append(
            AtMostField(
                op="AT_MOST_FIELD", field=FieldName.CLAIM_AMOUNT, other=FieldName.PASSBOOK_BALANCE
            )
        )
        pair = (FieldName.MEMBER_NAME, FieldName.ACCOUNT_HOLDER_NAME)
    else:
        pair = (FieldName.CANDIDATE_NAME, FieldName.MARKSHEET_NAME)
    found.append(
        NamesMatch(
            op="NAMES_MATCH",
            field=pair[0],
            other=pair[1],
            waived_by=Declaration.NAME_VARIANT_SAME_PERSON,
        )
    )
    return found


def default_moves(check: Check) -> list[Move]:
    """What to try when a check fails and nobody has said what worked."""
    match check:
        case MaxGapDays():
            return [
                TakeFieldFromDoc(
                    move="TAKE_FIELD_FROM_DOC", field=check.field, doc=DocKind.SERVICE_LETTER
                ),
                AddDeclaration(
                    move="ADD_DECLARATION", declaration=Declaration.SERVICE_GAP_EXPLAINED
                ),
            ]
        case NoOverlap():
            return [
                TakeFieldFromDoc(
                    move="TAKE_FIELD_FROM_DOC", field=check.field, doc=DocKind.SERVICE_LETTER
                )
            ]
        case NamesMatch():
            return [
                AskUser(move="ASK_USER", field=check.other),
                AddDeclaration(
                    move="ADD_DECLARATION", declaration=Declaration.NAME_VARIANT_SAME_PERSON
                ),
            ]
        case FieldPresent() | AtMostField():
            return [AskUser(move="ASK_USER", field=check.field)]
        case DocAttached() | DocMaxAgeDays() | DocIssuedOnOrAfter():
            return [AttachDoc(move="ATTACH_DOC", doc=check.doc)]


def _body(
    form: FilingPayload,
    checks: Sequence[Check],
    on_fail: Sequence[Move],
    *,
    skill_id: str | None,
    version: int,
    expires_on: date,
) -> SkillBody | None:
    fit = [c for c in checks if unfit_part(c, form.task) is None and _customary(c)][:_MAX_CHECKS]
    if not fit:
        return None
    moves = _distinct(m for m in on_fail if unfit_part(m, form.task) is None)
    moves = moves or _distinct(m for c in fit for m in default_moves(c))
    return SkillBody(
        skill_id=skill_id or ids.new("sk"),
        version=version,
        task=form.task,
        desk=form.desk,
        edition=form.edition,
        checks=fit,
        on_fail=moves[:_MAX_MOVES],
        expires_on=expires_on,
    )


def _customary(check: Check) -> bool:
    """A skill can be published. A limit that no office would choose may be the person's own gap,
    or the age or date of their paper, worked out from the filing or named in the letter."""
    match check:
        case MaxGapDays() | DocMaxAgeDays():
            return check.max_days in _ROUND_LIMITS
        case DocIssuedOnOrAfter():
            return check.on_or_after.day == 1
        case _:
            return True


def _gap_checks(before: FilingPayload, after: FilingPayload) -> list[Check]:
    """The limit is somewhere from the widest gap accepted without a word to one day under the
    gap that needed fixing. Take the highest round number in that range: the fewest warnings that
    the evidence allows. With no round number there, nothing is proposed."""
    wide = max(_periods_gaps(before), default=0)
    if wide <= 0:
        return []
    explained = Declaration.SERVICE_GAP_EXPLAINED in after.declarations
    accepted = 0 if explained else max([0, *_periods_gaps(after)])
    limit = next((n for n in _ROUND_LIMITS if accepted <= n < wide), None)
    if limit is None:
        return []
    return [
        MaxGapDays(
            op="MAX_GAP_DAYS",
            field=FieldName.SERVICE_PERIODS,
            max_days=limit,
            waived_by=Declaration.SERVICE_GAP_EXPLAINED,
        )
    ]


def _periods_gaps(payload: FilingPayload) -> list[int]:
    value = payload.fields.get(FieldName.SERVICE_PERIODS)
    periods: list[ServicePeriod] = value if isinstance(value, list) else []
    return gaps(periods)


def _loosest_gap_only(checks: list[Check]) -> list[Check]:
    limits = [c.max_days for c in checks if isinstance(c, MaxGapDays)]
    return [c for c in checks if not isinstance(c, MaxGapDays) or c.max_days == max(limits)]


def _distinct[T: (Check, Move)](items: Iterable[T]) -> list[T]:
    return list({canonical.dumps(item): item for item in items}.values())


def _plain(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", name).casefold().split())
