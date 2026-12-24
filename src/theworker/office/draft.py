"""The office's own agent: it applies the rules and drafts. It never decides.

The rules found here are not on the public checklist. Their names stay on the desk; the person
only ever reads the letter, which explains the problem in prose.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from theworker.contracts import (
    Checklist,
    Declaration,
    DocKind,
    FieldName,
    FilingPayload,
    Outcome,
    ServicePeriod,
    Task,
)

Lang = Literal["en-IN", "hi-IN"]

MAX_GAP_DAYS = 60
RULE_CHANGE_EDITION = "2026-B"
CERTIFICATE_CUTOFF = date(2026, 4, 1)

_REQUIRED: dict[Task, tuple[list[FieldName], list[DocKind]]] = {
    Task.PF_WITHDRAWAL: (
        [
            FieldName.MEMBER_NAME,
            FieldName.ACCOUNT_HOLDER_NAME,
            FieldName.SERVICE_PERIODS,
            FieldName.CLAIM_AMOUNT,
            FieldName.PASSBOOK_BALANCE,
        ],
        [DocKind.PASSBOOK, DocKind.BANK_PROOF],
    ),
    Task.EXAM_FORM: (
        [
            FieldName.CANDIDATE_NAME,
            FieldName.MARKSHEET_NAME,
            FieldName.EXAM_CODE,
            FieldName.FEE_CONCESSION,
        ],
        [DocKind.PHOTO],
    ),
}


def checklist(task: Task, edition: str) -> Checklist:
    fields, docs = _REQUIRED[task]
    return Checklist(task=task, edition=edition, required_fields=fields, required_docs=docs)


@dataclass(frozen=True)
class Finding:
    rule: str
    # Values for the letter's sentence, and the same facts for the officer.
    facts: dict[str, str]

    def reason(self) -> str:
        return f"{self.rule}: " + ", ".join(f"{k}={v}" for k, v in self.facts.items())


@dataclass(frozen=True)
class Draft:
    proposed_outcome: Outcome
    letter_text: str
    letter_lang: Lang
    reasons: list[str]
    drafted_by: str


# The seam for a model: it may word the letter, and it is handed findings it cannot change.
Writer = Callable[[Outcome, Sequence[Finding], Lang], str]


# --- names across scripts ----------------------------------------------------------------

_ROMAN_CONSONANTS = (
    "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l l v sh sh s h"
)
_ROMAN_VOWELS = "a aa i ee u oo ri e ai o au"
_ROMAN_SIGNS = "aa i ee u oo ri e ai o au"
_CONSONANTS = dict(
    zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसह", _ROMAN_CONSONANTS.split(), strict=True)
)
_VOWELS = dict(zip("अआइईउऊऋएऐओऔ", _ROMAN_VOWELS.split(), strict=True))
_SIGNS = dict(zip("ािीुूृेैोौ", _ROMAN_SIGNS.split(), strict=True))


def _latin(word: str) -> str:
    """Enough Devanagari transliteration to compare names; not a general transliterator."""
    out: list[str] = []
    chars = unicodedata.normalize("NFD", word).replace("़", "")
    for i, char in enumerate(chars):
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if char in _CONSONANTS:
            out.append(_CONSONANTS[char])
            # The inherent vowel is silent before a vowel sign, a virama and at the end.
            if nxt and nxt not in _SIGNS and nxt != "्":
                out.append("a")
        elif char in _VOWELS:
            out.append(_VOWELS[char])
        elif char in _SIGNS:
            out.append(_SIGNS[char])
        elif char in "ंँ":
            out.append("n")
        elif char != "्":
            out.append(char)
    return "".join(out)


def _name_key(name: str) -> list[str]:
    words = re.split(r"[\s.,]+", unicodedata.normalize("NFC", name).casefold().strip())
    folded = (_latin(w).replace("aa", "a").replace("ee", "i").replace("oo", "u") for w in words)
    return sorted(w for w in folded if w)


def names_match(a: str, b: str) -> bool:
    return _name_key(a) == _name_key(b)


# --- rules -------------------------------------------------------------------------------


def _missing(payload: FilingPayload) -> list[Finding]:
    fields, docs = _REQUIRED[payload.task]
    attached = {a.kind for a in payload.attachments}
    found = [
        Finding("MISSING_FIELD", {"field": f.value}) for f in fields if f not in payload.fields
    ]
    found += [Finding("MISSING_DOC", {"doc": d.value}) for d in docs if d not in attached]
    return found


def _gaps(payload: FilingPayload) -> list[Finding]:
    value = payload.fields.get(FieldName.SERVICE_PERIODS)
    if not isinstance(value, list) or Declaration.SERVICE_GAP_EXPLAINED in payload.declarations:
        return []
    found: list[Finding] = []
    last: ServicePeriod | None = None
    for period in sorted(value, key=lambda p: (p.start, p.end)):
        if last is not None:
            days = (period.start - last.end).days - 1
            if days > MAX_GAP_DAYS:
                facts = {
                    "days": str(days),
                    "first": last.employer_code,
                    "ended": last.end.isoformat(),
                    "second": period.employer_code,
                    "began": period.start.isoformat(),
                }
                found.append(Finding("SERVICE_GAP", facts))
        if last is None or period.end > last.end:
            last = period
    return found


def _name_findings(payload: FilingPayload, field: FieldName, other: FieldName) -> list[Finding]:
    a, b = payload.fields.get(field), payload.fields.get(other)
    if Declaration.NAME_VARIANT_SAME_PERSON in payload.declarations:
        return []
    if not isinstance(a, str) or not isinstance(b, str) or names_match(a, b):
        return []
    rule = "NAME_MISMATCH_BANK" if other is FieldName.ACCOUNT_HOLDER_NAME else "NAME_MISMATCH_MARKS"
    return [Finding(rule, {"first": a, "second": b})]


def apply_rules(payload: FilingPayload, edition: str) -> list[Finding]:
    """`edition` is the office's current one, not the one the filing was written against."""
    found = _missing(payload)
    if payload.task is Task.PF_WITHDRAWAL:
        found += _gaps(payload)
        found += _name_findings(payload, FieldName.MEMBER_NAME, FieldName.ACCOUNT_HOLDER_NAME)
        claim = payload.fields.get(FieldName.CLAIM_AMOUNT)
        balance = payload.fields.get(FieldName.PASSBOOK_BALANCE)
        if isinstance(claim, int) and isinstance(balance, int) and claim > balance:
            found.append(
                Finding("CLAIM_OVER_BALANCE", {"claim": str(claim), "balance": str(balance)})
            )
    else:
        found += _name_findings(payload, FieldName.CANDIDATE_NAME, FieldName.MARKSHEET_NAME)
        if (
            edition >= RULE_CHANGE_EDITION
            and payload.fields.get(FieldName.FEE_CONCESSION) is True
            and not any(
                a.kind is DocKind.INCOME_CERTIFICATE
                and a.issued_on is not None
                and a.issued_on >= CERTIFICATE_CUTOFF
                for a in payload.attachments
            )
        ):
            found.append(Finding("INCOME_CERTIFICATE_OLD", {"cutoff": str(CERTIFICATE_CUTOFF)}))
    return found


