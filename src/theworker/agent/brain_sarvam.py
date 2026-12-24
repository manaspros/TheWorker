"""The brain that asks Sarvam, checks every answer with code, and otherwise uses the rules.

No call that carries a letter, a notice, a paper or a transcript offers the model a tool (I8).
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

from pydantic import Field, TypeAdapter, ValidationError, field_validator

from theworker.agent import names, reading
from theworker.agent.brain import (
    Brain,
    BrainName,
    BrainUnavailable,
    CheckDraft,
    Heard,
    Lang,
    PaperReading,
    Plan,
    RefusalKind,
    RefusalSort,
    RulesBrain,
)
from theworker.common import ids, pii
from theworker.common.signing import Keypair
from theworker.contracts import (
    TASK_FIELDS,
    Check,
    CheckResult,
    Declaration,
    DocAttached,
    DocIssuedOnOrAfter,
    DocKind,
    DocMaxAgeDays,
    FieldName,
    FieldValue,
    FilingPayload,
    ServicePeriod,
    SkillBody,
    SkillStatus,
    Strict,
    Task,
)
from theworker.sarvam import datablock, stated
from theworker.sarvam.client import Sarvam, connect
from theworker.sarvam.errors import BadInput, BadReply, SarvamError
from theworker.sarvam.managed_agents import ManagedAgents, Mirror
from theworker.sarvam.prepare import Preparation, prepare_case
from theworker.sarvam.schemas import schema_for
from theworker.sarvam.settings import SarvamSettings
from theworker.sarvam.tools import CaseDesk
from theworker.skills import checks, induce
from theworker.skills.parse import TASK_DOCS, unfit_part

log = logging.getLogger(__name__)

MAX_TEXT = 12_000
_LEAST_PROBABILITY = 0.5


@dataclass(frozen=True)
class Answered:
    """Which brain answered one call, and why it was not Sarvam. Codes only."""

    method: str
    by: BrainName | None  # None when neither could
    why: str | None


class SarvamBrain:
    name: BrainName = "sarvam"

    def __init__(
        self,
        sarvam: Sarvam | None = None,
        *,
        rules: Brain | None = None,
        managed: ManagedAgents | None = None,
        use_managed: bool | None = None,
        on_answer: Callable[[Answered], None] | None = None,
    ) -> None:
        """Without arguments it reads the environment. Without a key it still works, on rules."""
        self._rules = rules or RulesBrain()
        self._on_answer = on_answer
        self._why_not: str | None = None
        self.answers: deque[Answered] = deque(maxlen=200)
        if sarvam is None:
            settings = SarvamSettings()
            use_managed = settings.tw_managed_agents if use_managed is None else use_managed
            try:
                sarvam = connect(settings)
            except SarvamError as problem:
                self._why_not = problem.code
        self._sarvam = sarvam
        self._use_managed = bool(use_managed)
        self._managed = managed
        secret = os.environ.get("TW_SIGNING_SECRET")
        if managed is None and sarvam is not None and secret:
            owner = ids.handle_for(Keypair.from_secret(secret).public_key)
            self._managed = ManagedAgents(sarvam.transport, owner)
        # A check on the same two names runs many times; ask about them once per process.
        self._same_name = lru_cache(maxsize=256)(self._compare_across_scripts)

    # --- the seam to the rules -----------------------------------------------------------------

    def _answer[T](self, method: str, ask: Callable[[Sarvam], T], rules: Callable[[], T]) -> T:
        if self._sarvam is None:
            why = self._why_not or "NOT_CONFIGURED"
        else:
            try:
                answer = ask(self._sarvam)
            except BrainUnavailable as problem:
                # Sarvam read it and the answer is no. The rules would not know better.
                self._note(method, None, problem.code)
                raise
            except SarvamError as problem:
                why = problem.code
            else:
                self._note(method, "sarvam", None)
                return answer
        try:
            answer = rules()
        except BrainUnavailable:
            self._note(method, None, why)
            raise
        self._note(method, "rules", why)
        return answer

    def _note(self, method: str, by: BrainName | None, why: str | None) -> None:
        answered = Answered(method, by, why)
        self.answers.append(answered)
        log.info("brain method=%s by=%s why=%s", method, by, why)
        if self._on_answer is not None:
            self._on_answer(answered)

    # --- Brain ---------------------------------------------------------------------------------

    def plan(self, text: str) -> Plan:
        return self._answer("plan", lambda s: self._plan(s, text), lambda: self._rules.plan(text))

    def read_paper(self, kind: DocKind, data: bytes, mime: str) -> PaperReading:
        if kind is DocKind.PHOTO:
            self._note("read_paper", "rules", "NOTHING_TO_READ")
            return self._rules.read_paper(kind, data, mime)
        return self._answer(
            "read_paper",
            lambda s: self._read_paper(s, kind, data, mime),
            lambda: self._rules.read_paper(kind, data, mime),
        )

    def draft_check(self, letter: str, payload: FilingPayload) -> CheckDraft | None:
        return self._answer(
            "draft_check",
            lambda s: self._draft(s, "REFUSAL_LETTER", letter, payload.task, payload),
            lambda: self._draft_by_rules(
                lambda: self._rules.draft_check(letter, payload), letter, payload.task, payload
            ),
        )

    def check_from_notice(self, text: str, task: Task) -> CheckDraft | None:
        return self._answer(
            "check_from_notice",
            lambda s: self._draft(s, "RULE_NOTICE", text, task, None),
            lambda: self._draft_by_rules(
                lambda: self._rules.check_from_notice(text, task), text, task, None
            ),
        )

    def sort_refusal(self, text: str) -> RefusalSort:
        return self._answer(
            "sort_refusal", lambda s: _sort(s, text), lambda: self._rules.sort_refusal(text)
        )

    def names_match(self, a: str, b: str) -> CheckResult:
        if _is_devanagari(a) == _is_devanagari(b):
            # One script needs no transliteration, so the names stay at home.
            self._note("names_match", "rules", "ONE_SCRIPT")
            return _at_most_unsure(a, b, self._rules.names_match(a, b))
        return self._answer(
            "names_match", lambda _: self._same_name(a, b), lambda: self._rules.names_match(a, b)
        )

    def hear(self, audio: bytes) -> Heard:
        return self._answer("hear", lambda s: _hear(s, audio), lambda: self._rules.hear(audio))

    def speak(self, text: str, lang: Lang) -> bytes:
        return self._answer(
            "speak",
            lambda s: s.bulbul.speak(_outgoing(text), lang, purpose="READ_ALOUD"),
            lambda: self._rules.speak(text, lang),
        )

    def translate(self, text: str, source: Lang, target: Lang) -> str:
        if source == target:
            return text
        return self._answer(
            "translate",
            lambda s: s.translate.translate(_outgoing(text), source, target, purpose="TRANSLATE"),
            lambda: self._rules.translate(text, source, target),
        )

    # --- beyond the protocol -------------------------------------------------------------------

    def prepare(self, desk: CaseDesk) -> Preparation:
        """Let a model propose moves on a draft. Raises BrainUnavailable: the rules do not loop."""
        if self._sarvam is None:
            raise BrainUnavailable(self._why_not or "NOT_CONFIGURED")
        try:
            done = prepare_case(
                desk, self._sarvam.chat, self._managed if self._use_managed else None
            )
        except SarvamError as problem:
            self._note("prepare", None, problem.code)
            raise BrainUnavailable(problem.code) from None
        self._note("prepare", "sarvam", done.fallback)
        return done

    def mirror_skill(self, skill: SkillBody, status: SkillStatus, on: date) -> Mirror:
        """Call after a skill's status changes. Copies it if supported, else removes the copy."""
        if self._managed is None:
            return Mirror.ABSENT
        if not self._use_managed:
            return self._managed.unmirror_skill(skill.skill_id)
        return self._managed.mirror_skill(skill, status, on)

    def unmirror_skill(self, skill_id: str) -> Mirror:
        """Works with the setting off too, for a copy made while it was on."""
        return Mirror.ABSENT if self._managed is None else self._managed.unmirror_skill(skill_id)

    # --- how each answer is made ---------------------------------------------------------------

    def _json[T](
        self,
        sarvam: Sarvam,
        purpose: str,
        system: str,
        block: str,
        schema: dict[str, Any],
        max_tokens: int,
        accept: Callable[[Any], T],
    ) -> T:
        """Ask, check, and ask once more with the reason if the answer does not hold up.

        `accept` raises ValueError with a reason in our own words, never those of the model or of
        the letter, because the reason goes outside the data block.
        """
        rule = f"{system} {datablock.RULE}"
        user, reason = block, ""
        for _ in range(2):
            try:
                reply = sarvam.chat.complete_json(rule, user, schema, max_tokens, purpose=purpose)
                return accept(reply.data)
            except ValidationError as problem:
                # An extra key is named by the model, so its name is left out.
                where = {
                    "unknown key"
                    if e["type"] == "extra_forbidden"
                    else ".".join(map(str, e["loc"])) + " " + e["type"]
                    for e in problem.errors(include_input=False)
                }
                reason = "wrong shape: " + "; ".join(sorted(where)[:8])
            except ValueError as problem:
                reason = str(problem)
            except BadReply as problem:
                reason = problem.code
            user = f"{block}\n\nYour last answer was refused by a check: {reason}. Answer again."
        raise BadReply("INVALID_TWICE")

    def _plan(self, sarvam: Sarvam, text: str) -> Plan:
        text = reading.tidy(_outgoing(text))

        def accept(data: Any) -> _Request:
            return _Request.model_validate(data)

        request = self._json(
            sarvam,
            "PLAN",
            "A person tells a paperwork helper what they need, in Hindi, English or a mix. "
            "PF_WITHDRAWAL: take money out of a provident fund (PF). EXAM_FORM: fill in an exam "
            "form. Use null for the task if it is neither or unclear, and null for every detail "
            "that the person did not say.",
            datablock.mark("REQUEST", text),
            schema_for(_Request, all_required=True),
            150,
            accept,
        )
        said = _really_said(request, text) if request.task else {}
        return Plan(task=request.task, lang=self._lang(sarvam, text), said=said, by="sarvam")

    def _lang(self, sarvam: Sarvam, text: str) -> Lang:
        if _is_devanagari(text):
            return "hi-IN"
        try:
            found = sarvam.language.detect(text[:1000], purpose="REQUEST_LANGUAGE").language
        except SarvamError:
            found = None
        if found in ("hi-IN", "en-IN"):
            return "hi-IN" if found == "hi-IN" else "en-IN"
        return "hi-IN" if reading.request_lang_is_hindi(text) else "en-IN"

    def _draft(
        self, sarvam: Sarvam, kind: str, text: str, task: Task, refused: FilingPayload | None
    ) -> CheckDraft | None:
        text = reading.tidy(_outgoing(text))

        def accept(data: Any) -> list[Check]:
            drafted = _DraftedChecks.model_validate(data).checks
            if refused is not None:
                return _explains(drafted, refused, text)
            if any(c.op == _OTHER_RULE for c in drafted):
                return []
            return _whole([_to_check(c, task) for c in drafted], text, task)

        found = self._json(
            sarvam,
            "CHECK_FROM_LETTER" if refused is not None else "CHECK_FROM_NOTICE",
            _drafting_rules(task, letter=refused is not None),
            datablock.mark(kind, text),
            _drafting_schema(task),
            500,
            accept,
        )
        return _with_moves(found, "sarvam") if found else None

    def _draft_by_rules(
        self,
        ask: Callable[[], CheckDraft | None],
        text: str,
        task: Task,
        refused: FilingPayload | None,
    ) -> CheckDraft | None:
        """The written rules can miss a date or a second duty too, so they are held to the same."""
        draft = ask()
        if draft is None:
            return None
        text = reading.tidy(text)
        try:
            if refused is None:
                found = _whole(draft.checks, text, task)
            else:
                dates, days = _own(refused)
                found = stated.fitted(draft.checks, text, task, dates, days)
                found = stated.with_every_date(found, text, dates)
        except ValueError:
            return None
        return _with_moves(found, draft.by) if found else None

    def _read_paper(self, sarvam: Sarvam, kind: DocKind, data: bytes, mime: str) -> PaperReading:
        printed = (reading.pdf_text(data) or "") if mime == "application/pdf" else ""
        if pii.scan(printed):
            # The caller refuses this paper. It must not leave the machine first.
            raise BadInput("FORBIDDEN_NUMBER")
        language = None
        if printed.strip():
            language = "hi-IN" if _is_devanagari(printed) else "en-IN"
        text = sarvam.documents.parse(data, mime, purpose="READ_PAPER", language=language)
        everything = f"{text}\n{printed}"
        if pii.scan(everything):
            return PaperReading(text=everything, by="sarvam")
        if reading.labels(text).get("paper", [kind.value]) != [kind.value]:
            raise BrainUnavailable("PAPER_IS_ANOTHER_KIND")
        wanted = _PAPER_FIELDS[kind]
        body = reading.tidy(text)

        def accept(answer: Any) -> _Details:
            return _details(answer, kind, body)

        nullable = {k: {"anyOf": [v, {"type": "null"}]} for k, v in wanted.items()}
        try:
            details = self._json(
                sarvam,
                "PAPER_FIELDS",
                f"Copy these details from a paper of the kind {kind.value}, exactly as printed. "
                "Write dates as YYYY-MM-DD and amounts as whole rupees. "
                "Use null for a detail that is not there. Never guess.",
                datablock.mark("PAPER", _outgoing(body)),
                {
                    "type": "object",
                    "properties": nullable,
                    "required": list(nullable),
                    "additionalProperties": False,
                },
                800,
                accept,
            )
        except BadReply:
            details = _Details({}, None)
        if len(details.fields) + (details.issued_on is not None) < len(wanted):
            details = self._second_reading(sarvam, kind, data, mime, language, body, details)
        if not details.fields and kind is not DocKind.INCOME_CERTIFICATE:
            raise BadReply("NOTHING_READ")
        return PaperReading(
            fields=details.fields, issued_on=details.issued_on, text=everything, by="sarvam"
        )

    def _second_reading(
        self,
        sarvam: Sarvam,
        kind: DocKind,
        data: bytes,
        mime: str,
        language: str | None,
        body: str,
        first: _Details,
    ) -> _Details:
        """Extract looks at the page itself, so it can find what the plain text lost. It costs
        more, and it is asked only for what is still missing."""
        have = {str(f) for f in first.fields} | ({"issued_on"} if first.issued_on else set())
        missing = {k: v for k, v in _PAPER_FIELDS[kind].items() if k not in have}
        try:
            found = sarvam.documents.extract(
                data,
                mime,
                {"type": "object", "properties": missing},
                purpose="READ_PAPER_AGAIN",
                language=language,
                instructions="Copy values exactly as printed. Write dates as YYYY-MM-DD.",
            ).found
            second = _details(found, kind, body)
        except (SarvamError, ValueError):
            return first
        return _Details({**second.fields, **first.fields}, first.issued_on or second.issued_on)

    def _compare_across_scripts(self, a: str, b: str) -> CheckResult:
        """PASS needs three readings to agree: ours, and Sarvam's in each direction.

        One direction is not enough. कमाल and कमल both come out as Kamal, and are two people.
        """
        assert self._sarvam is not None  # noqa: S101
        hindi, latin = (a, b) if _is_devanagari(a) else (b, a)
        ours = names.match(hindi, latin)
        spell = self._sarvam.transliterate.transliterate
        forward = names.match(spell(hindi, "hi-IN", "en-IN", purpose="NAME_TO_LATIN"), latin)
        if ours is CheckResult.FAIL and forward is CheckResult.FAIL:
            return CheckResult.FAIL
        if ours is not CheckResult.PASS or forward is not CheckResult.PASS:
            return CheckResult.CANNOT_TELL
        back = spell(latin, "en-IN", "hi-IN", purpose="NAME_TO_DEVANAGARI")
        return CheckResult.PASS if _words(back) == _words(hindi) else CheckResult.CANNOT_TELL


