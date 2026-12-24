"""Language detection for text. Docs: api-reference/text/identify-language"""

from __future__ import annotations

from dataclasses import dataclass

from theworker.sarvam import prices
from theworker.sarvam.errors import BadInput, BadReply
from theworker.sarvam.transport import API, Bill, Transport

MODEL = "text-lid"  # the endpoint has no model field; this is only the ledger's label
MAX_CHARACTERS = 1000


@dataclass(frozen=True)
class Detected:
    """Both can be None: the service was not sure."""

    language: str | None
    script: str | None


class LanguageDetection:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def detect(self, text: str, *, purpose: str) -> Detected:
        if not text.strip() or len(text) > MAX_CHARACTERS:
            raise BadInput("TEXT_LENGTH")
        cost = prices.per_1000_characters(prices.DETECT_LANGUAGE_PER_1000, text)
        reply = self._transport.paid(
            Bill("language_detection", MODEL, purpose, cost, lambda _: cost),
            "POST",
            f"{API}/text-lid",
            json={"input": text},
        )
        language, script = reply.body.get("language_code"), reply.body.get("script_code")
        if not isinstance(language, str | None) or not isinstance(script, str | None):
            raise BadReply("NO_LANGUAGE", status=reply.status, request_id=reply.request_id)
        return Detected(language, script)