# --- the letter --------------------------------------------------------------------------

_DOCS = {
    DocKind.PASSBOOK: ("passbook", "पासबुक"),
    DocKind.SERVICE_LETTER: ("service letter", "सेवा पत्र"),
    DocKind.BANK_PROOF: ("bank account proof", "बैंक खाते का प्रमाण"),
    DocKind.PHOTO: ("photograph", "फ़ोटो"),
    DocKind.MARKSHEET: ("mark sheet", "अंक पत्र"),
    DocKind.INCOME_CERTIFICATE: ("income certificate", "आय प्रमाण पत्र"),
}

_SENTENCES: dict[str, tuple[str, str]] = {
    "SERVICE_GAP": (
        "Your employment with {first} ended on {ended} and your employment with {second} began "
        "on {began}. That leaves a gap of {days} days between the two employers. Gaps over "
        "60 days need proof. Please send a paper that shows the correct dates, or explain the gap.",
        "{first} में आपकी नौकरी {ended} को समाप्त हुई और {second} में {began} को शुरू हुई। "
        "इस तरह दोनों नियोक्ताओं के बीच {days} दिनों का अंतर है। 60 दिनों से अधिक के अंतर के लिए "
        "प्रमाण चाहिए। कृपया सही तारीखें दिखाने वाला कागज़ भेजें या अंतर का कारण बताएँ।",
    ),
    "NAME_MISMATCH_BANK": (
        'The member name "{first}" and the name on the bank account "{second}" are not the same. '
        "If both are you, please say so in your filing.",
        'सदस्य का नाम "{first}" और बैंक खाते पर नाम "{second}" एक जैसे नहीं हैं। '
        "यदि दोनों आप ही हैं, तो कृपया अपने आवेदन में यह लिखें।",
    ),
    "NAME_MISMATCH_MARKS": (
        'The candidate name "{first}" and the name on the mark sheet "{second}" are not the same. '
        "If both are you, please say so in your form.",
        'परीक्षार्थी का नाम "{first}" और अंक पत्र पर नाम "{second}" एक जैसे नहीं हैं। '
        "यदि दोनों आप ही हैं, तो कृपया अपने फ़ॉर्म में यह लिखें।",
    ),
    "CLAIM_OVER_BALANCE": (
        "You have claimed Rs {claim}, but the passbook balance is Rs {balance}. "
        "The claim cannot be more than the balance.",
        "आपने {claim} रुपये माँगे हैं, पर पासबुक में शेष {balance} रुपये हैं। "
        "माँगी गई राशि शेष राशि से अधिक नहीं हो सकती।",
    ),
    "INCOME_CERTIFICATE_OLD": (
        "You have claimed the fee concession. It now needs an income certificate issued on or "
        "after {cutoff}. Please send a newer certificate.",
        "आपने शुल्क में छूट माँगी है। इसके लिए अब {cutoff} को या उसके बाद जारी आय प्रमाण पत्र "
        "चाहिए। कृपया नया प्रमाण पत्र भेजें।",
    ),
    "MISSING_DOC": (
        "Your {doc} was not attached. Please send it.",
        "आपका {doc} साथ नहीं लगा था। कृपया उसे भेजें।",
    ),
    "MISSING_FIELD": (
        "One of the required details was left blank. Please compare your form with the checklist.",
        "एक ज़रूरी जानकारी खाली रह गई है। कृपया अपना फ़ॉर्म जाँच सूची से मिलाएँ।",
    ),
}


