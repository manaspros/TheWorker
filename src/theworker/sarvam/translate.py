"""Translate short text. Docs: api-reference/text/translate-text"""

from __future__ import annotations

from theworker.sarvam import prices
from theworker.sarvam.errors import BadInput, BadReply
from theworker.sarvam.transport import API, Bill, Transport

MODEL = "sarvam-translate:v1"
MAX_CHARACTERS = 2000


class Translate:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def translate(self, text: str, source: str, target: str, *, purpose: str) -> str:
        if not text.strip() or len(text) > MAX_CHARACTERS:
            raise BadInput("TEXT_LENGTH")
        cost = prices.per_1000_characters(prices.TRANSLATE_PER_1000, text)
        reply = self._transport.paid(
            Bill("translate", MODEL, purpose, cost, lambda _: cost),
            "POST",
            f"{API}/translate",
            json={
                "input": text,
                "source_language_code": source,
                "target_language_code": target,
                "model": MODEL,
            },
        )
        translated = reply.body.get("translated_text")
        if not isinstance(translated, str) or not translated.strip():
            raise BadReply("NO_TRANSLATION", status=reply.status, request_id=reply.request_id)
        return translated.strip()