# --- what leaves the machine -------------------------------------------------------------------


def _outgoing(text: str) -> str:
    if pii.scan(text):
        raise BadInput("FORBIDDEN_NUMBER")
    if len(text) > MAX_TEXT:
        raise BadInput("TEXT_TOO_LONG")
    return text


def _is_devanagari(text: str) -> bool:
    return any("\u0900" <= c <= "\u097f" for c in text)


def _words(name: str) -> list[str]:
    return re.split(r"[\s.,]+", unicodedata.normalize("NFC", name).casefold().strip(" .,"))


def _at_most_unsure(a: str, b: str, result: CheckResult) -> CheckResult:
    """In one script a different spelling may be a different person: कमाल and कमल (M6)."""
    same = sorted(_words(a)) == sorted(_words(b))
    return result if same or result is not CheckResult.PASS else CheckResult.CANNOT_TELL


def _match_offline(a: str, b: str) -> CheckResult:
    result = names.match(a, b)
    return _at_most_unsure(a, b, result) if _is_devanagari(a) == _is_devanagari(b) else result


# --- requests ----------------------------------------------------------------------------------


class _Request(Strict):
    task: Task | None
    claim_amount: int | None = Field(description="rupees the person asked for")
    exam_code: str | None = Field(description="the code of the exam")
    fee_concession: bool | None = Field(description="whether they asked for a lower fee")


