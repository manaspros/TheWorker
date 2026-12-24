"""What the agent may ask a model for.

Every reply is a proposal in a closed type. Nothing here can approve, send, promote a skill or close
a case, and the caller checks each proposal with code whichever brain made it.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import Field

from theworker.agent import names, reading
from theworker.contracts import (
    Check,
    CheckResult,
    DocKind,
    FieldName,
    FieldValue,
    FilingPayload,
    Move,
    Strict,
    Task,
)
from theworker.skills import induce

Lang = Literal["en-IN", "hi-IN"]
BrainName = Literal["sarvam", "rules"]


class BrainUnavailable(Exception):
    """This brain cannot do this job now. `code` is safe to log and to show."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Plan(Strict):
    """What the person asked for. `task` is None when it was not understood."""

    task: Task | None
    lang: Lang
    # Only values the person actually said, such as an exam code or an amount.
    said: dict[FieldName, FieldValue] = Field(default={})
    by: BrainName


class PaperReading(Strict):
    fields: dict[FieldName, FieldValue] = Field(default={})
    issued_on: date | None = None
    # Everything that was read. The caller scans it for forbidden numbers and then drops it.
    text: str = ""
    by: BrainName


class CheckDraft(Strict):
    checks: list[Check] = Field(min_length=1, max_length=5)
    on_fail: list[Move] = Field(default=[], max_length=5)
    by: BrainName


class RefusalKind(StrEnum):
    SERVICE_GAP = "SERVICE_GAP"
    NAME_MISMATCH = "NAME_MISMATCH"
    AMOUNT_OVER_BALANCE = "AMOUNT_OVER_BALANCE"
    CERTIFICATE_DATE = "CERTIFICATE_DATE"
    MISSING_PAPER = "MISSING_PAPER"
    OTHER = "OTHER"


class RefusalSort(Strict):
    """A signal for the timeline. No code path branches on it."""

    kind: RefusalKind
    by: BrainName


class Heard(Strict):
    text: str
    lang: Lang
    by: BrainName


class Brain(Protocol):
    """Methods are synchronous, may be slow, and are never called inside a database transaction.

    They raise `BrainUnavailable` when they cannot answer, and return None (or CANNOT_TELL) when
    they ran and are not sure.
    """

    @property
    def name(self) -> BrainName: ...

    def plan(self, text: str) -> Plan: ...

    def read_paper(self, kind: DocKind, data: bytes, mime: str) -> PaperReading: ...

    def draft_check(self, letter: str, payload: FilingPayload) -> CheckDraft | None: ...

    def check_from_notice(self, text: str, task: Task) -> CheckDraft | None: ...

    def sort_refusal(self, text: str) -> RefusalSort: ...

    def names_match(self, a: str, b: str) -> CheckResult: ...

    def hear(self, audio: bytes) -> Heard: ...

    def speak(self, text: str, lang: Lang) -> bytes:
        """WAV bytes."""
        ...

    def translate(self, text: str, source: Lang, target: Lang) -> str: ...


class RulesBrain:
    """Offline. It knows the demo requests, the printed labels and the common faults."""

    name: BrainName = "rules"

    def plan(self, text: str) -> Plan:
        text = reading.tidy(text)
        task = reading.request_task(text)
        return Plan(
            task=task,
            lang="hi-IN" if reading.request_lang_is_hindi(text) else "en-IN",
            said=reading.request_said(text, task) if task else {},
            by="rules",
        )

    def read_paper(self, kind: DocKind, data: bytes, mime: str) -> PaperReading:
        if mime.startswith("image/"):
            if kind is DocKind.PHOTO:
                return PaperReading(by="rules")
            raise BrainUnavailable("PICTURE_NEEDS_OCR")
        text = reading.pdf_text(data)
        if text is None or not text.strip():
            raise BrainUnavailable("PAPER_UNREADABLE")
        found = reading.labels(text)
        if found.get("paper", [kind.value]) != [kind.value]:
            raise BrainUnavailable("PAPER_IS_ANOTHER_KIND")
        issued = found.get("issued on", [])
        return PaperReading(
            fields=reading.fields_from(kind, found),
            issued_on=reading.as_date(issued[0]) if len(issued) == 1 else None,
            text=text,
            by="rules",
        )

    def draft_check(self, letter: str, payload: FilingPayload) -> CheckDraft | None:
        return self._draft(letter, payload.task)

    def check_from_notice(self, text: str, task: Task) -> CheckDraft | None:
        return self._draft(text, task)

    def _draft(self, text: str, task: Task) -> CheckDraft | None:
        checks = reading.checks_in(text, task)
        if not checks:
            return None
        moves = {m.model_dump_json(): m for c in checks for m in induce.default_moves(c)}
        return CheckDraft(checks=checks, on_fail=list(moves.values())[:5], by="rules")

    def sort_refusal(self, text: str) -> RefusalSort:
        for task in Task:
            for check in reading.checks_in(text, task):
                return RefusalSort(kind=_SORTS.get(check.op, RefusalKind.OTHER), by="rules")
        return RefusalSort(kind=RefusalKind.OTHER, by="rules")

    def names_match(self, a: str, b: str) -> CheckResult:
        return names.match(a, b)

    def hear(self, audio: bytes) -> Heard:
        raise BrainUnavailable("VOICE_NEEDS_SARVAM")

    def speak(self, text: str, lang: Lang) -> bytes:
        raise BrainUnavailable("VOICE_NEEDS_SARVAM")

    def translate(self, text: str, source: Lang, target: Lang) -> str:
        if source == target:
            return text
        raise BrainUnavailable("TRANSLATION_NEEDS_SARVAM")


_SORTS = {
    "MAX_GAP_DAYS": RefusalKind.SERVICE_GAP,
    "NAMES_MATCH": RefusalKind.NAME_MISMATCH,
    "AT_MOST_FIELD": RefusalKind.AMOUNT_OVER_BALANCE,
    "DOC_ISSUED_ON_OR_AFTER": RefusalKind.CERTIFICATE_DATE,
    "DOC_MAX_AGE_DAYS": RefusalKind.CERTIFICATE_DATE,
    "DOC_ATTACHED": RefusalKind.MISSING_PAPER,
}


class Answered(Protocol):
    """Which brain answered one call, and why it was not the one that was asked for."""

    @property
    def method(self) -> str: ...

    @property
    def by(self) -> str | None: ...

    @property
    def why(self) -> str | None: ...


_listening: ContextVar[list[Answered] | None] = ContextVar("listening", default=None)


@contextmanager
def listening() -> Iterator[list[Answered]]:
    """What the brain says about its answers while this block runs, in this thread only."""
    heard: list[Answered] = []
    token = _listening.set(heard)
    try:
        yield heard
    finally:
        _listening.reset(token)


def _on_answer(answered: Answered) -> None:
    heard = _listening.get()
    if heard is not None:
        heard.append(answered)


def brain_for(name: str) -> Brain:
    """`TW_BRAIN`. Anything but a working SarvamBrain means the offline rules."""
    if name == "sarvam":
        try:
            module = importlib.import_module("theworker.sarvam.brain")
        except ModuleNotFoundError:
            logging.getLogger(__name__).warning("code=SARVAM_BRAIN_MISSING brain=rules")
        else:
            brain: Brain = module.SarvamBrain(on_answer=_on_answer)
            return brain
    return RulesBrain()
