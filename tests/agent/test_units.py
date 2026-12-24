"""Parts that need no database."""

from __future__ import annotations

import io
from datetime import UTC, date, datetime

import pytest
from pypdf import PdfWriter

from theworker.agent import drafting, names, reading, registry, speech, steps
from theworker.agent.drafting import Draft, Fault, Paper
from theworker.agent.settings import Settings
from theworker.common.signing import Keypair
from theworker.contracts import (
    DESK_FOR_TASK,
    AddDeclaration,
    CheckResult,
    Declaration,
    DocKind,
    FieldName,
    FieldValue,
    FilingPayload,
    MaxGapDays,
    NamesMatch,
    ServicePeriod,
    Task,
)
from theworker.demo.people import PEOPLE

ENV = {
    "TW_DATABASE_URL": "postgresql://x",
    "TW_CITIZEN": "asha",
    "TW_OWNER_TOKEN": "secret-owner",
    "TW_SIGNING_SECRET": Keypair.generate().secret(),
    "TW_OFFICE_TOKEN": "secret-office",
    "TW_OFFICE_PUBLIC_KEY": "k",
}


def test_a_lease_outlasts_a_whole_request() -> None:
    settings = Settings.from_env(ENV)
    assert settings.http_timeout * 3 < settings.lease_seconds
    with pytest.raises(ValueError, match="outlast"):
        Settings.from_env(ENV | {"TW_HTTP_TIMEOUT": "5"})


def test_settings_do_not_print_secrets() -> None:
    shown = repr(Settings.from_env(ENV))
    assert not any(ENV[k] in shown for k in ENV if "TOKEN" in k or "SECRET" in k)


@pytest.mark.parametrize(
    ("a", "b", "result"),
    [
        ("Asha Kumari", "आशा कुमारी", "PASS"),
        ("Ravi Kumar", "ravi  kumar", "PASS"),
        ("Asha Kumari", "Ravi Kumar", "FAIL"),
        ("Asha Kumari", "मीना देवी", "FAIL"),
        ("Suneeta Rao", "Sunita Rao", "CANNOT_TELL"),
        ("Smt. Asha Kumari", "KUMARI ASHA", "PASS"),
    ],
)
def test_names_across_scripts(a: str, b: str, result: str) -> None:
    assert names.match(a, b) == result
    assert names.match(b, a) == result


@pytest.mark.parametrize("person", sorted(PEOPLE))
def test_every_demo_paper_is_read(person: str) -> None:
    who = PEOPLE[person]
    for paper in who.papers:
        if paper.kind is DocKind.PHOTO:
            continue
        text = reading.pdf_text(who.path(paper).read_bytes())
        assert text is not None
        fields = reading.fields_from(paper.kind, reading.labels(text))
        if paper.kind is not DocKind.INCOME_CERTIFICATE:
            assert fields, paper.filename
    # The dates that decide the story.
    if person == "asha":
        letter = next(p for p in who.papers if p.kind is DocKind.SERVICE_LETTER)
        text = reading.pdf_text(who.path(letter).read_bytes()) or ""
        fields = reading.fields_from(letter.kind, reading.labels(text))
        periods = fields[FieldName.SERVICE_PERIODS]
        assert isinstance(periods, list)
        assert [str(p.end) for p in periods] == ["2023-06-30"]


@pytest.mark.parametrize(
    ("text", "task"),
    [
        ("मेरा पीएफ निकलवा दो", Task.PF_WITHDRAWAL),
        ("Withdraw my provident fund", Task.PF_WITHDRAWAL),
        ("परीक्षा का फ़ॉर्म भर दो", Task.EXAM_FORM),
        ("Fill my exam form", Task.EXAM_FORM),
        ("What is the weather", None),
    ],
)
def test_requests_are_understood(text: str, task: Task | None) -> None:
    assert reading.request_task(text) is task


def test_speech_covers_every_state_in_both_languages() -> None:
    states = {
        "INTAKE", "READING", "NEEDS_INPUT", "AWAITING_APPROVAL", "SENDING", "UNCLEAR", "FILED",
        "REFUSED", "FIXING", "RULE_CHANGED", "DONE", "CANCELLED",
    }  # fmt: skip
    for state in states:
        for task in Task:
            assert speech.about(task, state, [], 0, "en-IN").isascii()
            assert not speech.about(task, state, [], 1, "hi-IN").isascii()
    assert "accepted" not in speech.about("EXAM_FORM", "FILED", [], 0, "en-IN")


def test_every_timer_kind_has_a_handler() -> None:
    kinds = {"STEP", "POLL", "FOLLOW_UP", "NOTICES", "RULE", "LEARN", "RECHECK", "CREDIT"}
    assert kinds | {"EXPIRY", "PEER", "MIRROR", "CALL", "TRANSLATE"} == set(steps.HANDLERS)


_RULE = (
    "SIMULATED NOTICE. From edition 2026-B, every candidate who claims the fee concession must"
    " attach an income certificate issued on or after 2026-04-01."
)
_RULE_HI = (
    "सिमुलेटेड सूचना (नमूना)। संस्करण 2026-B से, शुल्क में छूट माँगने वाले हर परीक्षार्थी को 2026-04-01 को"
    " या उसके बाद जारी आय प्रमाण पत्र लगाना होगा।"
)