def template_letter(outcome: Outcome, findings: Sequence[Finding], lang: Lang) -> str:
    hindi = int(lang == "hi-IN")
    greeting = ("Dear applicant,", "प्रिय आवेदक,")[hindi]
    if outcome is Outcome.ACCEPTED:
        body = [
            (
                "We have checked your papers and your request has been accepted.",
                "हमने आपके कागज़ जाँच लिए हैं और आपका आवेदन स्वीकार कर लिया गया है।",
            )[hindi]
        ]
    else:
        body = [
            (
                "We could not accept your request this time, for the following reason.",
                "हम इस बार आपका आवेदन स्वीकार नहीं कर सके। कारण नीचे लिखा है।",
            )[hindi]
        ]
        for finding in findings:
            facts = dict(finding.facts)
            if "doc" in facts:
                facts["doc"] = _DOCS[DocKind(facts["doc"])][hindi]
            body.append(_SENTENCES[finding.rule][hindi].format(**facts))
    closing = ("Regards,\nSimulated office", "सादर,\nसिमुलेटेड कार्यालय")[hindi]
    return "\n\n".join([mark_simulated("", lang).strip(), greeting, *body, closing])


_MARKS = {"en-IN": "SIMULATED LETTER", "hi-IN": "सिमुलेटेड पत्र (नमूना)"}


def mark_simulated(text: str, lang: Lang) -> str:
    """Every letter says it is simulated, including one an officer typed."""
    if any(mark in text for mark in _MARKS.values()):
        return text
    return f"{_MARKS[lang]}\n\n{text}"


def draft(
    payload: FilingPayload,
    edition: str,
    lang: Lang,
    writer: Writer = template_letter,
    drafted_by: str = "rules",
) -> Draft:
    findings = apply_rules(payload, edition)
    outcome = Outcome.REFUSED if findings else Outcome.ACCEPTED
    letter = mark_simulated(writer(outcome, findings, lang), lang)
    return Draft(outcome, letter, lang, [f.reason() for f in findings], drafted_by)