_NUMBER = re.compile(r"(\d[\d,]*)\s*(हज़ार|हजार|thousand|hazaa?r|लाख|lakhs?|lacs?)?(?!\w)", re.I)


def _really_said(request: _Request, text: str) -> dict[FieldName, FieldValue]:
    """Keep a value only if the words of the request contain it."""
    assert request.task is not None  # noqa: S101
    said: dict[FieldName, FieldValue] = {}
    if request.task is Task.PF_WITHDRAWAL:
        spoken = set()
        for digits, unit in _NUMBER.findall(reading.tidy(text)):
            lakh = unit[:1].casefold() in ("l", "ल")
            spoken.add(int(digits.replace(",", "")) * (100_000 if lakh else 1000 if unit else 1))
        if request.claim_amount in spoken:
            said[FieldName.CLAIM_AMOUNT] = request.claim_amount
        return said
    if request.exam_code:
        code = request.exam_code.strip().upper()
        if _squeeze(code) and _squeeze(code) in _squeeze(text):
            said[FieldName.EXAM_CODE] = code
    # The rules look for the word itself, so a yes needs both to have found it.
    by_rules = reading.request_said(text, request.task).get(FieldName.FEE_CONCESSION)
    if by_rules is not None and by_rules == request.fee_concession:
        said[FieldName.FEE_CONCESSION] = by_rules
    return {k: v for k, v in said.items() if reading.valid_field(request.task, k, v)}


