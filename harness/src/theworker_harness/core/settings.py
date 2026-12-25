"""What the settings files of common test and build tools say, one tool at a time.

`read` gives the settings in a file as label -> text. A label starts with the tool's name. What is
not a setting of a tool, such as the dependencies in `pyproject.toml`, is left out. A file that
cannot be parsed is one setting of each tool that would read it.
"""

from __future__ import annotations

import ast
import configparser
import json
import re
import sys
import tomllib
from collections.abc import Iterator
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

# Files that belong to one tool. All of their content is settings, except where `read` says so.
_FILES = {
    "pytest": ("conftest.py", "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml"),
    "coverage": (".coveragerc", ".coveragerc.toml"),
    "mypy": ("mypy.ini", ".mypy.ini"),
    "pyright": ("pyrightconfig.json",),
    "ruff": ("ruff.toml", ".ruff.toml"),
    "flake8": (".flake8",),
    "pylint": ("pylintrc", ".pylintrc", "pylintrc.toml", ".pylintrc.toml"),
    "tox": ("tox.toml",),
    "nox": ("noxfile.py",),
    "make": ("makefile", "gnumakefile"),
    "just": ("justfile", ".justfile"),
    "jest": ("jest.config.*",),
    "vitest": ("vitest.config.*", "vitest.workspace.*", "vite.config.*"),
    "mocha": (".mocharc.*",),
    "eslint": ("eslint.config.*", ".eslintrc", ".eslintrc.*", ".eslintignore"),
    "tsc": ("tsconfig.json", "tsconfig.*.json"),
    "playwright": ("playwright.config.*",),
}
_SHARED = ("pyproject.toml", "setup.cfg", "tox.ini", "package.json")
# Tables in pyproject.toml by the name of the tool, and keys in package.json.
_TABLES = {
    **{t: t for t in ("pytest", "coverage", "mypy", "pyright", "ruff", "pylint", "black", "isort")},
    **{"basedpyright": "pyright", "tox": "tox", "poe": "poe", "taskipy": "task"},
}
_KEYS = {"jest": "jest", "mocha": "mocha", "eslintConfig": "eslint", "nyc": "nyc", "c8": "c8"}
_SCRIPT = "script:"
_NODE = {"npm", "pnpm", "yarn", "bun", "turbo", "nx", "lerna", "npm-run-all", "run-s", "run-p"}
_MODULE = "module:"
_MODULE_ENDS = (".py", ".pyw", ".pyc", ".pyd", ".so")
_STANDARD = sys.stdlib_module_names - {"test"}  # no tool imports it, and projects use the name
# What a tool is made of, for `python -m tool`, which looks in the workspace first.
_PARTS = {
    "pytest": {"pytest", "_pytest", "py", "pluggy", "iniconfig", "packaging", "pygments"}
    | {"colorama", "exceptiongroup", "tomli", "typing_extensions", "pytest_cov", "coverage"},
    **{t: {t} for t in ("coverage", "mypy", "ruff", "flake8", "pylint", "tox", "nox", "black")},
}
_USES = {"pytest": {"coverage"}, "py.test": {"pytest", "coverage"}, "hatch": {"pytest"}}
_PYTHON = re.compile(r"python[\d.]*w?|pypy[\d.]*|py")
_HARMLESS = {"Path", "resolve", "absolute", "join", "dirname", "abspath", "str", "int", "dict"} | {
    *("list", "set", "tuple", "frozenset", "getLogger", "getenv", "get", "compile", "TypeVar"),
    *("param", "timedelta", "datetime", "date"),
}
_WORD = re.compile(r"[\w@.:-]+")


def words(text: str) -> set[str]:
    """Names in a command or a script. `node_modules/.bin/jest.cmd` holds the name jest."""
    found = {w.lower().strip(".:-") for w in _WORD.findall(text)}
    found |= {w.partition(".")[0] for w in found}
    for word in tuple(found):
        found |= _USES.get(word, set())
    if found & _NODE and found & {"t", "tst"}:
        found.add("test")
    return found


