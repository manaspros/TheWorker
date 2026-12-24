"""What an office's letter or notice states, found by code and not by a model.

A model drafts the checks. These functions say whether the draft holds everything that the text
states: its cut-off dates, its limits in days, the papers it names and the duties it sets. Where
they cannot make sense of a date or a duty they say so, and the caller then answers "unclear".
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from theworker.contracts import (
    AtMostField,
    Check,
    DocAttached,
    DocIssuedOnOrAfter,
    DocKind,
    DocMaxAgeDays,
    FieldName,
    FieldPresent,
    MaxGapDays,
    NamesMatch,
    NoOverlap,
    Task,
)

_NUKTA = "\u093c"


def flat(text: str) -> str:
    """One spelling: ASCII digits, no nukta, one nasal sign, small letters. फ़ीस and फीस agree."""
    text = unicodedata.normalize("NFC", text).replace(_NUKTA, "").replace("\u0901", "\u0902")
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)
    return re.sub(r"[^\S\n]+", " ", text).casefold()


# Where a Hindi word begins and ends. To `re` a vowel sign is no letter, so \\b fails there.
_START, _END = "(?<![\u0900-\u097f])", "(?![\u0900-\u097f])"


def _re(*parts: str) -> re.Pattern[str]:
    """Alternatives, spelled the way `flat` spells."""
    pattern = unicodedata.normalize("NFC", "|".join(parts))
    return re.compile(pattern.replace(_NUKTA, "").replace("\u0901", "\u0902"))


# --- sentences ---------------------------------------------------------------------------------

_STOP = _re(r"(?<=[.।!?])\s+|\n+")
_ABBREVIATION = _re(r"\b(rs|no|dr|mr|mrs|smt)\.")
_HEADING = _re(
    r"^(?:simulated (?:notice|letter)|सिमुलेटेड (?:सूचना|पत्र)|नमूना सूचना)\W*(?:\(नमूना\)\W*)?$"
)


def sentences(text: str) -> list[str]:
    whole = _ABBREVIATION.sub(r"\1", flat(text))
    return [s.strip() for s in _STOP.split(whole) if s.strip() and not _HEADING.match(s.strip())]


# --- dates -------------------------------------------------------------------------------------

_MONTHS = {
    flat(name): number
    for number, names in enumerate(
        (
            "january jan जनवरी", "february feb फ़रवरी", "march mar मार्च", "april apr अप्रैल",
            "may मई", "june jun जून", "july jul जुलाई", "august aug अगस्त",
            "september sept sep सितंबर सितम्बर", "october oct अक्टूबर अक्तूबर",
            "november nov नवंबर नवम्बर", "december dec दिसंबर दिसम्बर",
        ),
        start=1,
    )
    for name in names.split()
}  # fmt: skip
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(
    r"\b(?:(?P<y1>\d{4})-(?P<m1>\d\d)-(?P<d1>\d\d)"
    r"|(?P<d2>\d{1,2})[/.-](?P<m2>\d{1,2})[/.-](?P<y2>\d{4})"
    rf"|(?P<d3>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<m3>{_MONTH})(?![a-z\u0900-\u097f])\.?,?"
    r"(?: (?P<y3>\d{4}))?"
    rf"|(?P<m4>{_MONTH})\.? (?P<d4>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,? (?P<y4>\d{{4}}))?)"
)

_ISSUED = _re(
    r"issued|dated|\bmade\b|\btaken\b|obtained|\bdate\b|जारी|बना|बनवा|तारीख|दिनांक|का (?:है|हो)"
)
_REFUSED = _re(
    r"\bnot\b|\bcannot\b|\bno longer\b|refus|reject|invalid|नहीं|अमान्य|अस्वीकार|ना मंज़ूर|नामंज़ूर"
)
_ON_OR_AFTER = _re(
    r"(?:on or after|(?:not|no)(?: be)?(?: issued| dated| made)? "
    r"(?:before|older than|earlier than)|since|from|starting)(?: the| on)?$"
)
_AFTER = _re(r"(?:after|later than|newer than)(?: the)?$")
_BEFORE = _re(r"(?:before|older than|earlier than|prior to)(?: the)?$")
_OR_LATER = _re(
    r"^,?(?: (?:or|and) (?:later|after|newer|afterwards|onwards)|,? onwards?"
    r"| (?:को |के )?(?:या|और|व) (?:उसके|इसके|उस के)? ?बाद| से (?:या|और) (?:उसके|इसके)? ?बाद)"
)
_LATER = _re(r"^ के बाद")
_EARLIER = _re(r"^ से (?:पहले|पुरान)")

_REPLY = _re(
    r"repl|respond|response|answer|last (?:date|day)|deadline|appl(?:y|ied)|submit|send|sent|reach"
    r"|जवाब|उत्तर|अंतिम|आखिरी|भेज|जमा|आवेदन"
)
_BY = _re(
    r"(?:\bby|\bbefore|\buntil|\btill|no later than|last (?:date|day)(?: \w+){0,4})(?: the)?$"
)
_UPTO = _re(r"^ (?:तक|से पहले|है)")
_LETTER_DATE = _re(r"^(?:date|दिनांक|तारीख) ?[:-]")


@dataclass(frozen=True)
class _Cutoff:
    """`stated` is the date as printed. `means` is the first day that is good, or None if the text
    puts the date to a use that no check has."""

    stated: date | None
    means: date | None


def _day(match: re.Match[str]) -> date | None:
    part = match.groupdict()
    for n in "1234":
        if part[f"d{n}"] is not None:
            month, year = part[f"m{n}"], part[f"y{n}"]
            try:
                return date(
                    int(year or 0),  # no year: year 0 is no date, so it cannot be covered
                    int(month) if month.isdigit() else _MONTHS[month],
                    int(part[f"d{n}"]),
                )
            except ValueError:
                return None
    return None


def one_date(text: str) -> date | None:
    """The date that a short text is, however it is written."""
    match = _DATE.fullmatch(flat(text).strip())
    return _day(match) if match else None


def _cutoffs(text: str, own: Collection[date]) -> list[_Cutoff]:
    """Every date that is not the person's own and not the last day to reply."""
    found: list[_Cutoff] = []
    for sentence in sentences(text):
        if _LETTER_DATE.match(sentence):
            continue
        for match in _DATE.finditer(sentence):
            day = _day(match)
            before = sentence[: match.start()].rstrip()
            after = sentence[match.end() :]
            ends = _BY.search(before) or _UPTO.match(after)
            if ends and _REPLY.search(sentence) and not _ISSUED.search(before[-30:] + after[:30]):
                continue
            issued = _ISSUED.search(sentence)
            means = _first_good(day, before, after, sentence) if issued else None
            # A cut-off can fall on one of the person's own dates, and it is still a cut-off.
            if means is None and day is not None and day in own:
                continue
            found.append(_Cutoff(day, means))
    return found


