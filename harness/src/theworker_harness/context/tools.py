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
from .findings import READING, RECALLED, Findings, render
from .look import int_arg, schema, text_arg
from .messages import tokens
from .names import MOST_GIVEN, Names
from .place import reach_of
from .records import Records
from .records import render as render_records

if TYPE_CHECKING:
    from ..native.models import ChatModel

_PAGE_CHARS = 12_000
_NOTE_CHARS = 4_000
# In the prompt of a new run (`told_notes`).
NOTES_TOKENS = 800
_TOLD_CHARS = 600  # of one note
_MOST_NOTES = 500


def context_tools(home: Home, model: ChatModel | None = None) -> list[ToolSpec]:
    """`find`, `recall` and `note`.

    `model` runs the search for `find`. Left out, it is the scout named in config.toml, looked
    up at each call. With neither, `find` ranks lines by words and says so.
    """
    findings, blobs, records = Findings(home.db), Blobs(home.db), Records(home.db)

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
        wanted, words = text_arg(args, "id", "").strip(), text_arg(args, "query", "").strip()
        if words:
            if wanted:
                raise ToolError("Give `id` or `query`, one of the two.")
            others = _names(args, "other_names")
            reach = reach_of(home.db, ctx)
            return render_records(records.search(ctx.owner, words, reach, others=others))
        if args.get("other_names"):
            raise ToolError("`other_names` go with a `query`.")
        if not wanted:
            return _known(ctx, findings, blobs)
        if wanted.startswith("f_"):
            finding = findings.get(ctx.owner, ctx.workspace, wanted)
            if finding is None:
                raise ToolError(f"There is no finding {wanted!r}.")
            return render(finding)
        blob = blobs.get(ctx.owner, ctx.scope, wanted)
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
        proposed = ""
        if both := _names(args, "same_thing"):
            if len(both) != 2:
                raise ToolError("`same_thing` is two names for one thing.")
            proposed = " " + Names(home.db).propose(ctx, *both)
        return f"Noted ({short(blobs.put(ctx.owner, ctx.scope, 'note', {}, text))}).{proposed}"

    return [
        ToolSpec(
            "find",
            "Find something in the workspace's files without reading them yourself. Ask one full"
            " question in plain words, with any names you know. Returns a short answer with the"
            " exact lines it rests on. Code checks that these lines are in the file, not that the"
            " answer follows from them. Prefer this to searching and reading files.",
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
            "Read something stored outside this conversation. `query`: words of what the person"
            " or an agent said in earlier work on this folder, with dates. It finds words and not"
            " meaning, so give other names for the thing in `other_names`. `id`: a finding, a note,"
            " or the full text of an earlier search. Without either, list the notes and current"
            " findings.",
            schema(
                [],
                query={"type": "string"},
                other_names={
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": MOST_GIVEN,
                    "description": "What else it may have been called, for example its short name",
                },
                id={"type": "string"},
                start={"type": "integer", "description": "Character to continue from"},
            ),
            "read",
            recall,
        ),
        ToolSpec(
            "note",
            "Store a decision or fact that must outlast this conversation, for example why you"
            " chose something. Later runs of this task are told the newest notes; of a long one"
            " only the beginning, so put the decision first. In a chat, recall lists the notes.",
            schema(
                ["text"],
                text={"type": "string"},
                same_thing={
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 2,
                    "description": "Two names for one thing. The person is asked whether searches"
                    " may count them as the same",
                },
            ),
            "control",
            note,
        ),
    ]


def _names(args: Mapping[str, Any], name: str) -> list[str]:
    found = args.get(name) or []
    if not isinstance(found, list) or not all(isinstance(one, str) for one in found):
        raise ToolError(f"`{name}` is a list of names.")
    return found


def notes(home: Home, owner: str, scope: str, limit: int = 20) -> list[str]:
    """The notes of a task or chat, oldest first."""
    return [blob.text for blob in Blobs(home.db).made_by(owner, scope, "note", limit)]


def told_notes(home: Home, owner: str, scope: str, limit: int, *, recall: bool) -> str:
    """The notes of a task for its next run, newest first, inside `limit` tokens. A long one is cut,
    and the ones that do not fit are counted. `recall` is whether the engine has that tool."""
    kept = Blobs(home.db).made_by(owner, scope, "note", _MOST_NOTES)[::-1]
    left = "{} older did not fit." + (
        " recall without an id lists the newest 20." if recall else ""
    )
    room = limit - tokens(left) - 2  # two for the count and the line around it
    parts: list[str] = []
    for blob in kept:
        text = f"{blob.created_at[:10]}: {blob.text[:_TOLD_CHARS]}"
        if len(blob.text) > _TOLD_CHARS:
            text += f" (cut; recall with id {short(blob.id)} has the rest)" if recall else " (cut)"
        if (size := tokens(text) + 1) > room:
            break
        parts.append(text)
        room -= size
    if len(parts) < len(kept):
        parts.append(left.format(len(kept) - len(parts)))
    return "\n".join(parts)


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
    current, more = findings.current_and_more(ctx.owner, ctx.workspace, RECALLED)
    if current:
        lines.append(f"Findings. Their quoted lines are in the files; {READING}:")
    for finding in current:
        lines.append(f"{finding.id}: {finding.question} -> {finding.answer[:200]}")
    if count := more.and_(0):
        lines.append(f"{count} not listed here. find with the same question still gives each.")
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