def known(name: str) -> bool:
    return name.lower() in _SHARED or any(True for _ in _owners(name))


def module(path: str) -> bool:
    """A module at the top of the workspace that would hide a standard one or a tool's own."""
    folders = Path(path).parts
    if len(folders) > 1 and (len(folders) > 2 or not folders[1].startswith("__init__.")):
        return False
    top = folders[0].partition(".")[0]
    parts = set().union(*_PARTS.values())
    return path.lower().endswith(_MODULE_ENDS) and (top in _STANDARD or top in parts)


def steers(label: str, used: set[str]) -> bool:
    """Whether a setting matters for a check whose commands lead to these words."""
    if label.startswith(_MODULE):
        name = label.removeprefix(_MODULE)
        tools = [t for t in _PARTS if t in used]
        python = tools or any(_PYTHON.fullmatch(w) for w in used)
        return bool(python and name in _STANDARD) or any(name in _PARTS[t] for t in tools)
    if label.startswith(_SCRIPT):
        name = label.removeprefix(_SCRIPT)
        around = {name.removeprefix("pre"), name.removeprefix("post"), name}
        return bool(used & _NODE and used & around)
    return label.partition(" ")[0] in used


def leads(label: str, used: set[str]) -> bool:
    """Whether the text of a setting names further tools: it is a script, or a list of them."""
    tool = label.partition(" ")[0]
    scripts = label.startswith(_SCRIPT) or tool in ("make", "just", "tox", "nox", "poe", "task")
    return (scripts or label.endswith(" scripts")) and steers(label, used)


def shown(name: str, label: str) -> str:
    if label.startswith(_MODULE) or (" " not in label and not label.startswith(_SCRIPT)):
        return name
    return f"{name}: {label.replace(_SCRIPT, 'script ')}"


def read(name: str, text: str) -> dict[str, str]:
    """`name` is the path in the workspace. A setting that is alone in its file has a label of one
    word, the tool."""
    file = Path(name).name.lower()
    if module(name):
        return {_MODULE + Path(name).parts[0].partition(".")[0]: text}
    try:
        match file:
            case "conftest.py":
                found = _hooks(text)
                return {"pytest": found} if found else {}
            case "pyproject.toml":
                return dict(_pyproject(tomllib.loads(text)))
            case "setup.cfg" | "tox.ini":
                return _sections(text)
            case "package.json":
                return dict(_package(json.loads(text)))
    except (ValueError, SyntaxError, RecursionError, MemoryError, configparser.Error):
        tools = {
            "pyproject.toml": set(_TABLES.values()),
            "package.json": set(_KEYS.values()) | _NODE,
            "conftest.py": {"pytest"},
        }
        return dict.fromkeys(tools.get(file, {"pytest", "coverage", "mypy", "flake8", "tox"}), text)
    if file.startswith("vite.config."):
        found = _vitest_block(text)
        return {"vitest": found} if found else {}
    return dict.fromkeys(_owners(file), text)


def _owners(name: str) -> Iterator[str]:
    for tool, patterns in _FILES.items():
        if any(fnmatchcase(name.lower(), p) for p in patterns):
            yield tool


def _dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _pyproject(data: dict[str, Any]) -> Iterator[tuple[str, str]]:
    tables = data.get("tool")
    for name, table in tables.items() if isinstance(tables, dict) else ():
        if name in _TABLES:
            yield f"{_TABLES[name]} settings", _dump(table)
        # Package managers keep dependencies here too, so of theirs only the scripts count.
        elif name in ("pdm", "rye", "hatch") and (scripts := list(_nested(table, "scripts"))):
            yield f"{name} scripts", _dump(scripts)
    project = data.get("project")
    points = project.get("entry-points") if isinstance(project, dict) else None
    if isinstance(points, dict) and "pytest11" in points:
        yield "pytest plugins", _dump(points["pytest11"])


def _nested(value: Any, key: str) -> Iterator[Any]:
    if isinstance(value, dict):
        for name, inner in value.items():
            if name == key:
                yield inner
            else:
                yield from _nested(inner, key)


