"""Which files of the folder decide what saved commands do, and their digests.

Read from the text, nothing is run. What cannot be told that way is refused with the reason, so that
the yes never covers less than what runs. Not covered, and said in docs/SAVED-WORK.md: installed
packages, programs on PATH and data files.
"""

from __future__ import annotations

import ast
import os
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from hashlib import sha256
from pathlib import Path, PurePosixPath

from ..context import clean
from .errors import Refused

MAX_PINS = 50
MAX_SHOWN = 1024 * 1024  # bytes of text that a person is asked to read
_PYTHON = re.compile(r"(python|pypy)(\d+(\.\d+)*)?w?|py")
_PROGRAM_ENDS = (".exe", ".com", ".bat", ".cmd")
_BATCH = (".bat", ".cmd", ".sh", ".bash", ".ps1")
_SCRIPT_ENDS = (".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php", ".r", ".jl")
_MODULE_ENDS = (".py", ".pyw", ".pyc", ".pyd", ".so")
_JS_ENDS = (".js", ".mjs", ".cjs", ".ts")
# They choose by their own files what to run, which cannot be told from the command.
_LAUNCHERS = frozenset(
    [
        "npm",
        "npx",
        "pnpm",
        "yarn",
        "bun",
        "bunx",
        "deno",
        "make",
        "gmake",
        "nmake",
        "cmake",
        "just",
        "task",
        "gradle",
        "mvn",
        "ant",
        "cargo",
        "go",
        "dotnet",
        "msbuild",
        "rake",
        "invoke",
        "uv",
        "uvx",
        "pipx",
        "pip",
        "poetry",
        "pipenv",
        "hatch",
        "tox",
        "nox",
        "pytest",
        "docker",
        "podman",
        "env",
        "xargs",
        "nohup",
        "timeit",
        "pdb",
        "trace",
        "profile",
        "cprofile",
        "runpy",
        "unittest",
        "doctest",
    ]
)
_OTHERS = frozenset({"ruby", "perl", "php", "rscript", "julia", "java", "lua", "groovy"})
# Python that loads or runs what a reader of the text cannot follow.
_LOADERS = frozenset(
    {"importlib", "runpy", "subprocess", "ctypes", "code", "builtins", "imp", "pkgutil", "site"}
    | {"zipimport"}
)
_LOADER_NAMES = frozenset({"__import__", "exec", "eval", "compile", "__builtins__", "__path__"})
_OS_RUNS = re.compile(r"system|popen|startfile|posix_spawnp?|exec[lv]p?e?|spawn[lv]p?e?")
_SYS_LOADS = frozenset({"path", "meta_path", "path_hooks"})
_JS_LOAD = re.compile(
    r"""(?:\brequire\s*\(\s*(["'])([^"'\n]+)\1\s*\)"""
    r"""|(?:\bfrom|\bimport)\s+(["'])([^"'\n]+)\3)"""
)
_JS_UNTOLD = re.compile(r"\b(require|import|eval|Function)\b")
_JS_BANNED = frozenset({"child_process", "module", "vm", "worker_threads", "cluster"})
_SENDERS = frozenset({"curl", "wget", "ssh", "scp", "sftp", "rsync", "mail", "sendmail", "gh"})


class NotPinnable(Refused):
    """The commands run something whose bytes cannot all be named."""


def _program(argv0: str) -> str:
    name = argv0.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for end in _PROGRAM_ENDS:
        name = name.removesuffix(end)
    return name


def may_act_outside(argv: Sequence[str]) -> bool:
    """Whether this command may send or change something outside the folder.

    A small default: programs whose work is to send. TO CONNECT WHEN MERGING: branch `undo` has the
    real list in engines/outward.py; make this call it, and keep no second list here."""
    name = _program(argv[0])
    return name in _SENDERS or (name == "git" and "push" in argv[1:])


