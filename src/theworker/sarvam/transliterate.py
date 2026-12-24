"""Transliterate: the same sounds in another script. Docs: api-reference/text/transliterate-text"""

from __future__ import annotations

from theworker.sarvam import prices
from theworker.sarvam.errors import BadInput, BadReply
from theworker.sarvam.transport import API, Bill, Transport

MODEL = "transliterate"  # the endpoint has no model field; this is only the ledger's label
MAX_CHARACTERS = 1000


class Transliterate:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def transliterate(self, text: str, source: str, target: str, *, purpose: str) -> str:
        if not text.strip() or len(text) > MAX_CHARACTERS:
            raise BadInput("TEXT_LENGTH")
        cost = prices.per_1000_characters(prices.TRANSLITERATE_PER_1000, text)
        reply = self._transport.paid(
            Bill("transliterate", MODEL, purpose, cost, lambda _: cost),
            "POST",
            f"{API}/transliterate",
            json={"input": text, "source_language_code": source, "target_language_code": target},
        )
        written = reply.body.get("transliterated_text")
        if not isinstance(written, str) or not written.strip():
            raise BadReply("NO_TRANSLITERATION", status=reply.status, request_id=reply.request_id)
        return written.strip()
