"""Rule-based reading: labels on papers, and the fault a letter or notice describes in prose.

Letters and notices are data. They can only select from the closed set of checks below.
"""

from __future__ import annotations

import io
import re
import unicodedata
from datetime import date

from pydantic import TypeAdapter, ValidationError
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from theworker.contracts import (
    DESK_FOR_TASK,
    TASK_FIELDS,
    AtMostField,
    Check,
    Declaration,
    DocAttached,
    DocIssuedOnOrAfter,
    DocKind,
    FieldName,
    FieldValue,
    FilingPayload,
    MaxGapDays,
    NamesMatch,
    NoOverlap,
    ServicePeriod,
    Task,
)

MAX_PAGES = 30
_DATE = TypeAdapter(date)


def tidy(text: str) -> str:
    """One spelling for nukta letters, ASCII digits, and plain spaces."""
    text = unicodedata.normalize("NFC", text)
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)
    return re.sub(r"[^\S\n]+", " ", text)


# --- papers ------------------------------------------------------------------------------


class TooManyPages(Exception):
    """The rest would be stored without anyone having looked at it."""


def pdf_text(data: bytes) -> str | None:
    """None when the file cannot be read as a PDF."""
    try:
        reader = PdfReader(io.BytesIO(data))
        if len(reader.pages) > MAX_PAGES:
            raise TooManyPages
        return "\n".join(page.extract_text() for page in reader.pages)
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError):
        # pypdf raises many plain exceptions on damaged files.
        return None


_LINE = re.compile(r"^\s*([^:\n]{1,40}?)\s*:\s*(\S.*?)\s*$", re.M)
_PERIOD = re.compile(r"^(EMP-[A-Z]{1,8}) (\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)$")

_PLAIN_LABELS: dict[DocKind, dict[str, FieldName]] = {
    DocKind.PASSBOOK: {
        "member name": FieldName.MEMBER_NAME,
        "passbook balance": FieldName.PASSBOOK_BALANCE,
    },
    DocKind.SERVICE_LETTER: {"member name": FieldName.MEMBER_NAME},
    DocKind.BANK_PROOF: {"account holder name": FieldName.ACCOUNT_HOLDER_NAME},
    DocKind.MARKSHEET: {
        "candidate name": FieldName.CANDIDATE_NAME,
        "name on mark sheet": FieldName.MARKSHEET_NAME,
        "exam code": FieldName.EXAM_CODE,
        "fee concession claimed": FieldName.FEE_CONCESSION,
    },
}


