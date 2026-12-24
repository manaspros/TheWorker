"""Prepare one case: propose moves until the checks stop failing. The person still decides."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from theworker.contracts import Move
from theworker.sarvam.chat import Chat
from theworker.sarvam.errors import SarvamError
from theworker.sarvam.managed_agents import INSTRUCTIONS, ManagedAgents
from theworker.sarvam.tools import CaseDesk, case_tools


@dataclass(frozen=True)
class Preparation:
    moves: tuple[Move, ...]
    by: Literal["managed", "direct"]
    ended: str
    tokens: int
    tools_used: tuple[str, ...]
    # Why Managed Agents was not used, if it was asked for.
    fallback: str | None = None


def prepare_case(desk: CaseDesk, chat: Chat, managed: ManagedAgents | None) -> Preparation:
    """Pass `managed` only if the setting is on. Raises SarvamError if the direct loop fails too."""
    moves: list[Move] = []
    tools = case_tools(desk, moves)
    message = f"Prepare the draft for {desk.task.value}."
    fallback = None
    if managed is not None:
        try:
            done = managed.run(message, tools, purpose="PREPARE_CASE")
            return Preparation(tuple(moves), "managed", done.ended, done.tokens, done.tools_used)
        except SarvamError as problem:
            # Moves already made stay in the draft; the direct loop goes on from there.
            fallback = problem.code
    done = chat.run_tools(INSTRUCTIONS, message, tools, purpose="PREPARE_CASE")
    return Preparation(tuple(moves), "direct", done.ended, done.tokens, done.tools_used, fallback)
