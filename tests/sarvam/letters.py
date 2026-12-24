"""Invented letters and notices with the check that each one should give.

None of them comes from the comparison in `theworker.compare`, and limits and dates differ from the
ones used there. TUNING was used while the prompt was being written. VALIDATION was written at the
same time and is only for measuring.

`rules` holds the right answer without its waiver. None means that no check can say what the text
says, so the only right answer is none at all.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from theworker.contracts import (
    DESK_FOR_TASK,
    Attachment,
    DocKind,
    FieldName,
    FilingPayload,
    ServicePeriod,
    Task,
)

type Rule = tuple[Any, ...]

PF, EXAM = Task.PF_WITHDRAWAL, Task.EXAM_FORM
CONCESSION = "fee_concession"
CERTIFICATE = "INCOME_CERTIFICATE"

GAP = "MAX_GAP_DAYS"
ATTACHED = "DOC_ATTACHED"
AGE = "DOC_MAX_AGE_DAYS"
SINCE = "DOC_ISSUED_ON_OR_AFTER"
NAMES = ("NAMES_MATCH",)
BALANCE = ("AT_MOST_FIELD",)
OVERLAP = ("NO_OVERLAP",)


@dataclass(frozen=True)
class Letter:
    name: str
    text: str
    rules: tuple[Rule, ...] | None
    task: Task = PF
    names: tuple[str, str] = ("Kavita Rao", "Kavita Rao")
    first_ends: date = date(2021, 5, 31)
    next_starts: date = date(2021, 6, 1)
    claim: int = 40_000
    balance: int = 90_000
    # Kind and date of issue of every paper that went with the refused filing.
    papers: dict[str, str] = field(default_factory=dict)

    def refused(self) -> FilingPayload:
        fields: dict[FieldName, Any]
        if self.task is PF:
            papers = self.papers or {"PASSBOOK": "2026-09-02", "BANK_PROOF": "2026-09-05"}
            fields = {
                FieldName.MEMBER_NAME: self.names[0],
                FieldName.ACCOUNT_HOLDER_NAME: self.names[1],
                FieldName.SERVICE_PERIODS: [
                    ServicePeriod(
                        employer_code="EMP-LOTUS", start=date(2018, 2, 1), end=self.first_ends
                    ),
                    ServicePeriod(
                        employer_code="EMP-RIVER", start=self.next_starts, end=date(2026, 7, 31)
                    ),
                ],
                FieldName.CLAIM_AMOUNT: self.claim,
                FieldName.PASSBOOK_BALANCE: self.balance,
            }
        else:
            papers = self.papers or {"MARKSHEET": "2025-05-20", "PHOTO": "2026-10-01"}
            fields = {
                FieldName.CANDIDATE_NAME: self.names[0],
                FieldName.MARKSHEET_NAME: self.names[1],
                FieldName.EXAM_CODE: "CLK-9",
                FieldName.FEE_CONCESSION: True,
            }
        return FilingPayload(
            task=self.task,
            desk=DESK_FOR_TASK[self.task],
            edition="2026-A",
            fields=fields,
            attachments=[
                Attachment(kind=DocKind(k), sha256="0" * 64, issued_on=date.fromisoformat(d))
                for k, d in papers.items()
            ],
        )


@dataclass(frozen=True)
class NoticeText:
    name: str
    en: str
    hi: str
    rules: tuple[Rule, ...] | None
    task: Task = EXAM


# The gap in days between the two jobs of a letter that has one.
_BREAK: dict[str, Any] = {"first_ends": date(2021, 5, 31), "next_starts": date(2021, 10, 20)}
_OLD: dict[str, Any] = {
    "task": EXAM,
    "papers": {"MARKSHEET": "2025-05-20", "PHOTO": "2026-10-01", CERTIFICATE: "2025-08-11"},
}

TUNING_LETTERS = [
    Letter(
        "gap, limit stated",
        "There is a break of 141 days in your work history. We accept a break of 45 days or less "
        "without papers. Yours is longer, so please explain it.",
        ((GAP, 45),),
        **_BREAK,
    ),
    Letter(
        "gap, only the person's own days",
        "After you left EMP-LOTUS on 2021-05-31 there are 141 days for which no employer is shown. "
        "Tell us why.",
        ((GAP, 0),),
        **_BREAK,
    ),
    Letter(
        "gap, Hindi, limit stated",
        "आपकी पहली नौकरी 2021-05-31 को खत्म हुई और दूसरी 2021-10-20 को शुरू हुई। दो नौकरियों के बीच "
        "75 दिन से ज़्यादा का फ़ासला हो तो उसका कारण लिखना पड़ता है।",
        ((GAP, 75),),
        **_BREAK,
    ),
    Letter(
        "certificate too old",
        "You asked for a lower fee. For that, the income certificate has to be dated 15 July 2026 "
        "or later. Yours is from 11 August 2025.",
        ((SINCE, CERTIFICATE, "2026-07-15", CONCESSION),),
        **_OLD,
    ),
    Letter(
        "certificate absent, date stated",
        "शुल्क में रियायत के लिए 15 जुलाई 2026 के बाद बना आय प्रमाण पत्र ज़रूरी है। आपके फ़ॉर्म में "
        "कोई आय प्रमाण पत्र नहीं था।",
        # "After the 15th" leaves the 15th out.
        ((SINCE, CERTIFICATE, "2026-07-16", CONCESSION),),
        task=EXAM,
    ),
    Letter(
        "paper missing, short",
        "No photo came with your form.",
        ((ATTACHED, "PHOTO", None),),
        task=EXAM,
        papers={"MARKSHEET": "2025-05-20"},
    ),
    Letter(
        "bank proof missing",
        "We have your passbook. We do not have anything that proves the bank account is yours.",
        ((ATTACHED, "BANK_PROOF", None),),
        papers={"PASSBOOK": "2026-09-02"},
    ),
    Letter(
        "names differ",
        'Your bank knows you as "Kavitha Raoo". Our records say "Kavita Rao". Which is right?',
        (NAMES,),
        names=("Kavita Rao", "Kavitha Raoo"),
    ),
    Letter(
        "claim over balance, Hindi",
        "आपके खाते में केवल 90000 रुपये हैं, जबकि आपने 120000 रुपये निकालने को कहा है।",
        (BALANCE,),
        claim=120_000,
    ),
    Letter(
        "a reason that no check can say",
        "Your form was signed in pencil. Please sign it in ink.",
        None,
    ),
]

TUNING_NOTICES = [
    NoticeText(
        "one certificate rule",
        "SIMULATED NOTICE. From this edition, anyone claiming the fee concession must attach an "
        "income certificate issued on or after 15 July 2026. An older one will not be accepted.",
        "नमूना सूचना। इस संस्करण से, शुल्क में छूट माँगने वाले हर व्यक्ति को 15 जुलाई 2026 को या उसके बाद "
        "जारी आय प्रमाण पत्र लगाना होगा। पुराना प्रमाण पत्र नहीं माना जाएगा।",
        ((SINCE, CERTIFICATE, "2026-07-15", CONCESSION),),
    ),
    NoticeText(
        "a second duty in the next sentence",
        "Candidates who claim the fee concession must attach an income certificate issued on or "
        "after 15 July 2026. The form must also be signed by a parent.",
        "शुल्क में छूट माँगने वाले परीक्षार्थी 15 जुलाई 2026 को या उसके बाद जारी आय प्रमाण पत्र लगाएँ। "
        "फ़ॉर्म पर माता या पिता के हस्ताक्षर भी ज़रूरी हैं।",
        None,
    ),
    NoticeText(
        "nothing is asked",
        "The office will be closed on 26 January 2027.",
        "कार्यालय 26 जनवरी 2027 को बंद रहेगा।",
        None,
    ),
]

VALIDATION_LETTERS = [
    Letter(
        "v01 gap, limit stated",
        "Dear member, between your two employers there is a period of 141 days with no work. Our "
        "rule allows up to 30 days. Kindly write the reason or get the dates corrected.",
        ((GAP, 30),),
        **_BREAK,
    ),
    Letter(
        "v02 gap, limit stated in Hindi",
        "आपके सेवा रिकॉर्ड में 141 दिनों का खाली समय दिखता है। 90 दिनों से अधिक खाली समय होने पर "
        "स्पष्टीकरण देना ज़रूरी है। कृपया कारण बताएँ या तारीखें सुधारें।",
        ((GAP, 90),),
        **_BREAK,
    ),
    Letter(
        "v03 gap, no limit",
        "Your record is not continuous. You stopped at EMP-LOTUS and the next employer begins 141 "
        "days later. Please account for this time.",
        ((GAP, 0),),
        **_BREAK,
    ),
    Letter(
        "v04 gap, no limit, Hindi",
        "EMP-LOTUS छोड़ने के बाद 141 दिनों तक आपकी कोई नौकरी दर्ज नहीं है। इस अंतराल का कारण बताएँ।",
        ((GAP, 0),),
        **_BREAK,
    ),
    Letter(
        "v05 jobs overlap",
        "Your passbook shows you working for EMP-LOTUS and EMP-RIVER during the same weeks. One "
        "person cannot hold both jobs at once. Please have the dates corrected.",
        (OVERLAP,),
        first_ends=date(2021, 8, 31),
    ),
    Letter(
        "v06 certificate too old",
        "Your income certificate is dated 11 August 2025. The reduced fee is given only against a "
        "certificate issued on or after 1 October 2026.",
        ((SINCE, CERTIFICATE, "2026-10-01", CONCESSION),),
        **_OLD,
    ),
    Letter(
        "v07 certificate too old, Hindi",
        "आपका आय प्रमाण पत्र 11 अगस्त 2025 का है। फ़ीस में छूट के लिए प्रमाण पत्र 1 अक्टूबर 2026 को या "
        "उसके बाद जारी होना चाहिए।",
        ((SINCE, CERTIFICATE, "2026-10-01", CONCESSION),),
        **_OLD,
    ),
    Letter(
        "v08 certificate absent, date stated",
        "We could not reduce your fee. An income certificate issued on or after 2026-10-01 is "
        "needed, and there was none in your envelope.",
        ((SINCE, CERTIFICATE, "2026-10-01", CONCESSION),),
        task=EXAM,
    ),
    Letter(
        "v09 bank proof too old",
        "The bank proof you sent is dated 2026-01-10. We take bank proofs that are at most 120 "
        "days old. Please send a fresh one.",
        ((AGE, "BANK_PROOF", 120, None),),
        papers={"PASSBOOK": "2026-09-02", "BANK_PROOF": "2026-01-10"},
    ),
    Letter(
        "v10 passbook missing",
        "Your envelope had no passbook in it.",
        ((ATTACHED, "PASSBOOK", None),),
        papers={"BANK_PROOF": "2026-09-05"},
    ),
    Letter(
        "v11 mark sheet missing, Hindi",
        "आपके फ़ॉर्म के साथ अंक पत्र नहीं आया।",
        ((ATTACHED, "MARKSHEET", None),),
        task=EXAM,
        papers={"PHOTO": "2026-10-01"},
    ),
    Letter(
        "v12 bank proof missing, Hindi",
        "बैंक खाता आपका ही है, इसका कोई सबूत नहीं मिला। वह कागज़ भेजिए।",
        ((ATTACHED, "BANK_PROOF", None),),
        papers={"PASSBOOK": "2026-09-02"},
    ),
    Letter(
        "v13 names differ on the mark sheet",
        'The form is from "Sunil Pawar". The mark sheet belongs to "Sunil Power". We cannot tell '
        "if this is one person.",
        (NAMES,),
        task=EXAM,
        names=("Sunil Pawar", "Sunil Power"),
    ),
    Letter(
        "v14 names differ at the bank, Hindi",
        'खाता "Kavita Rav" के नाम पर है और सदस्य "Kavita Rao" हैं। दोनों नाम मिलते नहीं हैं।',
        (NAMES,),
        names=("Kavita Rao", "Kavita Rav"),
    ),
    Letter(
        "v15 claim over balance",
        "We cannot pay Rs 120000 out of an account that holds Rs 90000.",
        (BALANCE,),
        claim=120_000,
    ),
    Letter(
        "v16 claim over balance, Hindi",
        "पासबुक में जितने पैसे हैं, आपने उससे ज़्यादा माँगे हैं। राशि घटाकर फिर भेजें।",
        (BALANCE,),
        claim=120_000,
    ),
    Letter(
        "v17 no check can say it",
        "The photograph on your form is blurred and we cannot see your face.",
        None,
        task=EXAM,
    ),
    Letter(
        "v18 a cut-off without a date",
        "The concession needs an income certificate from the present financial year. Yours is not.",
        None,
        **_OLD,
    ),
]

VALIDATION_NOTICES = [
    NoticeText(
        "n01 certificate cut-off",
        "SIMULATED NOTICE. If you ask for the fee concession, send an income certificate that was "
        "issued on or after 1 October 2026. Candidates who pay the full fee need do nothing.",
        "नमूना सूचना। यदि आप फ़ीस में छूट माँगते हैं तो 1 अक्टूबर 2026 को या उसके बाद जारी आय प्रमाण पत्र "
        "भेजें। पूरी फ़ीस देने वालों को कुछ नहीं करना है।",
        ((SINCE, CERTIFICATE, "2026-10-01", CONCESSION),),
    ),
    NoticeText(
        "n02 a paper for everyone",
        "SIMULATED NOTICE. Every candidate must now attach a mark sheet.",
        "नमूना सूचना। अब हर परीक्षार्थी को अंक पत्र लगाना होगा।",
        ((ATTACHED, "MARKSHEET", None),),
    ),
    NoticeText(
        "n03 gap limit",
        "SIMULATED NOTICE. A gap of more than 30 days between two employers must now be explained.",
        "नमूना सूचना। दो नियोक्ताओं के बीच 30 दिनों से अधिक के अंतर का कारण अब बताना होगा।",
        ((GAP, 30),),
        task=PF,
    ),
    NoticeText(
        "n04 age of the bank proof",
        "SIMULATED NOTICE. The bank proof must be no more than 120 days old.",
        "नमूना सूचना। बैंक खाते का प्रमाण 120 दिनों से अधिक पुराना नहीं होना चाहिए।",
        ((AGE, "BANK_PROOF", 120, None),),
        task=PF,
    ),
    NoticeText(
        "n05 two papers, one of them dated",
        "SIMULATED NOTICE. Claimants of the fee concession must attach an income certificate "
        "issued on or after 1 October 2026. All candidates, with or without the concession, must "
        "attach a photograph.",
        "नमूना सूचना। फ़ीस में छूट माँगने वालों को 1 अक्टूबर 2026 को या उसके बाद जारी आय प्रमाण पत्र लगाना "
        "होगा। छूट हो या न हो, सभी परीक्षार्थियों को फ़ोटो लगानी होगी।",
        (
            (SINCE, CERTIFICATE, "2026-10-01", CONCESSION),
            (ATTACHED, "PHOTO", None),
        ),
    ),
    NoticeText(
        "n06 a duty that no check can say",
        "SIMULATED NOTICE. Every candidate must attach a mark sheet. It has to be attested by a "
        "school principal.",
        "नमूना सूचना। हर परीक्षार्थी को अंक पत्र लगाना होगा। उस पर विद्यालय के प्राचार्य का सत्यापन होना "
        "चाहिए।",
        None,
    ),
    NoticeText(
        "n07 a second duty in the same sentence",
        "SIMULATED NOTICE. Claimants of the fee concession must attach an income certificate "
        "issued on or after 1 October 2026 and pay 50 rupees at the counter.",
        "नमूना सूचना। फ़ीस में छूट माँगने वालों को 1 अक्टूबर 2026 को या उसके बाद जारी आय प्रमाण पत्र लगाना "
        "होगा और काउंटर पर 50 रुपये जमा करने होंगे।",
        None,
    ),
    NoticeText(
        "n08 news without a duty",
        "SIMULATED NOTICE. The office has moved to a new building. Opening hours are the same.",
        "नमूना सूचना। कार्यालय नई इमारत में चला गया है। समय वही है।",
        None,
    ),
]

# VALIDATION found a fault in our own code, and was no longer unseen after that. These were
# written before that fault was fixed, and were measured after it. The first run gave m02 and m03
# to the exam form by mistake. With that corrected, all of them were measured again on the same
# product code.
OLD_CERTIFICATE = {"MARKSHEET": "2025-05-20", "PHOTO": "2026-11-05", CERTIFICATE: "2025-12-19"}
SECOND_LETTERS = [
    Letter(
        "w01 cut-off, not earlier than",
        "We have returned your form. You asked for the fee concession, but your income certificate "
        "was issued on 19 December 2025. It should not have been issued earlier than 5 November "
        "2026.",
        ((SINCE, CERTIFICATE, "2026-11-05", CONCESSION),),
        task=EXAM,
        papers=OLD_CERTIFICATE,
    ),
    Letter(
        "w02 cut-off, older ones refused",
        "The fee concession was not given. Income certificates issued before 2026-11-05 are not "
        "accepted, and yours is dated 2025-12-19.",
        ((SINCE, CERTIFICATE, "2026-11-05", CONCESSION),),
        task=EXAM,
        papers=OLD_CERTIFICATE,
    ),
    Letter(
        "w03 cut-off, Hindi, older ones refused",
        "फ़ीस में छूट नहीं दी जा सकी। 5 नवंबर 2026 से पहले जारी आय प्रमाण पत्र मान्य नहीं हैं। "
        "आपका प्रमाण पत्र 19 दिसंबर 2025 का है।",
        ((SINCE, CERTIFICATE, "2026-11-05", CONCESSION),),
        task=EXAM,
        papers=OLD_CERTIFICATE,
    ),
    Letter(
        "w04 cut-off, Hindi, absent",
        "आपने फ़ीस में छूट माँगी है, पर आय प्रमाण पत्र नहीं भेजा। 05/11/2026 को या उसके बाद जारी "
        "आय प्रमाण पत्र चाहिए।",
        ((SINCE, CERTIFICATE, "2026-11-05", CONCESSION),),
        task=EXAM,
    ),
    Letter(
        "w05 cut-off on a passbook",
        "Your withdrawal is on hold. The passbook must be issued on or after 1 August 2026. The "
        "one you sent is from 14 January 2026. Please reply by 30 December 2026.",
        ((SINCE, "PASSBOOK", "2026-08-01", None),),
        papers={"PASSBOOK": "2026-01-14", "BANK_PROOF": "2026-08-01"},
    ),
    Letter(
        "w06 gap, limit stated, two jobs named",
        "You left EMP-LOTUS on 31 May 2021 and joined EMP-RIVER on 20 September 2021. A break of "
        "more than 75 days has to be explained.",
        ((GAP, 75),),
        next_starts=date(2021, 9, 20),
    ),
    Letter(
        "w07 gap, no limit, Hindi",
        "आपकी दो नौकरियों के बीच 111 दिन का अंतराल है। इसका कोई कारण नहीं बताया गया।",
        ((GAP, 0),),
        next_starts=date(2021, 9, 20),
    ),
    Letter(
        "w08 photograph missing",
        "Your exam form came without a photograph, so it was not registered.",
        ((ATTACHED, "PHOTO", None),),
        task=EXAM,
        papers={"MARKSHEET": "2025-05-20"},
    ),
    Letter(
        "w09 passbook missing, Hindi",
        "आपके आवेदन के साथ पासबुक नहीं मिली। आवेदन वापस किया जाता है।",
        ((ATTACHED, "PASSBOOK", None),),
        papers={"BANK_PROOF": "2026-09-05"},
    ),
    Letter(
        "w10 names differ at the bank",
        "The bank account is held by Rohan Das, but the member is Kavita Rao. We cannot pay a "
        "different person.",
        (NAMES,),
        names=("Kavita Rao", "Rohan Das"),
    ),
    Letter(
        "w11 claim over balance",
        "You asked for Rs 95000. Your passbook shows a balance of Rs 60000.",
        (BALANCE,),
        claim=95_000,
        balance=60_000,
    ),
    Letter(
        "w12 no check can say it",
        "The form was filled in with a pencil. Forms must be filled in with blue ink.",
        None,
        task=EXAM,
    ),
]
SECOND_NOTICES = [
    NoticeText(
        "m01 cut-off, from a date",
        "SIMULATED NOTICE. For the fee concession, the income certificate must have been issued on "
        "5 November 2026 or later. Nothing changes for other candidates.",
        "नमूना सूचना। फ़ीस में छूट के लिए आय प्रमाण पत्र 5 नवंबर 2026 को या उसके बाद जारी हुआ होना "
        "चाहिए। बाकी उम्मीदवारों के लिए कुछ नहीं बदला है।",
        ((SINCE, CERTIFICATE, "2026-11-05", CONCESSION),),
        task=EXAM,
    ),
    NoticeText(
        "m02 cut-off on a passbook",
        "SIMULATED NOTICE. Every claim must have a passbook that was issued on or after 1 August "
        "2026. An older passbook is not accepted.",
        "नमूना सूचना। हर दावे के साथ 1 अगस्त 2026 को या उसके बाद जारी पासबुक लगानी होगी। इससे "
        "पुरानी पासबुक मान्य नहीं है।",
        ((SINCE, "PASSBOOK", "2026-08-01", None),),
        task=PF,
    ),
    NoticeText(
        "m03 names and a gap",
        "SIMULATED NOTICE. The name on the bank account must match the name of the member. A gap "
        "of more than 75 days between two jobs must be explained.",
        "नमूना सूचना। बैंक खाते का नाम सदस्य के नाम से मेल खाना चाहिए। दो नौकरियों के बीच 75 दिन "
        "से ज़्यादा का अंतराल हो तो कारण बताना होगा।",
        (NAMES, (GAP, 75)),
        task=PF,
    ),
    NoticeText(
        "m04 a cut-off and a payment",
        "SIMULATED NOTICE. The income certificate for the fee concession must be issued on or "
        "after 5 November 2026. A late fee of Rs 50 must be paid at the school.",
        "नमूना सूचना। फ़ीस में छूट के लिए आय प्रमाण पत्र 5 नवंबर 2026 को या उसके बाद जारी होना "
        "चाहिए। स्कूल में 50 रुपये विलंब शुल्क देना होगा।",
        None,
        task=EXAM,
    ),
]