def _first_good(day: date | None, before: str, after: str, sentence: str) -> date | None:
    if day is None:
        return None
    if _ON_OR_AFTER.search(before) or _OR_LATER.match(after):
        return day
    if (_BEFORE.search(before) or _EARLIER.match(after)) and _REFUSED.search(sentence):
        return day
    if _AFTER.search(before) or _LATER.match(after):
        return day + timedelta(days=1)
    return None


# --- limits in days ----------------------------------------------------------------------------

_WORDS = {
    "fifteen": 15, "thirty": 30, "forty-five": 45, "forty five": 45, "sixty": 60, "ninety": 90,
    "पंद्रह": 15, "तीस": 30, "पैंतालीस": 45, "साठ": 60, "नब्बे": 90,
}  # fmt: skip
_SPELLED = re.compile("|".join(rf"(?<!\w){flat(w)}(?!\w)" for w in _WORDS))
_VALUE = {flat(w): n for w, n in _WORDS.items()}
_DAYS = _re(r"(?<![\d-])(\d{1,4})[ -](?:days?|दिन(?:ों)?)(?!\w)")
# A number word that is not read above. It must not pass for "no limit stated".
_UNREAD = _re(
    r"(?:ten|twenty|forty|fifty|seventy|eighty|hundred|one|two|three|four|five|six|seven|eight|nine)"
    r"[ -]days?\b",
    rf"{_START}(?:दस|बीस|पच्चीस|चालीस|पचास|सत्तर|पचहत्तर|अस्सी|सौ) दिन",
)
_WITHIN = _re(r"within(?: the next)?$")
_INSIDE = _re(r"^ (?:के )?(?:भीतर|अंदर)")
_AT_LEAST = _re(r"(?:at least|less than|under|fewer than|younger than|कम से कम)$")
_OR_MORE = _re(r"^(?: or (?:more|longer|over)| या (?:उससे|इससे|उस से)? ?(?:अधिक|ज़्यादा|लंब)| से कम)")
_OTHER_UNITS = _re(
    r"(?:\d+|\bone|\btwo|\bthree|\bsix|\ba) ?(?:months?|weeks?|years?)",
    r"(?:\d+|एक|दो|तीन|छह|छः) ?(?:महीन|माह|हफ़्त|सप्ताह|साल)",
)


