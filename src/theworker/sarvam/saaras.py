"""Saaras: speech to text. Docs: api-reference/speech-to-text/transcribe"""

from __future__ import annotations

import io
import wave
from dataclasses import dataclass

from theworker.sarvam import prices
from theworker.sarvam.errors import BadInput, BadReply
from theworker.sarvam.transport import API, Bill, Transport

MODEL = "saaras:v4"
MAX_SECONDS = 30


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str | None  # such as "hi-IN"; None when nothing was recognised


class Saaras:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def transcribe(self, audio: bytes, *, purpose: str, language: str = "unknown") -> Transcript:
        seconds = wav_seconds(audio)
        if seconds is not None and seconds > MAX_SECONDS:
            raise BadInput("AUDIO_TOO_LONG")
        # Only WAV says how long it is. Anything else is charged here at the longest allowed.
        cost = prices.speech(MAX_SECONDS if seconds is None else seconds)
        name, mime = _kind(audio)
        reply = self._transport.paid(
            Bill("saaras", MODEL, purpose, cost, lambda _: cost),
            "POST",
            f"{API}/speech-to-text",
            files={"file": (name, audio, mime)},
            data={"model": MODEL, "mode": "transcribe", "language_code": language},
        )
        text, code = reply.body.get("transcript"), reply.body.get("language_code")
        if not isinstance(text, str) or not isinstance(code, str | None):
            raise BadReply("NO_TRANSCRIPT", status=reply.status, request_id=reply.request_id)
        return Transcript(text.strip(), code)


def wav_seconds(audio: bytes) -> float | None:
    """From the size of the data: a streamed WAV has a false frame count in its header."""
    try:
        with wave.open(io.BytesIO(audio)) as sound:
            rate = sound.getframerate() * sound.getnchannels() * sound.getsampwidth()
    except (wave.Error, EOFError):
        return None
    return max(len(audio) - 44, 0) / rate if rate else None  # 44: the header


def _kind(audio: bytes) -> tuple[str, str]:
    """Browsers record WebM or MP4, and the upload's own label is not always right."""
    if audio[:4] == b"RIFF":
        return "speech.wav", "audio/wav"
    if audio[:4] == b"\x1a\x45\xdf\xa3":
        return "speech.webm", "audio/webm"
    if audio[:4] == b"OggS":
        return "speech.ogg", "audio/ogg"
    if audio[4:8] == b"ftyp":
        return "speech.m4a", "audio/mp4"
    if audio[:3] == b"ID3" or audio[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "speech.mp3", "audio/mpeg"
    raise BadInput("UNKNOWN_AUDIO_FORMAT")
