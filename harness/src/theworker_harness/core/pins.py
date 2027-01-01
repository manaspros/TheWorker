"""Which files of the folder decide what saved commands do, and their digests.

Read from the text, nothing is run. What cannot be told that way is refused with the reason, so that
the yes never covers less than what runs. Not covered, and said in docs/SAVED-WORK.md: installed
packages, programs on PATH and data files.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from hashlib import sha256
from pathlib import Path, PurePosixPath

from ..context import clean
from ..engines import outward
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
_PYTHON_OPTION = re.compile(r"-[bBdEhiIOPqsSuv]+|-[XW]|-[XW].+|[a-z0-9_]+(=.*)?|--version")
_NETWORK = frozenset(
    {"requests", "httpx", "urllib", "urllib3", "http", "smtplib", "imaplib", "poplib", "ftplib"}
    | {"socket", "ssl", "boto3", "botocore", "paramiko", "aiohttp", "websockets"}
)
_JS_NETWORK = re.compile(r"""\bfetch\s*\(|["'](node:)?(https?|net|tls|dgram|axios)["']""")
_CHANGES = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|replace|merge|source)\b",
    re.IGNORECASE,
)
_JS_BANNED = frozenset({"child_process", "module", "vm", "worker_threads", "cluster"})


class NotPinnable(Refused):
    """The commands run something whose bytes cannot all be named."""


def _program(argv0: str) -> str:
    name = argv0.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for end in _PROGRAM_ENDS:
        name = name.removesuffix(end)
    return name


def may_act_outside(argv: Sequence[str]) -> bool:
    """Whether this command may send or change something outside the folder: what is held for a yes
    elsewhere (engines/outward.py), and whatever it runs on another computer."""
    program = _program(argv[0])
    if program in ("ssh", "sftp") or outward.held_argv(argv) is not None:
        return True
    if program not in ("psql", "mysql", "mariadb"):
        return False
    said = list(argv[1:])
    from_a_file = any(w == "-f" or w.startswith("--file") for w in said) and program == "psql"
    return from_a_file or any(_CHANGES.search(w) for w in said)