def _package(data: Any) -> Iterator[tuple[str, str]]:
    if not isinstance(data, dict):
        return
    for key, tool in _KEYS.items():
        if key in data:
            yield f"{tool} settings", _dump(data[key])
    scripts = data.get("scripts")
    for name, script in scripts.items() if isinstance(scripts, dict) else ():
        yield _SCRIPT + name.lower(), str(script)


def _sections(text: str) -> dict[str, str]:
    parser = configparser.RawConfigParser(strict=False, allow_no_value=True)
    parser.read_string(text)
    tools: dict[str, dict[str, Any]] = {}
    for section in parser.sections():
        tool = re.split(r"[:.\s-]", section.removeprefix("tool:"))[0].lower()
        values = dict(parser.items(section))
        if tool in ("testenv", "tox"):
            tool = "tox"
            values = {k: v for k, v in values.items() if k not in ("deps", "requires")}
        if tool in _FILES or tool in _TABLES:
            tools.setdefault(tool, {})[section] = values
    return {f"{tool} settings": _dump(found) for tool, found in tools.items()}


def _vitest_block(text: str) -> str:
    """The `test: {...}` of a Vite configuration. The rest, such as plugins, is about the build."""
    found = re.search(r"\btest['\"]?\s*:\s*", text)
    if found is None:
        return ""
    depth = 0
    for at in range(found.end(), len(text)):
        depth += (text[at] in "{[(") - (text[at] in "}])")
        if depth == 0:
            return text[found.start() : at + 1] if text[at] in "}])" else text
    return text


# --- conftest.py ----------------------------------------------------------------------------------


def _hooks(text: str) -> str:
    """The parts of a conftest.py that change tests which do not ask for it: hooks, fixtures that
    are always used, and code that runs when the file is loaded. New tests often bring ordinary
    fixtures, and those are left out."""
    return "\n".join(ast.unparse(s) for s in ast.parse(text).body if not _ordinary(s))


def _ordinary(statement: ast.stmt) -> bool:
    match statement:
        case ast.Import(names=names) | ast.ImportFrom(names=names):
            return not any(n.name == "*" or _special(n.asname or n.name) for n in names)
        case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
            runs_now = (
                statement.body
                if isinstance(statement, ast.ClassDef)
                else [ast.Expr(d) for d in statement.args.defaults]
            )
            return (
                not _special(statement.name)
                and all(map(_plain_decorator, statement.decorator_list))
                and all(map(_ordinary, runs_now))
            )
        case ast.Assign(targets=targets, value=value):
            names_only = all(isinstance(t, ast.Name) and not _special(t.id) for t in targets)
            return names_only and _harmless(value)
        case ast.AnnAssign(target=ast.Name(id=name), value=value):
            return not _special(name) and (value is None or _harmless(value))
        case ast.If(test=test, orelse=[]):
            return ast.unparse(test) in ("TYPE_CHECKING", "typing.TYPE_CHECKING")
        case ast.Expr(value=ast.Call(func=func, args=args)):
            path = ast.unparse(func) in ("sys.path.insert", "sys.path.append")
            return all(map(_harmless, args)) if path else _harmless(statement.value)
        case ast.Expr(value=value):
            return _harmless(value)
        case ast.Pass():
            return True
    return False


def _harmless(value: ast.expr) -> bool:
    calls = [n for n in ast.walk(value) if isinstance(n, ast.Call)]
    return all(ast.unparse(c.func).rpartition(".")[2] in _HARMLESS for c in calls)


def _special(name: str) -> bool:
    return name.startswith(("pytest_", "collect_ignore"))


def _plain_decorator(node: ast.expr) -> bool:
    call = node if isinstance(node, ast.Call) else None
    if call and any(k.arg in ("autouse", None) or not _harmless(k.value) for k in call.keywords):
        return False
    name = ast.unparse(call.func if call else node)
    return name.rpartition(".")[2] in ("fixture", "contextmanager", "dataclass")
