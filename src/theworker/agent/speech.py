"""What the agent says aloud about a case. Code builds every sentence from typed values."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from theworker.agent.brain import Lang

_TASKS = {
    "PF_WITHDRAWAL": ("your provident fund claim", "आपका पीएफ का दावा"),
    "EXAM_FORM": ("your exam form", "आपका परीक्षा फ़ॉर्म"),
}
_STATES = {
    "INTAKE": ("I have started on {task}.", "मैंने {task} शुरू कर दिया है।"),
    "READING": ("I am reading your papers for {task}.", "मैं {task} के लिए आपके कागज़ पढ़ रहा हूँ।"),
    "NEEDS_INPUT": ("I need something from you for {task}.", "{task} के लिए मुझे आपसे कुछ चाहिए।"),
    "AWAITING_APPROVAL": (
        "{task} is ready. Please check it and approve it. Nothing goes until you do.",
        "{task} तैयार है। कृपया देखकर मंज़ूरी दें। आपकी मंज़ूरी के बिना कुछ नहीं भेजा जाएगा।",
    ),
    "SENDING": ("I am sending {task}.", "मैं {task} भेज रहा हूँ।"),
    "UNCLEAR": (
        "I cannot tell whether the office received {task}. I will not send it again on my own.",
        "मुझे पता नहीं चल रहा कि कार्यालय को {task} मिला या नहीं। मैं अपने आप दोबारा नहीं भेजूँगा।",
    ),
    "FILED": (
        "The office has {task}. It has not decided yet. I am following up.",
        "कार्यालय को {task} मिल गया है। अभी फ़ैसला नहीं हुआ है। मैं नज़र रख रहा हूँ।",
    ),
    "REFUSED": (
        "The office refused {task}. I am reading its letter.",
        "कार्यालय ने {task} लौटा दिया है। मैं उसका पत्र पढ़ रहा हूँ।",
    ),
    "FIXING": (
        "The office refused {task}. I am putting it right.",
        "कार्यालय ने {task} लौटा दिया है। मैं उसे ठीक कर रहा हूँ।",
    ),
    "RULE_CHANGED": (
        "A rule has changed. I am checking {task}.",
        "एक नियम बदला है। मैं {task} जाँच रहा हूँ।",
    ),
    "DONE": (
        "The office has accepted {task}. I have its signed receipt.",
        "कार्यालय ने {task} स्वीकार कर लिया है। उसकी हस्ताक्षर वाली रसीद मेरे पास है।",
    ),
    "CANCELLED": ("{task} is cancelled.", "{task} रद्द कर दिया गया है।"),
}
_DOCS = {
    "PASSBOOK": ("passbook", "पासबुक"),
    "SERVICE_LETTER": ("service letter", "सेवा पत्र"),
    "BANK_PROOF": ("bank account proof", "बैंक खाते का प्रमाण"),
    "PHOTO": ("photo", "फ़ोटो"),
    "MARKSHEET": ("mark sheet", "अंक पत्र"),
    "INCOME_CERTIFICATE": ("income certificate", "आय प्रमाण पत्र"),
}
_FIELDS = {
    "member_name": ("member name", "सदस्य का नाम"),
    "account_holder_name": ("name on the bank account", "बैंक खाते पर नाम"),
    "service_periods": ("dates of service", "नौकरी की तारीखें"),
    "claim_amount": ("amount to claim", "निकालने की राशि"),
    "passbook_balance": ("passbook balance", "पासबुक में शेष राशि"),
    "candidate_name": ("candidate name", "परीक्षार्थी का नाम"),
    "marksheet_name": ("name on the mark sheet", "अंक पत्र पर नाम"),
    "exam_code": ("exam code", "परीक्षा का कोड"),
    "fee_concession": ("fee concession, yes or no", "शुल्क में छूट, हाँ या नहीं"),
}
_DECLARATIONS = {
    "SERVICE_GAP_EXPLAINED": (
        "Is it true that you can explain the gap between your two jobs?",
        "क्या यह सच है कि आप दोनों नौकरियों के बीच के अंतर का कारण बता सकते हैं?",
    ),
    "NAME_VARIANT_SAME_PERSON": (
        "Is it true that both names are yours?",
        "क्या यह सच है कि दोनों नाम आपके ही हैं?",
    ),
}
_QUESTIONS = {
    "SEND_UNCLEAR": (
        "Should I look again, or send the same filing once more?",
        "क्या मैं फिर से पता करूँ, या वही आवेदन दोबारा भेजूँ?",
    ),
    "SEND_REJECTED": (
        "The office could not take the filing. Should I prepare it again?",
        "कार्यालय आवेदन नहीं ले सका। क्या मैं इसे फिर से तैयार करूँ?",
    ),
    "REFUSAL_UNCLEAR": (
        "I did not understand the office's letter. Please read it and change the draft.",
        "मैं कार्यालय का पत्र समझ नहीं पाया। कृपया उसे पढ़ें और मसौदा बदलें।",
    ),
    "RULE_UNCLEAR": (
        "I cannot tell whether the new rule affects you. Does it?",
        "मुझे पता नहीं चल रहा कि नया नियम आप पर लागू है या नहीं। क्या लागू है?",
    ),
    "DENIED": (
        "You did not approve the draft. Change it, or cancel.",
        "आपने मसौदे को मंज़ूरी नहीं दी। उसे बदलें या रद्द करें।",
    ),
}


def _question(question: Mapping[str, Any], i: int) -> str:
    match question["code"]:
        case "NEED_PAPER":
            doc = _DOCS[question["doc"]][i]
            return (f"Please add your {doc}.", f"कृपया अपना यह कागज़ जोड़ें: {doc}।")[i]
        case "NEED_FIELD":
            name = _FIELDS[question["field"]][i]
            return (f"Please tell me the {name}.", f"कृपया यह बताएँ: {name}।")[i]
        case "CONFIRM_DECLARATION":
            return _DECLARATIONS[question["declaration"]][i]
        case code:
            return _QUESTIONS[code][i]


def about(
    task: str, state: str, questions: Sequence[Mapping[str, Any]], warnings: int, lang: Lang
) -> str:
    i = int(lang == "hi-IN")
    said = [_STATES[state][i].format(task=_TASKS[task][i])]
    said += [_question(q, i) for q in questions]
    if warnings and state == "AWAITING_APPROVAL":
        said.append(
            (
                "A learned check has a warning about this draft. You can still send it.",
                "एक सीखी हुई जाँच ने इस मसौदे पर चेतावनी दी है। फिर भी आप इसे भेज सकते हैं।",
            )[i]
        )
    text = " ".join(said)
    return text[0].upper() + text[1:]