def labels(text: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for label, value in _LINE.findall(tidy(text)):
        found.setdefault(label.casefold(), []).append(value)
    return found


def fields_from(kind: DocKind, found: dict[str, list[str]]) -> dict[FieldName, FieldValue]:
    fields: dict[FieldName, FieldValue] = {}
    for label, name in _PLAIN_LABELS.get(kind, {}).items():
        values = set(found.get(label, []))
        # Two different answers on one paper is not an answer.
        if len(values) == 1 and (value := _typed(name, values.pop())) is not None:
            fields[name] = value
    if periods := _periods(kind, found):
        fields[FieldName.SERVICE_PERIODS] = periods
    return fields


def _typed(name: FieldName, value: str) -> FieldValue | None:
    match name:
        case FieldName.PASSBOOK_BALANCE:
            digits = value.replace(",", "")
            return int(digits) if digits.isascii() and digits.isdigit() else None
        case FieldName.FEE_CONCESSION:
            return {"yes": True, "no": False}.get(value.casefold())
        case _:
            return value if len(value) <= 120 else None


def _periods(kind: DocKind, found: dict[str, list[str]]) -> list[ServicePeriod] | None:
    rows: list[tuple[str, str, str]] = []
    if kind is DocKind.PASSBOOK:
        for line in found.get("service period", []):
            match = _PERIOD.match(line)
            if match is None:
                return None  # a history with a hole in it would look like a gap
            rows.append((match[1], match[2], match[3]))
    elif kind is DocKind.SERVICE_LETTER:
        parts = [found.get(k, []) for k in ("employer code", "date of joining", "last working day")]
        if all(len(p) == 1 for p in parts):
            rows.append((parts[0][0], parts[1][0], parts[2][0]))
    try:
        return [ServicePeriod.model_validate(dict(employer_code=e, start=s, end=t))
                for e, s, t in rows] or None  # fmt: skip
    except ValidationError:
        return None


def as_date(value: str) -> date | None:
    try:
        return _DATE.validate_python(value)
    except ValidationError:
        return None


def valid_field(task: Task, name: FieldName, value: object) -> bool:
    """The wire type is the judge of what a field may hold."""
    try:
        FilingPayload.model_validate(
            {
                "task": task,
                "desk": DESK_FOR_TASK[task],
                "edition": "2000-A",
                "fields": {name: value},
                "attachments": [],
            }
        )
    except ValidationError:
        return False
    return True


# --- requests ----------------------------------------------------------------------------

_PF = re.compile(r"\be?pf\b|provident fund|पी\.? ?एफ|भविष्य निधि|प्रोविडेंट", re.I)
_EXAM = re.compile(r"\bexams?\b|\bpariksha\b|परीक्षा|एग्ज़?ाम|इम्तिहान", re.I)
_HINGLISH = re.compile(
    r"\b(?:mera|meri|mere|mujhe|nikalwa|bhar|do|dijiye|karo|chahiye|ka|ki)\b", re.I
)
_CODE = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b", re.I)
_AMOUNT = re.compile(
    r"(?:rs\.?|inr|₹|रु\.?|रुपये) ?(\d[\d,]*)|(\d[\d,]*) ?(?:rupees|rs\b|रुपये|रुपए|रु\b)", re.I
)
_CONCESSION = re.compile(r"concession|छूट|रियायत", re.I)
_WITHOUT = re.compile(r"\b(?:no|not|without)\b[^.]{0,20}concession|बिना[^।]{0,20}(?:छूट|रियायत)"
                      r"|(?:छूट|रियायत) (?:नहीं|मत)", re.I)  # fmt: skip


def request_lang_is_hindi(text: str) -> bool:
    if any("\u0900" <= c <= "\u097f" for c in text):
        return True
    return len(_HINGLISH.findall(text)) >= 2


def request_task(text: str) -> Task | None:
    pf, exam = bool(_PF.search(text)), bool(_EXAM.search(text))
    if pf == exam:
        return None
    return Task.PF_WITHDRAWAL if pf else Task.EXAM_FORM


def request_said(text: str, task: Task) -> dict[FieldName, FieldValue]:
    said: dict[FieldName, FieldValue] = {}
    if task is Task.PF_WITHDRAWAL:
        if amount := _AMOUNT.search(text):
            said[FieldName.CLAIM_AMOUNT] = int((amount[1] or amount[2]).replace(",", ""))
    else:
        if code := _CODE.search(text):
            said[FieldName.EXAM_CODE] = code.group().upper()
        if _CONCESSION.search(text):
            said[FieldName.FEE_CONCESSION] = not _WITHOUT.search(text)
    return said


# --- letters and notices -----------------------------------------------------------------

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "january jan जनवरी", "february feb फ़रवरी फरवरी", "march mar मार्च", "april apr अप्रैल",
            "may मई", "june jun जून", "july jul जुलाई", "august aug अगस्त",
            "september sept sep सितंबर सितम्बर", "october oct अक्टूबर", "november nov नवंबर नवम्बर",
            "december dec दिसंबर दिसम्बर",
        ),
        start=1,
    )
    for name in names.split()
}  # fmt: skip
_MONTH = "|".join(sorted(map(tidy, _MONTHS), key=len, reverse=True))
_MONTH_NUMBER = {tidy(k): v for k, v in _MONTHS.items()}


def _day(side: str) -> str:
    """ISO, `1 April 2026` or `April 1, 2026`. Group names end in `side` so two fit one pattern."""
    ordinal = "(?:st|nd|rd|th)?"
    return (
        rf"(?:(?P<y{side}>\d{{4}})-(?P<m{side}>\d\d)-(?P<d{side}>\d\d)"
        rf"|(?P<d2{side}>\d{{1,2}}){ordinal} (?P<n{side}>{_MONTH})\.?,? (?P<y2{side}>\d{{4}})"
        rf"|(?P<n3{side}>{_MONTH})\.? (?P<d3{side}>\d{{1,2}}){ordinal},? (?P<y3{side}>\d{{4}}))"
    )