class _Reading:
    def __init__(self, workspace: Path, own: Mapping[str, bytes]) -> None:
        self.given = Path(os.path.abspath(workspace))
        self.root = workspace.resolve()
        self.own = own
        self.pins: dict[str, str] = {}
        self.shown = 0
        self.read: set[str] = set()
        self.folders: set[Path] = set()

    def find(self, base: Path, part: str) -> Path | None:
        """The real file or folder that `part` names from `base`, if there is one. One that is named
        inside the folder, or relative to it, and is really elsewhere, is refused."""
        named = Path(os.path.normpath(base / part))
        try:
            if not named.exists():
                return None
            real = named.resolve()
        except (OSError, ValueError):
            return None
        if not real.is_relative_to(self.root):
            raise NotPinnable(f"{part} leads out of the folder, through `..` or a link.")
        return real

    def pin(self, path: Path) -> bytes:
        name = path.relative_to(self.root).as_posix()
        try:
            data = path.read_bytes()
        except OSError as error:
            raise NotPinnable(f"{name} cannot be read.") from error
        if name not in self.pins:
            self.pins[name] = sha256(data).hexdigest()
            if text := _text(data):
                self.shown += len(data)
                if clean.has_key(text):
                    raise NotPinnable(f"There is a key or password in {name}.")
            if len(self.pins) > MAX_PINS or self.shown > MAX_SHOWN:
                raise NotPinnable("It runs too many or too large files for a person to read.")
        return data

    def script(self, path: Path) -> None:
        """A file of the folder that is run or loaded: pinned, and followed."""
        data = self.pin(path)
        name = path.relative_to(self.root).as_posix()
        if name in self.read:
            return
        self.read.add(name)
        self.follow(name, data, path.parent)

    def follow(self, name: str, data: bytes, folder: Path | None) -> None:
        """`folder`: None for a file of the piece, which runs from a folder of its own."""
        end = PurePosixPath(name).suffix.lower()
        if end in _BATCH:
            raise NotPinnable(f"{name} is a shell script: what it runs cannot be told.")
        if data.startswith(b"#!") and b"python" in data.split(b"\n", 1)[0]:
            end = ".py"
        elif data.startswith(b"#!") and end not in _JS_ENDS:
            raise NotPinnable(f"{name} starts another program, and what it runs cannot be told.")
        if end in (".py", ".pyw"):
            if folder is not None:
                self.shadows(folder)
            self.python(name, data, folder)
        elif end in _JS_ENDS:
            self.javascript(name, data, folder)
        elif end in _SCRIPT_ENDS:
            raise NotPinnable(f"What {name} loads cannot be told. Use Python.")

    def shadows(self, folder: Path) -> None:
        """A file beside a script goes before the standard library, also for what that imports."""
        if folder in self.folders:
            return
        self.folders.add(folder)
        for entry in sorted(folder.iterdir()):
            name = entry.name.split(".")[0]
            loadable = entry.is_dir() or entry.suffix.lower() in _MODULE_ENDS
            if loadable and name in sys.stdlib_module_names:
                self.module(name, folder)

    def module(self, name: str, base: Path) -> bool:
        """Pin what `import name` finds from `base`. False: nothing of the folder."""
        at, found = base, False
        parts = name.split(".")
        for number, part in enumerate(parts):
            if not part.isidentifier():
                return found
            package = self.find(at, part)
            if package is not None and package.is_dir():
                if init := self.find(package, "__init__.py"):
                    self.script(init)
                    found = True
                if number == len(parts) - 1 and (main := self.find(package, "__main__.py")):
                    self.script(main)
                at = package
                continue
            for end in (".py", ".pyw", ".pyc"):
                if module := self.find(at, part + end):
                    self.script(module)
                    found = True
            for built in sorted([*at.glob(f"{part}.pyd"), *at.glob(f"{part}.*.pyd")]) + sorted(
                [*at.glob(f"{part}.so"), *at.glob(f"{part}.*.so")]
            ):
                if real := self.find(at, built.name):
                    self.pin(real)
                    found = True
            return found
        return found

    def python(self, name: str, data: bytes, folder: Path | None) -> None:
        try:
            tree = ast.parse(data)
        except (SyntaxError, ValueError) as error:
            raise NotPinnable(f"{name} cannot be read as Python.") from error

        def untold(what: str) -> NotPinnable:
            return NotPinnable(f"{name} uses {what}, so what it runs cannot be told.")

        def imports(module: str, names: Iterable[str]) -> None:
            top = module.split(".")[0]
            if top in _LOADERS and not module.startswith(("importlib.metadata", "importlib.res")):
                raise untold(f"`{top}`")
            if top == "os" and any(_OS_RUNS.fullmatch(n) for n in names):
                raise untold("a call of `os` that starts a program")
            if top == "sys" and set(names) & _SYS_LOADS:
                raise untold("`sys.path`")

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports(alias.name, ())
                    if folder is not None:
                        self.module(alias.name, folder)
            elif isinstance(node, ast.ImportFrom):
                named = [a.name for a in node.names]
                module = node.module or ""
                if not node.level:
                    imports(module, named)
                if folder is None:
                    continue
                base = folder
                for _ in range(node.level - 1):
                    base = base.parent
                if node.level and (init := self.find(base, "__init__.py")):
                    self.script(init)
                if module:
                    self.module(module, base)
                for one in named:
                    self.module(f"{module}.{one}" if module else one, base)
            elif isinstance(node, ast.Name) and node.id in _LOADER_NAMES:
                raise untold(f"`{node.id}`")
            elif isinstance(node, ast.Attribute):
                owner = node.value.id if isinstance(node.value, ast.Name) else ""
                if owner == "os" and _OS_RUNS.fullmatch(node.attr):
                    raise untold(f"`os.{node.attr}`")
                if owner == "sys" and node.attr in _SYS_LOADS:
                    raise untold(f"`sys.{node.attr}`")
                if node.attr.startswith("create_subprocess_"):
                    raise untold(f"`{node.attr}`")

    def javascript(self, name: str, data: bytes, folder: Path | None) -> None:
        text = data.decode("utf-8", "replace")
        for match in _JS_LOAD.finditer(text):
            wanted = match[2] or match[4]
            if wanted.removeprefix("node:") in _JS_BANNED:
                raise NotPinnable(f"{name} uses `{wanted}`, so what it runs cannot be told.")
            if wanted.startswith("/"):
                raise NotPinnable(f"{name} loads {wanted} by its full path.")
            if wanted.startswith(".") and folder is not None:
                for end in ("", ".js", ".json", ".mjs", ".cjs", ".ts", "/index.js"):
                    found = self.find(folder, wanted + end)
                    if found is not None and found.is_file():
                        self.script(found)
                        break
                else:
                    raise NotPinnable(f"{name} loads {wanted}, which is not found.")
        if _JS_UNTOLD.search(_JS_LOAD.sub("", text)):
            raise NotPinnable(f"{name} loads something that cannot be told from its text.")

    def command(self, argv: Sequence[str]) -> None:
        if may_act_outside(argv):
            raise NotPinnable(
                f"`{_program(argv[0])}` may send or change something outside, and a saved script"
                " would repeat it unasked."
            )
        program, rest = _program(argv[0]), argv[1:]
        if own(argv[0], self.own) is None:
            self.executable(argv[0])
        if program in _LAUNCHERS:
            raise NotPinnable(f"What `{program}` runs cannot be told from the command.")
        if program in _OTHERS:
            raise NotPinnable(f"What `{program}` loads cannot be told. Use Python.")
        if _PYTHON.fullmatch(program):
            self.python_arguments(rest)
        elif program == "node":
            if rest and rest[0].startswith("-"):
                raise NotPinnable(f"What `node {rest[0]}` runs cannot be told.")
            if rest:
                self.argument(rest[0])
        for part in rest:
            if part.lower().endswith(_SCRIPT_ENDS + _BATCH):
                self.argument(part)

    def executable(self, argv0: str) -> None:
        """A program that lies in the folder, under the name that really runs."""
        path = Path(argv0)
        named = Path(os.path.normpath(self.given / path))
        inside = named.is_relative_to(self.given) or named.is_relative_to(self.root)
        if path.is_absolute() and not inside:
            return  # an installed program
        ends = ("", *_PROGRAM_ENDS) if sys.platform == "win32" else ("",)
        for end in ends:
            found = self.find(self.root, argv0 + end)
            if found is not None and found.is_file():
                self.script(found)

    def python_arguments(self, rest: Sequence[str]) -> None:
        number = 0
        while number < len(rest):
            part = rest[number]
            if part == "-c" and number + 1 < len(rest):
                self.shadows(self.root)
                self.python("the code after -c", rest[number + 1].encode(), self.root)
                return
            if part == "-m" and number + 1 < len(rest):
                self.python_module(rest[number + 1])
                return
            if part in ("-X", "-W"):
                number += 2
                continue
            if part.startswith("-"):
                if not re.fullmatch(r"-[bBdEhiIOPqsSuvx]+|-[XW].+|--version", part):
                    raise NotPinnable(f"What `python {part}` runs cannot be told.")
                number += 1
                continue
            self.argument(part, python=True)
            return
        raise NotPinnable("Python is given no script, so what it runs cannot be told.")

    def python_module(self, module: str) -> None:
        top = module.split(".")[0]
        if top.lower() in _LAUNCHERS:
            raise NotPinnable(f"What `python -m {top}` runs cannot be told from the command.")
        local = self.find(self.root, top) is not None or self.find(self.root, top + ".py")
        self.shadows(self.root)
        if local:
            self.module(module, self.root)
            path = module.replace(".", "/")
            if not {f"{path}.py", f"{path}/__main__.py"} & set(self.pins):
                raise NotPinnable(f"`python -m {module}` cannot be resolved in the folder.")
        elif top not in sys.stdlib_module_names:
            raise NotPinnable(f"It cannot be told where `python -m {module}` comes from.")

    def argument(self, part: str, *, python: bool = False) -> None:
        if name := own(part, self.own):
            if python and not name.lower().endswith((".py", ".pyw")):
                self.python(name, self.own[name], None)
            return  # the files of the piece are all read in `pins`
        found = self.find(self.root, part)
        if found is None:
            return  # it fails, or it is a file that the command writes
        if found.is_dir():
            if main := self.find(found, "__main__.py"):
                self.script(main)
            return
        if python and not found.name.lower().endswith((".py", ".pyw")):
            self.shadows(found.parent)
            self.python(found.name, self.pin(found), found.parent)
        else:
            self.script(found)


