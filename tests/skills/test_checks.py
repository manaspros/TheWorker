from __future__ import annotations

import random
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from theworker.contracts import (
    DESK_FOR_TASK,
    Attachment,
    Check,
    CheckResult,
    Declaration,
    DocKind,
    FieldName,
    FilingPayload,
    MaxGapDays,
    NoOverlap,
    ServicePeriod,
    SkillBody,
    Task,
)
from theworker.skills import checks

PASS, FAIL, CANNOT_TELL = CheckResult.PASS, CheckResult.FAIL, CheckResult.CANNOT_TELL
ON = date(2026, 12, 1)
_CHECK: TypeAdapter[Check] = TypeAdapter(Check)


def names(a: str, b: str) -> CheckResult:
    if "?" in a + b:
        return CANNOT_TELL
    return PASS if a.casefold() == b.casefold() else FAIL


def never(a: str, b: str) -> CheckResult:
    raise AssertionError("the matcher must not be asked")


def period(start: str, end: str, code: str = "EMP-TARA") -> ServicePeriod:
    return ServicePeriod(
        employer_code=code, start=date.fromisoformat(start), end=date.fromisoformat(end)
    )


def filing(
    task: Task = Task.PF_WITHDRAWAL,
    declarations: tuple[Declaration, ...] = (),
    docs: tuple[tuple[DocKind, str | None], ...] = (),
    **fields: Any,
) -> FilingPayload:
    return FilingPayload(
        task=task,
        desk=DESK_FOR_TASK[task],
        edition="2026-A",
        fields={FieldName(k): v for k, v in fields.items()},
        attachments=[
            Attachment(
                kind=kind, sha256="0" * 64, issued_on=date.fromisoformat(day) if day else None
            )
            for kind, day in docs
        ],
        declarations=list(declarations),
    )


def run(payload: FilingPayload, matcher: checks.NameMatcher = names, **check: Any) -> CheckResult:
    return checks.evaluate(_CHECK.validate_python(check), payload, ON, matcher)


GAP: dict[str, Any] = {"op": "MAX_GAP_DAYS", "field": "service_periods", "max_days": 60}
OVERLAP: dict[str, Any] = {"op": "NO_OVERLAP", "field": "service_periods"}
SAME: dict[str, Any] = {
    "op": "NAMES_MATCH",
    "field": "member_name",
    "other": "account_holder_name",
}
CLAIM: dict[str, Any] = {
    "op": "AT_MOST_FIELD",
    "field": "claim_amount",
    "other": "passbook_balance",
}


# --- service periods ---------------------------------------------------------------------


def test_ends_on_the_30th_and_starts_on_the_1st_is_no_gap() -> None:
    payload = filing(
        service_periods=[period("2020-04-01", "2023-06-30"), period("2023-07-01", "2026-08-31")]
    )
    assert run(payload, **{**GAP, "max_days": 0}) is PASS
    assert run(payload, **OVERLAP) is PASS


@pytest.mark.parametrize(
    ("last_day", "first_day", "gap"),
    [
        ("2023-06-30", "2023-07-02", 1),
        ("2024-02-28", "2024-03-01", 1),  # leap day
        ("2023-02-28", "2023-03-01", 0),
        ("2023-12-31", "2024-01-01", 0),
        ("2023-06-30", "2023-08-30", 60),
        ("2023-06-30", "2023-08-31", 61),
    ],
)
def test_gap_days_at_the_edges(last_day: str, first_day: str, gap: int) -> None:
    payload = filing(
        service_periods=[period("2020-01-01", last_day), period(first_day, "2026-01-01")]
    )
    assert run(payload, **{**GAP, "max_days": gap}) is PASS
    if gap:
        assert run(payload, **{**GAP, "max_days": gap - 1}) is FAIL


def test_same_day_handover_is_an_overlap_and_not_a_gap() -> None:
    payload = filing(
        service_periods=[period("2020-01-01", "2023-06-30"), period("2023-06-30", "2026-01-01")]
    )
    assert run(payload, **OVERLAP) is FAIL
    assert run(payload, **{**GAP, "max_days": 0}) is PASS


def test_a_short_job_inside_a_long_one_leaves_no_gap() -> None:
    payload = filing(
        service_periods=[
            period("2020-01-01", "2023-12-31"),
            period("2020-03-01", "2020-04-30", "EMP-SAGAR"),
            period("2024-01-01", "2026-01-01", "EMP-KIRAN"),
        ]
    )
    assert run(payload, **GAP) is PASS
    assert run(payload, **OVERLAP) is FAIL


