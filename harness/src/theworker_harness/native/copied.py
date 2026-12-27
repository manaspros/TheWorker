"""A copy of an agent of the built-in engine, for one question about it.

It is made in memory from the file of the conversation, which is read and never opened for writing.
Its request begins like the agent's last one, so the provider still has that part. The tools are
only named to the model: nothing here holds their code, and every call is answered with a no.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from contextlib import aclosing
from dataclasses import dataclass

from ..context.ledger import Session
from ..context.messages import Message, ToolResult, most_tokens, tokens
from ..context.scout import Spent
from ..types import Copied, Finished, ToolSpec, Usage
from .http import ModelError
from .models import ChatModel, Price, Reply

TURNS = 2
ANSWER_TOKENS = 2_000  # of the longest answer, with its thinking
_LIKELY_ANSWER = 1_000
_KEPT_S = 300.0  # how long a provider keeps the start of a request, if nothing else is agreed
_NO = "Refused. You are a copy that only answers a question. No tool works here."


@dataclass(frozen=True)
class NativeCopy:
    chat: ChatModel  # which is set to answer with `ANSWER_TOKENS` at the most
    system: str
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...]
    kept: int  # the provider's own count of the last request
    added: int  # tokens at the most of what came into the conversation after that
    engine: str = "native"
    kept_s: float = _KEPT_S

    @property
    def model(self) -> str:
        return self.chat.name

    def most_tokens(self, tokens: int) -> int:
        # The second request holds the first answer too.
        once = self.kept + self.added + tokens + ANSWER_TOKENS
        return TURNS * once + ANSWER_TOKENS

    def cost(self, tokens: int) -> tuple[int, int] | None:
        price: Price | None = getattr(self.chat, "price", None)
        if price is None:
            return None
        likely = self.kept * price.cached * TURNS + _LIKELY_ANSWER * price.output
        dearest = max(price.input, price.cached, price.cache_write or 0)
        answers = TURNS * ANSWER_TOKENS
        most = (self.most_tokens(tokens) - answers) * dearest + answers * price.output
        return round(likely), round(most) + 1

    async def ask(self, prompt: str, *, timeout_s: float, max_microusd: int) -> Copied:
        messages = [*self.messages, Message("person", prompt)]
        spent, cached = Spent(), None
        known = True

        def ended(text: str = "", error: str | None = None) -> Copied:
            usage = spent.usage if known else Usage(known=False)
            cost = spent.cost_microusd if known else None
            return Copied(
                Finished("error" if error else "ok", text, usage, cost, None, error), cached
            )

        try:
            async with asyncio.timeout(timeout_s):
                for _ in range(TURNS):
                    known = False  # until this request has said what it used
                    reply = await _reply(self.chat, self.system, messages, self.tools)
                    if reply is None:
                        return ended(error="Its answer was too long.")
                    known = reply.measured
                    if cached is None and known:
                        cached = reply.usage.cached_tokens
                    spent.add(reply.usage, reply.cost_microusd)
                    if not reply.message.calls:
                        text = reply.message.text.strip()
                        if reply.stop == "refused":
                            return ended(error="It did not want to answer.")
                        return ended(text, None if text else "It gave no answer.")
                    no = tuple(ToolResult(c.id, _NO, False) for c in reply.message.calls)
                    messages += [reply.message, Message("tools", results=no)]
        except TimeoutError:
            return ended(error="It took too long.")
        except ModelError as error:
            known = not error.maybe_billed
            return ended(error=str(error))
        return ended(error="It only tried to use tools, and none of them works in a copy.")


async def _reply(
    chat: ChatModel, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
) -> Reply | None:
    said = ""
    async with aclosing(chat.stream(system, messages, tools)) as parts:
        async for part in parts:
            if isinstance(part, Reply):
                return part
            said += part.text
            if tokens(said) > ANSWER_TOKENS:
                return None
    raise ModelError("The model gave no answer.", maybe_billed=True)


def last_request(session: Session) -> tuple[int, int] | None:
    """What the provider counted for it, and the most tokens that came after. None: the start of the
    conversation changed since then, or nobody counted."""
    after = 0
    for entry in reversed(session.ledger):
        match entry["type"]:
            case "measured":
                newest = session.view[len(session.view) - after :]
                return entry["input_tokens"], sum(map(_most, newest))
            case "message":
                after += 1
            case _:
                return None
    return None


def _most(message: Message) -> int:
    parts = [message.text, *(r.text for r in message.results)]
    parts += [f"{c.name}{json.dumps(dict(c.input), ensure_ascii=False)}" for c in message.calls]
    return sum(most_tokens(part) for part in parts) + 20 * (1 + len(message.results))
