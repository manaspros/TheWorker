"""Run a skill's checks against a filing. Pure: the date and the name matcher are passed in.

A result is PASS only when the data needed to say so is there. Anything missing or doubtful is
CANNOT_TELL, so that a gap in what the agent knows is asked about and never waved through.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date

from theworker.contracts import (
    FIELD_TYPES,
    TASK_FIELDS,
    AtMostField,
    Attachment,
    Check,
    CheckResult,
    Declaration,
    DocAttached,
    DocIssuedOnOrAfter,
    DocKind,
    DocMaxAgeDays,
    FieldName,
    FieldPresent,
    FieldType,
    FilingPayload,
    MaxGapDays,
    NamesMatch,
    NoOverlap,
    ServicePeriod,
    SkillBody,
)

NameMatcher = Callable[[str, str], CheckResult]

_PASS, _FAIL, _CANNOT_TELL = CheckResult.PASS, CheckResult.FAIL, CheckResult.CANNOT_TELL


@dataclass(frozen=True)
class CheckRun:
    check: Check
    result: CheckResult


def evaluate(
    check: Check, payload: FilingPayload, on: date, match_names: NameMatcher
) -> CheckResult:
    """`on` is the date the filing is judged on: the caller's clock, never the host's."""
    match check:
        case MaxGapDays():
            return _waivable(_max_gap(check, payload), check.waived_by, payload)
        case NoOverlap():
            periods = _periods(payload, check.field)
            return _verdict(all(gap >= 0 for gap in gaps(periods))) if periods else _CANNOT_TELL
        case NamesMatch():
            return _names(check, payload, match_names)
        case FieldPresent():
            return _present(check.field, payload)
        case AtMostField():
            return _at_most(check, payload)
        case DocAttached():
            return _when(
                check.when_true, payload, lambda: _verdict(bool(_attached(payload, check.doc)))
            )
        case DocMaxAgeDays():
            return _when(
                check.when_true,
                payload,
                lambda: _dated(
                    payload, check.doc, on, lambda issued: (on - issued).days <= check.max_days
                ),
            )
        case DocIssuedOnOrAfter():
            return _when(
                check.when_true,
                payload,
                lambda: _dated(payload, check.doc, on, lambda issued: issued >= check.on_or_after),
            )


def applies(skill: SkillBody, payload: FilingPayload, on: date) -> bool:
    """A skill speaks only about the task and form edition it was learned on, until it expires."""
    return (
        skill.task is payload.task
        and skill.desk is payload.desk
        and skill.edition == payload.edition
        and on <= skill.expires_on
    )


def run(
    skill: SkillBody, payload: FilingPayload, on: date, match_names: NameMatcher
) -> list[CheckRun]:
    """Every check of a skill, or nothing if the skill does not apply to this filing."""
    if not applies(skill, payload, on):
        return []
    return [CheckRun(c, evaluate(c, payload, on, match_names)) for c in skill.checks]


def overall(results: Iterable[CheckResult]) -> CheckResult:
    """FAIL outranks CANNOT_TELL, which outranks PASS. No results at all prove nothing."""
    seen = set(results)
    if _FAIL in seen:
        return _FAIL
    return _PASS if seen == {_PASS} else _CANNOT_TELL


def gaps(periods: list[ServicePeriod]) -> list[int]:
    """Whole days not worked before each later period. Negative when periods overlap.

    Both ends of a period are worked days, so 30 June to 1 July is a gap of 0. Measured from the
    latest end so far, because a short job inside a longer one leaves no gap after it.
    """
    found: list[int] = []
    worked_until: date | None = None
    for period in sorted(periods, key=lambda p: (p.start, p.end)):
        if worked_until is None:
            worked_until = period.end
            continue
        found.append((period.start - worked_until).days - 1)
        worked_until = max(worked_until, period.end)
    return found


def _verdict(ok: bool) -> CheckResult:
    return _PASS if ok else _FAIL


def _periods(payload: FilingPayload, field: FieldName) -> list[ServicePeriod]:
    value = payload.fields.get(field)
    return value if isinstance(value, list) else []


def _waivable(
    result: CheckResult, waived_by: Declaration | None, payload: FilingPayload
) -> CheckResult:
    """A declaration answers a FAIL. It does not stand in for data that is not there."""
    if result is _FAIL and waived_by is not None and waived_by in payload.declarations:
        return _PASS
    return result


def _max_gap(check: MaxGapDays, payload: FilingPayload) -> CheckResult:
    periods = _periods(payload, check.field)
    if not periods:
        return _CANNOT_TELL
    return _verdict(all(gap <= check.max_days for gap in gaps(periods)))


def _names(check: NamesMatch, payload: FilingPayload, match_names: NameMatcher) -> CheckResult:
    a, b = _name(check.field, payload), _name(check.other, payload)
    if a is None or b is None:
        return _CANNOT_TELL
    # Both names are here and the person has declared that they are one person: that settles a
    # doubtful comparison as well as a failed one.
    if check.waived_by is not None and check.waived_by in payload.declarations:
        return _PASS
    return match_names(a, b)


def _name(field: FieldName, payload: FilingPayload) -> str | None:
    value = payload.fields.get(field)
    if FIELD_TYPES[field] is not FieldType.NAME or not isinstance(value, str):
        return None
    return value if value.strip() else None


def _present(field: FieldName, payload: FilingPayload) -> CheckResult:
    if field not in TASK_FIELDS[payload.task]:
        return _CANNOT_TELL
    value = payload.fields.get(field)
    if value is None or value == [] or (isinstance(value, str) and not value.strip()):
        return _FAIL
    return _PASS


def _at_most(check: AtMostField, payload: FilingPayload) -> CheckResult:
    a, b = _amount(check.field, payload), _amount(check.other, payload)
    return _CANNOT_TELL if a is None or b is None else _verdict(a <= b)


def _amount(field: FieldName, payload: FilingPayload) -> int | None:
    value = payload.fields.get(field)
    # bool is an int in Python. A negative amount is a misread paper, not a small claim.
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return None
    return value


def _when(
    condition: FieldName | None, payload: FilingPayload, then: Callable[[], CheckResult]
) -> CheckResult:
    """`when_true`: a plain False means that the rule asks nothing of this person."""
    if condition is None:
        return then()
    match payload.fields.get(condition):
        case True:
            return then()
        case False:
            return _PASS
        case _:
            return _CANNOT_TELL


def _attached(payload: FilingPayload, doc: DocKind) -> list[Attachment]:
    return [a for a in payload.attachments if a.kind is doc]


def _dated(
    payload: FilingPayload, doc: DocKind, on: date, good: Callable[[date], bool]
) -> CheckResult:
    """One good paper is enough. No paper, no date or a date in the future is CANNOT_TELL:
    whether the paper is there at all is DOC_ATTACHED's question."""
    dates = [a.issued_on for a in _attached(payload, doc)]
    known = [d for d in dates if d is not None and d <= on]
    if any(good(d) for d in known):
        return _PASS
    return _FAIL if known and len(known) == len(dates) else _CANNOT_TELL
