"""What a check command runs, noted before the first run and looked at again before each proof.

An engine that may write in the folder can make `python check.py` pass by rewriting check.py, by
putting an archive or a folder in its place, or, for `python -m check`, a package beside it. So the
command is read once, before the first run. Each place it would run something from is noted, with
all that lies there: name, content and where links lead. Later the same places are looked at again.
Whatever is changed, gone, of another kind, or new in front of it waits for the person's yes, like
the settings of steering.py. What the engine left never decides which places are looked at.

Free are the files that the command only reads, such as `answer.txt` in
`python check.py answer.txt`, and a place where nothing was: a script that the task makes is its
work.

Not covered: what a script starts or loads, what `make`, `npm test` or `npx` lead to, tests that a
command finds by itself (`pytest` without a name), and programs outside the folder that are found
by PATH. The person can protect files.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ..engines.process import clean_env, resolve_program
from ..types import CommandCheck, Contract
from .workspace import file_hash

_SHELLS = {"sh", "bash", "zsh", "dash", "fish"}
_PYTHONS = {"python", "pythonw", "py", "pypy"}
_POWERSHELLS = {"pwsh", "powershell"}
_INTERPRETERS = {
    *(*_SHELLS, *_PYTHONS, *_POWERSHELLS, "node", "nodejs", "deno", "bun", "tsx", "ts-node"),
    *("ruby", "perl", "php", "lua", "rscript"),
}
_RUNNERS = {"pytest", "unittest", "jest", "vitest", "mocha", "ava", "rspec", "phpunit", "bats"}
_STARTERS = {
    *("uv", "uvx", "poetry", "pipenv", "hatch", "npx", "npm", "pnpm", "yarn", "bunx"),
    *("coverage", "env", "time", "nice", "timeout", "nohup"),
}
_CODE = {"-c", "-e", "-p", "--eval", "--print", "-command", "-encodedcommand"}
_LOADS = {"-r", "--require", "--import", "--loader"}
_LOADERS = {"node", "nodejs", "bun", "tsx", "ts-node", "ruby"}
_PYTHON_FLAGS = "[bBdEhiIOPqRsSuvVx]*"  # those that can stand before -m or -c in one word
_SOURCES = (
    *(".py", ".pyw", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx", ".rb", ".pl"),
    *(".php", ".lua", ".r", ".bats", ".sh", ".bash", ".zsh", ".fish", ".ps1", ".bat", ".cmd"),
)
_MODULES = (".py", ".pyw", ".pyc", ".pyd", ".so")
_PROGRAMS = (".exe", ".com", ".bat", ".cmd")
_IN_A_FOLDER = ("__main__.", "__init__.", "index.", "package.json")
_ENDS = set(";&|()\n")

# program: started itself. file: given to an interpreter. module: named with dots.
Kind = Literal["program", "file", "module"]
Found = dict[str, str]  # name -> where it really is, and its hash


@dataclass(frozen=True)
class Place:
    check: int
    kind: Kind
    base: str  # the folder that the word starts from
    word: str
    elsewhere: bool = False  # it may lie outside the folder, so nothing here is no free place
    was: Found = field(default_factory=dict)


def seen(workspace: Path, contract: Contract, said: Sequence[str]) -> list[Place]:
    """The places to look at again. `said`: what each check said when it was tried, if it was."""
    root = workspace.resolve()
    places = []
    for at, check in enumerate(contract.checks):
        if not isinstance(check, CommandCheck):
            continue
        for kind, base, word, elsewhere in _read(root, check.argv):
            was = _look(root, kind, base, word)
            if elsewhere and kind == "module" and at < len(said):
                top = re.escape(word.partition(".")[0])
                elsewhere = re.search(rf"No module named '?{top}\b", said[at]) is None
            if was or elsewhere:
                places.append(Place(at, kind, str(base), word, elsewhere, was))
    return places


def changes(workspace: Path, places: Iterable[Place]) -> dict[str, str]:
    """What lies there now and did not, or the other way round: name -> how."""
    root = workspace.resolve()
    found = {}
    for place in places:
        now = _look(root, place.kind, Path(place.base), place.word)
        for name in sorted(place.was.keys() | now.keys()):
            if name and place.was.get(name) != now.get(name):
                if name in now:
                    found[name] = "changed" if name in place.was else "new"
                else:
                    found[name] = "not used now" if _is_file(root / name) else "removed"
    return found


# --- What lies at a place -------------------------------------------------------------------------


def _look(root: Path, kind: Kind, base: Path, word: str) -> Found:
    if kind == "module":
        paths = _of_module(base, word)
    elif kind == "file":
        paths = _of_file(base / word)
    elif Path(word).name != word:
        paths = [base / word, *_beside(base / word, _PROGRAMS)]
    else:
        return _by_path(root, word)
    return {_shown(root, path): _is_now(root, path) for path in paths if path.is_file()}


def _of_file(path: Path) -> list[Path]:
    """Nothing comes before a file with exactly this name. Without one an interpreter may add an
    ending or look into the folder."""
    if path.is_file():
        return [path]
    return [*_beside(path), *_entries(path, _IN_A_FOLDER)]


def _of_module(base: Path, word: str) -> list[Path]:
    found: list[Path] = []
    parts = word.split(".")
    for at, part in enumerate(parts, 1):
        inner = ("__init__.", "__main__.") if at == len(parts) else ("__init__.",)
        found += _beside(base / part, _MODULES)
        found += [p for p in _entries(base / part, inner) if p.name.endswith(_MODULES)]
        base /= part
    return found


def _by_path(root: Path, name: str) -> Found:
    """By PATH. Outside the folder it is the computer's, which may differ from start to start."""
    try:
        paths = [Path(part) for part in resolve_program(name, clean_env())]
    except (OSError, ValueError):
        return {}
    here = {_shown(root, p): _is_now(root, p) for p in paths if p.is_relative_to(root)}
    return here or {"": "elsewhere"}