_CUTOFF = re.compile(
    r"(?:on or after|issued after|not (?:be )?(?:older than|before|earlier than)|since) (?:the )?"
    + _day("a")
    + "|"
    + _day("b")
    + r" (?:को )?(?:या|से|और) (?:उसके|इसके|उस के)? ?बाद",
    re.I,
)

_LIMIT = re.compile(
    r"(?:over|more than|exceed(?:s|ing)?|longer than|above|beyond|at most|up to) (\d{1,4}) days"
    r"|(\d{1,4}) दिनों? से (?:अधिक|ज़्यादा|ज्यादा|बड़ा|लंबा)",
    re.I,
)
_GAP = re.compile(r"\bgap|\bbreak in|\bbreak between|अंतराल|अंतर", re.I)
_SERVICE = re.compile(r"employ|service|job|work|नौकरी|सेवा|नियोक्ता|रोज़गार", re.I)
_OVERLAP = re.compile(r"overlap|एक ही समय|एक साथ दो", re.I)
_NAMES = re.compile(r"\bnames?\b|नाम", re.I)
_DIFFER = re.compile(
    r"not the same|do(?:es)? not (?:match|agree)|different|differ|mismatch"
    r"|एक जैसे नहीं|एक जैसा नहीं|मेल नहीं|अलग",
    re.I,
)
_BALANCE = re.compile(r"balance|शेष", re.I)
_CLAIM = re.compile(r"claim|amount|withdraw|माँगे|मांगे|माँगी|मांगी|राशि|दावा", re.I)
_EXCEEDS = re.compile(r"more than|exceed|over|above|higher|larger|greater|अधिक|ज़्यादा|ज्यादा", re.I)
_CERTIFICATE = re.compile(r"income certificate|आय (?:का )?प्रमाण ?-?पत्र", re.I)
_MISSING = re.compile(
    r"not (?:been )?(?:attached|enclosed|included|received)|missing|did not attach"
    r"|साथ नहीं|नहीं लगा|नहीं मिला|संलग्न नहीं",
    re.I,
)
_DOC_WORDS: dict[DocKind, re.Pattern[str]] = {
    DocKind.PASSBOOK: re.compile(r"passbook|पासबुक", re.I),
    DocKind.SERVICE_LETTER: re.compile(r"service letter|सेवा पत्र", re.I),
    DocKind.BANK_PROOF: re.compile(r"bank (?:account )?proof|बैंक खाते का प्रमाण", re.I),
    DocKind.PHOTO: re.compile(r"photo|फ़ोटो|फोटो", re.I),
    DocKind.MARKSHEET: re.compile(r"mark ?sheet|अंक ?-?पत्र", re.I),
    DocKind.INCOME_CERTIFICATE: _CERTIFICATE,
}
_NAME_PAIR = {
    Task.PF_WITHDRAWAL: (FieldName.MEMBER_NAME, FieldName.ACCOUNT_HOLDER_NAME),
    Task.EXAM_FORM: (FieldName.CANDIDATE_NAME, FieldName.MARKSHEET_NAME),
}


def checks_in(text: str, task: Task) -> list[Check]:
    """The checks that a letter or notice describes, sentence by sentence."""
    text = tidy(text)
    found: list[Check] = []
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    if FieldName.SERVICE_PERIODS in TASK_FIELDS[task]:
        found += [c for p in paragraphs if (c := _gap(p))]
        if _OVERLAP.search(text):
            found.append(NoOverlap(op="NO_OVERLAP", field=FieldName.SERVICE_PERIODS))
        found += [c for p in paragraphs if (c := _amount(p))]
    for sentence in _sentences(text):
        if _NAMES.search(sentence) and _DIFFER.search(sentence):
            field, other = _NAME_PAIR[task]
            found.append(
                NamesMatch(
                    op="NAMES_MATCH",
                    field=field,
                    other=other,
                    waived_by=Declaration.NAME_VARIANT_SAME_PERSON,
                )
            )
        if _MISSING.search(sentence):
            found += [
                DocAttached(op="DOC_ATTACHED", doc=doc)
                for doc, words in _DOC_WORDS.items()
                if words.search(sentence)
            ]
    if task is Task.EXAM_FORM and (cutoff := _certificate(paragraphs)):
        found.append(cutoff)
    unique = {c.model_dump_json(): c for c in found}
    return list(unique.values())[:5]


