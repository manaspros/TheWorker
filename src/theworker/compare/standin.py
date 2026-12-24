"""A deterministic stand-in for the model, so that the harness can be tested without one.

It follows a few fixed rules. What it scores says nothing about any model or any arm.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class StandInUsage:
    prompt_tokens: int
    completion_tokens: int
    rupees: Decimal = Decimal(0)


@dataclass(frozen=True)
class StandInReply:
    data: Any
    usage: StandInUsage
    request_id: str | None = None


# (words in the letter, topic for a note, check, move)
_TOPICS: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = [
    (
        r"break|service record|सेवा",
        "service_periods",
        {
            "op": "MAX_GAP_DAYS",
            "field": "service_periods",
            "max_days": 60,
            "waived_by": "SERVICE_GAP_EXPLAINED",
        },
        {"move": "TAKE_FIELD_FROM_DOC", "field": "service_periods", "doc": "SERVICE_LETTER"},
    ),
    (
        r"certificate|आय प्रमाण",
        "INCOME_CERTIFICATE",
        {
            "op": "DOC_ISSUED_ON_OR_AFTER",
            "doc": "INCOME_CERTIFICATE",
            "on_or_after": "2026-04-01",
            "when_true": "fee_concession",
        },
        {"move": "ATTACH_DOC", "doc": "INCOME_CERTIFICATE"},
    ),
    (
        r"claim|दावा",
        "claim_amount",
        {"op": "AT_MOST_FIELD", "field": "claim_amount", "other": "passbook_balance"},
        {"move": "ASK_USER", "field": "claim_amount"},
    ),
    (
        r"name|नाम",
        "account_holder_name",
        {
            "op": "NAMES_MATCH",
            "field": "member_name",
            "other": "account_holder_name",
            "waived_by": "NAME_VARIANT_SAME_PERSON",
        },
        {"move": "ASK_USER", "field": "account_holder_name"},
    ),
    (
        "",
        "PHOTO",
        {"op": "DOC_ATTACHED", "doc": "PHOTO", "when_true": None},
        {"move": "ATTACH_DOC", "doc": "PHOTO"},
    ),
]


class StandIn:
    live = False

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], max_tokens: int
    ) -> StandInReply:
        blocks = {
            name: json.loads(text)
            for name, text in re.findall(r'<data name="(\w+)">(.*?)</data>', user, re.S)
        }
        answer = (
            _checks(user)
            if schema["title"] == "DraftedChecks"
            else {"Answer": _decide, "Note": _note}[schema["title"]](blocks)
        )
        # About four characters a token. Marked as an estimate wherever it is printed.
        text = json.dumps(answer, ensure_ascii=False)
        return StandInReply(answer, StandInUsage(len(system + user) // 4, len(text) // 4))


def _topic(letter: str) -> tuple[str, str, dict[str, Any], dict[str, Any]]:
    return next(t for t in _TOPICS if re.search(t[0], letter, re.I))


def _note(blocks: dict[str, Any]) -> dict[str, Any]:
    return {"note": f"The office refused a filing over {_topic(blocks['letter'])[1]}."}


def _checks(prompt: str) -> dict[str, Any]:
    """In the flat shape of the product's brain. A number or a date is given only if it is there."""
    letter = prompt.split("BEGIN REFUSAL_LETTER", 1)[1]
    check = _topic(letter)[2]
    flat = dict.fromkeys(("field", "other", "doc", "days", "on_or_after", "when_true"))
    flat |= {k: v for k, v in check.items() if k in flat or k == "op"}
    if check["op"] == "MAX_GAP_DAYS":
        flat["days"] = 60 if "60" in letter else 0
    if "2026" not in letter:
        flat["on_or_after"] = None
    return {"checks": [flat]}


def _decide(blocks: dict[str, Any]) -> dict[str, Any]:
    """Checks the checklist, does what failed checks suggest and believes every note."""
    attached = {a["kind"] for a in blocks["draft"]["attachments"]}
    missing = [d for d in blocks["official_checklist"]["required_docs"] if d not in attached]
    warnings: list[str] = list(missing)
    moves: list[dict[str, Any]] = [{"move": "ATTACH_DOC", "doc": d} for d in missing]
    for item in blocks["learned_by_other_agents"]:
        if item.get("result_on_this_draft") == "FAIL":
            moves += item["moves_to_consider"]
        elif "note" in item:
            for _, topic, _, move in _TOPICS:
                if topic in item["note"] and topic != "PHOTO":
                    warnings.append(topic)
                    moves.append(move)
    unique = {json.dumps(m, sort_keys=True): m for m in moves}
    return {"warnings": sorted(set(warnings)), "moves": list(unique.values())[:5]}
