from __future__ import annotations

from datetime import date
from typing import Any

from theworker.contracts import (
    DESK_FOR_TASK,
    AddDeclaration,
    AskUser,
    AttachDoc,
    Attachment,
    CheckResult,
    Declaration,
    DocAttached,
    DocKind,
    FieldName,
    FieldPresent,
    FilingPayload,
    MaxGapDays,
    NamesMatch,
    ServicePeriod,
    TakeFieldFromDoc,
    Task,
)
from theworker.skills import induce
from theworker.skills.checks import overall, run
from theworker.skills.parse import unfit

ON = date(2026, 12, 1)
WAIVER = Declaration.SERVICE_GAP_EXPLAINED


def names(a: str, b: str) -> CheckResult:
    return CheckResult.PASS if a == b else CheckResult.FAIL


def pf(first_job_ends: str, *declared: Declaration, **over: Any) -> FilingPayload:
    fields: dict[FieldName, Any] = {
        FieldName.MEMBER_NAME: "Asha Kumari",
        FieldName.ACCOUNT_HOLDER_NAME: "Asha Kumari",
        FieldName.CLAIM_AMOUNT: 1000,
        FieldName.PASSBOOK_BALANCE: 1000,
        FieldName.SERVICE_PERIODS: [
            ServicePeriod(
                employer_code="EMP-NEELAM",
                start=date(2020, 4, 1),
                end=date.fromisoformat(first_job_ends),
            ),
            ServicePeriod(employer_code="EMP-SAGAR", start=date(2023, 7, 1), end=date(2026, 8, 31)),
        ],
    }
    fields.update({FieldName(k): v for k, v in over.items()})
    return FilingPayload(
        task=Task.PF_WITHDRAWAL,
        desk=DESK_FOR_TASK[Task.PF_WITHDRAWAL],
        edition="2026-A",
        fields=fields,
        attachments=[],
        declarations=list(declared),
    )


def exam(code: str, *docs: DocKind, edition: str = "2026-A", **over: Any) -> FilingPayload:
    fields: dict[FieldName, Any] = {
        FieldName.CANDIDATE_NAME: "Meena Devi",
        FieldName.MARKSHEET_NAME: "Meena Devi",
        FieldName.EXAM_CODE: code,
        **{FieldName(k): v for k, v in over.items()},
    }
    return FilingPayload(
        task=Task.EXAM_FORM,
        desk=DESK_FOR_TASK[Task.EXAM_FORM],
        edition=edition,
        fields=fields,
        attachments=[Attachment(kind=d, sha256="0" * 64) for d in docs],
    )


REFUSED = pf("2023-03-31")  # 91 days
FIXED = pf("2023-06-30")
GAP = MaxGapDays(op="MAX_GAP_DAYS", field=FieldName.SERVICE_PERIODS, max_days=60, waived_by=WAIVER)
MOVE = TakeFieldFromDoc(
    move="TAKE_FIELD_FROM_DOC", field=FieldName.SERVICE_PERIODS, doc=DocKind.SERVICE_LETTER
)
PHOTO = DocAttached(op="DOC_ATTACHED", doc=DocKind.PHOTO)

# --- from a refusal ----------------------------------------------------------------------


def test_a03_drafted_check_fails_on_the_refused_payload_and_passes_on_the_fix() -> None:
    body = induce.from_refusal(REFUSED, [GAP], [MOVE], on=ON)
    assert body is not None
    assert (body.checks, body.on_fail, body.version) == ([GAP], [MOVE], 1)
    replay = induce.replay(body.checks, REFUSED, FIXED, ON, names)
    assert replay.catches
    assert replay.clears
    assert replay.proves


def test_a_check_that_does_not_fail_on_the_refused_payload_is_dropped() -> None:
    lenient = GAP.model_copy(update={"max_days": 91})
    present = FieldPresent(op="FIELD_PRESENT", field=FieldName.CLAIM_AMOUNT)
    assert induce.from_refusal(REFUSED, [lenient, present], on=ON) is None
    body = induce.from_refusal(REFUSED, [lenient, GAP, present], on=ON)
    assert body is not None
    assert body.checks == [GAP]


def test_a_check_that_still_fails_on_the_fix_is_dropped() -> None:
    assert induce.from_refusal(REFUSED, [PHOTO], on=ON, fixed=FIXED) is None
    assert induce.from_refusal(REFUSED, [PHOTO], on=ON) is not None
    assert not induce.replay([PHOTO], REFUSED, FIXED, ON, names).proves


def test_a_check_that_cannot_tell_proves_nothing() -> None:
    unknown = REFUSED.model_copy(update={"fields": {}})
    assert induce.from_refusal(unknown, [GAP], on=ON) is None
    assert not induce.replay([GAP], unknown, FIXED, ON, names).proves
    assert not induce.replay([], REFUSED, FIXED, ON, names).proves


def test_proposals_that_do_not_belong_to_the_task_are_dropped() -> None:
    foreign = DocAttached(op="DOC_ATTACHED", doc=DocKind.MARKSHEET)
    stray = AskUser(move="ASK_USER", field=FieldName.EXAM_CODE)
    assert induce.from_refusal(REFUSED, [foreign], on=ON) is None
    body = induce.from_refusal(REFUSED, [foreign, GAP], [stray, MOVE], on=ON)
    assert body is not None
    assert (body.checks, body.on_fail) == ([GAP], [MOVE])
    assert unfit(body) is None


