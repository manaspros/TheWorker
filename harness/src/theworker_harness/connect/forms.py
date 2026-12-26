"""What a command line starts, as far as the line itself can say it.

A command is called fixed only in the forms that are known here: a package that was installed at one
version, an image with its digest, or a runtime such as node or python with a file, a module or code
that it is given. Every other form is not known, and then it needs the second yes. A form that is
missing here costs a person one more click. One that is wrong here lets a program change unseen.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from . import packages
from .packages import Package, plain

SECRET_NAME = re.compile(
    r"key|token|secret|pass|pwd|auth|credential|bearer|signature|(^|[-_])(pat|sig|jwt|pin|otp)"
    r"($|[-_])",
    re.IGNORECASE,
)
# They start other programs, or fetch some. What stands behind one of them decides what runs.
_LAUNCHERS = {
    *("npx", "npm", "pnpm", "pnpx", "yarn", "bun", "bunx", "corepack", "uv", "uvx", "pipx", "pip"),
    *("deno", "go", "cargo", "docker", "podman", "nerdctl", "wsl", "nix", "nix-shell", "mise"),
    *("asdf", "volta", "fnm", "nvm", "conda", "mamba", "micromamba", "poetry", "pdm", "hatch"),
    *("rye", "make", "just", "task", "env", "sudo", "doas", "nohup", "time", "timeout", "start"),
    *("cmd", "sh", "bash", "zsh", "fish", "dash", "pwsh", "powershell", "wscript", "cscript"),
    *("mshta", "rundll32", "regsvr32", "msiexec", "ssh", "xargs", "find", "tsx", "ts-node"),
}
_SHELLS = {"sh", "bash", "zsh", "dash"}
_PYTHONS = re.compile(r"python[\d.]*w?|pyw?")
_NODES = {"node", "nodejs"}
_SCRIPTS = {"ruby", "php", "perl"}  # only in the form `ruby file`
# Options of a runtime that change nothing about what is run.
_HARMLESS = {
    "python": re.compile(
        r"-[uBEsSOqvbPdxI]{1,8}|-\d(\.\d+)?(-\d+)?|-W[a-z]+"
        r"|-X(utf8|dev|importtime|faulthandler|tracemalloc|no_debug_ranges|frozen_modules)(=\w+)?"
    ),
    "node": re.compile(
        r"--no-(warnings|deprecation)|--(enable-source-maps|trace-(warnings|deprecation|uncaught)"
        r"|(max-old-space-size|stack-size|max-semi-space-size)=\d+|use-(system|openssl|bundled)-ca"
        r"|input-type=\w+|experimental-(strip-types|transform-types|default-type=\w+|vm-modules"
        r"|json-modules|wasm-modules|fetch|websocket|sqlite|require-module|detect-module"
        r"|import-meta-resolve)|(unhandled-rejections|disable-warning|dns-result-order)=\w+)"
    ),
    "java": re.compile(r"-Xm[xsn]\d+[kmgKMG]?|-Xss\d+[kmgKMG]?|-Dfile\.encoding=[\w-]+|-server"),
}
_BRINGS = {  # of a runtime: a file that is run too, or that sets such options
    *("--import", "--require", "-r", "--loader", "--experimental-loader", "--env-file"),
    *("--env-file-if-exists",),
}
_CODE = {"python": {"-c"}, "node": {"-e", "--eval", "-p", "--print", "-pe"}}
# Of any program: what stands behind one of these may be run, so it is always shown.
_MAY_RUN = {
    *("-c", "--command", "-command", "/c", "--eval", "--exec", "--code", "--script", "--import"),
    *("--require", "--entrypoint", "--mount", "--volume", "-v", "--shell", "--init", "--plugin"),
}


# In a name: its value is started, whatever else the name says, such as in --password-command.
_STARTS = {
    *("command", "cmd", "exec", "execute", "helper", "program", "script", "hook", "shell"),
    *("askpass", "launcher", "entrypoint", "eval", "run"),
}
# Files of node and Python that are package managers. They fetch what they start.
_MANAGERS = {
    *("npm", "npx", "pnpm", "pnpx", "yarn", "yarnpkg", "corepack", "bun", "bunx", "tsx", "ts-node"),
    *("pip", "pipx", "uv", "uvx", "poetry", "pdm", "hatch", "jbang"),
}


@dataclass(frozen=True)
class Brought:
    """A part that is run and does not stand in the line itself."""

    kind: Literal["script", "module", "file"]
    name: str
    runtime: str


@dataclass(frozen=True)
class Form:
    known: bool  # what it starts is fixed by the line and by the files it brings
    package: Package | None = None
    own: int = 0  # from here on the words go to the program itself; all words if nobody can say
    why: str = ""  # why it is not known, in a sentence
    brings: tuple[Brought, ...] = ()
    code: frozenset[int] = frozenset()  # words that are code
    values: frozenset[int] = frozenset()  # words such as NAME=value in front of the image


def look(words: Sequence[str]) -> Form:
    form = _look(words)
    if form.package is None and form.known:
        for part in form.brings:
            if manager := manager_of(part.name):
                return replace(form, known=False, why=WHY_A_MANAGER.format(manager))
    return form


WHY_A_MANAGER = (
    "This starts {0}, which fetches what it runs again at each start. Write it with the name of the"
    " program, such as npx or uvx, and this app can keep it at one version."
)


def manager_of(name: str) -> str | None:
    """npx-cli.js, yarn-4.1.0.cjs and pnpm.cjs are package managers, by whatever they are run."""
    last = re.split(r"[\\/]", name)[-1].lower()
    first = re.split(r"[-.]", last)[0]
    return next((m for m in (last, first, last.partition(".")[0]) if m in _MANAGERS), None)


def _look(words: Sequence[str]) -> Form:
    runner = plain(words[0]) if words else ""
    package = packages.of(words)
    if package is not None:
        return Form(
            known=package.exact,
            package=package,
            own=len(words) - len(package.args),
            why=packages.why_loose(package) or "",
            values=frozenset(package.values),
        )
    if _PYTHONS.fullmatch(runner):
        return _runtime("python", words)
    if runner in _NODES:
        return _runtime("node", words)
    if runner == "java" and "-jar" in words:
        return _jar(words)
    if runner in _SCRIPTS | _SHELLS and len(words) > 1 and not words[1].startswith("-"):
        return Form(True, own=2, brings=(Brought("script", words[1], runner),))
    if runner == "dotnet" and len(words) > 1 and words[1].lower().endswith(".dll"):
        return Form(True, own=2, brings=(Brought("script", words[1], runner),))
    if runner in _LAUNCHERS | _SCRIPTS or runner in ("java", "dotnet"):
        return Form(
            False,
            own=len(words),
            why=f"{runner} can start other programs in this way, and fetch them again each time."
            " So this app cannot say what will run tomorrow.",
        )
    return Form(
        False,
        own=1,
        why="This app does not know this program. If it is one that starts others or fetches them,"
        " another one can run tomorrow. Only its own file is checked.",
    )


def is_runtime(program: str) -> bool:
    """Whether it only runs another file. An update of it is not another service, so its path is
    enough, and the file itself is not watched."""
    name = plain(program)
    if _PYTHONS.fullmatch(name) or name in _NODES | _SCRIPTS | _LAUNCHERS:
        return True
    return name in ("java", "dotnet")


def _runtime(kind: Literal["python", "node"], words: Sequence[str]) -> Form:
    brings: list[Brought] = []
    at = 1

    def unknown(what: str) -> Form:
        return Form(
            False,
            own=len(words),
            why=f"This app does not know what {what[:60]!r} does here, so it cannot say what will"
            " run tomorrow.",
        )

    while at < len(words):
        word = words[at]
        option, equals, value = word.partition("=")
        if word in _CODE[kind]:
            code = frozenset({at + 1} & set(range(len(words))))
            return Form(True, own=at + 2, brings=tuple(brings), code=code)
        if equals and option in _CODE[kind]:
            return Form(True, own=at + 1, brings=tuple(brings), code=frozenset({at}))
        if option in _BRINGS:
            if not equals:
                at += 1
                value = words[at] if at < len(words) else ""
            if not is_path(value):
                return unknown(option)
            brings.append(Brought("file", value, kind))
        elif kind == "python" and word == "-m" and at + 1 < len(words):
            name = words[at + 1]
            if not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", name) or any(
                re.fullmatch(r"-\w*[IP]\w*", w) for w in words[1:at]
            ):
                return unknown(f"-m {name}")
            brings.append(Brought("module", name, kind))
            return Form(True, own=at + 2, brings=tuple(brings))
        elif not word.startswith("-"):
            brings.append(Brought("script", word, kind))
            return Form(True, own=at + 1, brings=tuple(brings))
        elif not _HARMLESS[kind].fullmatch(word):
            return unknown(option)
        at += 1
    return unknown(words[0])


def _jar(words: Sequence[str]) -> Form:
    at = words.index("-jar")
    if at + 1 < len(words) and all(_HARMLESS["java"].fullmatch(w) for w in words[1:at]):
        return Form(True, own=at + 2, brings=(Brought("script", words[at + 1], "java"),))
    return Form(False, own=len(words), why="This app does not know the options of java in this.")


def words_of(name: str) -> list[str]:
    """--auth-command, AUTH_COMMAND and authCommand are auth and command."""
    apart = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    return [w for w in re.split(r"[^A-Za-z0-9]+", apart.lower()) if w]


def runs(name: str) -> bool:
    """Whether what stands behind this name is started, as the name says itself."""
    return any(w in _STARTS or w.endswith(("command", "cmd")) for w in words_of(name))


def is_path(text: str) -> bool:
    return bool(re.match(r"[A-Za-z]:[\\/]|\.{0,2}[\\/]|~[\\/]", text))


def far(text: str) -> bool:
    """A place on another computer. On Windows only to look at one signs in there."""
    return bool(re.match(r"[\\/]{2}", text))


def may_hide(form: Form, words: Sequence[str], at: int, pos: int) -> bool:
    """Whether a name may stand in place of a value here: `pos` characters into word `at`. Only
    where the value cannot be a program, code, an option, a file or a folder."""
    if at == 0 or at in form.code:
        return False
    before = words[at][:pos]
    if at in form.values:
        return pos >= value_start(form, words[at], at) > 0
    if words[at].startswith("-") and not re.search(r"[=:]", before):
        return False  # part of an option
    option = option_of(words, at)
    if option.lower() in _MAY_RUN or runs(option):
        return False
    if at >= form.own:
        return True
    # Nobody can say here which words are the program's own, so the name has to say it.
    return unclear(form) and bool(SECRET_NAME.search(option))


def unclear(form: Form) -> bool:
    """Whether nobody can say here which word is the program and which are its arguments."""
    return not form.known and (form.package is None or form.package.kind == "other")


def value_start(form: Form, word: str, at: int) -> int:
    """Where in a word the value begins: behind NAME= in front of an image, or behind --option=."""
    if at in form.values:
        prefix = re.match(r"(--env=|-e=)?+[^=]*=", word)
        return prefix.end() if prefix else 0
    return word.find("=") + 1 if word.startswith("-") else 0


def option_of(words: Sequence[str], at: int) -> str:
    """The option that this word belongs to, such as --api-key, or nothing."""
    if words[at].startswith("-"):
        return words[at].partition("=")[0]
    before = words[at - 1] if at else ""
    return before if before.startswith("-") and "=" not in before else ""