# The words of a plain certificate rule. A notice with any other word may ask for something else.
_KNOWN_WORDS = frozenset(
    re.findall(
        r"\S+",
        "from edition every each all any candidate candidates applicant applicants who claim claims"
        " claiming the a an fee concession must shall attach enclose submit income certificate"
        " issued संस्करण से शुल्क में छूट रियायत माँगने मांगने वाले वाली हर प्रत्येक सभी परीक्षार्थी"
        " परीक्षार्थियों अभ्यर्थी को जारी आय का प्रमाण पत्र लगाना होगा",
    )
)
_LABEL = re.compile(r"simulated(?: notice)?|सिमुलेटेड सूचना(?: \(नमूना\))?", re.I)


def covers(text: str, task: Task, checks: list[Check], edition: str) -> bool:
    """True only if every sentence of a notice asks for one of `checks` and for nothing more.

    A model may have proposed the checks, so they have to be what the rules here read as well. It
    errs towards False, which costs the person one question.
    """
    agreed = {c.model_dump_json() for c in checks}
    asks = False
    for sentence in _sentences(tidy(text)):
        if _LABEL.fullmatch(sentence.strip(" .।")):
            continue
        read = {c.model_dump_json() for c in checks_in(sentence, task)}
        rest = _CUTOFF.sub(" ", sentence.replace(tidy(edition), " "))
        words = {w.strip(".,;।") for w in rest.casefold().split()} - {""}
        if not read or not read <= agreed or not words <= _KNOWN_WORDS:
            return False
        asks = True
    return asks


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.।!?])\s+|\n+", text) if s.strip()]


def _gap(paragraph: str) -> Check | None:
    if not (_GAP.search(paragraph) and _SERVICE.search(paragraph)):
        return None
    limit = _LIMIT.search(paragraph)
    # A letter that names no limit objects to the gap as such.
    days = int(limit[1] or limit[2]) if limit else 0
    if days > 3650:
        return None
    return MaxGapDays(
        op="MAX_GAP_DAYS",
        field=FieldName.SERVICE_PERIODS,
        max_days=days,
        waived_by=Declaration.SERVICE_GAP_EXPLAINED,
    )


def _amount(paragraph: str) -> Check | None:
    if not all(p.search(paragraph) for p in (_BALANCE, _CLAIM, _EXCEEDS)):
        return None
    return AtMostField(
        op="AT_MOST_FIELD", field=FieldName.CLAIM_AMOUNT, other=FieldName.PASSBOOK_BALANCE
    )


def _certificate(paragraphs: list[str]) -> Check | None:
    for paragraph in paragraphs:
        if not _CERTIFICATE.search(paragraph):
            continue
        # Other dates, such as the last day to respond, are not the cut-off. Two cut-offs: unsure.
        cutoffs = {d for m in _CUTOFF.finditer(paragraph) if (d := _match_date(m)) is not None}
        if len(cutoffs) == 1:
            return DocIssuedOnOrAfter(
                op="DOC_ISSUED_ON_OR_AFTER",
                doc=DocKind.INCOME_CERTIFICATE,
                on_or_after=cutoffs.pop(),
                when_true=FieldName.FEE_CONCESSION if _CONCESSION.search(paragraph) else None,
            )
    return None


def _match_date(match: re.Match[str]) -> date | None:
    g = {k: v for k, v in match.groupdict().items() if v is not None}
    for side in "ab":
        for y, m, d in (("y", "m", "d"), ("y2", "n", "d2"), ("y3", "n3", "d3")):
            if y + side in g:
                month = g[m + side]
                number = int(month) if month.isdigit() else _MONTH_NUMBER[month.casefold()]
                try:
                    return date(int(g[y + side]), number, int(g[d + side]))
                except ValueError:
                    return None
    return None