@pytest.mark.parametrize("check", [GAP, OVERLAP])
def test_no_periods_is_cannot_tell(check: dict[str, Any]) -> None:
    assert run(filing(), **check) is CANNOT_TELL
    assert run(filing(service_periods=[]), **check) is CANNOT_TELL
    assert run(filing(service_periods=[period("2020-01-01", "2021-01-01")]), **check) is PASS


def test_gap_is_waived_only_by_the_named_declaration() -> None:
    periods = [period("2020-01-01", "2020-12-31"), period("2022-01-01", "2023-01-01")]
    waivable = {**GAP, "waived_by": "SERVICE_GAP_EXPLAINED"}
    explained = filing(Task.PF_WITHDRAWAL, (Declaration.SERVICE_GAP_EXPLAINED,))
    explained = explained.model_copy(update={"fields": {FieldName.SERVICE_PERIODS: periods}})
    other = explained.model_copy(update={"declarations": [Declaration.NAME_VARIANT_SAME_PERSON]})
    assert run(explained, **waivable) is PASS
    assert run(explained, **GAP) is FAIL
    assert run(other, **waivable) is FAIL
    # A declaration does not stand in for dates that nobody has.
    nothing = explained.model_copy(update={"fields": {}})
    assert run(nothing, **waivable) is CANNOT_TELL


# --- names -------------------------------------------------------------------------------


def test_names_use_the_matcher_that_was_passed_in() -> None:
    assert run(filing(member_name="Asha", account_holder_name="ASHA"), **SAME) is PASS
    assert run(filing(member_name="Asha", account_holder_name="Ravi"), **SAME) is FAIL
    assert run(filing(member_name="Asha?", account_holder_name="Asha"), **SAME) is CANNOT_TELL


def test_missing_or_blank_names_are_cannot_tell_without_asking() -> None:
    waivable = {**SAME, "waived_by": "NAME_VARIANT_SAME_PERSON"}
    declared = (Declaration.NAME_VARIANT_SAME_PERSON,)
    cases: list[dict[str, Any]] = [
        {"member_name": "Asha"},
        {"member_name": "Asha", "account_holder_name": "  "},
    ]
    for fields in cases:
        assert run(filing(**fields), never, **SAME) is CANNOT_TELL
        payload = filing(Task.PF_WITHDRAWAL, declared, **fields)
        assert run(payload, never, **waivable) is CANNOT_TELL


def test_declared_name_variant_settles_a_doubt() -> None:
    declared = (Declaration.NAME_VARIANT_SAME_PERSON,)
    fields: dict[str, Any] = {"member_name": "Asha?", "account_holder_name": "Aasha"}
    payload = filing(Task.PF_WITHDRAWAL, declared, **fields)
    assert run(payload, **{**SAME, "waived_by": "NAME_VARIANT_SAME_PERSON"}) is PASS
    assert run(payload, **SAME) is CANNOT_TELL


def test_a_check_on_the_wrong_kind_of_field_is_cannot_tell() -> None:
    payload = filing(member_name="Asha", claim_amount=5, passbook_balance=9)
    assert run(payload, never, **{**SAME, "other": "claim_amount"}) is CANNOT_TELL
    assert run(payload, **{**CLAIM, "other": "member_name"}) is CANNOT_TELL
    assert run(payload, op="FIELD_PRESENT", field="exam_code") is CANNOT_TELL


# --- fields and amounts ------------------------------------------------------------------


def test_field_present() -> None:
    check: dict[str, Any] = {"op": "FIELD_PRESENT", "field": "fee_concession"}
    assert run(filing(Task.EXAM_FORM, fee_concession=False), **check) is PASS
    assert run(filing(Task.EXAM_FORM), **check) is FAIL
    blank = filing(Task.EXAM_FORM, exam_code=" ")
    assert run(blank, op="FIELD_PRESENT", field="exam_code") is FAIL
    no_periods = filing(service_periods=[])
    assert run(no_periods, op="FIELD_PRESENT", field="service_periods") is FAIL


@pytest.mark.parametrize(
    ("claim", "balance", "expected"),
    [(100, 100, PASS), (101, 100, FAIL), (0, 0, PASS), (-1, 100, CANNOT_TELL)],
)
def test_at_most_field(claim: int, balance: int, expected: CheckResult) -> None:
    # Built without validation: the check must not rely on the contract to stop a negative amount.
    whole = filing(claim_amount=0, passbook_balance=0)
    amounts = {FieldName.CLAIM_AMOUNT: claim, FieldName.PASSBOOK_BALANCE: balance}
    payload = FilingPayload.model_construct(**{**dict(whole), "fields": amounts})
    assert run(payload, **CLAIM) is expected


