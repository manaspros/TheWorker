"""What a drafted check must hold before the live brain gives it to anyone."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from theworker.agent.brain import BrainUnavailable, CheckDraft
from theworker.agent.brain_sarvam import SarvamBrain
from theworker.contracts import Task

from .conftest import Fake, chat
from .letters import ATTACHED, CERTIFICATE, CONCESSION, EXAM, SINCE, Letter

CUT_OFF = Letter(
    "cut-off",
    "SIMULATED LETTER\n\nYou claimed the fee concession. The income certificate must be issued on "
    "or after 15 July 2026. Yours is dated 2 March 2026.",
    ((SINCE, CERTIFICATE, "2026-07-15", CONCESSION),),
    task=EXAM,
    papers={"MARKSHEET": "2025-05-20", "PHOTO": "2026-10-01", CERTIFICATE: "2026-03-02"},
)
NOTICE_EN = (
    "SIMULATED NOTICE. Candidates who claim the fee concession must attach an income certificate "
    "issued on or after 15 July 2026."
)
NOTICE_HI = (
    "नमूना सूचना। फ़ीस में छूट माँगने वालों को 15 जुलाई 2026 को या उसके बाद जारी आय प्रमाण पत्र लगाना होगा।"
)
ISSUED = {"op": SINCE, "doc": CERTIFICATE, "on_or_after": "2026-07-15"}
BARE = {"op": ATTACHED, "doc": CERTIFICATE}


@pytest.fixture
def brain(fake: Fake) -> SarvamBrain:
    return SarvamBrain(fake.sarvam)


def answer(fake: Fake, *replies: list[dict[str, Any]]) -> None:
    fake.replies += [chat({"checks": checks}) for checks in replies]


def refuse(brain: SarvamBrain, letter: Letter) -> CheckDraft | None:
    try:
        return brain.draft_check(letter.text, letter.refused())
    except BrainUnavailable:
        return None


def test_a_cut_off_date_that_the_check_leaves_out_is_asked_for_again(
    fake: Fake, brain: SarvamBrain
) -> None:
    answer(fake, [{**BARE, "on_or_after": "2026-07-15"}], [ISSUED])
    draft = refuse(brain, CUT_OFF)
    assert draft is not None
    (check,) = draft.checks
    assert check.op == "DOC_ISSUED_ON_OR_AFTER"
    assert (check.on_or_after, check.when_true) == (date(2026, 7, 15), CONCESSION)
    assert len(fake.requests) == 2


def test_a_cut_off_date_that_is_also_the_persons_own_date_still_counts(
    fake: Fake, brain: SarvamBrain
) -> None:
    letter = replace(CUT_OFF, papers={**CUT_OFF.papers, "PHOTO": "2026-07-15"})
    answer(fake, [BARE], [ISSUED])
    draft = refuse(brain, letter)
    assert draft is not None
    assert [c.op for c in draft.checks] == [SINCE]


@pytest.mark.parametrize("day", ["2026-07-15", "15 July 2026"])
def test_an_absent_paper_keeps_its_cut_off_date(fake: Fake, brain: SarvamBrain, day: str) -> None:
    text = (
        "SIMULATED LETTER\n\nThe fee concession needs an income certificate issued on or after "
        "15 July 2026. There was none with your form."
    )
    answer(fake, [{**ISSUED, "on_or_after": day}, BARE])
    draft = refuse(brain, Letter("absent", text, None, task=EXAM))
    assert draft is not None
    assert [c.op for c in draft.checks] == [SINCE]
    assert len(fake.requests) == 1


@pytest.mark.parametrize("text", [NOTICE_EN, NOTICE_HI])
def test_g03_a_notice_whose_date_no_check_covers_is_unclear(
    fake: Fake, brain: SarvamBrain, text: str
) -> None:
    answer(fake, [BARE], [BARE])
    draft = brain.check_from_notice(text, Task.EXAM_FORM)
    # The written rules answer after two bad ones, and they are held to the same test.
    assert draft is None or [c.op for c in draft.checks] == [SINCE]


def test_g03_english_and_hindi_give_the_same_check(fake: Fake, brain: SarvamBrain) -> None:
    answer(fake, [ISSUED], [BARE, ISSUED])
    drafts = [brain.check_from_notice(t, Task.EXAM_FORM) for t in (NOTICE_EN, NOTICE_HI)]
    assert drafts[0] is not None
    assert drafts[1] is not None
    assert drafts[0].checks == drafts[1].checks


@pytest.mark.parametrize(
    "text",
    [
        NOTICE_EN + " The certificate must be signed by the head of the school.",
        NOTICE_EN + " Candidates must also attach a photograph.",
        NOTICE_EN + " They must bring it to the office.",
        NOTICE_HI + " उन्हें फ़ोटो भी लगानी होगी।",
        NOTICE_HI + " प्रमाण पत्र पर हस्ताक्षर ज़रूरी है।",
    ],
)
def test_g03_a_duty_that_no_check_covers_makes_the_notice_unclear(
    fake: Fake, brain: SarvamBrain, text: str
) -> None:
    answer(fake, [ISSUED], [ISSUED])
    assert brain.check_from_notice(text, Task.EXAM_FORM) is None


def test_g03_a_duty_the_model_cannot_put_into_a_check_makes_the_notice_unclear(
    fake: Fake, brain: SarvamBrain
) -> None:
    answer(fake, [ISSUED, {"op": "OTHER_RULE"}])
    assert brain.check_from_notice(NOTICE_EN, Task.EXAM_FORM) is None
    assert len(fake.requests) == 1


@pytest.mark.parametrize("pair", [("member_name", "account_holder_name")])
def test_a_name_refusal_asks_about_the_papers_name_in_either_order(
    fake: Fake, brain: SarvamBrain, pair: tuple[str, str]
) -> None:
    letter = Letter(
        "names",
        "SIMULATED LETTER\n\nThe member's name and the name on the bank account are not the same.",
        (("NAMES_MATCH",),),
        names=("Kavita Rao", "Meena Joshi"),
    )
    for field, other in (pair, pair[::-1]):
        answer(fake, [{"op": "NAMES_MATCH", "field": field, "other": other}])
        draft = refuse(brain, letter)
        assert draft is not None
        (check,) = draft.checks
        assert check.op == "NAMES_MATCH"
        assert (check.field, check.other) == pair
        asked = [m.field for m in draft.on_fail if m.move == "ASK_USER"]
        assert asked == ["account_holder_name"]


GAP = "SIMULATED LETTER\n\nThere is a gap of 91 days between your two employers."


@pytest.mark.parametrize(
    ("text", "days", "limit"),
    [
        (GAP, 91, 0),
        (GAP, None, 0),
        (GAP + " Gaps over 45 days need proof.", 45, 45),
        (GAP + " Gaps over 45 days need proof.", 91, None),
        (GAP + " Gaps over twenty days need proof.", None, None),
    ],
)
def test_a03_a_persons_own_gap_is_never_the_limit(
    fake: Fake, brain: SarvamBrain, text: str, days: int | None, limit: int | None
) -> None:
    letter = Letter("gap", text, None, first_ends=date(2021, 5, 31), next_starts=date(2021, 8, 31))
    answer(fake, *[[{"op": "MAX_GAP_DAYS", "days": days}]] * 2)
    draft = refuse(brain, letter)
    if draft is not None and draft.by == "sarvam":
        assert [c.max_days for c in draft.checks if c.op == "MAX_GAP_DAYS"] == [limit]
    else:
        assert limit is None


def test_two_reasons_in_one_letter_are_both_kept(fake: Fake, brain: SarvamBrain) -> None:
    letter = Letter(
        "two",
        GAP + " Gaps over 45 days need proof. Your passbook is also too old: it must be issued on "
        "or after 1 August 2026.",
        None,
        first_ends=date(2021, 5, 31),
        next_starts=date(2021, 8, 31),
        papers={"PASSBOOK": "2026-02-02", "BANK_PROOF": "2026-09-05"},
    )
    gap = {"op": "MAX_GAP_DAYS", "days": 45}
    passbook = {"op": SINCE, "doc": "PASSBOOK", "on_or_after": "2026-08-01"}
    answer(fake, [gap, passbook, {"op": "NAMES_MATCH"}])
    draft = refuse(brain, letter)
    assert draft is not None
    assert {c.op for c in draft.checks} == {"MAX_GAP_DAYS", SINCE}


def test_an_age_limit_is_not_lost_in_a_bare_check(fake: Fake, brain: SarvamBrain) -> None:
    text = "SIMULATED NOTICE. All candidates must attach a photograph not older than 90 days."
    bare = {"op": ATTACHED, "doc": "PHOTO"}
    answer(fake, [bare], [{"op": "DOC_MAX_AGE_DAYS", "doc": "PHOTO", "days": 90}])
    draft = brain.check_from_notice(text, Task.EXAM_FORM)
    assert draft is not None
    assert [c.op for c in draft.checks] == ["DOC_MAX_AGE_DAYS"]


def test_the_schema_has_no_place_for_a_date_that_would_be_lost(
    fake: Fake, brain: SarvamBrain
) -> None:
    answer(fake, [ISSUED])
    brain.check_from_notice(NOTICE_EN, Task.EXAM_FORM)
    schema = json.loads(fake.requests[0].content)["response_format"]["json_schema"]["schema"]
    shapes = schema["properties"]["checks"]["items"]["anyOf"]
    dated = [s["properties"]["op"]["enum"] for s in shapes if "on_or_after" in s["properties"]]
    assert dated == [[SINCE]]
