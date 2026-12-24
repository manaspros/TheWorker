"""Every Sarvam product that the agent uses, on one transport."""

from __future__ import annotations

from dataclasses import dataclass

from theworker.common import db
from theworker.sarvam.bulbul import Bulbul
from theworker.sarvam.chat import Chat
from theworker.sarvam.document_ai import DocumentAI
from theworker.sarvam.errors import NotConfigured
from theworker.sarvam.language import LanguageDetection
from theworker.sarvam.ledger import Ledger
from theworker.sarvam.prism import Prism
from theworker.sarvam.saaras import Saaras
from theworker.sarvam.settings import SarvamSettings
from theworker.sarvam.translate import Translate
from theworker.sarvam.transliterate import Transliterate
from theworker.sarvam.transport import Transport


@dataclass(frozen=True)
class Sarvam:
    transport: Transport
    chat: Chat
    saaras: Saaras
    bulbul: Bulbul
    prism: Prism
    documents: DocumentAI
    translate: Translate
    transliterate: Transliterate
    language: LanguageDetection

    @classmethod
    def on(cls, transport: Transport) -> Sarvam:
        return cls(
            transport,
            Chat(transport),
            Saaras(transport),
            Bulbul(transport),
            Prism(transport),
            DocumentAI(transport),
            Translate(transport),
            Transliterate(transport),
            LanguageDetection(transport),
        )


def connect(settings: SarvamSettings | None = None) -> Sarvam:
    """The real thing. Raises NotConfigured without a key or a ledger; the caller uses the rules."""
    settings = settings or SarvamSettings()
    key, ops_url = settings.key(), settings.ops_url()
    if not key:
        raise NotConfigured("NO_KEY")
    if not ops_url:
        raise NotConfigured("NO_LEDGER")
    return Sarvam.on(Transport(key, Ledger(db.pool(ops_url, max_size=2))))
