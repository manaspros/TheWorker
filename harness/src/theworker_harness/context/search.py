"""Finding lines without a model: patterns, and ranking by words (SQLite FTS5, BM25)."""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
import threading
import unicodedata
from collections import OrderedDict
from collections.abc import Iterator
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

from ..engines.process import clean_env
from ..types import ToolError
from .workspace import TextFile, list_paths, locate, read_listed

PATTERN_SECONDS = 20
_PATTERN_CHARS = 4_000
# No repeats, groups or sets: every part matches one character at most, so the time is bounded.
_SIMPLE = re.compile(r"(?:[^\\*+?{}\[\]()]|\\[^\w]|\\[bBdDsSwW])*")
_LINE_CHARS = 300
_CLOSE = 5
_CLOSE_CHARS = 4  # a shorter word is close to too much
_PASSAGE_LINES = 3
_KEPT_WORKSPACES = 4

# Default settings split Hindi words at their vowel signs. Listing marks (M*) keeps them whole.
_TOKENS = "tokenize=\"porter unicode61 remove_diacritics 0 categories 'L* N* Co M*'\""

_COMMON_WORDS = """
a an and are as at be by can do does for from has have how if in into is it its of on or that the
their then there these this those to use used uses was what when where which who why will with
file files value set find name called
का की के को में से है हैं और या क्या कौन कितना कितने कितनी पर यह वह
"""
COMMON = frozenset(_COMMON_WORDS.split())


@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    text: str


@dataclass(frozen=True)
class Passage:
    path: str
    start: int
    end: int


def grep(
    workspace: Path,
    pattern: str,
    glob: str | None = None,
    *,
    path: str | None = None,
    ignore_case: bool | None = None,
    limit: int = 100,
) -> tuple[list[Hit], int]:
    """Matching lines, at most `limit`, and how many there are in all.

    `path` is one file or folder. Unless `ignore_case` says otherwise, a pattern without a capital
    letter matches any case.
    """
    if len(pattern) > _PATTERN_CHARS:
        raise ToolError(f"The pattern is too long. Use at most {_PATTERN_CHARS:,} characters.")
    if ignore_case is None:
        ignore_case = not re.search(r"[^\W\d_a-z]", _LETTERS_OF_SYNTAX.sub("", pattern))
    files = list(_files(workspace, glob, path))
    # Compiling or matching a pattern can take longer than anyone will wait, and Python cannot
    # interrupt either. In its own process it can be stopped.
    simple = _SIMPLE.fullmatch(pattern)
    places = (_match if simple else _match_alone)(files, pattern, ignore_case)
    hits = [
        Hit(files[f].path, line + 1, _around(files[f].lines[line], at))
        for f, line, at in places[:limit]
    ]
    return hits, len(places)


def close(
    workspace: Path, pattern: str, glob: str | None = None, *, path: str | None = None
) -> list[Hit]:
    """Lines that match but for capitals, `_`, `-` and spaces. For a pattern that found nothing."""
    wanted = []
    for option in _LETTERS_OF_SYNTAX.sub(" ", pattern).split("|"):
        # The `_` in `max_tries` joins one word, and so may the space in `max tries`.
        words = re.findall(r"\w+", _joined(option))
        if sum(map(len, words)) >= _CLOSE_CHARS and not re.search(r"[\[{]", option):
            wanted.append(words)
    hits: list[Hit] = []
    for file in _files(workspace, glob, path) if wanted else ():
        for number, line in enumerate(file.lines, 1):
            if any(_in_order(words, _joined(line)) for words in wanted):
                hits.append(Hit(file.path, number, _around(line.strip(), 0)))
                if len(hits) == _CLOSE:
                    return hits
    return hits


# `\S`, `\B` and `(?P<name>` hold letters that are not text to look for.
_LETTERS_OF_SYNTAX = re.compile(r"\\.|\(\?P")


