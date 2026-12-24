"""Function tools a model may call while it prepares a case (I1).

A tool can read or draft. There is no third kind, so there is nothing here that can approve, send,
close a case or change the status of a skill.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, Field, ValidationError

from theworker.contracts import (
    AddDeclaration,
    AskUser,
    AttachDoc,
    Check,
    CheckResult,
    Declaration,
    DocKind,
    FieldName,
    Move,
    Strict,
    TakeFieldFromDoc,
    Task,
)
from theworker.sarvam.schemas import schema_for

Json = dict[str, Any]


class Effect(StrEnum):
    READ = "READ"
    DRAFT = "DRAFT"


@dataclass(frozen=True)
class ToolSpec:
    name: str
    effect: Effect
    description: str
    arguments: type[BaseModel]

    def declaration(self) -> Json:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": schema_for(self.arguments),
        }


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    run: Callable[[Any], Any]


def by_name(tools: Sequence[Tool]) -> dict[str, Tool]:
    return {t.spec.name: t for t in tools}


def run_tool(tools: Mapping[str, Tool], name: str, raw: str | Json) -> tuple[str, bool]:
    """The text for the model, and whether it worked. A wrong call is an answer, not a crash."""
    tool = tools.get(name)
    if tool is None:
        return json.dumps({"error": "UNKNOWN_TOOL"}), False
    try:
        if isinstance(raw, str):
            arguments = tool.spec.arguments.model_validate_json(raw or "{}")
        else:
            arguments = tool.spec.arguments.model_validate(raw)
        result = tool.run(arguments)
    except ValidationError:
        return json.dumps({"error": "BAD_ARGUMENTS"}), False
    return json.dumps(result, ensure_ascii=False), True


# --- the tools for preparing one case ----------------------------------------------------------


class PaperOnFile(Strict):
    """Which details a paper can supply. The details themselves stay at home."""

    kind: DocKind
    supplies: list[FieldName]


class CheckOutcome(Strict):
    check: Check
    result: CheckResult


class CaseDesk(Protocol):
    """What the agent lends for one case. `propose` changes a draft that nobody has approved."""

    @property
    def task(self) -> Task: ...

    def papers(self) -> list[PaperOnFile]: ...

    def run_checks(self) -> list[CheckOutcome]: ...

    def propose(self, move: Move) -> bool:
        """False if the move cannot be applied to this draft."""
        ...


class _Nothing(Strict):
    pass


class _MoveName(StrEnum):
    TAKE_FIELD_FROM_DOC = "TAKE_FIELD_FROM_DOC"
    ATTACH_DOC = "ATTACH_DOC"
    ADD_DECLARATION = "ADD_DECLARATION"
    ASK_USER = "ASK_USER"


class ProposedMove(Strict):
    """Flat, because models fill one flat object more reliably than a choice between four."""

    move: _MoveName
    field: FieldName | None = Field(default=None, description="for TAKE_FIELD_FROM_DOC, ASK_USER")
    doc: DocKind | None = Field(default=None, description="for TAKE_FIELD_FROM_DOC, ATTACH_DOC")
    declaration: Declaration | None = Field(default=None, description="for ADD_DECLARATION")

    def to_move(self) -> Move | None:
        match self.move:
            case _MoveName.TAKE_FIELD_FROM_DOC if self.field and self.doc:
                return TakeFieldFromDoc(move="TAKE_FIELD_FROM_DOC", field=self.field, doc=self.doc)
            case _MoveName.ATTACH_DOC if self.doc:
                return AttachDoc(move="ATTACH_DOC", doc=self.doc)
            case _MoveName.ADD_DECLARATION if self.declaration:
                return AddDeclaration(move="ADD_DECLARATION", declaration=self.declaration)
            case _MoveName.ASK_USER if self.field:
                return AskUser(move="ASK_USER", field=self.field)
        return None


LIST_PAPERS = ToolSpec(
    "list_papers",
    Effect.READ,
    "The person's papers and the fields each one can supply.",
    _Nothing,
)
RUN_CHECKS = ToolSpec(
    "run_checks",
    Effect.READ,
    "Run every check on the current draft. Results: PASS, FAIL or CANNOT_TELL.",
    _Nothing,
)
PROPOSE_MOVE = ToolSpec(
    "propose_move",
    Effect.DRAFT,
    "Change the draft with one move and run the checks again. The person decides later.",
    ProposedMove,
)
CASE_TOOLS = (LIST_PAPERS, RUN_CHECKS, PROPOSE_MOVE)


def case_tools(desk: CaseDesk, accepted: list[Move]) -> list[Tool]:
    """`accepted` collects the moves that the desk could apply to the draft."""

    def outcomes() -> list[Json]:
        return [o.model_dump(mode="json") for o in desk.run_checks()]

    def propose(arguments: ProposedMove) -> Json:
        move = arguments.to_move()
        if move is None:
            return {"applied": False, "why": "MISSING_PART"}
        if not desk.propose(move):
            return {"applied": False, "why": "DOES_NOT_FIT"}
        accepted.append(move)
        return {"applied": True, "checks": outcomes()}

    return [
        Tool(LIST_PAPERS, lambda _: [p.model_dump(mode="json") for p in desk.papers()]),
        Tool(RUN_CHECKS, lambda _: outcomes()),
        Tool(PROPOSE_MOVE, propose),
    ]