@dataclass(frozen=True)
class _Limit:
    """`means` is the largest number of days that is still good."""

    stated: int
    means: int


_NO_LIMIT = _Limit(-1, -1)


def _limits(sentence: str, own: Collection[int]) -> list[_Limit]:
    sentence = _SPELLED.sub(lambda m: str(_VALUE[m.group()]), sentence)
    found = []
    for match in _DAYS.finditer(sentence):
        days, before = int(match[1]), sentence[: match.start()].rstrip()
        after = sentence[match.end() :]
        if days in own or _WITHIN.search(before) or _INSIDE.match(after):
            continue
        strict = _AT_LEAST.search(before) or _OR_MORE.match(after)
        found.append(_Limit(days, days - 1 if strict else days))
    for match in _UNREAD.finditer(sentence):
        after = sentence[match.end() :]
        if not re.search(r"within(?: \S+){0,3}$", sentence[: match.start()].rstrip()) and not (
            _INSIDE.match(after.removeprefix("ों"))
        ):
            found.append(_NO_LIMIT)
    return found


# --- subjects ----------------------------------------------------------------------------------

_PAPERS = {
    DocKind.PASSBOOK: _re(r"pass ?book|पासबुक"),
    DocKind.SERVICE_LETTER: _re(r"service (?:letter|certificate)|सेवा (?:पत्र|प्रमाण)"),
    DocKind.BANK_PROOF: _re(
        r"bank (?:account )?proof|proof of (?:your |the )?bank|बैंक (?:खाते )?का (?:प्रमाण|सबूत)"
    ),
    DocKind.PHOTO: _re(r"photo|फ़ोटो|तस्वीर"),
    DocKind.MARKSHEET: _re(r"mark ?-?sheet|marks sheet|अंक ?-?(?:पत्र|सूची|तालिका)|मार्कशीट"),
    DocKind.INCOME_CERTIFICATE: _re(
        r"(?<!service )(?<!birth )certificate|(?<!सेवा )(?<!जन्म )प्रमाण ?-?पत्र"
    ),
}
_GAP = _re(r"\bgaps?\b|\bbreaks?\b|\binterval|अंतराल|अंतर(?!ि)|फ़ासला|खाली समय")
_OVERLAP = _re(r"overlap|at the same time|एक ही समय|एक साथ")
_NAME = _re(r"\bnames?\b|नाम(?!ांक|ंज)")
_SAME = _re(r"\bsame\b|match|agree|differ|identical|मेल|मिल|एक जैस|अलग|समान")
_AMOUNT = _re(r"claim|amount|withdraw|माँग|राशि|दावा|निकाल")
_BALANCE = _re(r"balance|शेष|जमा राशि")
_CODE = _re(r"exam code|परीक्षा कोड")

_CONCESSION = _re(
    r"concession|(?:reduced?|lower|less)(?: \w+)? fee|fee (?:reduction|waiver)|discount|छूट|रियायत"
)
_EITHER_WAY = _re(
    r"with (?:or|and) without|whether or not",
    r"(?:हो|लें|माँगें) या न|साथ या (?:उसके )?बिना|चाहे",
)
_NO_CONCESSION = _re(
    r"\b(?:not|without|no)(?: \w+){0,3} concession",
    r"(?:छूट|रियायत) (?:नहीं|न )|बिना (?:\S+ )?(?:छूट|रियायत)",
)

type Subject = DocKind | str


def _subjects(sentence: str) -> set[Subject]:
    found: set[Subject] = {doc for doc, words in _PAPERS.items() if words.search(sentence)}
    if _GAP.search(sentence):
        found.add("GAP")
    if _OVERLAP.search(sentence):
        found.add("OVERLAP")
    if _NAME.search(sentence) and _SAME.search(sentence):
        found.add("NAMES")
    if _AMOUNT.search(sentence) and _BALANCE.search(sentence):
        found.add("AMOUNT")
    if _CODE.search(sentence):
        found.add(FieldName.EXAM_CODE.value)
    return found


def _subject(check: Check) -> Subject:
    match check:
        case MaxGapDays():
            return "GAP"
        case NoOverlap():
            return "OVERLAP"
        case NamesMatch():
            return "NAMES"
        case AtMostField():
            return "AMOUNT"
        case FieldPresent():
            return check.field.value
        case DocAttached() | DocMaxAgeDays() | DocIssuedOnOrAfter():
            return check.doc