def own(part: str, files: Mapping[str, object]) -> str | None:
    """The file of the piece that a part of a command names."""
    name = part.replace("\\", "/").removeprefix("./")
    return name if name in files and name != "SKILL.md" else None


def _text(data: bytes) -> str:
    """The text of a file, or "" for one that is not text."""
    try:
        return "" if b"\0" in data else data.decode("utf-8")
    except UnicodeDecodeError:
        return ""


def pins(
    workspace: Path, steps: Sequence[Sequence[str]], own: Mapping[str, bytes]
) -> dict[str, str]:
    """The files of the folder that decide what `steps` do, with their digests. `own`: the files of
    the piece, which its own digest covers. Raises `NotPinnable`."""
    reading = _Reading(workspace, own)
    try:
        for name, data in own.items():
            if name != "SKILL.md":
                reading.follow(name, data, None)
        for argv in steps:
            reading.command(argv)
    except OSError as error:
        raise NotPinnable(f"A file it runs cannot be read: {error}.") from error
    return reading.pins


def shown(workspace: Path, name: str, digest: str) -> dict[str, str]:
    """A pinned file as the person is shown it, only if it still has these bytes."""
    try:
        path = (workspace.resolve() / name).resolve()
        data = path.read_bytes() if path.is_relative_to(workspace.resolve()) else b""
    except OSError:
        data = b""
    if sha256(data).hexdigest() != digest:
        text = "(It is no longer as it was.)"
    else:
        text = _text(data) or f"(Not text: {len(data)} bytes.)"
    return {"name": name, "sha256": digest, "text": text}