@pytest.mark.parametrize("text", [_RULE, _RULE_HI])
def test_g01_the_prepared_rule_is_covered_by_its_check(text: str) -> None:
    checks = reading.checks_in(_RULE, Task.EXAM_FORM)
    assert reading.covers(text, Task.EXAM_FORM, checks, "2026-B")


@pytest.mark.parametrize(
    "text",
    [
        "SIMULATED NOTICE.",
        _RULE + " Attach a mark sheet.",
        _RULE + " Photographs need a white background.",
        _RULE.replace("2026-04-01.", "2026-04-01 and signed by the head of the school."),
        _RULE.replace("who claims", "with or without"),
        _RULE.replace("2026-04-01", "2026-05-01"),
        _RULE.replace("2026-B", "2026-C"),
        _RULE_HI + " सभी को अंक पत्र भी लगाना होगा।",
    ],
)
def test_g03_a_notice_that_may_ask_for_more_is_not_covered(text: str) -> None:
    checks = reading.checks_in(_RULE, Task.EXAM_FORM)
    assert not reading.covers(text, Task.EXAM_FORM, checks, "2026-B")


def test_a_pdf_with_more_pages_than_are_read_is_refused() -> None:
    writer = PdfWriter()
    for _ in range(reading.MAX_PAGES):
        writer.add_blank_page(100, 100)
    out = io.BytesIO()
    writer.write(out)
    assert reading.pdf_text(out.getvalue()) is not None
    writer.add_blank_page(100, 100)
    writer.write(out := io.BytesIO())
    with pytest.raises(reading.TooManyPages):
        reading.pdf_text(out.getvalue())


def test_a_learned_skill_does_not_give_away_the_day_it_was_learned() -> None:
    days = {registry.last_day(date(2026, 12, d)) for d in (1, 2)}
    assert days == {date(2027, 5, 31)}
    assert registry.last_day(date(2026, 7, 5)) == date(2027, 1, 31)


@pytest.mark.parametrize(("name", "kept"), [("Asha Kumari", True), ("Asha Devi", False)])
def test_a_rebuilt_draft_keeps_a_declaration_only_for_the_same_names(name: str, kept: bool) -> None:
    said = [Declaration.NAME_VARIANT_SAME_PERSON]
    fields: dict[FieldName, FieldValue] = {FieldName.MEMBER_NAME: "Asha Kumari"}
    old = FilingPayload(
        task=Task.PF_WITHDRAWAL,
        desk=DESK_FOR_TASK[Task.PF_WITHDRAWAL],
        edition="2026-A",
        fields=fields,
        attachments=[],
        declarations=said,
    )
    new = drafting.change(old, fields={FieldName.MEMBER_NAME: name}, declarations=[])
    edit = AddDeclaration(move="ADD_DECLARATION", declaration=said[0])
    carried = drafting.carry_over(Draft(old), Draft(new), [edit], [])
    assert carried.payload.declarations == (said if kept else [])


_JOB = ServicePeriod(employer_code="EMP-A", start=date(2020, 1, 1), end=date(2021, 1, 1))
_GAP = MaxGapDays(
    op="MAX_GAP_DAYS",
    field=FieldName.SERVICE_PERIODS,
    max_days=60,
    waived_by=Declaration.SERVICE_GAP_EXPLAINED,
)
_NAMES = NamesMatch(
    op="NAMES_MATCH",
    field=FieldName.MEMBER_NAME,
    other=FieldName.ACCOUNT_HOLDER_NAME,
    waived_by=Declaration.NAME_VARIANT_SAME_PERSON,
)


@pytest.mark.parametrize(
    ("check", "doc", "on_paper"),
    [
        (_GAP, DocKind.SERVICE_LETTER, {FieldName.SERVICE_PERIODS: [_JOB]}),
        (_NAMES, DocKind.BANK_PROOF, {FieldName.ACCOUNT_HOLDER_NAME: "A Kumari"}),
    ],
)
def test_a_statement_is_asked_for_only_after_the_paper_that_could_settle_it(
    check: MaxGapDays | NamesMatch, doc: DocKind, on_paper: dict[FieldName, FieldValue]
) -> None:
    fields: dict[FieldName, FieldValue] = {
        FieldName.MEMBER_NAME: "Asha Kumari",
        FieldName.ACCOUNT_HOLDER_NAME: "A Kumari",
        FieldName.SERVICE_PERIODS: [_JOB],
    }
    payload = FilingPayload(
        task=Task.PF_WITHDRAWAL,
        desk=DESK_FOR_TASK[Task.PF_WITHDRAWAL],
        edition="2026-A",
        fields=fields,
        attachments=[],
    )

    def asked(declined: list[str], *papers: Paper) -> str:
        return drafting.ask_about(Fault(check, (), CheckResult.FAIL), payload, declined, papers).key

    paper, statement = f"NEED_PAPER:{doc}", f"CONFIRM_DECLARATION:{check.waived_by}"
    now = datetime(2026, 12, 1, tzinfo=UTC)
    assert asked([]) == paper
    assert asked([paper]) == statement
    assert asked([], Paper(doc, "0" * 64, None, now, {})) == paper  # nothing could be read on it
    shown = Paper(doc, "0" * 64, None, now, on_paper)
    assert asked([], shown) == statement  # the paper is there and says the same
    assert asked([statement], shown) == paper