# --- duties ------------------------------------------------------------------------------------

_DUTY = _re(
    r"\bmust\b|\bshall\b|\bneed|requir|\b(?:have|has|had) to\b|\bshould\b|compulsor|mandator",
    r"necessary|obligat|\bonly (?:if|with|against)\b|\bplease\b|\bkindly\b",
    # An order. "Candidates who pay the full fee" is none.
    r"(?:^|, |\band |\bthen |\balso )(?:attach|enclose|submit|send|bring|provide|upload)\b",
    r"(?:^|, |\band |\bthen |\balso )(?:sign|pay)\b",
    r"चाहिए|ज़रूरी|अनिवार्य|आवश्यक|होगा|होगी|होंगे|पड़ेगा|पड़ेगी|पड़ता|कृपया",
    rf"(?:लगाए|भेजे|दे|लाए|करे|बताए|दिखाए|भरे|जोड़े)ं{_END}|(?:लगाइ|भेजि|दीजि|लाइ|कीजि|बताइ|दिखाइ|भरि)ए",
    r"(?:लगा|भेज|दे|ला|कर|बता|दिखा|भर|जोड़)(?:ना है|नी है|ने हैं)",
)
_NO_DUTY = _re(
    r"need(?:s)?(?: not| do nothing| to do nothing| no \w+)|(?:do|does) not (?:need|have) to"
    r"|(?:is|are) not (?:required|necessary|needed)|nothing (?:to do|is needed|more)"
    r"|no (?:action|change)(?: is)?(?: needed| required)?"
    r"|(?:ज़रूरत|आवश्यकता|ज़रूरी|आवश्यक) नहीं|कुछ (?:भी )?नहीं करना(?: है| होगा)?|कुछ (?:भी )?करने की"
)
# No check can say these, so a duty with one of them is never covered.
_BEYOND = _re(
    r"\bsign|stamp|\bseal|attest|notari|original|photocop|\bcop(?:y|ies)\b|\bcolou?r|\bsize\b",
    r"\bpay|rupees|\brs ?\d|₹|in person|\bvisit|online|portal|\bcounter\b|witness|parent",
    rf"हस्ताक्षर|मुहर|सत्याप|{_START}(?:मूल|प्रति|प्रतियाँ){_END}|रंगीन|आकार|रुपये|रुपए|काउंटर",
    r"ऑनलाइन|पोर्टल|गवाह",
)
_VAGUE = _re(
    r"(?:financial|fiscal|current|present|this|same|last) (?:financial |fiscal )?year|\brecent"
    r"|\blatest\b|(?:वित्तीय|वित्त|चालू|वर्तमान|इस|इसी) (?:वित्तीय |वित्त )?(?:वर्ष|साल)|हाल (?:का|ही|के)"
)


# --- the questions a caller asks ---------------------------------------------------------------


class NotCovered(ValueError):
    """The draft leaves out something that the text states. The message is in our own words."""


def fitted(
    checks: Iterable[Check],
    text: str,
    task: Task,
    own_dates: Collection[date] = (),
    own_days: Collection[int] = (),
) -> list[Check]:
    """The checks with the days, dates and scope that the text states, or NotCovered.

    What code can read for certain replaces what the model wrote. `own_dates` and `own_days` are
    this person's, which a letter repeats and which are no rule.
    """
    spoken = sentences(text)
    cutoffs = _cutoffs(text, own_dates)
    limits = [limit for s in spoken for limit in _limits(s, own_days)]
    found: list[Check] = []
    for check in checks:
        match check:
            case MaxGapDays():
                check = check.model_copy(
                    update={"max_days": _gap_limit(check, limits, spoken, own_days)}
                )
            case DocMaxAgeDays():
                means = {n.means for n in limits if check.max_days in (n.stated, n.means)}
                if len(means) != 1:
                    raise NotCovered(f"the number of days in {check.op} is not a limit in the text")
                check = check.model_copy(update={"max_days": means.pop()})
            case DocIssuedOnOrAfter():
                first = {c.means for c in cutoffs if check.on_or_after in (c.stated, c.means)}
                if len(first) != 1 or None in first:
                    raise NotCovered(f"the date in {check.op} is not a cut-off date in the text")
                check = check.model_copy(update={"on_or_after": first.pop()})
            case _:
                pass
        if isinstance(check, DocAttached | DocMaxAgeDays | DocIssuedOnOrAfter):
            check = check.model_copy(update={"when_true": _scope(check.doc, spoken, task)})
        found.append(check)
    return found