def _squeeze(text: str) -> str:
    return "".join(c for c in reading.tidy(text).casefold() if c.isalnum())


def _hear(sarvam: Sarvam, audio: bytes) -> Heard:
    heard = sarvam.saaras.transcribe(audio, purpose="HEAR_REQUEST")
    if not heard.text:
        raise BadReply("NOTHING_HEARD")
    # Short Hindi is sometimes taken for a sister language in the same script.
    if heard.language == "hi-IN" or _is_devanagari(heard.text):
        return Heard(text=heard.text, lang="hi-IN", by="sarvam")
    if heard.language == "en-IN":
        return Heard(text=heard.text, lang="en-IN", by="sarvam")
    raise BadReply("OTHER_LANGUAGE")


# --- letters and notices -----------------------------------------------------------------------


_OTHER_RULE = "OTHER_RULE"

_PAPERS = {
    DocKind.PASSBOOK: "PF passbook, पासबुक",
    DocKind.SERVICE_LETTER: "letter from an employer with the dates of a job, सेवा पत्र",
    DocKind.BANK_PROOF: "proof that the bank account is the person's, बैंक खाते का प्रमाण",
    DocKind.PHOTO: "photograph, फ़ोटो",
    DocKind.MARKSHEET: "mark sheet, अंक पत्र",
    DocKind.INCOME_CERTIFICATE: "income certificate, आय प्रमाण पत्र",
}


