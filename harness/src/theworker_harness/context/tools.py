"""The context tools every engine gets, in the native loop or through `worker mcp`."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from ..home import Home
from ..store.events import emit
from ..types import Finding, Finished, ToolContext, ToolError, ToolSpec, Usage
from . import scout
from .blobs import Blobs, short
from .findings import CLAIM, Findings, render
from .look import int_arg, schema, text_arg

if TYPE_CHECKING:
    from ..native.models import ChatModel

_PAGE_CHARS = 12_000
_NOTE_CHARS = 4_000


def context_tools(home: Home, model: ChatModel | None = None) -> list[ToolSpec]:
    """`find`, `recall` and `note`.

    `model` runs the search for `find`. Left out, it is the scout named in config.toml, looked
    up at each call. With neither, `find` ranks lines by words and says so.
    """
    findings, blobs = Findings(home.db), Blobs(home.db)

    def find(ctx: ToolContext, args: Mapping[str, Any]) -> str:
        question = text_arg(args, "question").strip()
        if not args.get("again"):
            known = findings.answering(ctx.owner, ctx.workspace, question)
            if known is not None:
                _tell(home, ctx, known, scout.Spent(), stored=True, counted=True)
                return "Already known, and its files have not changed.\n" + render(known)
        spent = scout.Spent()
        found = _search(home, model, ctx, question, findings, blobs, spent)
        counted = scout.charge(spent)
        _tell(home, ctx, found, spent, stored=False, counted=counted)
        return render(found)

    def recall(ctx: ToolContext, args: Mapping[str, Any]) -> str:
        wanted = text_arg(args, "id", "").strip()
        if not wanted:
            return _known(ctx, findings, blobs)
        if wanted.startswith("f_"):
            finding = findings.get(ctx.owner, ctx.workspace, wanted)
            if finding is None:
                raise ToolError(f"There is no finding {wanted!r}.")
            return render(finding)
        blob = blobs.get(ctx.owner, wanted)
        start = max(0, int_arg(args, "start", 0))
        end = min(len(blob.text), start + _PAGE_CHARS)
        head = f"Stored text {short(blob.id)} as it was at {blob.created_at[:19]}Z"
        if start or end < len(blob.text):
            head += f", characters {start}-{end} of {len(blob.text)}"
            head += f". Continue with start={end}" if end < len(blob.text) else ""
        return f"{head}\n{blob.text[start:end]}"

    def note(ctx: ToolContext, args: Mapping[str, Any]) -> str:
        text = text_arg(args, "text").strip()
        if len(text) > _NOTE_CHARS:
            raise ToolError(f"A note holds at most {_NOTE_CHARS} characters.")
        return f"Noted ({short(blobs.put(ctx.owner, ctx.scope, 'note', {}, text))})."

    return [
        ToolSpec(
            "find",
            "Find something in the workspace's files without reading them yourself. Ask one full"
            " question in plain words, with any names you know. Returns a short answer with the"
            " exact lines that prove it. Prefer this to searching and reading files.",
            schema(
                ["question"],
                question={"type": "string"},
                again={
                    "type": "boolean",
                    "description": "Search again even if this question has a stored answer",
                },
            ),
            "read",
            find,
        ),
        ToolSpec(
            "recall",
            "Read something stored outside this conversation: a finding, a note, or the full"
            " text of an earlier search. Without an id, list the notes and current findings.",
            schema(
                [],
                id={"type": "string"},
                start={"type": "integer", "description": "Character to continue from"},
            ),
            "read",
            recall,
        ),
        ToolSpec(
            "note",
            "Store a decision or fact that must outlast this conversation, for example why you"
            " chose something. Later runs of this task see it.",
            schema(["text"], text={"type": "string"}),
            "control",
            note,
        ),
    ]


def report_spec() -> ToolSpec:
    """For an engine that can cut its own conversation. The engine runs it, not this handler."""

    def handler(_ctx: ToolContext, _args: Mapping[str, Any]) -> str:
        raise ToolError("This engine cannot cut its conversation. Use find.")

    return ToolSpec(
        "report",
        "Call this when a tool result says that your search has become large and it has answered a"
        " question. The answer is stored, and everything you searched and read for it is removed"
        " from this conversation: only what you report here stays. So include every name and value"
        " you will need. A small search needs no report.",
        schema(["question", "status", "answer", "evidence"], question={"type": "string"}, **CLAIM),
        "control",
        handler,
    )


def notes(home: Home, owner: str, scope: str, limit: int = 20) -> list[str]:
    """The notes of a task or chat, oldest first, for a new run's prompt."""
    return [blob.text for blob in Blobs(home.db).made_by(owner, scope, "note", limit)]


