"""Parts that need no database."""

from __future__ import annotations

import pytest

from theworker.agent import names, reading, speech, steps
from theworker.agent.settings import Settings
from theworker.common.signing import Keypair
from theworker.contracts import DocKind, FieldName, Task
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
    assert kinds | {"EXPIRY", "PEER", "MIRROR"} == set(steps.HANDLERS)