class _Reading:
    def __init__(self, workspace: Path, own: Mapping[str, bytes]) -> None:
        self.given = Path(os.path.abspath(workspace))
        self.root = workspace.resolve()
        self.own = own
        self.pins: dict[str, str] = {}
        self.shown = 0
        self.read: set[tuple[str, Path]] = set()
        self.network = False
        self.extra: list[Path] = []  # folders of the workspace that an editable install puts on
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

    def script(self, path: Path, search: Path | None = None) -> None:
        """A file of the folder that is run or loaded: pinned, and followed. `search`: where its
        imports by full name are looked up, which is the folder of the script that was started."""
        data = self.pin(path)
        name = path.relative_to(self.root).as_posix()
        search = search or path.parent
        if (name, search) in self.read:
            return
        self.read.add((name, search))
        self.follow(name, data, path.parent, search)

    def follow(
        self, name: str, data: bytes, folder: Path | None, search: Path | None = None
    ) -> None:
        """`folder`: None for a file of the piece, which runs from a folder of its own."""
        end = PurePosixPath(name).suffix.lower()
        if end in _BATCH:
            raise NotPinnable(f"{name} is a shell script: what it runs cannot be told.")
        if data.startswith(b"#!") and b"python" in data.split(b"\n", 1)[0]:
            end = ".py"
        elif data.startswith(b"#!") and end not in _JS_ENDS:
            raise NotPinnable(f"{name} starts another program, and what it runs cannot be told.")
        if end in (".py", ".pyw"):
            search = search or folder
            if search is not None:
                self.shadows(search)
            self.python(name, data, folder, search)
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
                self.module(name, folder, folder)

    def module(self, name: str, base: Path, search: Path) -> None:
        """Pin what `import name` finds from `base`, in Python's order: a package, then a module,
        then a folder with no `__init__.py`."""
        at = base
        parts = name.split(".")
        for number, part in enumerate(parts):
            if not part.isidentifier():
                return
            package = self.find(at, part)
            if package is not None and not package.is_dir():
                package = None
            init = self.find(package, "__init__.py") if package else None
            if init:
                self.script(init, search)
            else:
                if self.file_module(at, part, search):
                    return  # a module has nothing below it
            if package is None:
                return
            if number == len(parts) - 1 and (main := self.find(package, "__main__.py")):
                self.script(main, search)
            at = package

    def file_module(self, at: Path, part: str, search: Path) -> bool:
        found = False
        for end in (".py", ".pyw", ".pyc"):
            if module := self.find(at, part + end):
                self.script(module, search)
                found = True
        built = [*at.glob(f"{part}.pyd"), *at.glob(f"{part}.*.pyd")]
        built += [*at.glob(f"{part}.so"), *at.glob(f"{part}.*.so")]
        for one in sorted(built):
            if real := self.find(at, one.name):
                self.pin(real)
                found = True
        return found

    def python(self, name: str, data: bytes, folder: Path | None, search: Path | None) -> None:
        try:
            tree = ast.parse(data)
        except (SyntaxError, ValueError) as error:
            raise NotPinnable(f"{name} cannot be read as Python.") from error

        def untold(what: str) -> NotPinnable:
            return NotPinnable(f"{name} uses {what}, so what it runs cannot be told.")

        # `import os as o` is `os` all the same.
        named_as = {
            alias.asname or alias.name: alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }

        def processes() -> NotPinnable:
            return NotPinnable(
                f"{name} starts other processes (`multiprocessing`, `ProcessPoolExecutor`),"
                " which a saved script may not."
            )

        def imports(module: str, names: Iterable[str]) -> None:
            top = module.split(".")[0]
            if top == "multiprocessing" or "ProcessPoolExecutor" in names:
                raise processes()
            self.network = self.network or top in _NETWORK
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
                    for at in [*([search] if search else []), *self.extra]:
                        self.module(alias.name, at, at)
            elif isinstance(node, ast.ImportFrom):
                named = [a.name for a in node.names]
                module = node.module or ""
                if not node.level:
                    imports(module, named)
                if not node.level:
                    for at in self.extra:
                        for one in [module, *(f"{module}.{n}" for n in named)]:
                            self.module(one, at, at)
                if folder is None or search is None:
                    continue
                base = search
                if node.level:
                    base = folder
                    for _ in range(node.level - 1):
                        base = base.parent
                    if init := self.find(base, "__init__.py"):
                        self.script(init, search)
                if module:
                    self.module(module, base, search)
                for one in named:
                    self.module(f"{module}.{one}" if module else one, base, search)
            elif isinstance(node, ast.Name) and node.id in _LOADER_NAMES:
                raise untold(f"`{node.id}`")
            elif isinstance(node, ast.Attribute):
                owner = node.value.id if isinstance(node.value, ast.Name) else ""
                owner = named_as.get(owner, owner)
                if owner == "os" and _OS_RUNS.fullmatch(node.attr):
                    raise untold(f"`os.{node.attr}`")
                if owner == "sys" and node.attr in _SYS_LOADS:
                    raise untold(f"`sys.{node.attr}`")
                if node.attr == "ProcessPoolExecutor":
                    raise processes()
                if node.attr.startswith("create_subprocess_"):
                    raise untold(f"`{node.attr}`")

    def javascript(self, name: str, data: bytes, folder: Path | None) -> None:
        text = data.decode("utf-8", "replace")
        self.network = self.network or bool(_JS_NETWORK.search(text))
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
        fetches = program == "git" and {"fetch", "pull", "clone"} & set(rest)
        self.network = self.network or program in ("curl", "wget") or bool(fetches)
        if own(argv[0], self.own) is None:
            self.executable(argv[0])
        started = argv[0].lower().endswith((".py", ".pyw"))
        if started and not _PYTHON.fullmatch(program):
            raise NotPinnable(f"Start {program} with python, so that it can be watched as it runs.")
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
        call = python_call(["python", *rest])
        if call is None:
            raise NotPinnable("Python is given no script, so what it runs cannot be told.")
        options, mode, target, _ = call
        for part in options:
            if not _PYTHON_OPTION.fullmatch(part):
                raise NotPinnable(f"What `python {part}` runs cannot be told.")
        if mode == "code":
            self.shadows(self.root)
            self.python("the code after -c", target.encode(), self.root, self.root)
        elif mode == "module":
            self.python_module(target)
        else:
            self.argument(target, python=True)

    def python_module(self, module: str) -> None:
        top = module.split(".")[0]
        if top.lower() in _LAUNCHERS:
            raise NotPinnable(f"What `python -m {top}` runs cannot be told from the command.")
        local = self.find(self.root, top) is not None or self.find(self.root, top + ".py")
        self.shadows(self.root)
        if local:
            self.module(module, self.root, self.root)
            path = module.replace(".", "/")
            if not {f"{path}.py", f"{path}/__main__.py"} & set(self.pins):
                raise NotPinnable(f"`python -m {module}` cannot be resolved in the folder.")
        elif top not in sys.stdlib_module_names:
            raise NotPinnable(f"It cannot be told where `python -m {module}` comes from.")

    def argument(self, part: str, *, python: bool = False) -> None:
        if name := own(part, self.own):
            if python and not name.lower().endswith((".py", ".pyw")):
                self.python(name, self.own[name], None, None)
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
            self.python(found.name, self.pin(found), found.parent, found.parent)
        else:
            self.script(found)