def _drafting_schema(task: Task) -> dict[str, Any]:
    """One shape for each op, with only the keys that it has. In one flat shape for all of them the
    model wrote a cut-off date next to an op that has none, and the date was lost."""
    docs = {"doc": {"type": "string", "enum": sorted(TASK_DOCS[task])}}
    fields = {"field": {"type": "string", "enum": sorted(TASK_FIELDS[task])}}
    keys: dict[str, dict[str, Any]] = {
        "NAMES_MATCH": {},
        "DOC_ISSUED_ON_OR_AFTER": {
            **docs,
            "on_or_after": {"type": "string", "description": "YYYY-MM-DD"},
        },
        "DOC_MAX_AGE_DAYS": {**docs, "days": {"type": "integer"}},
        "DOC_ATTACHED": docs,
        "FIELD_PRESENT": fields,
        _OTHER_RULE: {},
    }
    if task is Task.PF_WITHDRAWAL:
        days = {"anyOf": [{"type": "integer"}, {"type": "null"}]}
        keys = {"MAX_GAP_DAYS": {"days": days}, "NO_OVERLAP": {}, "AT_MOST_FIELD": {}, **keys}
    shapes = [
        {
            "type": "object",
            "properties": {"op": {"type": "string", "enum": [op]}, **own},
            "required": ["op", *own],
            "additionalProperties": False,
        }
        for op, own in keys.items()
    ]
    checks_ = {"type": "array", "maxItems": 5, "items": {"anyOf": shapes}}
    return {
        "type": "object",
        "properties": {"checks": checks_},
        "required": ["checks"],
        "additionalProperties": False,
    }