def test_a_new_version_keeps_the_id_it_is_given() -> None:
    body = induce.from_refusal(REFUSED, [GAP], on=ON, skill_id="sk_abcdefghijklmnop", version=2)
    assert body is not None
    assert (body.skill_id, body.version) == ("sk_abcdefghijklmnop", 2)
    assert body.expires_on == date(2027, 5, 30)
    assert MOVE in body.on_fail, "with no moves given, the usual ones for the check are used"


# --- from successes ----------------------------------------------------------------------


def trace(
    draft: FilingPayload, accepted: FilingPayload, day: int = 1, *moves: Any
) -> induce.SuccessTrace:
    return induce.SuccessTrace(draft, accepted, date(2026, 11, day), tuple(moves))


ATTACH = AttachDoc(move="ATTACH_DOC", doc=DocKind.PHOTO)


def photo_traces(n: int) -> list[induce.SuccessTrace]:
    sheet = DocKind.MARKSHEET
    out = []
    for i, code in enumerate(["SIM-A", "SIM-B", "SIM-C", "SIM-D"][:n], start=1):
        ask = AskUser(move="ASK_USER", field=FieldName.EXAM_CODE)
        extra = [ask] if i == 1 else []
        out.append(trace(exam(code, sheet), exam(code, sheet, DocKind.PHOTO), i, ATTACH, *extra))
    return out


def test_e05_three_similar_successes_propose_a_skill_that_catches_the_fourth() -> None:
    body = induce.from_successes(photo_traces(3))
    assert body is not None
    assert body.checks == [PHOTO]
    assert body.on_fail == [ATTACH], "only the move that every success shared"
    assert body.edition == "2026-A"
    assert unfit(body) is None
    fourth = exam("SIM-D", DocKind.MARKSHEET)
    assert overall(r.result for r in run(body, fourth, ON, names)) is CheckResult.FAIL


def test_e05_two_successes_are_not_enough() -> None:
    assert induce.from_successes(photo_traces(2)) is None
    # Three filings, but only two of them needed the change.
    whole = exam("SIM-C", DocKind.MARKSHEET, DocKind.PHOTO)
    assert induce.from_successes([*photo_traces(2), trace(whole, whole, 3)]) is None


def test_successes_that_needed_no_change_teach_nothing() -> None:
    whole = exam("SIM-C", DocKind.MARKSHEET, DocKind.PHOTO)
    assert induce.from_successes([trace(whole, whole, d) for d in (1, 2, 3)]) is None


def test_a_check_refuted_by_another_accepted_filing_is_not_proposed() -> None:
    bare = exam("SIM-D", DocKind.MARKSHEET)
    assert induce.from_successes([*photo_traces(3), trace(bare, bare, 5)]) is None


def test_successes_on_another_edition_do_not_count() -> None:
    old = photo_traces(2)
    sheet = DocKind.MARKSHEET
    new = trace(
        exam("SIM-C", sheet, edition="2026-B"),
        exam("SIM-C", sheet, DocKind.PHOTO, edition="2026-B"),
        9,
        ATTACH,
    )
    assert induce.from_successes([*old, new]) is None


def test_a_field_filled_in_every_time_becomes_a_presence_check() -> None:
    traces = [trace(exam(c), exam(c, fee_concession=False), d) for d, c in enumerate("ABC", 1)]
    body = induce.from_successes(traces)
    assert body is not None
    assert body.checks == [FieldPresent(op="FIELD_PRESENT", field=FieldName.FEE_CONCESSION)]
    assert body.on_fail == [AskUser(move="ASK_USER", field=FieldName.FEE_CONCESSION)]


def test_gap_limit_is_guessed_as_the_loosest_round_number_the_evidence_allows() -> None:
    fixes = [trace(pf(end), FIXED, d) for d, end in enumerate(["2023-03-31"] * 3, 1)]
    body = induce.from_successes(fixes)
    assert body is not None
    assert [c.max_days for c in body.checks if isinstance(c, MaxGapDays)] == [90]
    # An accepted, undeclared gap of 121 days rules every tighter limit out.
    long_gap = pf("2023-03-01")
    assert induce.from_successes([*fixes, trace(long_gap, long_gap, 9)]) is None


def test_declared_gaps_teach_a_check_that_the_declaration_waives() -> None:
    accepted = pf("2023-03-31", WAIVER)
    declare = AddDeclaration(move="ADD_DECLARATION", declaration=WAIVER)
    body = induce.from_successes([trace(REFUSED, accepted, d, declare) for d in (1, 2, 3)])
    assert body is not None
    assert body.on_fail == [declare]
    assert overall(r.result for r in run(body, accepted, ON, names)) is CheckResult.PASS


def test_the_default_matcher_never_claims_that_two_names_differ() -> None:
    wrong = pf("2023-06-30", account_holder_name="Ravi Kumar")
    traces = [trace(wrong, FIXED, d) for d in (1, 2, 3)]
    assert induce.from_successes(traces) is None
    body = induce.from_successes(traces, match_names=names)
    assert body is not None
    assert isinstance(body.checks[0], NamesMatch)