def python_call(argv: Sequence[str]) -> tuple[list[str], str, str, list[str]] | None:
    """The options of Python, how it is started ("file", "module" or "code"), with what, and the
    script's own arguments. None: this is not Python with something to run."""
    if not _PYTHON.fullmatch(_program(argv[0])):
        return None
    options: list[str] = []
    rest = list(argv[1:])
    while rest:
        part = rest.pop(0)
        if part in ("-c", "-m") and rest:
            return options, "code" if part == "-c" else "module", rest[0], rest[1:]
        if part in ("-X", "-W") and rest:
            options += [part, rest.pop(0)]
        elif part.startswith("-"):
            options.append(part)
        else:
            return options, "file", part, rest
    return None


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


def _editable(root: Path, steps: Sequence[Sequence[str]]) -> list[Path]:
    """The folders of the workspace that an editable install of a step's Python imports from. Read
    from its `.pth` files and finders: nothing is run."""
    found: set[Path] = set()
    for argv in steps:
        if not _PYTHON.fullmatch(_program(argv[0])):
            continue
        named = root / argv[0] if Path(argv[0]).name != argv[0] else None
        program = named or Path(shutil.which(argv[0]) or argv[0])
        for base in (program.parent, program.parent.parent):
            sites = [base / "Lib" / "site-packages", *base.glob("lib/python*/site-packages")]
            for site in (s for s in sites if s.is_dir()):
                for path in _put_on_the_path(site):
                    real = path.resolve()
                    inside = real == root or root in real.parents
                    if inside and "site-packages" not in real.parts and real.is_dir():
                        found.add(real)
    return sorted(found)


def _put_on_the_path(site: Path) -> Iterator[Path]:
    for file in site.glob("*.pth"):
        for line in file.read_text("utf-8", errors="replace").splitlines():
            if line.strip() and not line.startswith(("#", "import ", "import\t")):
                yield site / line.strip()
    for file in site.glob("__editable___*_finder.py"):  # setuptools: name to folder of a package
        try:
            tree = ast.parse(file.read_bytes())
        except (SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for value in node.values:
                    if isinstance(value, ast.Constant) and isinstance(value.value, str):
                        yield Path(value.value).parent


def _read(workspace: Path, steps: Sequence[Sequence[str]], own: Mapping[str, bytes]) -> _Reading:
    reading = _Reading(workspace, own)
    try:
        reading.extra = _editable(reading.root, steps)
        for name, data in own.items():
            if name != "SKILL.md":
                reading.follow(name, data, None)
        for argv in steps:
            reading.command(argv)
    except OSError as error:
        raise NotPinnable(f"A file it runs cannot be read: {error}.") from error
    return reading


def pins(
    workspace: Path, steps: Sequence[Sequence[str]], own: Mapping[str, bytes]
) -> dict[str, str]:
    """The files of the folder that decide what `steps` do, with their digests. `own`: the files of
    the piece, which its own digest covers. Raises `NotPinnable`."""
    return _read(workspace, steps, own).pins


def uses_network(workspace: Path, steps: Sequence[Sequence[str]], own: Mapping[str, bytes]) -> bool:
    """Whether the commands or what they load are seen to use the network."""
    return _read(workspace, steps, own).network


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
