"""Document AI: read a page, or pull named fields out of it.

Docs: api-reference/doc-ai/job/{parse,extract,status,results}
"""

from __future__ import annotations

import io
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from theworker.sarvam import prices
from theworker.sarvam.errors import BadInput, BadReply, Unreachable
from theworker.sarvam.transport import API, Bill, Json, Reply, Transport

JOBS = f"{API}/doc-ai/v1/job"
MODEL = "sarvam-vision-v1"  # the documented default; the field is left out of the request
MAX_PAGES = 5  # ours, to bound the cost of one paper
_FINISHED = {"completed", "partially_completed", "failed", "rejected", "cancelled"}
_FILES = {
    "application/pdf": "paper.pdf",
    "image/jpeg": "paper.jpg",
    "image/png": "paper.png",
}


@dataclass(frozen=True)
class Extracted:
    """`missing` are fields that were asked for and are not on the paper."""

    found: Json
    missing: tuple[str, ...]


class DocumentAI:
    def __init__(
        self,
        transport: Transport,
        *,
        seconds: float = 40,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._transport = transport
        self._seconds = seconds
        self._clock = clock

    def parse(self, data: bytes, mime: str, *, purpose: str, language: str | None = None) -> str:
        """All the text on the pages, in reading order."""
        form = {"output_format": "json"}
        body = self._run("parse", prices.PARSE_PER_PAGE, data, mime, form, language, purpose)
        lines: list[str] = []
        for document in body.get("documents") or []:
            for page in document.get("pages") or []:
                blocks = sorted(page.get("blocks") or [], key=lambda b: b.get("reading_order") or 0)
                lines += [b["text"] for b in blocks if isinstance(b.get("text"), str)]
        return "\n".join(lines)

    def extract(
        self,
        data: bytes,
        mime: str,
        schema: Json,
        *,
        purpose: str,
        language: str | None = None,
        instructions: str = "",
    ) -> Extracted:
        """`schema` is an object schema whose properties are the fields to look for."""
        form = {"schema": json.dumps(schema), "mode": "basic", "output_format": "json"}
        if instructions:
            form["instructions"] = instructions
        body = self._run("extract", prices.EXTRACT_PER_PAGE, data, mime, form, language, purpose)
        result = body.get("result")
        if not isinstance(result, dict):
            raise BadReply("NO_RESULT")
        # A field that is not on the page comes back as null with confidence 1, though the docs
        # say 0. So only the value is looked at, and confidence is never read as "it was found".
        found = {k: v for k, v in result.items() if v is not None and v != "" and v != []}
        return Extracted(found, tuple(k for k in schema["properties"] if k not in found))

    def _run(
        self,
        kind: str,
        per_page: Decimal,
        data: bytes,
        mime: str,
        form: dict[str, str],
        language: str | None,
        purpose: str,
    ) -> Json:
        if mime not in _FILES:
            raise BadInput("FILE_TYPE")
        cost = per_page * page_count(data, mime)
        if language:
            form["language"] = language
        submitted = self._transport.paid(
            Bill(f"document_ai_{kind}", MODEL, purpose, cost, lambda _: cost),
            "POST",
            f"{JOBS}/{kind}",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            files={"file": (_FILES[mime], data, mime)},
            data=form,
        )
        job = submitted.body.get("job_id")
        if not isinstance(job, str):
            raise BadReply("NO_JOB", status=submitted.status, request_id=submitted.request_id)
        self._wait(job, submitted)
        results: Json = without_file_links(
            self._transport.free("GET", f"{JOBS}/{job}/results").body
        )
        return results

    def _wait(self, job: str, submitted: Reply) -> None:
        stop_at = self._clock() + self._seconds
        pause = 1.0
        while True:
            status = self._transport.free("GET", f"{JOBS}/{job}/status").body.get("status")
            if status in _FINISHED:
                break
            if self._clock() >= stop_at:
                raise Unreachable("JOB_TOO_SLOW", request_id=submitted.request_id)
            self._transport.sleep(pause)
            pause = min(pause * 1.5, 5.0)
        if status != "completed":
            raise BadReply("JOB_NOT_COMPLETED", request_id=submitted.request_id)


def page_count(data: bytes, mime: str) -> int:
    if mime != "application/pdf":
        return 1
    try:
        pages = len(PdfReader(io.BytesIO(data)).pages)
    except (PyPdfError, ValueError, KeyError):
        raise BadInput("UNREADABLE_PDF") from None
    if not 1 <= pages <= MAX_PAGES:
        raise BadInput("PAGE_COUNT")
    return pages


def without_file_links(value: Any) -> Any:
    """Results carry a link that opens the uploaded paper for an hour without a key."""
    if isinstance(value, dict):
        return {k: without_file_links(v) for k, v in value.items() if k != "source_file"}
    if isinstance(value, list):
        return [without_file_links(v) for v in value]
    return value