def _drafting_rules(task: Task, *, letter: bool) -> str:
    papers = "; ".join(f"{d.value} ({_PAPERS[d]})" for d in sorted(TASK_DOCS[task]))
    jobs = (
        "MAX_GAP_DAYS: the longest gap without a job between two employers that the office lets "
        "pass, in `days`. A letter often says how long this person's own gap is: that is not "
        "the limit. Use null if no limit is stated. "
        "NO_OVERLAP: two jobs at the same time. "
        "AT_MOST_FIELD: more money is claimed than there is in the account. "
    )
    names_ = (
        "the member and the holder of the bank account"
        if task is Task.PF_WITHDRAWAL
        else "the candidate and the mark sheet"
    )
    found = (
        "An office refused a filing, and this is its letter. Say what was wrong with the filing, "
        "as checks that can be run on other filings before they are sent. Give the reason for the "
        "refusal and not what the letter asks for as a repair. Most letters have one reason. "
        if letter
        else "An office tells everyone about a rule. Turn all that it asks for into checks. "
        "Give one check for each thing that somebody has to do. Leave out sentences that say for "
        "whom nothing changes. "
    )
    return (
        f"{found}The kinds of check are: "
        f"{jobs if task is Task.PF_WITHDRAWAL else ''}"
        f"NAMES_MATCH: the names of {names_} are different. "
        "DOC_ISSUED_ON_OR_AFTER: a paper must be issued on or after a date that the text states. "
        "Use it whenever there is such a date, also if the paper was not there at all. "
        "DOC_MAX_AGE_DAYS: a paper may be at most so many days old. "
        "DOC_ATTACHED: a paper was missing or must be there, and no date or age is stated for it. "
        "FIELD_PRESENT: a detail on the form was left empty. "
        f"{_OTHER_RULE}: anything else that is asked for, such as a signature, a payment, a "
        "copy, or how a paper must look. "
        f"The papers are: {papers}. "
        "Give an empty list if the text asks for nothing and refuses nothing."
    )


class _DraftedCheck(Strict):
    """Any op, with the keys that some other op has left empty."""

    op: str
    field: FieldName | None = None
    other: FieldName | None = None
    doc: DocKind | None = None
    days: int | None = None
    on_or_after: date | None = None
    when_true: FieldName | None = None

    @field_validator("on_or_after", mode="before")
    @classmethod
    def _any_spelling(cls, value: Any) -> Any:
        """The model sometimes copies "15 July 2026" as the letter has it."""
        return (stated.one_date(value) or value) if isinstance(value, str) else value


class _DraftedChecks(Strict):
    checks: list[_DraftedCheck] = Field(max_length=5)


_CHECK: TypeAdapter[Check] = TypeAdapter(Check)

# In one order, so that the default move asks about the paper's name and never about the person's
# own, whichever way round the letter puts them.
_NAME_PAIR = {
    Task.PF_WITHDRAWAL: (FieldName.MEMBER_NAME, FieldName.ACCOUNT_HOLDER_NAME),
    Task.EXAM_FORM: (FieldName.CANDIDATE_NAME, FieldName.MARKSHEET_NAME),
}


def _to_check(drafted: _DraftedCheck, task: Task) -> Check:
    """The contract's type, with only the parts that the op has. Where a task has one possible
    pair of fields, code names it. `when_true` is read from the text later, in `stated`."""
    parts: dict[str, Any] = {"op": drafted.op}
    match drafted.op:
        case "MAX_GAP_DAYS":
            parts |= {
                "field": FieldName.SERVICE_PERIODS,
                "max_days": drafted.days or 0,
                "waived_by": Declaration.SERVICE_GAP_EXPLAINED,
            }
        case "NO_OVERLAP":
            parts |= {"field": FieldName.SERVICE_PERIODS}
        case "NAMES_MATCH":
            field, other = _NAME_PAIR[task]
            parts |= {
                "field": field,
                "other": other,
                "waived_by": Declaration.NAME_VARIANT_SAME_PERSON,
            }
        case "FIELD_PRESENT":
            parts |= {"field": drafted.field}
        case "AT_MOST_FIELD":
            parts |= {"field": FieldName.CLAIM_AMOUNT, "other": FieldName.PASSBOOK_BALANCE}
        case "DOC_ATTACHED":
            parts |= {"doc": drafted.doc}
        case "DOC_MAX_AGE_DAYS":
            parts |= {"doc": drafted.doc, "max_days": drafted.days}
        case "DOC_ISSUED_ON_OR_AFTER":
            parts |= {"doc": drafted.doc, "on_or_after": drafted.on_or_after}
    check = _CHECK.validate_python(parts)
    if misfit := unfit_part(check, task):
        raise ValueError(f"{check.op} does not fit this task: {misfit.value}")
    return check


