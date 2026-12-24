"""Prices in rupees before GST, pay as you go, from the pricing page as read on 2026-12-25.

The 105B and DeepSeek prices are introductory and documented only through the end of 2026.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal

_MILLION = Decimal(1_000_000)

SPEECH_TO_TEXT_PER_MINUTE = Decimal("0.49")
TEXT_TO_SPEECH_PER_1000 = Decimal("2.00")
TRANSLATE_PER_1000 = Decimal("2.00")
TRANSLITERATE_PER_1000 = Decimal("2.00")
DETECT_LANGUAGE_PER_1000 = Decimal("0.35")
PRISM_PER_MILLION = Decimal(4)
PARSE_PER_PAGE = Decimal("0.50")
EXTRACT_PER_PAGE = Decimal("1.00")
VOICE_AGENT_PER_MINUTE = Decimal("3.50")
VOICE_LINE_PER_HALF_MINUTE = Decimal("0.20")


@dataclass(frozen=True)
class TokenPrice:
    """Per million tokens."""

    fresh: Decimal
    cached: Decimal
    out: Decimal

    def cost(self, prompt: int, completion: int, cached: int = 0) -> Decimal:
        fresh = max(prompt - cached, 0)
        return (self.fresh * fresh + self.cached * cached + self.out * completion) / _MILLION


CHAT: dict[str, TokenPrice] = {
    "sarvam-105b": TokenPrice(Decimal(10), Decimal("0.25"), Decimal(25)),
    "deepseekv4.1-flash-1214": TokenPrice(Decimal(14), Decimal("0.25"), Decimal(55)),
    "gemma4": TokenPrice(Decimal(35), Decimal(10), Decimal(90)),
}


def per_1000_characters(price: Decimal, text: str) -> Decimal:
    return price * len(text) / 1000


def speech(seconds: float) -> Decimal:
    return SPEECH_TO_TEXT_PER_MINUTE * math.ceil(seconds) / 60


def prism(tokens: int) -> Decimal:
    return PRISM_PER_MILLION * tokens / _MILLION


def most_tokens(*texts: str) -> int:
    """An upper bound: no token is shorter than one byte. The margin is for the chat template."""
    return sum(len(t.encode()) for t in texts) + 200
