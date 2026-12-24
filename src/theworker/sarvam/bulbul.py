"""Bulbul: text to speech. Docs: api-reference/text-to-speech/convert"""

from __future__ import annotations

import base64
import binascii

from theworker.sarvam import prices
from theworker.sarvam.errors import BadInput, BadReply
from theworker.sarvam.transport import API, Bill, Transport

MODEL = "bulbul:v4-flash"
MAX_CHARACTERS = 2500
# A voice belongs to one model; another model's voice is a 400.
_VOICES = {"hi-IN": "aparna_hi_customer", "en-IN": "simran_en_customer"}


class Bulbul:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def speak(self, text: str, language: str, *, purpose: str) -> bytes:
        """WAV bytes, 16 kHz."""
        if not text.strip() or len(text) > MAX_CHARACTERS:
            raise BadInput("TEXT_LENGTH")
        if language not in _VOICES:
            raise BadInput("LANGUAGE")
        cost = prices.per_1000_characters(prices.TEXT_TO_SPEECH_PER_1000, text)
        reply = self._transport.paid(
            Bill("bulbul", MODEL, purpose, cost, lambda _: cost),
            "POST",
            f"{API}/text-to-speech",
            json={
                "text": text,
                "model": MODEL,
                "speaker": _VOICES[language],
                "language_code": language,
                "speech_sample_rate": 16000,
                "output_audio_codec": "wav",
            },
        )
        try:
            [encoded] = reply.body["audios"]
            sound = base64.b64decode(encoded, validate=True)
        except (KeyError, TypeError, ValueError, binascii.Error):
            sound = b""
        if sound[:4] != b"RIFF":
            raise BadReply("NO_AUDIO", status=reply.status, request_id=reply.request_id)
        return sound