def with_searches(tx: sqlite3.Connection, run_id: str, finished: Finished) -> Finished:
    """What a run used, with the paid searches it made through `worker mcp`.

    Those run in another process, so the engine cannot know of them. The built-in loop counts its
    own, and they are not added again. Call this where a run's totals are stored.
    """
    rows = tx.execute(
        "SELECT json_extract(data, '$.input_tokens') AS input,"
        " json_extract(data, '$.cached_tokens') AS cached,"
        " json_extract(data, '$.output_tokens') AS output,"
        " json_extract(data, '$.cost_microusd') AS cost FROM events"
        " WHERE run_id = ? AND type = 'finding'"
        " AND NOT coalesce(json_extract(data, '$.counted'), 0)",
        (run_id,),
    ).fetchall()
    total = scout.Spent(finished.usage, finished.cost_microusd)
    for row in rows:
        total.add(Usage(row["input"], row["cached"], row["output"]), row["cost"])
    return replace(finished, usage=total.usage, cost_microusd=total.cost_microusd)


def _known(ctx: ToolContext, findings: Findings, blobs: Blobs) -> str:
    lines = [f"Note: {blob.text}" for blob in blobs.made_by(ctx.owner, ctx.scope, "note")]
    for finding in findings.current(ctx.owner, ctx.workspace):
        lines.append(f"{finding.id}: {finding.question} -> {finding.answer[:200]}")
    return "\n".join(lines) or "Nothing is stored yet."


def _search(
    home: Home,
    model: ChatModel | None,
    ctx: ToolContext,
    question: str,
    findings: Findings,
    blobs: Blobs,
    spent: scout.Spent,
) -> Finding:
    from ..native.config import load_scout
    from ..native.http import ModelError

    why = "No search model is set, so this is a search by words."
    try:
        chosen = model or load_scout(home)
        if chosen is not None:
            why = ""
            search = scout.find(chosen, ctx, question, findings, blobs, spent)
            # The caller may be inside an event loop, so the scout gets its own thread and loop.
            with ThreadPoolExecutor(1, "scout") as pool:
                return pool.submit(asyncio.run, search).result()
    except ModelError as error:
        if error.maybe_billed:
            spent.cost_microusd = None
        why = f"The search model could not be used ({error}), so this is a search by words."
    except TimeoutError:
        spent.cost_microusd = None
        why = "The search model took too long, so this is a search by words."
    except Exception as error:  # what it has already cost must still be recorded
        why = f"The search model failed ({type(error).__name__}), so this is a search by words."
    return scout.by_words(ctx, question, findings, why)


def _tell(
    home: Home,
    ctx: ToolContext,
    finding: Finding,
    spent: scout.Spent,
    *,
    stored: bool,
    counted: bool,
) -> None:
    with home.db.tx() as tx:
        emit(
            tx,
            ctx.owner,
            "finding",
            {
                "id": finding.id,
                "question": finding.question,
                "status": finding.status,
                "from_store": stored,
                "scout_calls": spent.calls,
                "input_tokens": spent.usage.input_tokens,
                "cached_tokens": spent.usage.cached_tokens,
                "output_tokens": spent.usage.output_tokens,
                "cost_microusd": spent.cost_microusd,
                "counted": counted,  # the run adds this search to its own total
            },
            task_id=ctx.task_id,
            chat_id=ctx.chat_id,
            run_id=ctx.run_id,
        )