def _with_moves(found: list[Check], by: BrainName) -> CheckDraft:
    moves = {m.model_dump_json(): m for c in found for m in induce.default_moves(c)}
    return CheckDraft(checks=found, on_fail=list(moves.values())[:5], by=by)


def _whole(found: list[Check], text: str, task: Task) -> list[Check]:
    """The checks of a notice, or ValueError if they leave out something that it asks for."""
    if not found:
        return []
    fitted = stated.with_every_date(stated.fitted(found, text, task), text)
    stated.require_whole_notice(fitted, text)
    return fitted


def _own(refused: FilingPayload) -> tuple[set[date], set[int]]:
    """The dates and the days without a job that are this person's. A letter repeats them."""
    periods = refused.fields.get(FieldName.SERVICE_PERIODS)
    jobs = [p for p in periods if isinstance(p, ServicePeriod)] if isinstance(periods, list) else []
    dates = {d for p in jobs for d in (p.start, p.end)}
    dates |= {a.issued_on for a in refused.attachments if a.issued_on is not None}
    # Offices count the days of a gap with or without its last day.
    return dates, {n + more for n in checks.gaps(jobs) for more in (0, 1) if n > 0}


def _on_refused(check: Check, refused: FilingPayload, today: date) -> CheckResult:
    result = checks.evaluate(check, refused, today, _match_offline)
    if result is CheckResult.CANNOT_TELL and isinstance(check, DocIssuedOnOrAfter | DocMaxAgeDays):
        # An absent paper has no date to test, but its absence is a reason to refuse.
        bare = DocAttached(op="DOC_ATTACHED", doc=check.doc, when_true=check.when_true)
        if checks.evaluate(bare, refused, today, _match_offline) is CheckResult.FAIL:
            return CheckResult.FAIL
    return result


def _explains(drafted: list[_DraftedCheck], refused: FilingPayload, text: str) -> list[Check]:
    """Only the checks that would have caught the filing that this letter refused.

    Unlike a notice, a letter comes with a filing to test against. So a bad extra check is dropped
    here and does not cost the good one beside it.
    """
    dates, days = _own(refused)
    found: list[Check] = []
    problem: ValueError | None = None
    for one in drafted:
        if one.op == _OTHER_RULE:
            continue
        try:
            found += stated.fitted([_to_check(one, refused.task)], text, refused.task, dates, days)
        except ValueError as wrong:
            problem = wrong
    if not found:
        if problem is not None:
            raise problem
        return []
    today = datetime.now(UTC).date()
    results = [(c, _on_refused(c, refused, today)) for c in stated.without_bare_doubles(found)]
    for wanted in (CheckResult.FAIL, CheckResult.CANNOT_TELL):
        kept = [c for c, result in results if result is wanted]
        if any(c.op != "DOC_ATTACHED" for c in kept):
            # "Send a paper that shows the right dates" is how to repair the filing, not a rule
            # for everyone. If the paper is a rule too, the next refusal says so.
            kept = [c for c in kept if c.op != "DOC_ATTACHED"]
        if kept:
            return stated.with_every_date(kept, text, dates)
    raise ValueError(
        "every check passes on the filing that was refused, so none of them is the reason. "
        "Look for what the office found wrong"
    )


_KINDS: dict[RefusalKind, str] = {
    RefusalKind.SERVICE_GAP: "A gap between two jobs, or service dates that do not join up",
    RefusalKind.NAME_MISMATCH: "Two names that should be the same person are different",
    RefusalKind.AMOUNT_OVER_BALANCE: "The amount claimed is more than the balance",
    RefusalKind.CERTIFICATE_DATE: "A certificate is too old or has the wrong date",
    RefusalKind.MISSING_PAPER: "A paper was not attached",
    RefusalKind.OTHER: "Any other reason, or no refusal at all",
}


def _sort(sarvam: Sarvam, text: str) -> RefusalSort:
    found = sarvam.prism.choose(
        _outgoing(text),
        "Why did the office refuse this filing?",
        {k.value: v for k, v in _KINDS.items()},
        purpose="SORT_REFUSAL",
    )
    sure = found.probability >= _LEAST_PROBABILITY
    return RefusalSort(kind=RefusalKind(found.label) if sure else RefusalKind.OTHER, by="sarvam")


# --- papers ------------------------------------------------------------------------------------