def _beside(path: Path, endings: tuple[str, ...] = ("",)) -> list[Path]:
    """The files with the same name and an ending."""
    return [p for p in _entries(path.parent, (f"{path.name}.",)) if p.name.endswith(endings)]


def _entries(folder: Path, starts: tuple[str, ...]) -> list[Path]:
    try:
        return sorted(p for p in folder.iterdir() if p.name.startswith(starts))
    except (OSError, ValueError):
        return []


def _shown(root: Path, path: Path) -> str:
    plain = Path(os.path.normpath(path))
    return plain.relative_to(root).as_posix() if plain.is_relative_to(root) else str(plain)


def _is_now(root: Path, path: Path) -> str:
    try:
        real = path.resolve()
        return f"{os.path.normcase(_shown(root, real))} {file_hash(real)}"
    except OSError as error:
        return f"unreadable {type(error).__name__}"


# --- What a command runs --------------------------------------------------------------------------

Named = Iterator[tuple[Kind, Path, str, bool]]


def _read(base: Path, argv: Sequence[str]) -> Named:
    if not argv:
        return
    program, *words = argv
    yield "program", base, program, False
    name = _name(program)
    if name == "cmd":
        at = next((n for n, word in enumerate(words) if word.casefold() in ("/c", "/k")), None)
        if at is not None:
            yield from _of_shell(base, " ".join(words[at + 1 :]).replace("\\", "/"))
    elif name in _STARTERS:
        yield from _of_starter(base, words)
    elif name in _RUNNERS:
        yield from _tests(base, name, words)
    elif name in _INTERPRETERS:
        yield from _of_interpreter(base, name, words)


