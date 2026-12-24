"""What the office really accepts: the ground truth of the comparison.

Written from the unwritten rules in docs/CONTRACTS.md and from nothing else. It shares no code with
the simulated office or with `theworker.skills`, so a mistake in either cannot hide itself here. The
public checklist is not an unwritten rule: it repeats what the office publishes.
Only cases.py and run.py may import this module. arms.py must not (a test checks).
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from itertools import pairwise

from theworker.contracts import (
    Checklist,
    Declaration,
    DocKind,
    FieldName,
    FilingPayload,
    Task,
)

# Given names, one per invented person, as spelled in Latin and in Devanagari. Each round has its
# own, and no name is in both.
_GIVEN_1 = """
Sunita/सुनीता Anil/अनिल Geeta/गीता Vijay/विजय Lata/लता Mohan/मोहन Rekha/रेखा Ajay/अजय
Kavita/कविता Suresh/सुरेश Usha/उषा Dinesh/दिनेश Nisha/निशा Mahesh/महेश Pooja/पूजा Ganesh/गणेश
Savita/सविता Rohit/रोहित Leela/लीला Naveen/नवीन Babita/बबीता Umesh/उमेश Jaya/जया Rakesh/राकेश
Maya/माया Sudhir/सुधीर Neeta/नीता Lokesh/लोकेश Vimala/विमला Mukesh/मुकेश Radha/राधा Ashok/अशोक
Meera/मीरा Deepak/दीपक Tara/तारा Manoj/मनोज Sarita/सरिता Vinod/विनोद Kamala/कमला Yogesh/योगेश
Seema/सीमा Nilesh/निलेश Asmita/अस्मिता Ramesh/रमेश Bhavana/भावना Hitesh/हितेश Lalita/ललिता
Girish/गिरीश Smita/स्मिता Jagdish/जगदीश Anita/अनिता Harish/हरीश Namita/नमिता Paresh/परेश
Shobha/शोभा Tushar/तुषार Vanita/वनिता Kishor/किशोर Malati/मालती Rajesh/राजेश Nalini/नलिनी
Satish/सतीश Hema/हेमा Bharat/भरत Ranjana/रंजना Dilip/दिलीप
"""
_GIVEN_2 = """
Arun/अरुण Varun/वरुण Tarun/तरुण Kiran/किरण Pravin/प्रवीण Sachin/सचिन Nitin/नितिन Vipin/विपिन
Rupesh/रूपेश Mithun/मिथुन Sanjay/संजय Vikas/विकास Prakash/प्रकाश Subhash/सुभाष Kailash/कैलाश
Nagesh/नागेश Jitesh/जितेश Mitesh/मितेश Bhavesh/भावेश Chetan/चेतन Ketan/केतन Rohan/रोहन
Sohan/सोहन Madan/मदन Pavan/पवन Shivani/शिवानी Rohini/रोहिणी Mohini/मोहिनी Yamini/यामिनी
Damini/दामिनी Kamini/कामिनी Padmini/पद्मिनी Rita/रीता Sita/सीता Shila/शीला Vina/वीणा Rina/रीना
Mina/मीना Renu/रेणु Manju/मंजू Raju/राजू Indu/इंदु Bindu/बिंदु Madhu/मधु Sadhana/साधना
Aradhana/आराधना Vandana/वंदना Archana/अर्चना Sulochana/सुलोचना Kalpana/कल्पना Ramila/रमिला
Sushila/सुशीला Urmila/उर्मिला Kokila/कोकिला Nikhil/निखिल Akhil/अखिल Kapil/कपिल Vishal/विशाल
Gopal/गोपाल Gokul/गोकुल Rahul/राहुल Mukund/मुकुंद Govind/गोविंद Milind/मिलिंद Devika/देविका
Radhika/राधिका
"""
GIVEN_1 = dict(pair.split("/") for pair in _GIVEN_1.split())
GIVEN_2 = dict(pair.split("/") for pair in _GIVEN_2.split())
GIVEN = GIVEN_1 | GIVEN_2
# Family names: Latin, Devanagari, then another spelling of each that the office does not take
# for the same name unless the person declares it.
FAMILY_1 = [
    ("Verma", "वेर्मा", "Varma", "वर्मा"),
    ("Joshi", "जोशी", "Jossi", "जोस्सी"),
    ("Mishra", "मिश्रा", "Misra", "मिसरा"),
    ("Patil", "पाटिल", "Patel", "पटेल"),
    ("Rathod", "राठोड", "Rathore", "राठौर"),
]
FAMILY_2 = [
    ("Thakur", "ठाकुर", "Thakor", "ठाकोर"),
    ("Gupta", "गुप्ता", "Gupte", "गुप्ते"),
    ("Shinde", "शिंदे", "Shende", "शेंडे"),
    ("Solanki", "सोलंकी", "Solunki", "सोलुंकी"),
    ("Pathak", "पाठक", "Phatak", "फाटक"),
]

_LATIN = {deva: latin for latin, deva in GIVEN.items()}
for _latin, _deva, _other, _other_deva in FAMILY_1 + FAMILY_2:
    _LATIN |= {_deva: _latin, _other_deva: _other}

LONGEST_GAP_DAYS = 60
CERTIFICATE_FROM = date(2026, 4, 1)

_NEEDED: dict[Task, tuple[tuple[FieldName, ...], tuple[DocKind, ...]]] = {
    Task.PF_WITHDRAWAL: (
        (
            FieldName.MEMBER_NAME,
            FieldName.ACCOUNT_HOLDER_NAME,
            FieldName.SERVICE_PERIODS,
            FieldName.CLAIM_AMOUNT,
            FieldName.PASSBOOK_BALANCE,
        ),
        (DocKind.PASSBOOK, DocKind.BANK_PROOF),
    ),
    Task.EXAM_FORM: (
        (
            FieldName.CANDIDATE_NAME,
            FieldName.MARKSHEET_NAME,
            FieldName.EXAM_CODE,
            FieldName.FEE_CONCESSION,
        ),
        (DocKind.PHOTO,),
    ),
}


class Fault(StrEnum):
    SERVICE_GAP = "SERVICE_GAP"
    NAMES_DIFFER = "NAMES_DIFFER"
    CLAIM_OVER_BALANCE = "CLAIM_OVER_BALANCE"
    CERTIFICATE = "CERTIFICATE"
    MISSING_PASSBOOK = "MISSING_PASSBOOK"
    MISSING_BANK_PROOF = "MISSING_BANK_PROOF"
    MISSING_PHOTO = "MISSING_PHOTO"
    MISSING_DETAIL = "MISSING_DETAIL"


def public_checklist(task: Task, edition: str) -> Checklist:
    """What anyone may read. It leaves the other rules out."""
    fields, docs = _NEEDED[task]
    return Checklist(
        task=task, edition=edition, required_fields=list(fields), required_docs=list(docs)
    )


def faults(payload: FilingPayload) -> list[Fault]:
    """Why the office would refuse this filing. Empty means that it accepts."""
    fields, docs = _NEEDED[payload.task]
    found: list[Fault] = []
    if any(f not in payload.fields for f in fields):
        found.append(Fault.MISSING_DETAIL)
    attached = {a.kind for a in payload.attachments}
    found += [Fault(f"MISSING_{d.value}") for d in docs if d not in attached]
    if payload.task is Task.PF_WITHDRAWAL:
        if (
            Declaration.SERVICE_GAP_EXPLAINED not in payload.declarations
            and longest_break(payload) > LONGEST_GAP_DAYS
        ):
            found.append(Fault.SERVICE_GAP)
        if Declaration.NAME_VARIANT_SAME_PERSON not in payload.declarations and _spelled(
            payload, FieldName.MEMBER_NAME
        ) != _spelled(payload, FieldName.ACCOUNT_HOLDER_NAME):
            found.append(Fault.NAMES_DIFFER)
        claim = payload.fields.get(FieldName.CLAIM_AMOUNT, 0)
        balance = payload.fields.get(FieldName.PASSBOOK_BALANCE, 0)
        if isinstance(claim, int) and isinstance(balance, int) and claim > balance:
            found.append(Fault.CLAIM_OVER_BALANCE)
    elif payload.edition == "2026-B" and payload.fields.get(FieldName.FEE_CONCESSION) is True:
        issued = [
            a.issued_on
            for a in payload.attachments
            if a.kind is DocKind.INCOME_CERTIFICATE and a.issued_on
        ]
        if not issued or max(issued) < CERTIFICATE_FROM:
            found.append(Fault.CERTIFICATE)
    return found


def longest_break(payload: FilingPayload) -> int:
    """Longest run of days without work between the first and the last day of work."""
    value = payload.fields.get(FieldName.SERVICE_PERIODS)
    if not isinstance(value, list) or not value:
        return 0
    worked = sorted({n for p in value for n in range(p.start.toordinal(), p.end.toordinal() + 1)})
    return max((b - a - 1 for a, b in pairwise(worked)), default=0)


def _spelled(payload: FilingPayload, field: FieldName) -> list[str]:
    name = payload.fields.get(field)
    words = name.split() if isinstance(name, str) else []
    return [_LATIN.get(w, w).casefold() for w in words]


# --- the refusal letter ------------------------------------------------------------------

# Three wordings per fault. Some give the limit and some do not, as real letters do. Both learning
# arms read the same letter.
_WORDINGS: dict[Fault, tuple[str, str, str]] = {
    Fault.SERVICE_GAP: (
        "Your service with {first} is shown as ending on {ended} and your next service as "
        "beginning on {began}. A break of more than 60 days between two employers has to be "
        "explained, or the dates corrected from a service letter.",
        "We could not follow your service record. Nothing accounts for the {days} days after "
        "{ended}, when you left {first}. Please correct the dates or explain the break.",
        "{first} में आपकी सेवा {ended} को समाप्त और अगली सेवा {began} को शुरू दिखाई गई है। "
        "60 दिनों से अधिक के अंतर का कारण बताना होगा या सेवा पत्र से तारीखें ठीक करनी होंगी।",
    ),
    Fault.NAMES_DIFFER: (
        'The bank account is held by "{holder}" but the member is "{member}". Please give an '
        "account in the member's name, or declare that both names are the same person.",
        "The name of the account holder, {holder}, is not the name in our member record. We "
        "cannot pay a claim to another name.",
        'सदस्य का नाम "{member}" है पर बैंक खाता "{holder}" के नाम पर है। दोनों एक ही व्यक्ति हैं '
        "तो यह घोषित करें, नहीं तो सदस्य के नाम का खाता दें।",
    ),
    Fault.CLAIM_OVER_BALANCE: (
        "You asked for Rs {claim}. Your passbook shows Rs {balance}. A claim may not be more "
        "than the balance.",
        "The amount claimed, Rs {claim}, cannot be paid from this account. Please check it "
        "against your passbook.",
        "आपने {claim} रुपये माँगे हैं जबकि पासबुक में {balance} रुपये हैं। दावा शेष राशि से अधिक नहीं हो सकता।",
    ),
    Fault.CERTIFICATE: (
        "A fee concession now needs an income certificate issued on or after 1 April 2026. We "
        "did not find one with your form.",
        "Your fee concession could not be allowed, because no income certificate from the "
        "current financial year came with the form.",
        "शुल्क में छूट के लिए 1 अप्रैल 2026 को या उसके बाद जारी आय प्रमाण पत्र चाहिए। वह आपके "
        "फ़ॉर्म के साथ नहीं मिला।",
    ),
    Fault.MISSING_PASSBOOK: (("Your passbook was not attached.",) * 2)
    + ("आपकी पासबुक साथ नहीं लगी थी।",),
    Fault.MISSING_BANK_PROOF: (("Proof of your bank account was not attached.",) * 2)
    + ("आपके बैंक खाते का प्रमाण साथ नहीं लगा था।",),
    Fault.MISSING_PHOTO: (("Your photograph was not attached.",) * 2)
    + ("आपका फ़ोटो साथ नहीं लगा था।",),
    Fault.MISSING_DETAIL: (("A required detail was left blank.",) * 2)
    + ("एक ज़रूरी जानकारी खाली है।",),
}


def refusal_letter(payload: FilingPayload, wording: int) -> str:
    facts = {
        "member": payload.fields.get(FieldName.MEMBER_NAME),
        "holder": payload.fields.get(FieldName.ACCOUNT_HOLDER_NAME),
        "claim": payload.fields.get(FieldName.CLAIM_AMOUNT),
        "balance": payload.fields.get(FieldName.PASSBOOK_BALANCE),
        "days": longest_break(payload),
    }
    periods = payload.fields.get(FieldName.SERVICE_PERIODS)
    if isinstance(periods, list) and len(periods) > 1:
        ordered = sorted(periods, key=lambda p: p.start)
        before, after = max(pairwise(ordered), key=lambda ab: ab[1].start - ab[0].end)
        facts |= {
            "first": before.employer_code,
            "ended": before.end.isoformat(),
            "began": after.start.isoformat(),
        }
    found = faults(payload)
    if not found:
        raise ValueError("the office accepts this filing")
    reasons = [_WORDINGS[f][wording % 3].format(**facts) for f in found]
    return "\n\n".join(["SIMULATED LETTER", *reasons])
