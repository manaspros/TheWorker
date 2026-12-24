"""Token Factory: another model plays invented citizens. For tests and the live script only.

A test checks that no product module imports this file.
"""

from __future__ import annotations

from enum import StrEnum

from theworker.contracts import Task
from theworker.sarvam.chat import Chat, TextReply
from theworker.sarvam.transport import Transport

MODEL = "deepseekv4.1-flash-1214"


class Speech(StrEnum):
    HINDI = "simple spoken Hindi in Devanagari"
    ENGLISH = "simple Indian English"
    MIXED = "Hindi mixed with English words, all in Roman letters, as people type on a phone"


_WANTS = {
    Task.PF_WITHDRAWAL: "take the money out of their provident fund (PF)",
    Task.EXAM_FORM: "fill in the form for a government job exam",
}


class TestCitizen:
    __test__ = False  # the name is right, but pytest should not collect it

    def __init__(self, transport: Transport) -> None:
        self._chat = Chat(transport, MODEL, "token_factory")

    def ask(self, task: Task, speech: Speech, temperature: float = 0.9) -> TextReply:
        return self._chat.complete_text(
            "You play an invented person who is talking to a helper app on a phone. Say only what "
            "the person says: one short sentence, no quotes. Give no name, number, date or place.",
            f"The person wants to {_WANTS[task]}. They speak {speech.value}.",
            120,
            purpose="TEST_CITIZEN",
            temperature=temperature,
        )
