"""The stand-in service of tests/connect, with places where a test can make it misbehave."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from starlette.requests import Request
from starlette.responses import Response

from tests.connect.standin import Standin


@dataclass
class Service(Standin):
    tools_now: list[dict[str, Any]] | None = None  # lists these in place of its own
    result: dict[str, Any] | None = None  # answers every tool call with this
    after_call: Callable[[Any], Response] | None = None  # the work is done, then this is sent
    at_token: Callable[[], None] | None = None  # while the browser's code is exchanged
    at_revoke: Callable[[], Any] | None = None

    def _tools(self) -> list[dict[str, Any]]:
        return super()._tools() if self.tools_now is None else self.tools_now

    async def _call(
        self, id_: Any, params: dict[str, Any], account: str, scopes: list[str], header: str
    ) -> Response:
        answer = await super()._call(id_, params, account, scopes, header)
        if self.after_call:
            return self.after_call(id_)
        return self._answer(id_, self.result) if self.result else answer

    async def token(self, request: Request) -> Response:
        if self.at_token:
            self.at_token()
        return await super().token(request)

    async def revoke(self, request: Request) -> Response:
        if self.at_revoke:
            await self.at_revoke()
        return await super().revoke(request)


def tool(name: str, *, reads: bool = True, **more: Any) -> dict[str, Any]:
    schema = {"type": "object", "properties": {"text": {"type": "string"}}}
    described = {"name": name, "description": f"{name}.", "inputSchema": schema, **more}
    return described | {"annotations": {"readOnlyHint": reads}}
