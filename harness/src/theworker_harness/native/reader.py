"""One question to a model of the settings, with no tools and no conversation that is kept."""

from __future__ import annotations

import asyncio
from contextlib import aclosing
from dataclasses import dataclass

from ..context.messages import Message, tokens
from ..types import Finished, Usage, too_dear
from .http import ModelError
from .models import Brief, ChatModel, Reply

_ANSWER_TOKENS = 2_000  # of the longest answer, with its thinking
_UNKNOWN = Usage(known=False)


@dataclass(frozen=True)
class NativeReader:
    chat: ChatModel
    name: str | None
    engine: str = "native"

    @property
    def model(self) -> str:
        return self.chat.name

    def refuses(self, tokens: int, max_microusd: int, *, known_cost: bool) -> str | None:
        price = getattr(self.chat, "price", None)
        if price is None or not isinstance(self.chat, Brief):
            if known_cost:
                return "It has no price in the settings, and there is a money limit."
            return None
        if price.cost(Usage(tokens, 0, _ANSWER_TOKENS)) > max_microusd:
            return too_dear(max_microusd)
        return None

    async def read(
        self, system: str, prompt: str, *, timeout_s: float, max_microusd: int
    ) -> Finished:
        said = ""
        chat = self.chat.brief(_ANSWER_TOKENS) if isinstance(self.chat, Brief) else self.chat
        try:
            async with asyncio.timeout(timeout_s):
                asked = [Message("person", prompt)]
                async with aclosing(chat.stream(system, asked, ())) as parts:
                    async for part in parts:
                        if isinstance(part, Reply):
                            return _finished(part)
                        said += part.text
                        if tokens(said) > _ANSWER_TOKENS:
                            return _failed("Its answer was too long.")
        except TimeoutError:
            return _failed("It took too long.")
        except ModelError as error:
            if error.maybe_billed:
                return _failed(str(error))
            return Finished("error", "", Usage(), cost_microusd=0, error=str(error))
        return _failed("It gave no answer.")


def _finished(reply: Reply) -> Finished:
    # Without the server's own numbers, the cost is not known.
    usage, cost = (reply.usage, reply.cost_microusd) if reply.measured else (_UNKNOWN, None)
    error = None
    if reply.message.calls:
        error = "It tried to use a tool, and it has none."
    elif reply.stop not in ("end", "length"):
        error = "It did not want to answer."
    elif not reply.message.text.strip():
        error = "Its answer reached the longest length before it said anything."
    return Finished("error" if error else "ok", reply.message.text, usage, cost, error=error)


def _failed(error: str) -> Finished:
    return Finished("error", "", _UNKNOWN, cost_microusd=None, error=error)