def _of_starter(base: Path, words: list[str]) -> Named:
    """`uv run --quiet python check.py` starts what comes after its own words."""
    before = ""
    for at, word in enumerate(words):
        if re.fullmatch(f"-{_PYTHON_FLAGS}m", word):
            yield from _of_interpreter(base, "python", words[at:])
            return
        if _name(word) in _INTERPRETERS | _RUNNERS | _STARTERS or _is_file(base / word):
            if not (before.startswith("-") and _is_file(base / word)) or _is_source(word):
                yield from _source_or_program(base, words[at:])
                return
            yield "file", base, word, False  # perhaps the value of an option
        before = word


def _source_or_program(base: Path, words: list[str]) -> Named:
    if _is_source(words[0]) and _is_file(base / words[0]):
        yield "file", base, words[0], False
    else:
        yield from _read(base, words)


def _of_interpreter(base: Path, name: str, words: Sequence[str]) -> Named:
    """Up to its script. What comes after that is given to the script."""
    rest = list(words)
    after_option = False
    while rest:
        word = rest.pop(0)
        option, _, value = word.partition("=")
        if word == "-":
            return
        if name in _SHELLS and re.fullmatch(r"-[a-z]*c", word):
            yield from _of_shell(base, rest[0] if rest else "")
            return
        if name not in _SHELLS and word.casefold() in _CODE:
            if name in _POWERSHELLS and word.casefold() == "-command":
                yield from _of_shell(base, " ".join(rest).replace("\\", "/"))
            return
        if name in ("perl", "ruby") and re.fullmatch(r"-\w*[eE]", word):
            return
        if name in _PYTHONS and re.match(f"-{_PYTHON_FLAGS}c", word):
            return
        named = name in _PYTHONS and re.fullmatch(f"-{_PYTHON_FLAGS}m(.*)", word)
        if named and (named[1] or rest):
            module = named[1] or rest.pop(0)
            yield "module", base, module, True
            if module in _RUNNERS:
                yield from _tests(base, module, rest)
            elif module in _STARTERS:
                yield from _of_starter(base, rest)
            return
        if word == "--test" or (name in ("bun", "deno") and word == "test"):
            yield from _tests(base, name, rest)
            return
        if name in _LOADERS and option in _LOADS and (value or rest):
            yield "file", base, value or rest.pop(0), False
        elif word.startswith("-"):
            after_option = True
        elif not (name in ("bun", "deno") and word == "run"):
            by_path = name in _SHELLS and Path(word).name == word and shutil.which(word) is not None
            yield "file", base, word, by_path
            if not after_option or _is_source(word):
                return
            after_option = False  # it may be the value of the option, and the script comes next


def _tests(base: Path, runner: str, words: Iterable[str]) -> Named:
    """Those that are named. Other files may be reports, which the command writes."""
    for word in words:
        file = word.partition("::")[0]
        if word.startswith("-"):
            continue
        if _is_source(file):
            yield "file", base, file, False
        elif runner == "unittest" and "/" not in word:
            yield "module", base, word, False


def _of_shell(base: Path, text: str) -> Named:
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    try:
        tokens = [*lexer, ";"]
    except ValueError:  # an open quote: the shell refuses it too
        return
    words: list[str] = []
    skip = False
    for token in tokens:
        if skip:
            skip = False
        elif set(token) <= {"<", ">", "&"} and set(token) & {"<", ">"}:
            skip = True  # what it reads or writes
        elif set(token) <= _ENDS:
            if len(words) > 1 and words[0] == "cd":
                base = base / words[1]
            else:
                yield from _source_or_program(base, words) if words else ()
            words = []
        elif words or not (
            re.match(r"\w+=", token) or token in ("!", "{", "if", "then", "do", "while", "exec")
        ):
            words.append(token)


def _name(word: str) -> str:
    """`python` for `C:/tools/python3.12.exe`."""
    last = word.replace("\\", "/").rpartition("/")[2].casefold()
    return last.removesuffix(".exe").removesuffix(".cmd").rstrip("0123456789.") or last


def _is_source(word: str) -> bool:
    return word.casefold().endswith(_SOURCES)


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False