def _gap_limit(
    check: MaxGapDays, limits: Sequence[_Limit], spoken: Sequence[str], own: Collection[int]
) -> int:
    about = " ".join(s for s in spoken if _GAP.search(s))
    if _OTHER_UNITS.search(about):
        raise NotCovered("the text gives the limit in months or weeks, and a check counts days")
    if not limits and (check.max_days == 0 or check.max_days in own):
        # An office that names no limit objects to the gap as such.
        return 0
    means = {n.means for n in limits if check.max_days in (n.stated, n.means)}
    if len(means) != 1:
        raise NotCovered("`days` must be the limit that the office states, not this person's gap")
    return means.pop()


def _scope(doc: DocKind, spoken: Sequence[str], task: Task) -> FieldName | None:
    """Whether a rule about a paper is only for those who claim the fee concession."""
    if task is not Task.EXAM_FORM:
        return None
    about = [s for s in spoken if _PAPERS[doc].search(s)]
    if doc is DocKind.INCOME_CERTIFICATE:
        about = list(spoken)  # it has no other use here, and the concession may be named before it
    claims = any(_CONCESSION.search(s) and not _EITHER_WAY.search(s) for s in about)
    return FieldName.FEE_CONCESSION if claims else None


def without_bare_doubles(checks: Iterable[Check]) -> list[Check]:
    """A dated check on a paper also says that the paper is needed, so the bare one can go."""
    checks = list(checks)
    papers = {c.doc for c in checks if isinstance(c, DocIssuedOnOrAfter | DocMaxAgeDays)}
    return [c for c in checks if not (isinstance(c, DocAttached) and c.doc in papers)]


def with_every_date(
    checks: Iterable[Check], text: str, own_dates: Collection[date] = ()
) -> list[Check]:
    """The checks in one order and without doubles, or NotCovered if a stated date is in none."""
    checks, spoken = list(checks), sentences(text)
    dated = {c.on_or_after for c in checks if isinstance(c, DocIssuedOnOrAfter)}
    if any(c.means is None or c.means not in dated for c in _cutoffs(text, own_dates)):
        raise NotCovered(
            "the text states a date that no check covers. A paper that must be issued on or after "
            "a date needs DOC_ISSUED_ON_OR_AFTER with that date"
        )
    checks = without_bare_doubles(checks)
    papers = {c.doc for c in checks if isinstance(c, DocIssuedOnOrAfter | DocMaxAgeDays)}
    bare = {c.doc for c in checks if isinstance(c, DocAttached)}
    for sentence in spoken:
        if _VAGUE.search(sentence) and _subjects(sentence) & (papers | bare):
            raise NotCovered("the text limits the age of a paper without a date or a number")
        if _limits(sentence, ()) and _subjects(sentence) & bare:
            raise NotCovered("a paper with an age limit in days needs DOC_MAX_AGE_DAYS")
    unique = {c.model_dump_json(): c for c in checks}
    return [unique[k] for k in sorted(unique)]


def require_whole_notice(checks: Sequence[Check], text: str) -> None:
    """Every sentence that sets a duty must be covered, and every check must be in the text (G03).

    A letter speaks about one filing and asks for repairs, so this is only for notices.
    """
    covered = {_subject(c) for c in checks}
    days = {c.max_days for c in checks if isinstance(c, MaxGapDays | DocMaxAgeDays)}
    spoken = sentences(text)
    if covered - {subject for s in spoken for subject in _subjects(s)}:
        raise NotCovered("a check is about something that the text does not speak of")
    for sentence, subjects in _duties(spoken):
        if not subjects or subjects - covered:
            raise NotCovered("the text sets a duty that no check covers")
        if any(n.means not in days for n in _limits(sentence, ())):
            raise NotCovered("the text states a limit in days that no check covers")
        if _BEYOND.search(sentence):
            raise NotCovered("the text sets a duty that no kind of check can say")
        if _NO_CONCESSION.search(sentence) and not _EITHER_WAY.search(sentence):
            raise NotCovered("the text sets a duty for people without the concession")


def _duties(spoken: Sequence[str]) -> Iterator[tuple[str, set[Subject]]]:
    for sentence in spoken:
        left = _NO_DUTY.sub(" ", sentence)
        subjects = _subjects(sentence)
        if _DUTY.search(left):
            yield left, subjects
        elif subjects and _REFUSED.search(left):
            # "An older certificate is not accepted" is a rule too. "It will be refused", with no
            # subject, only says what happens otherwise.
            yield left, subjects