@pytest.mark.parametrize("field", ["claim_amount", "passbook_balance"])
def test_the_contract_refuses_a_negative_amount(field: str) -> None:
    zero: dict[str, Any] = {field: 0}
    negative: dict[str, Any] = {field: -1}
    assert filing(**zero).fields == {FieldName(field): 0}
    with pytest.raises(ValidationError):
        filing(**negative)


def test_at_most_field_with_a_side_missing() -> None:
    assert run(filing(claim_amount=1), **CLAIM) is CANNOT_TELL
    assert run(filing(passbook_balance=1), **CLAIM) is CANNOT_TELL


# --- papers ------------------------------------------------------------------------------

CERT = DocKind.INCOME_CERTIFICATE
ATTACHED: dict[str, Any] = {"op": "DOC_ATTACHED", "doc": "INCOME_CERTIFICATE"}
AFTER: dict[str, Any] = {
    "op": "DOC_ISSUED_ON_OR_AFTER",
    "doc": "INCOME_CERTIFICATE",
    "on_or_after": "2026-04-01",
}
AGE: dict[str, Any] = {"op": "DOC_MAX_AGE_DAYS", "doc": "INCOME_CERTIFICATE", "max_days": 30}


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        ("2026-04-01", PASS),
        ("2026-03-31", FAIL),
        ("2026-12-01", PASS),
        ("2026-12-02", CANNOT_TELL),  # dated tomorrow
        (None, CANNOT_TELL),
    ],
)
def test_issued_on_or_after(day: str | None, expected: CheckResult) -> None:
    assert run(filing(Task.EXAM_FORM, docs=((CERT, day),)), **AFTER) is expected


@pytest.mark.parametrize(
    ("day", "expected"),
    [("2026-11-01", PASS), ("2026-10-31", FAIL), ("2026-12-01", PASS), ("2027-01-01", CANNOT_TELL)],
)
def test_max_age(day: str, expected: CheckResult) -> None:
    assert run(filing(Task.EXAM_FORM, docs=((CERT, day),)), **AGE) is expected


def test_a_date_check_with_no_paper_leaves_the_verdict_to_doc_attached() -> None:
    none = filing(Task.EXAM_FORM)
    assert run(none, **AFTER) is CANNOT_TELL
    assert run(none, **AGE) is CANNOT_TELL
    assert run(none, **ATTACHED) is FAIL


def test_two_copies_of_a_paper() -> None:
    old, new, undated = (CERT, "2025-05-12"), (CERT, "2026-05-20"), (CERT, None)
    assert run(filing(Task.EXAM_FORM, docs=(old, new)), **AFTER) is PASS
    assert run(filing(Task.EXAM_FORM, docs=(new, undated)), **AFTER) is PASS
    assert run(filing(Task.EXAM_FORM, docs=(old, undated)), **AFTER) is CANNOT_TELL


@pytest.mark.parametrize("check", [ATTACHED, AFTER, AGE])
def test_when_true(check: dict[str, Any]) -> None:
    conditional = {**check, "when_true": "fee_concession"}
    old = ((CERT, "2020-01-01"),)
    # Not a concession case: the rule asks nothing of this person, whatever is attached.
    assert run(filing(Task.EXAM_FORM, fee_concession=False), **conditional) is PASS
    assert run(filing(Task.EXAM_FORM, docs=old, fee_concession=False), **conditional) is PASS
    # Not known whether it applies, even when the paper itself would do.
    good = ((CERT, "2026-11-20"),)
    assert run(filing(Task.EXAM_FORM, docs=good), **conditional) is CANNOT_TELL
    assert run(filing(Task.EXAM_FORM, docs=good, fee_concession=True), **conditional) is PASS
    # A condition that is not a yes or no cannot be true or false.
    odd = {**check, "when_true": "exam_code"}
    assert run(filing(Task.EXAM_FORM, docs=good, exam_code="SIM-A"), **odd) is CANNOT_TELL


# --- whole skills ------------------------------------------------------------------------


def skill(**over: Any) -> SkillBody:
    base: dict[str, Any] = {
        "skill_id": "sk_abcdefghijklmnop",
        "version": 1,
        "task": "PF_WITHDRAWAL",
        "desk": "SIM_PF_OFFICE",
        "edition": "2026-A",
        "checks": [GAP, CLAIM],
        "expires_on": ON,
    }
    return SkillBody.model_validate({**base, **over})


def test_e08_a_skill_runs_through_its_last_day_and_not_after() -> None:
    payload = filing(claim_amount=9, passbook_balance=1)
    assert [r.result for r in checks.run(skill(), payload, ON, names)] == [CANNOT_TELL, FAIL]
    assert checks.run(skill(), payload, ON + timedelta(days=1), names) == []


