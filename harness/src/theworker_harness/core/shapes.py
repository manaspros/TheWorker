"""The shapes a drafted command may have. What is not listed here is refused (docs/GUIDE.md).

A list of what is allowed, because a list of what is refused always misses a way. It judges the
words only. A test, a script, a make target and the config of the folder are code, and can do
anything that the person can.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath

from ..engines import outward
from ..engines.process import clean_env, resolve_program
from .workspace import inside


class NotAllowed(Exception):
    """Why, in words that hold nothing of the model but what `plain` has cleaned."""


# An option's value: None for a flag, else what it may be, or the exact words it may be.
Kind = str | frozenset[str] | None
Options = Mapping[str, Kind]


def _flags(words: str) -> dict[str, Kind]:
    return dict.fromkeys(words.split())


def _taking(kind: Kind, words: str) -> dict[str, Kind]:
    return dict.fromkeys(words.split(), kind)


_PYTHON = _flags("-B -E -I -O -OO -s -u -b -q")
_PYTHON |= {"-W": frozenset({"error", "ignore", "default"}), "-X": frozenset({"utf8", "dev"})}
_PYTEST = _flags(
    "-q -v -vv -x -s --quiet --verbose --exitfirst --no-header --no-summary --strict-markers"
    " --strict-config --disable-warnings --lf --ff -ra -rA -rs -rf"
)
_PYTEST |= _taking("text", "-k -m")
_PYTEST |= _taking("text", "--url --base-url")  # options of the folder's own tests
_PYTEST |= _taking("number", "--maxfail")
_PYTEST |= _taking("file", "-c")
_PYTEST |= _taking("path", "--rootdir --ignore --deselect")
_PYTEST |= {
    "--tb": frozenset({"short", "long", "no", "line", "native", "auto"}),
    "-W": frozenset({"error", "ignore"}),
    "-p": frozenset({"no:cacheprovider"}),
}
_UNITTEST = _flags("-q -v -f -b -c --quiet --verbose --failfast --buffer --locals")
_UNITTEST |= _taking("text", "-k -p --pattern") | _taking("path", "-s -t --start-directory")
_MYPY = _flags(
    "--strict --ignore-missing-imports --no-incremental --check-untyped-defs --pretty"
    " --disallow-untyped-defs --show-error-codes --no-error-summary"
)
_MYPY |= _taking("text", "-p -m --python-version --exclude") | _taking("file", "--config-file")
_RUFF = _flags("-q --quiet --no-cache")
_RUFF |= _taking("text", "--select --ignore --extend-select") | _taking("file", "--config")
_RUFF_CHECK = _RUFF | _flags("--no-fix")
_RUFF_FORMAT = _RUFF | _flags("--check --diff")
_COMPILEALL = _flags("-q -qq -f -l") | _taking("text", "-x") | _taking("number", "-j")
_COVERAGE_RUN = _flags("--branch") | _taking("text", "--source --omit --include")
_COVERAGE_REPORT = _flags("-m --show-missing --skip-covered")
_COVERAGE_REPORT |= _taking("number", "--fail-under")
_UV = _flags("--frozen --locked --offline --no-sync -q --quiet")
_NPM = _flags("-s --silent")
_CARGO = _flags(
    "-q --quiet --release --workspace --all-targets --all-features --offline --locked --frozen"
    " --no-fail-fast --lib"
)
_CARGO |= _taking("text", "-p --package --features --test --bin")
_CARGO_TEST = _flags("--nocapture --exact --quiet")
_GO = _flags("-v -race -short -cover -failfast") | _taking("text", "-run -count -timeout")

_MODULES = ("pytest", "unittest", "mypy", "ruff", "compileall", "coverage")
_SENDS = frozenset({"deploy", "publish", "release", "push"})  # a script or a target by such a name
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]*")


def plain(text: str, limit: int = 120) -> str:
    """One line that hides nothing: what would show as nothing or as space becomes a space."""
    text = re.sub(r"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)?)?", "", text)
    flat = " ".join("".join(" " if hidden(c) else c for c in text).split())
    return flat if len(flat) <= limit else f"{flat[: limit - 3]}..."


# Letters and marks that show as nothing, besides what is not printable.
_BLANK = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0")


def hidden(char: str) -> bool:
    """A control or format character, a space other than the plain one, or another blank."""
    if char == " ":
        return False
    code = ord(char)
    selector = 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF or 0x180B <= code <= 0x180F
    return not char.isprintable() or selector or char in _BLANK


def quoted(text: str) -> str:
    """With its borders shown."""
    return json.dumps(text, ensure_ascii=False)


# --- Places ---------------------------------------------------------------------------------------


def place(root: Path, text: str) -> Path:
    """Refuses what is, or may be read as, a place outside the folder."""
    outside = NotAllowed(f"{quoted(plain(text))} leads outside the folder")
    windows, posix = PureWindowsPath(text), PurePosixPath(text)
    if windows.drive or windows.root or posix.root or text.startswith("~"):
        raise outside
    if ".." in re.split(r"[\\/]", text):
        raise outside
    try:
        return inside(root, text)
    except ValueError as error:
        raise outside from error
    except OSError:  # too long or with signs no file name has: it is no path
        return root / "-"


def _own_argument(root: Path, word: str) -> None:
    """A word that only the folder's own test or script reads. `/health` may be a text, but not
    when there is something on this computer where it begins."""
    for part in (word, word.partition("=")[2]):
        first = re.match(r"[\\/]([^\\/]+)", part)
        rooted = first and not part.startswith(("//", "\\\\")) and ".." not in part
        if rooted and first and not Path("/", first[1]).exists():
            continue
        if part:
            place(root, part)


def _file(root: Path, word: str, what: str) -> None:
    if not place(root, word).is_file():
        raise NotAllowed(f"{what} {quoted(plain(word))} is not there")


# --- Options --------------------------------------------------------------------------------------


def _options(
    root: Path,
    words: Sequence[str],
    allowed: Options,
    target: Callable[[str], None],
    *,
    one_dash: bool = False,  # as go writes them: -run=x
) -> None:
    left = iter(words)
    for word in left:
        if not word.startswith("-") or word == "-":
            if word == "-":
                raise NotAllowed('"-" reads from elsewhere')
            target(word)
            continue
        name, equals, value = word, "", ""
        if word not in allowed:
            if word.startswith("--") or one_dash:
                name, equals, value = word.partition("=")
            elif allowed.get(word[:2]) is not None:
                name, value = word[:2], word[2:]
            elif all(allowed.get(f"-{c}", "?") is None for c in word[1:]):
                continue  # flags written together, as -qx
        if name not in allowed:
            raise NotAllowed(f"the option {quoted(plain(name))} is not in the list")
        kind = allowed[name]
        if kind is None:
            if equals:
                raise NotAllowed(f"the option {name} takes no value")
            continue
        if not equals and not value:
            value = next(left, "")
        _value(root, name, kind, value)


def _value(root: Path, name: str, kind: str | frozenset[str], value: str) -> None:
    wrong = NotAllowed(f"{quoted(plain(value))} is not a value that {name} may have")
    if not value:
        raise NotAllowed(f"the option {name} needs a value")
    if isinstance(kind, frozenset):
        if value not in kind:
            raise wrong
    elif kind == "number":
        if not value.isdigit():
            raise wrong
    elif kind == "file":
        _file(root, value, "the config")
    elif kind == "path":
        place(root, value.partition("::")[0])
    elif name in ("--url", "--base-url"):
        _own_argument(root, value)


# --- The shapes -----------------------------------------------------------------------------------


def judge(root: Path, argv: Sequence[str]) -> None:
    """Raises NotAllowed. `root` is resolved. Starts nothing."""
    if any(word.startswith("@") for word in argv):
        raise NotAllowed("a word that begins with @ reads more words from a file")
    program, rest = argv[0], list(argv[1:])
    if "/" in program or "\\" in program:
        _by_itself(root, program, rest)
        return
    shape = _SHAPES.get(program)
    if shape is None:
        raise NotAllowed(f"{quoted(plain(program))} is not a program in the list")
    shape(root, rest)
    try:
        resolve_program(program, clean_env())
    except OSError as error:
        raise NotAllowed("that program is not there") from error


def _by_itself(root: Path, program: str, rest: Sequence[str]) -> None:
    """The file that the card names must be the file that runs."""
    _file(root, program, "the program")
    if sys.platform == "win32" and not program.lower().endswith((".exe", ".com")):
        # Windows would add an ending and run another file, and starts no script by itself.
        raise NotAllowed("on Windows only a .exe runs by itself, named with its ending")
    named = place(root, program)
    try:
        runs = Path(resolve_program(str(named), clean_env())[-1]).resolve()
    except OSError as error:
        raise NotAllowed("that file cannot be run") from error
    if runs != named:
        raise NotAllowed(f"another file would run: {quoted(plain(runs.name))}")
    for word in rest:
        _own_argument(root, word)


def _script(root: Path, words: Sequence[str]) -> None:
    """`script args`: what follows belongs to the script."""
    _file(root, words[0], "the script")
    for word in words[1:]:
        _own_argument(root, word)


def _python(root: Path, words: Sequence[str]) -> None:
    rest = list(words)
    while rest:
        word = rest.pop(0)
        if word.startswith("-m"):
            module = word[2:] or (rest.pop(0) if rest else "")
            if module not in _MODULES:
                raise NotAllowed(f"python -m {quoted(plain(module))} is not in the list")
            _SHAPES[module](root, rest)
            return
        if not word.startswith("-"):
            _script(root, [word, *rest])
            return
        if word in _PYTHON and _PYTHON[word] is None:
            continue
        name = word[:2]
        kind = _PYTHON.get(name)
        if kind is None:
            raise NotAllowed(f"python may not have the option {quoted(plain(word))}")
        _value(root, name, kind, word[2:] or (rest.pop(0) if rest else ""))
    raise NotAllowed("python is given no script and no module")


def _node(root: Path, words: Sequence[str]) -> None:
    if not words or not words[0].endswith((".js", ".mjs", ".cjs", ".ts")):
        raise NotAllowed("node takes a script of the folder, with no option before it")
    _script(root, words)


def _target(root: Path) -> Callable[[str], None]:
    def target(word: str) -> None:
        place(root, word.partition("::")[0])

    return target


def _simple(allowed: Options) -> Callable[[Path, Sequence[str]], None]:
    def shape(root: Path, words: Sequence[str]) -> None:
        _options(root, words, allowed, _target(root))

    return shape


def _ruff(root: Path, words: Sequence[str]) -> None:
    if words[:1] == ["check"]:
        _options(root, words[1:], _RUFF_CHECK, _target(root))
    elif words[:1] == ["format"] and {"--check", "--diff"}.intersection(words):
        _options(root, words[1:], _RUFF_FORMAT, _target(root))
    else:
        raise NotAllowed("of ruff, only `check` and `format --check` or `--diff` are allowed")


def _coverage(root: Path, words: Sequence[str]) -> None:
    if words[:1] == ["report"]:
        _options(root, words[1:], _COVERAGE_REPORT, _target(root))
        return
    if words[:1] != ["run"]:
        raise NotAllowed("of coverage, only `run` and `report` are allowed")
    rest = list(words[1:])
    own: list[str] = []
    while rest:
        word = rest.pop(0)
        if word == "-m":
            module = rest.pop(0) if rest else ""
            if module not in ("pytest", "unittest"):
                raise NotAllowed("coverage runs only the modules pytest and unittest")
            _options(root, own, _COVERAGE_RUN, _target(root))
            _SHAPES[module](root, rest)
            return
        if not word.startswith("-"):
            _options(root, own, _COVERAGE_RUN, _target(root))
            _script(root, [word, *rest])
            return
        own.append(word)
        if _COVERAGE_RUN.get(word) is not None and rest:
            own.append(rest.pop(0))
    _options(root, own, _COVERAGE_RUN, _target(root))


def _uv(root: Path, words: Sequence[str]) -> None:
    if words[:1] != ["run"]:
        raise NotAllowed("of uv, only `run` is allowed")
    rest = list(words[1:])
    while rest and rest[0] in _UV:
        rest.pop(0)
    if not rest or rest[0] not in ("pytest", "mypy", "ruff", "coverage", "python"):
        raise NotAllowed("`uv run` runs only pytest, mypy, ruff, coverage or python here")
    _SHAPES[rest[0]](root, rest[1:])


def _package(root: Path, words: Sequence[str]) -> None:
    said = [word for word in words if word not in _NPM]
    if said[:1] == ["test"] and len(said) == 1:
        name = "test"
    elif said[:1] == ["run"] and len(said) == 2 and _NAME.fullmatch(said[1]):
        name = said[1]
    else:
        raise NotAllowed("only `test` and `run <script>` are allowed, with no more words")
    try:
        scripts = json.loads((root / "package.json").read_text("utf-8-sig"))["scripts"]
        lines = [str(scripts[name])]
        lines += [str(scripts[one]) for one in (f"pre{name}", f"post{name}") if one in scripts]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise NotAllowed(f"package.json has no script {quoted(plain(name))}") from error
    _only_looks(name, lines)


def _make(root: Path, words: Sequence[str]) -> None:
    if len(words) != 1 or not _NAME.fullmatch(words[0]):
        raise NotAllowed("make takes one target and nothing else")
    found = None
    for file in ("GNUmakefile", "makefile", "Makefile"):
        if (root / file).is_file():
            found = (root / file).read_text("utf-8", errors="replace").splitlines()
            break
    recipe: list[str] | None = None
    for line in found or []:
        if re.match(rf"{re.escape(words[0])}\s*:(?!=)", line):
            recipe = [line.partition(";")[2]]
        elif recipe is not None:
            if not line.startswith("\t"):
                break
            recipe.append(line.strip().lstrip("@-+"))
    if recipe is None:
        raise NotAllowed(f"the Makefile has no target {quoted(plain(words[0]))}")
    _only_looks(words[0], recipe)


def _only_looks(name: str, lines: Sequence[str]) -> None:
    """A script or target that says it sends something away is not run. Others are not read."""
    if name.partition(":")[0].lower() in _SENDS:
        raise NotAllowed(f"{quoted(plain(name))} is a name for sending something away")
    for line in lines:
        if hit := outward.held(line):
            raise NotAllowed(f"{hit.why}, which is for you to do")


def _cargo(root: Path, words: Sequence[str]) -> None:
    if words[:1] not in (["test"], ["check"]):
        raise NotAllowed("of cargo, only `test` and `check` are allowed")
    rest = list(words[1:])
    after: list[str] = []
    if "--" in rest:
        rest, after = rest[: rest.index("--")], rest[rest.index("--") + 1 :]
    _options(root, rest, _CARGO, _target(root))
    _options(root, after, _CARGO_TEST, _target(root))


def _go(root: Path, words: Sequence[str]) -> None:
    if words[:1] not in (["test"], ["vet"]):
        raise NotAllowed("of go, only `test` and `vet` are allowed")

    def target(word: str) -> None:
        place(root, word.removesuffix("...").rstrip("/") or ".")

    _options(root, words[1:], _GO, target, one_dash=True)


_SHAPES: dict[str, Callable[[Path, Sequence[str]], None]] = {
    "pytest": _simple(_PYTEST),
    "unittest": _simple(_UNITTEST),
    "mypy": _simple(_MYPY),
    "compileall": _simple(_COMPILEALL),
    "ruff": _ruff,
    "coverage": _coverage,
    "python": _python,
    "python3": _python,
    "node": _node,
    "uv": _uv,
    "npm": _package,
    "pnpm": _package,
    "yarn": _package,
    "cargo": _cargo,
    "go": _go,
    "make": _make,
}