def _joined(text: str) -> str:
    return re.sub(r"[_\- ]", "", text.casefold())


def _in_order(words: list[str], line: str) -> bool:
    at = 0
    for word in words:
        at = line.find(word, at) + len(word)
        if at < len(word):
            return False
    return True


def _match(files: list[TextFile], pattern: str, ignore_case: bool) -> list[tuple[int, int, int]]:
    """File, line and column of the first match in each matching line, all from 0."""
    wanted = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
    return [
        (f, number, found.start())
        for f, file in enumerate(files)
        for number, line in enumerate(file.lines)
        if (found := wanted.search(line))
    ]


# The timer is a thread of the interpreter itself, which ends the process even in the middle of a
# match and when the harness that should have stopped it is gone.
_MATCHER = """
import faulthandler, json, re, sys
faulthandler.dump_traceback_later(float(sys.argv[1]), exit=True)
files, pattern, flags = json.load(sys.stdin)
try:
    search = re.compile(pattern, flags).search
except (re.error, OverflowError, RecursionError) as error:
    json.dump(str(error), sys.stdout)
    sys.exit()
json.dump([(f, n, m.start()) for f, lines in enumerate(files)
           for n, line in enumerate(lines) if (m := search(line))], sys.stdout)
"""


def _match_alone(
    files: list[TextFile], pattern: str, ignore_case: bool
) -> list[tuple[int, int, int]]:
    asked = [[f.lines for f in files], pattern, int(re.IGNORECASE) if ignore_case else 0]
    try:
        done = subprocess.run(
            [sys.executable, "-I", "-S", "-c", _MATCHER, str(PATTERN_SECONDS + 1)],
            input=json.dumps(asked).encode(),
            capture_output=True,
            timeout=PATTERN_SECONDS,
            env=clean_env(),
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except subprocess.TimeoutExpired:
        raise ToolError(
            f"The pattern took over {PATTERN_SECONDS} seconds. Use a simpler one, or plain words."
        ) from None
    if done.returncode != 0:
        raise ToolError("The search failed. Try a simpler pattern.")
    found = json.loads(done.stdout)
    if isinstance(found, str):
        raise ToolError(f"The pattern is not a valid regular expression: {found}")
    return [(f, line, at) for f, line, at in found]


def _files(workspace: Path, glob: str | None, path: str | None) -> Iterator[TextFile]:
    root = "." if path is None else locate(workspace, path)[1]
    if path is not None and not (workspace / root).exists():
        raise ToolError(f"There is no file or folder {path!r}.")
    for relative, _ in list_paths(workspace):
        if root not in (".", relative) and not relative.startswith(f"{root}/"):
            continue
        if glob is None or matches_glob(relative, glob):
            file = read_listed(workspace, relative)
            if file is not None:
                yield file


def matches_glob(relative: str, glob: str) -> bool:
    """`*.py` matches in any folder; `src`, `src/**` and `src/*` match everything below `src`."""
    glob = glob.replace("\\", "/").removeprefix("./")
    if relative.startswith(f"{glob.rstrip('/')}/"):
        return True
    if "/" not in glob:
        return fnmatch(relative.rsplit("/", 1)[-1], glob)
    return fnmatch(relative, glob) or fnmatch(relative, glob.replace("**/", ""))


def _around(line: str, at: int) -> str:
    if len(line) <= _LINE_CHARS:
        return line
    start = max(0, at - _LINE_CHARS // 3)
    end = start + _LINE_CHARS
    return ("…" if start else "") + line[start:end] + ("…" if end < len(line) else "")


class _Index:
    """Whole files of one workspace, brought up to date before each question."""

    def __init__(self, workspace: Path) -> None:
        self._workspace = workspace
        self._lock = threading.Lock()
        self._known: dict[str, tuple[int, int]] = {}
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._db.execute(f"CREATE VIRTUAL TABLE files USING fts5(path, body, parts, {_TOKENS})")

    def rank(self, question: str, limit: int) -> list[Passage]:
        query = _query(question)
        if not query:
            return []
        with self._lock:
            self._refresh()
            paths = [
                row[0]
                for row in self._db.execute(
                    "SELECT path FROM files WHERE files MATCH ?"
                    " ORDER BY bm25(files, 3.0, 1.0, 1.0) LIMIT 8",
                    (query,),
                )
            ]
            return self._passages(paths, query, limit)

    def _refresh(self) -> None:
        now = {path: (s.st_mtime_ns, s.st_size) for path, s in list_paths(self._workspace)}
        for path in [p for p, state in self._known.items() if now.get(p) != state]:
            self._db.execute("DELETE FROM files WHERE path = ?", (path,))
            del self._known[path]
        for path, state in now.items():
            if path not in self._known:
                file = read_listed(self._workspace, path)
                if file is not None:
                    text = unicodedata.normalize("NFC", file.text)
                    self._db.execute(
                        "INSERT INTO files VALUES (?,?,?)", (path, text, _word_parts(text))
                    )
                self._known[path] = state
        self._db.commit()

    def _passages(self, paths: list[str], query: str, limit: int) -> list[Passage]:
        """Rank short runs of lines from the best files with the same words and weights."""
        self._db.execute("DROP TABLE IF EXISTS passages")
        self._db.execute(
            "CREATE VIRTUAL TABLE temp.passages USING fts5("
            f"path UNINDEXED, start UNINDEXED, stop UNINDEXED, body, parts, {_TOKENS})"
        )
        for path in paths:
            file = read_listed(self._workspace, path)
            if file is None:
                continue
            for at in range(len(file.lines)):
                window = file.lines[at : at + _PASSAGE_LINES]
                text = unicodedata.normalize("NFC", "\n".join(window))
                self._db.execute(
                    "INSERT INTO passages VALUES (?,?,?,?,?)",
                    (path, at + 1, at + len(window), text, _word_parts(text)),
                )
        rows = self._db.execute(
            "SELECT path, start, stop FROM passages WHERE passages MATCH ?"
            " ORDER BY bm25(passages), path, start LIMIT ?",
            (query, limit * 6),
        )
        best: list[Passage] = []
        for path, start, stop in rows:
            overlaps = any(p.path == path and start <= p.end and p.start <= stop for p in best)
            if not overlaps and len(best) < limit:
                best.append(Passage(path, start, stop))
        return best


_indexes: OrderedDict[str, _Index] = OrderedDict()
_indexes_lock = threading.Lock()


def rank(workspace: Path, question: str, limit: int = 5) -> list[Passage]:
    """The passages that share the rarest words with the question, best first."""
    key = str(workspace.resolve())
    with _indexes_lock:
        index = _indexes.pop(key, None) or _Index(workspace)
        _indexes[key] = index
        while len(_indexes) > _KEPT_WORKSPACES:
            _indexes.popitem(last=False)
    return index.rank(question, limit)


def words(question: str) -> list[str]:
    """The words worth searching for. Marks stay with their letters."""
    text = unicodedata.normalize("NFC", question)
    runs = "".join(c if unicodedata.category(c)[0] in "LNM" or c == "_" else " " for c in text)
    seen = dict.fromkeys(w for w in runs.split() if w.casefold() not in COMMON)
    return list(seen)[:24]


def _query(question: str) -> str:
    terms = [part for word in words(question) for part in (word, *_split(word))]
    return " OR ".join(f'"{t}"' for t in dict.fromkeys(terms))


_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _split(word: str) -> list[str]:
    parts = _CAMEL.split(word)
    return parts if len(parts) > 1 else []


def _word_parts(text: str) -> str:
    """`parseHTTPReply` again as `parse HTTP Reply`. The tokenizer already splits at `_`."""
    return " ".join(p for word in re.findall(r"[A-Za-z0-9]+", text) for p in _split(word))