def test_a_skill_says_nothing_about_another_task_or_edition() -> None:
    payload = filing(claim_amount=9, passbook_balance=1)
    assert checks.run(skill(edition="2026-B"), payload, ON, names) == []
    assert checks.run(skill(), filing(Task.EXAM_FORM), ON, names) == []


def test_overall_never_hides_a_doubt() -> None:
    assert checks.overall([PASS, PASS]) is PASS
    assert checks.overall([PASS, CANNOT_TELL]) is CANNOT_TELL
    assert checks.overall([CANNOT_TELL, FAIL, PASS]) is FAIL
    assert checks.overall([]) is CANNOT_TELL


# --- properties, fixed seed --------------------------------------------------------------


def _random_periods(rng: random.Random) -> list[ServicePeriod]:
    out = []
    for _ in range(rng.randint(1, 5)):
        start = date(2018, 1, 1) + timedelta(days=rng.randint(0, 500))
        out.append(
            ServicePeriod(
                employer_code="EMP-TARA",
                start=start,
                end=start + timedelta(days=rng.randint(0, 120)),
            )
        )
    return out


def _worked_days(periods: list[ServicePeriod]) -> list[date]:
    """The slow, obvious model: write down every day that was worked."""
    days = {p.start + timedelta(days=i) for p in periods for i in range((p.end - p.start).days + 1)}
    return sorted(days)


def test_property_gap_and_overlap_agree_with_counting_days() -> None:
    rng = random.Random(20261225)
    verdicts = set()
    for _ in range(1500):
        periods = _random_periods(rng)
        days = _worked_days(periods)
        widest = max(((b - a).days - 1 for a, b in pairwise(days)), default=0)
        limit = rng.choice([0, widest, max(widest - 1, 0), rng.randint(0, 200)])
        payload = filing(service_periods=periods)
        check = MaxGapDays(op="MAX_GAP_DAYS", field=FieldName.SERVICE_PERIODS, max_days=limit)
        result = checks.evaluate(check, payload, ON, never)
        assert result is (PASS if widest <= limit else FAIL)

        total = sum((p.end - p.start).days + 1 for p in periods)
        no_overlap = NoOverlap(op="NO_OVERLAP", field=FieldName.SERVICE_PERIODS)
        overlap = checks.evaluate(no_overlap, payload, ON, never)
        assert overlap is (PASS if total == len(days) else FAIL)
        verdicts |= {(result, overlap)}
    assert len(verdicts) == 4, "the generator must reach every combination"


def test_property_order_of_periods_does_not_matter() -> None:
    rng = random.Random(7)
    for _ in range(300):
        periods = _random_periods(rng)
        mixed = rng.sample(periods, len(periods))
        limit = rng.randint(0, 100)
        assert run(filing(service_periods=periods), **{**GAP, "max_days": limit}) is run(
            filing(service_periods=mixed), **{**GAP, "max_days": limit}
        )


def test_property_taking_data_away_never_makes_a_pass() -> None:
    """FIELD_PRESENT and DOC_ATTACHED ask whether data is there, so for them it is a FAIL."""
    rng = random.Random(11)
    all_checks = [
        GAP, OVERLAP, SAME, CLAIM,
        {**GAP, "waived_by": "SERVICE_GAP_EXPLAINED"},
        {**SAME, "waived_by": "NAME_VARIANT_SAME_PERSON"},
        {**AFTER, "when_true": "fee_concession"},
        {**AGE, "when_true": "fee_concession"},
        AFTER, AGE,
    ]  # fmt: skip
    for _ in range(600):
        check = rng.choice(all_checks)
        exam = check["op"].startswith("DOC")
        fields: dict[str, Any] = (
            {"fee_concession": rng.random() < 0.7}
            if exam
            else {
                "service_periods": _random_periods(rng),
                "member_name": "Asha",
                "account_holder_name": rng.choice(["Asha", "Ravi", "Asha?"]),
                "claim_amount": rng.randint(0, 50),
                "passbook_balance": rng.randint(0, 50),
            }
        )
        full = filing(
            Task.EXAM_FORM if exam else Task.PF_WITHDRAWAL,
            tuple(d for d in Declaration if rng.random() < 0.5),
            docs=((CERT, "2026-11-20"),) if exam else (),
            **fields,
        )
        if exam:
            bare = full.model_copy(update={"attachments": []})
            if check.get("when_true") and not fields["fee_concession"]:
                assert run(bare, **check) is PASS
                bare = bare.model_copy(update={"fields": {}})
        else:
            used = {str(check[k]) for k in ("field", "other") if k in check}
            gone = rng.choice(sorted(used))
            kept = {k: v for k, v in full.fields.items() if k.value != gone}
            bare = full.model_copy(update={"fields": kept})
        assert run(bare, **check) is CANNOT_TELL
