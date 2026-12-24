"""The run, cut into parts that share nothing. Each part is a process with its own stack.

`python -m theworker.verify.parts <part> <file>` runs one of them and writes its rows.
"""

from __future__ import annotations

import json
import sys
import traceback
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from theworker.verify import approvals, crash, doubt, lifecycle, live, models, story
from theworker.verify.evidence import Book
from theworker.verify.world import World


@dataclass(frozen=True)
class Part:
    rows: Mapping[str, str]
    run: Callable[[Book], None]
    timeout: int = 300


def _in_world(run: Callable[[Book, World], None], name: str) -> Callable[[Book], None]:
    def go(book: Book) -> None:
        with World(name) as w:
            run(book, w)

    return go


# The longest first, so that a slow one does not start last.
PARTS: dict[str, Part] = {
    "screens": Part(live.ROWS_SCREENS, live.standalone_screens, 420),
    "crash-office-early": Part(crash.ROWS_OFFICE_EARLY, _in_world(crash.run_office_early, "c1")),
    "crash-office-late": Part(crash.ROWS_OFFICE_LATE, _in_world(crash.run_office_late, "c2")),
    "crash-other-early": Part(crash.ROWS_OTHER_EARLY, _in_world(crash.run_other_early, "c3")),
    "crash-other-late": Part(crash.ROWS_OTHER_LATE, _in_world(crash.run_other_late, "c4")),
    "fallback": Part(models.ROWS_FALLBACK, models.standalone_fallback),
    "story": Part(story.ROWS, _in_world(story.run, "story")),
    "doubt": Part(doubt.ROWS, _in_world(doubt.run, "doubt")),
    "lies": Part(models.ROWS_LIES, models.standalone_lies),
    "voice": Part(live.ROWS_VOICE, live.standalone_voice),
    "approvals": Part(approvals.ROWS, _in_world(approvals.run, "appr")),
    "lifecycle": Part(lifecycle.ROWS, _in_world(lifecycle.run, "life")),
    "records": Part(live.ROWS_RECORDS, live.standalone_records),
}


def main() -> int:
    name, out = sys.argv[1], Path(sys.argv[2])
    book, why = Book(PARTS[name].rows), ""
    try:
        PARTS[name].run(book)
    except Exception as error:
        traceback.print_exc()
        why = f"{type(error).__name__}: {str(error)[:300]}"
    rows = {k: asdict(r) for k, r in book.rows.items()}
    out.write_text(json.dumps({"rows": rows, "why": why}, ensure_ascii=False), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