_NAME = {"type": "string", "description": "the full name, exactly as printed"}
_DATE = {"type": "string", "description": "YYYY-MM-DD"}
_PERIODS = {
    "type": "array",
    "description": "every job on the paper, with its first and last day",
    "items": {
        "type": "object",
        "properties": {
            "employer_code": {"type": "string", "description": "such as EMP-ABC"},
            "start": _DATE,
            "end": _DATE,
        },
        "required": ["employer_code", "start", "end"],
        "additionalProperties": False,
    },
}
_ISSUED = {"issued_on": {"type": "string", "description": "the date of issue, YYYY-MM-DD"}}
_PAPER_FIELDS: dict[DocKind, dict[str, Any]] = {
    DocKind.PASSBOOK: {
        "member_name": _NAME,
        "service_periods": _PERIODS,
        "passbook_balance": {"type": "integer", "description": "the balance in rupees"},
        **_ISSUED,
    },
    DocKind.SERVICE_LETTER: {"member_name": _NAME, "service_periods": _PERIODS, **_ISSUED},
    DocKind.BANK_PROOF: {"account_holder_name": _NAME, **_ISSUED},
    DocKind.MARKSHEET: {
        "candidate_name": _NAME,
        "marksheet_name": {**_NAME, "description": "the name on the mark sheet, as printed"},
        "exam_code": {"type": "string", "description": "the exam code"},
        "fee_concession": {"type": "boolean", "description": "fee concession claimed: yes or no"},
        **_ISSUED,
    },
    DocKind.INCOME_CERTIFICATE: _ISSUED,
}
_EMPLOYER = re.compile(r"EMP-[A-Z]{1,8}\b")
_ISO_DATE = re.compile(r"\b\d{4}-\d\d-\d\d\b")


@dataclass(frozen=True)
class _Details:
    fields: dict[FieldName, FieldValue]
    issued_on: date | None


def _details(answer: Any, kind: DocKind, text: str) -> _Details:
    """Typed values that are really on the paper. A ValueError says what was wrong."""
    if not isinstance(answer, dict):
        raise ValueError("the answer is not an object")
    fields: dict[FieldName, FieldValue] = {}
    issued_on: date | None = None
    for key, value in answer.items():
        if value is None or key not in _PAPER_FIELDS[kind]:
            continue
        if key == "issued_on":
            issued_on = reading.as_date(str(value))
            if issued_on is None or not _has_date(issued_on, text):
                raise ValueError("issued_on is not a date on the paper")
            continue
        name = FieldName(key)
        fields[name] = _field(name, value, text)
    return _Details(fields, issued_on)


def _field(name: FieldName, value: Any, text: str) -> FieldValue:
    typed: FieldValue
    if name is FieldName.SERVICE_PERIODS:
        typed = _service_periods(value, text)
    elif isinstance(value, str):
        typed = " ".join(unicodedata.normalize("NFC", value).split())
        if _squeeze(typed) not in _squeeze(text):
            raise ValueError(f"{name.value} is not on the paper as you wrote it")
    elif isinstance(value, int) and not isinstance(value, bool):
        typed = value
        if not _has_number(value, text):
            raise ValueError(f"{name.value} is not on the paper as you wrote it")
    else:
        typed = value
    task = next(t for t, names_ in TASK_FIELDS.items() if name in names_)
    if not reading.valid_field(task, name, typed):
        raise ValueError(f"{name.value} has the wrong type")
    return typed


def _service_periods(value: Any, text: str) -> list[ServicePeriod]:
    try:
        periods = [ServicePeriod.model_validate(p) for p in value]
    except (ValidationError, TypeError):
        raise ValueError("a service period is not a code and two dates in order") from None
    # A job that is left out looks exactly like a gap.
    if {p.employer_code for p in periods} != set(_EMPLOYER.findall(text)):
        raise ValueError("the employers are not the same as on the paper")
    if not all(_has_date(d, text) for p in periods for d in (p.start, p.end)):
        raise ValueError("a date of a service period is not on the paper")
    return sorted(periods, key=lambda p: (p.start, p.end))


def _numbers(text: str) -> set[int]:
    """Commas inside a number are only grouping: 1,84,500."""
    joined = re.sub(r"(?<=\d),(?=\d)", "", text)
    return {int(n) for n in re.findall(r"\d+", joined)}


def _has_number(value: int, text: str) -> bool:
    return value in _numbers(text)


def _has_date(value: date, text: str) -> bool:
    """Exactly, if the text writes dates like ours. Else the day and the year, as the month may be a
    word."""
    if _ISO_DATE.search(text):
        return value.isoformat() in text
    return {value.day, value.year} <= _numbers(text)
