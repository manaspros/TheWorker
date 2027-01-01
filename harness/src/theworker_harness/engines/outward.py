"""Which commands do what cannot be undone: they push, publish, send, deploy or drop (docs/UNDO.md).

It reads a command line as a shell would, as far as that is needed to see which programs are
started with which words, and knows a list of those. It protects from mistakes and not from an
attacker: a script that does one of these, a variable that holds the program's name, or a program
that is not on the list gets through.
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import re
import shlex
import tomllib
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from itertools import pairwise
from typing import Literal

from ..home import Home

Shell = Literal["bash", "powershell", "cmd"]
_DEPTH = 6


@dataclass(frozen=True)
class Hit:
    why: str  # what it does, in words for the person
    never: bool = False  # no yes can be given: it is the person's own command


@dataclass(frozen=True)
class Settings:
    enabled: bool = True
    every_run: bool = False  # else only runs with full access
    patterns: tuple[str, ...] = ()  # more commands, such as "terraform *"

    def applies(self, access: str) -> bool:
        return self.enabled and (self.every_run or access == "full")


def settings(home: Home) -> Settings:
    """`[hold]` in config.toml. What cannot be read counts as the default."""
    try:
        table = tomllib.loads(home.config_file.read_text("utf-8-sig")).get("hold", {})
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return Settings()
    if not isinstance(table, dict):
        return Settings()
    patterns = table.get("patterns")
    return Settings(
        table.get("enabled") is not False,
        table.get("every_run") is True,
        tuple(p for p in patterns if isinstance(p, str)) if isinstance(patterns, list) else (),
    )


# --- Reading a command line -----------------------------------------------------------------------


@dataclass
class _Command:
    words: list[str] = field(default_factory=list)
    bodies: list[str] = field(default_factory=list)  # here-documents it reads
    piped: str = ""  # the words of the commands before it in the pipe


class _Reader:
    """Splits a line into commands. Substitutions in it are commands too."""

    def __init__(self, text: str, shell: Shell) -> None:
        self.text = text
        self.shell = shell
        self.at = 0
        self.found: list[_Command] = []
        self.inner: list[str] = []  # the texts of `$(…)` and backticks

    def read(self) -> list[_Command]:
        command, word, started = _Command(), "", False
        heredocs: list[tuple[str, _Command]] = []
        skip_next = here = False
        text, n = self.text, len(self.text)
        escape = {"bash": "\\", "powershell": "`", "cmd": "^"}[self.shell]

        def end_word() -> None:
            nonlocal word, started, skip_next, here
            if started:
                if here:  # `<<< 'text'` gives the program that text to read
                    command.bodies.append(word)
                    here = False
                elif skip_next:
                    skip_next = False
                else:
                    command.words.append(word)
            word, started = "", False

        def end_command(*, pipe: bool = False) -> None:
            nonlocal command
            end_word()
            before = ""
            if command.words or command.bodies:
                self.found.append(command)
                if pipe:
                    before = f"{command.piped} {' '.join(command.words)}".strip()
            command = _Command(piped=before)

        while self.at < n:
            char = text[self.at]
            two = text[self.at : self.at + 2]
            if (
                self.shell == "powershell"
                and two in ("@'", '@"')
                and text[self.at + 2 :][:1]
                in (
                    "\n",
                    "\r",
                )
            ):
                end = text.find("\n" + two[1] + "@", self.at + 2)
                end = n if end < 0 else end
                word += text[self.at + 2 : end].lstrip("\r\n")
                started = True
                self.at = end + 3
            elif char == escape and self.at + 1 < n:
                if text[self.at + 1] not in "\r\n":
                    word += text[self.at + 1]
                    started = True
                self.at += 2
                if two.endswith("\r") and text[self.at : self.at + 1] == "\n":
                    self.at += 1
            elif char == "'" and self.shell != "cmd":
                end = text.find("'", self.at + 1)
                end = n if end < 0 else end
                word += text[self.at + 1 : end]
                started = True
                self.at = end + 1
            elif char == '"':
                word += self._double(escape)
                started = True
            elif two == "$(" or (char == "`" and self.shell == "bash"):
                word += self._substitution()
                started = True
            elif char == "#" and not started and self.shell != "cmd":
                end = text.find("\n", self.at)
                self.at = n if end < 0 else end
            elif two == "<<" and self.shell == "bash" and text[self.at : self.at + 3] != "<<<":
                end_word()
                match = re.compile(r"<<-?[ \t]*(['\"]?)\\?([\w.-]+)\1").match(text, self.at)
                if match:
                    heredocs.append((match.group(2), command))
                    self.at = match.end()
                else:
                    self.at += 2
            elif self.shell == "bash" and text.startswith("<<<", self.at):
                end_word()
                here = True
                self.at += 3
            elif char in "<>":
                if word.isdigit():
                    word, started = "", False
                end_word()
                self.at += 1
                while self.at < n and text[self.at] in "<>&|":
                    self.at += 1
                skip_next = True
            elif char == "\n":
                end_command()
                self.at += 1
                for mark, owner in heredocs:
                    owner.bodies.append(self._body(mark))
                heredocs = []
            elif char in " \t\r":
                end_word()
                self.at += 1
            elif char == "|" and two != "||":
                end_command(pipe=True)
                self.at += 2 if two == "|&" else 1
            elif char == "&" and self.shell == "powershell" and two != "&&":
                if command.words or started:
                    end_command()
                self.at += 1  # `& "program"` starts it
            elif char in ";&|()":
                end_command()
                self.at += 2 if two in ("&&", "||", ";;") else 1
            elif (
                char in "{}"
                and not started
                and (
                    self.shell == "powershell"
                    or text[self.at + 1 : self.at + 2] in ("", " ", "\n", ";")
                )
            ) or (char == "}" and self.shell == "powershell"):
                end_command()
                self.at += 1
            else:
                word += char
                started = True
                self.at += 1
        end_command()
        for inner in self.inner:
            self.found += _Reader(inner, self.shell).read()
        return self.found

    def _double(self, escape: str) -> str:
        text, n = self.text, len(self.text)
        self.at += 1
        said = ""
        while self.at < n and text[self.at] != '"':
            char = text[self.at]
            following = text[self.at + 1 : self.at + 2]
            if char == escape and following and (self.shell != "bash" or following in '"\\$`\n'):
                said += "" if following == "\n" else following
                self.at += 2
            elif text[self.at : self.at + 2] == "$(" or (char == "`" and self.shell == "bash"):
                said += self._substitution()
            else:
                said += char
                self.at += 1
        self.at += 1
        return said

    def _substitution(self) -> str:
        text, n = self.text, len(self.text)
        if text[self.at] == "`":
            end = text.find("`", self.at + 1)
            end = n if end < 0 else end
            self.inner.append(text[self.at + 1 : end])
            self.at = end + 1
            return "$()"
        start = self.at + 2
        depth, at, quote = 1, start, ""
        heredoc = re.compile(r"<<-?[ \t]*(['\"]?)\\?([\w.-]+)\1")
        while at < n and depth:
            char = text[at]
            if quote:
                if char == quote:
                    quote = ""
                elif char == "\\" and quote == '"':
                    at += 1
            elif match := heredoc.match(text, at):
                closing = rf"\n[ \t]*{re.escape(match.group(2))}[ \t]*(?=\n|\)|$)"
                found_end = re.compile(closing).search(text, match.end())
                at = n if found_end is None else found_end.end()
                continue
            elif char in "'\"":
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            at += 1
        self.inner.append(text[start : at - 1 if not depth else at])
        self.at = at
        return "$()"

    def _body(self, mark: str) -> str:
        lines = []
        while self.at < len(self.text):
            end = self.text.find("\n", self.at)
            end = len(self.text) if end < 0 else end
            line = self.text[self.at : end]
            self.at = end + 1
            if line.strip() == mark:
                break
            lines.append(line)
        return "\n".join(lines)


# --- What it starts -------------------------------------------------------------------------------

_ASSIGN = re.compile(r"[A-Za-z_]\w*\+?=")
_PS_ASSIGN = re.compile(r"\$[\w:{}.]+")
_KEYWORDS = {"if", "then", "elif", "else", "do", "while", "until", "!", "time", "coproc", "return"}
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish", "ash"}
_POWERSHELLS = {"powershell", "pwsh"}
_ENDINGS = (".exe", ".cmd", ".bat", ".com", ".ps1")
_VERSION = re.compile(r"(?<=[\w-])@(latest|next|beta|canary|[\d^~][\w.-]*)$")  # `vercel@latest`
_GIT_TAKES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
# Programs that start the program named after their own options: their options that take a word.
_WRAPPERS: dict[str, set[str]] = {
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-r", "-t", "-U", "-D"},
    "doas": {"-u", "-a", "-C"},
    "nohup": set(),
    "nice": {"-n"},
    "ionice": {"-c", "-n", "-p"},
    "setsid": set(),
    "stdbuf": {"-i", "-o", "-e"},
    "command": set(),
    "builtin": set(),
    "exec": {"-a"},
    "xargs": {"-I", "-n", "-P", "-d", "-E", "-L", "-s", "-a"},
    "env": {"-u", "-C", "--unset", "--chdir"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "watch": {"-n", "-d"},
    "call": set(),
    "corepack": set(),
    "busybox": set(),
    "winpty": set(),
    "parallel": {"-j", "-n"},
    "npx": {"-p", "--package", "-c"},
    "bunx": set(),
    "uvx": {"--from", "--with", "--python", "-p"},
}
# The same with a word first: `uv run`, `poetry run`.
_RUNNERS: dict[str, tuple[set[str], set[str]]] = {
    "uv": ({"run"}, {"--with", "--python", "-p", "--project", "--directory", "--env-file"}),
    "poetry": ({"run"}, {"-C", "--directory", "-P"}),
    "pipenv": ({"run"}, set()),
    "pipx": ({"run"}, {"--spec", "--python"}),
    "pdm": ({"run"}, {"-p"}),
    "hatch": ({"run"}, {"-e"}),
    "bundle": ({"exec"}, set()),
    "pnpm": ({"dlx", "exec"}, {"-C", "--dir", "--filter", "-F"}),
    "yarn": ({"dlx", "exec"}, {"--cwd"}),
    "npm": ({"exec", "x"}, {"--prefix", "-w", "--workspace"}),
    "bun": ({"x"}, {"--cwd"}),
    "conda": ({"run"}, {"-n", "--name", "-p", "--prefix"}),
    "mise": ({"exec", "x"}, set()),
}
_TOOLS_BY_NAME = {"vercel", "netlify", "firebase", "wrangler", "serverless", "sst", "cdk", "prisma"}


def _program(word: str) -> str:
    name = word.replace("\\", "/").rstrip("/").rpartition("/")[2].lower()
    name = _VERSION.sub("", name)
    for ending in _ENDINGS:
        if name.endswith(ending) and len(name) > len(ending):
            return name.removesuffix(ending)
    return name


def _after_options(words: Sequence[str], takes: set[str]) -> list[str]:
    """What follows the options."""
    at = 0
    while at < len(words):
        word = words[at]
        if word == "--":
            return list(words[at + 1 :])
        if not word.startswith("-") or word == "-":
            break
        at += 2 if word in takes else 1
    return list(words[at:])


def _first_words(words: Sequence[str], takes: Collection[str] = ()) -> list[str]:
    """The words that are no options, with the words that options take left out."""
    found, at = [], 0
    while at < len(words):
        if words[at].startswith("-") and words[at] != "-":
            at += 2 if words[at] in takes else 1
            continue
        found.append(words[at])
        at += 1
    return found


class _Look:
    def __init__(self, patterns: Sequence[str], there: bool = False) -> None:
        self.there = there  # on another computer, where "localhost" is not this one
        self.patterns = patterns

    def line(self, text: str, shell: Shell, depth: int = 0) -> Hit | None:
        if depth > _DEPTH:
            return Hit("it is nested too deeply to be read")
        for command in _Reader(text, shell).read():
            if hit := self.command(command, shell, depth):
                return hit
        return None

    def command(self, command: _Command, shell: Shell, depth: int) -> Hit | None:
        words = list(command.words)
        while words:
            if _ASSIGN.match(words[0]) or words[0] in _KEYWORDS:
                words.pop(0)
                continue
            assigns = len(words) > 2 and words[1] in ("=", "+=")
            if shell == "powershell" and assigns and _PS_ASSIGN.fullmatch(words[0]):
                words = words[2:]
                continue
            program = _program(words[0])
            rest = words[1:]
            if program in _WRAPPERS:
                if program == "command" and rest[:1] in (["-v"], ["-V"]):
                    return None
                if program == "env":
                    for at, word in enumerate(rest):
                        if word in ("-S", "--split-string") and at + 1 < len(rest):
                            return self.line(" ".join(rest[at + 1 :]), "bash", depth + 1)
                words = _after_options(rest, _WRAPPERS[program])
                if program == "timeout":
                    words = words[1:]  # how long
                continue
            if program in _RUNNERS:
                verbs, takes = _RUNNERS[program]
                after = _after_options(rest, takes)
                if program == "uv" and after[:2] == ["tool", "run"]:
                    words = _after_options(after[2:], takes | {"--from"})
                    continue
                if after and after[0] in verbs:
                    words = _after_options(after[1:], takes)
                    continue
                if after and after[0] in _TOOLS_BY_NAME:
                    words = after
                    continue
            if re.fullmatch(r"python[\d.]*w?|py", program):
                if "-m" in rest and rest.index("-m") + 1 < len(rest):
                    module = rest[rest.index("-m") + 1]
                    words = [module, *rest[rest.index("-m") + 2 :]]
                    if module.startswith("theworker_harness"):
                        words[0] = "worker"
                    continue
                if script := next((w for w in rest if w.endswith("manage.py")), None):
                    words = ["manage.py", *rest[rest.index(script) + 1 :]]
                    program, rest = "manage.py", words[1:]
                if "upload" in rest and any(_program(w) == "setup.py" for w in rest):
                    return Hit(_PUBLISH)
            return self._started(program, rest, command, shell, depth)
        return None

    def _started(
        self, program: str, rest: list[str], command: _Command, shell: Shell, depth: int
    ) -> Hit | None:
        again = depth + 1
        if program in _SHELLS:
            for at, word in enumerate(rest):
                if re.fullmatch(r"-[a-z]*c[a-z]*", word) and at + 1 < len(rest):
                    return self.line(rest[at + 1], "bash", again)
            echoed = re.match(r"(?:echo|printf)\s+(?:-\w+\s+)*(.*)", command.piped, re.DOTALL)
            for text in [*command.bodies, *([echoed.group(1)] if echoed else [])]:
                if hit := self.line(text, "bash", again):
                    return hit
        elif program == "git" and (hit := self._alias(rest, command, shell, again)):
            return hit
        elif program == "trap" and rest:
            return self.line(rest[0], "bash", again)
        elif program in ("su", "runuser", "script") and "-c" in rest[:-1]:
            return self.line(rest[rest.index("-c") + 1], "bash", again)
        elif program in _POWERSHELLS:
            return self._powershell(program, rest, again)
        elif program == "cmd":
            for at, word in enumerate(rest):
                if word.lower() in ("/c", "/k", "//c"):
                    return self.line(" ".join(rest[at + 1 :]), "cmd", again)
        elif program in ("eval", "iex", "invoke-expression"):
            said = " ".join(w for w in rest if w.lower() != "-command")
            return self.line(said, shell, again)
        elif program == "wsl":
            return self.line(shlex.join(_after_options(rest, {"-d", "-u"})), "bash", again)
        elif program == "find":
            for at, word in enumerate(rest):
                if word in ("-exec", "-execdir", "-ok", "-okdir"):
                    end = next(
                        (i for i in range(at + 1, len(rest)) if rest[i] in (";", "+")), len(rest)
                    )
                    found = self.command(_Command(rest[at + 1 : end]), shell, again)
                    if found is not None:
                        return found
        elif program == "ssh":
            there = _after_options(rest, {"-i", "-p", "-o", "-l", "-F", "-J", "-L", "-R"})[1:]
            if there:
                return _Look(self.patterns, there=True).line(" ".join(there), "bash", again)
        elif program in ("start-process", "saps", "start"):
            parts = _started_by(rest)
            return self.command(_Command(parts), shell, again) if parts else None
        line = " ".join([program, *rest])
        if any(fnmatchcase(line, pattern) for pattern in self.patterns):
            return Hit("it matches a pattern under [hold] in your settings")
        return _rule(program, rest, command, shell, self.there)

    def _alias(self, rest: list[str], command: _Command, shell: Shell, depth: int) -> Hit | None:
        """`git -c alias.p=push p`: what the alias stands for is what runs."""
        aliases = {}
        for option, value in pairwise(rest):
            if option == "-c" and value.startswith("alias."):
                name, _, means = value.removeprefix("alias.").partition("=")
                aliases[name] = means
        after = _after_options(rest, _GIT_TAKES)
        if not after or after[0] not in aliases or depth > _DEPTH:
            return None
        means = aliases[after[0]]
        if means.startswith("!"):
            return self.line(" ".join([means[1:], *after[1:]]), "bash", depth)
        return self._started("git", [*means.split(), *after[1:]], command, shell, depth)

    def _powershell(self, program: str, rest: list[str], depth: int) -> Hit | None:
        at = 0
        while at < len(rest):
            word = rest[at]
            flag = word.lower().lstrip("/-")
            if not word.startswith(("-", "/")):
                if program == "powershell":  # the old one takes a bare command
                    return self.line(" ".join(rest[at:]), "powershell", depth)
                return None
            if flag and "command".startswith(flag):
                return self.line(" ".join(rest[at + 1 :]), "powershell", depth)
            if flag and ("encodedcommand".startswith(flag) or flag == "ec") and at + 1 < len(rest):
                try:
                    said = base64.b64decode(rest[at + 1]).decode("utf-16-le")
                except (binascii.Error, UnicodeDecodeError, ValueError):
                    return Hit("it runs an encoded command that cannot be read")
                return self.line(said, "powershell", depth)
            takes = flag in ("ep", "wd") or any(n.startswith(flag) for n in _POWERSHELL_TAKES)
            at += 2 if flag and takes else 1
        return None


_POWERSHELL_TAKES = (
    "executionpolicy",
    "windowstyle",
    "workingdirectory",
    "inputformat",
    "outputformat",
    "version",
    "configurationname",
)


def _started_by(rest: Sequence[str]) -> list[str]:
    """The program and words of `Start-Process`. Its arguments may be one text or a list."""
    program, arguments, at = "", [], 0
    while at < len(rest):
        word = rest[at]
        lower = word.lower()
        if lower in ("-filepath", "-argumentlist", "-args"):
            at += 1
        elif lower in ("-workingdirectory", "-verb", "-windowstyle", "-credential"):
            at += 2
        elif (word.startswith("-") and not program) or lower in ("-wait", "/wait", "-nonewwindow"):
            at += 1
        else:
            if program:
                arguments += [part for part in re.split(r"[,\s]+", word) if part]
            else:
                program = word
            at += 1
    return [program, *arguments] if program else []


# --- The list -------------------------------------------------------------------------------------

_SEND = "it sends mail"
_COMMITS = "it sends commits to another repository"
_PAGE_PORT = 8765  # of `worker up`, unless another is given
_FILES = "it sends or changes files on another computer"
_DEPLOY = "it changes what runs on another computer"
_PUBLISH = "it publishes a package or an image"
_DROP = "it deletes data in a database"
_HTTP = "it sends data to another computer"
_SQL = re.compile(
    r"\bdrop\s+(table|database|schema|collection|user|role|index|view)\b|\btruncate\s+(table\s+)?\w"
    r"|\bdropDatabase\b|\.drop\(\s*\)|\bflush(all|db)\b",
    re.IGNORECASE,
)
# Not sqlite3 or duckdb: their data is a file here.
_DATABASES = {"psql", "mysql", "mariadb", "sqlcmd", "clickhouse-client", "cockroach"}
_DATABASES |= {"mongosh", "mongo", "bq", "invoke-sqlcmd"}
# Program -> words that start what cannot be undone, and what that is.
_VERBS: dict[str, tuple[set[str], str]] = {
    "twine": ({"upload"}, _PUBLISH),
    "lerna": ({"publish"}, _PUBLISH),
    "changeset": ({"publish"}, _PUBLISH),
    "poetry": ({"publish"}, _PUBLISH),
    "uv": ({"publish"}, _PUBLISH),
    "flit": ({"publish"}, _PUBLISH),
    "hatch": ({"publish"}, _PUBLISH),
    "pdm": ({"publish"}, _PUBLISH),
    "cargo": ({"publish", "yank", "owner"}, _PUBLISH),
    "gem": ({"push", "yank"}, _PUBLISH),
    "vsce": ({"publish", "unpublish"}, _PUBLISH),
    "netlify": ({"deploy"}, _DEPLOY),
    "firebase": ({"deploy", "functions:delete", "database:remove", "firestore:delete"}, _DEPLOY),
    "fly": ({"deploy", "destroy"}, _DEPLOY),
    "flyctl": ({"deploy", "destroy"}, _DEPLOY),
    "serverless": ({"deploy", "remove"}, _DEPLOY),
    "sls": ({"deploy", "remove"}, _DEPLOY),
    "sst": ({"deploy", "remove"}, _DEPLOY),
    "cdk": ({"deploy", "destroy"}, _DEPLOY),
    "terraform": ({"apply", "destroy"}, _DEPLOY),
    "tofu": ({"apply", "destroy"}, _DEPLOY),
    "pulumi": ({"up", "destroy"}, _DEPLOY),
    "railway": ({"up", "deploy"}, _DEPLOY),
    "amplify": ({"publish", "push"}, _DEPLOY),
}
_MAIL = {"mail", "mailx", "sendmail", "msmtp", "mutt", "neomutt", "swaks", "send-mailmessage"}
_MAIL |= {"send-mgusermail"}


def _rule(
    program: str, rest: list[str], command: _Command, shell: Shell, there: bool
) -> Hit | None:
    words = _first_words(rest)
    verb = words[0] if words else ""
    options = {w.partition("=")[0] for w in rest if w.startswith("-")}
    asks = ("--help", "--version")
    # Not when it is what an option is given, as in `--body '--help'`.
    if any(w in asks and not (n and rest[n - 1].startswith("-")) for n, w in enumerate(rest)):
        return None
    dry = "--dry-run" in options
    if program == "worker":
        words = _first_words(rest, {"--home"})
        if words and words[0] in ("approve", "deny", "undo", "redo", "forget", "up", "web"):
            return Hit("only the person may run this command", never=True)
        return None
    if program == "git":
        return _git(rest)
    if program in ("gh", "glab"):
        return _github(rest)
    if program in _MAIL:
        reads = program in ("mail", "mailx") and not (words or command.piped or command.bodies)
        return None if reads else Hit(_SEND)
    if program in ("scp", "rsync", "rclone"):
        return _copy(program, rest, words, dry)
    if program == "jj":
        return Hit(_COMMITS) if words[:2] == ["git", "push"] and not dry else None
    if program == "hg":
        return Hit(_COMMITS) if verb == "push" else None
    if program == "svn":
        return Hit(_COMMITS) if verb == "commit" else None
    if program == "hub" and verb in ("pull-request", "release", "create", "fork", "delete"):
        return Hit("it changes what others see on the code host")
    if program == "hub":
        return _git(rest)
    if program == "semantic-release":
        return None if dry or "-d" in rest else Hit(_PUBLISH)
    if program == "goreleaser":
        skipped = "--snapshot" in options or "--skip=publish" in rest
        return Hit(_PUBLISH) if verb == "release" and not skipped else None
    if program in _DATABASES or program in ("dropdb", "dropuser", "redis-cli", "mysqladmin"):
        return _database(program, rest, command, there)
    if there and program in ("sqlite3", "duckdb"):  # a file there is not one of this folder
        return _database(program, rest, command, there)
    if program in ("curl", "wget", "http", "https", "xh"):
        return _web(program, rest, shell, there)
    if program in ("invoke-webrequest", "invoke-restmethod", "iwr", "irm"):
        return _powershell_web(rest, there)
    if program in ("npm", "pnpm", "yarn", "bun"):
        words = _first_words(rest, {"--filter", "-F", "-C", "--dir", "--cwd", "-w", "--workspace"})
        if words[:1] in (["npm"], ["workspace"]):  # yarn npm publish, yarn workspace x publish
            words = words[1:] if words[0] == "npm" else words[2:]
        if words and words[0] in ("publish", "unpublish", "deprecate") and not dry:
            return Hit(_PUBLISH)
        return None
    if program in _VERBS:
        verbs, why = _VERBS[program]
        if program == "pulumi" or program in ("terraform", "tofu"):
            words = _first_words(rest)
        return Hit(why) if words and words[0] in verbs and not dry else None
    if program == "vercel":
        if dry or verb not in ("", "deploy", "remove", "rm", "promote", "rollback", "alias", "env"):
            # A word that is a folder to deploy looks like a path.
            return Hit(_DEPLOY) if re.search(r"^\.|[\\/]", verb) else None
        if verb == "env" and words[1:2] not in (["add"], ["rm"]):
            return None
        return Hit(_DEPLOY)
    if program == "wrangler":
        pairs = words[:2]
        gone = verb in ("deploy", "publish", "delete") or pairs == ["pages", "deploy"]
        return Hit(_DEPLOY) if gone and not dry else None
    if program in ("kubectl", "oc"):
        words = _first_words(rest, {"-n", "--namespace", "--context", "--kubeconfig", "-f"})
        changes = {"apply", "delete", "create", "replace", "patch", "scale", "rollout", "set"}
        changes |= {"drain", "edit"}
        read = words[:2] in (["rollout", "status"], ["rollout", "history"])
        if words and words[0] in changes and not dry and not read:
            return Hit(_DEPLOY)
        return None
    if program == "helm":
        if words[:1] and words[0] in ("push",):
            return Hit(_PUBLISH)
        releases = ("install", "upgrade", "uninstall", "rollback", "delete")
        return Hit(_DEPLOY) if verb in releases and not dry else None
    if program in ("docker", "podman", "nerdctl"):
        words = _first_words(rest, {"--context", "-H", "--host", "--config", "-f", "-t"})
        pushed = words[:1] == ["push"] or words[:2] in (["image", "push"], ["compose", "push"])
        if pushed or (("--push" in options) and "build" in words):
            return Hit(_PUBLISH)
        return None
    if program == "dotnet":
        if words[:2] == ["nuget", "push"]:
            return Hit(_PUBLISH)
        return Hit(_DROP) if words[:3] == ["ef", "database", "drop"] else None
    if program == "nuget":
        return Hit(_PUBLISH) if verb in ("push", "delete") else None
    if program in ("mvn", "mvnw", "gradle", "gradlew"):
        goals = [w for w in words if w in ("deploy", "release:perform") or "publish" in w.lower()]
        return Hit(_PUBLISH) if goals and not dry and "ToMavenLocal" not in goals[0] else None
    if program == "ansible-playbook":
        return (
            None if options & {"--check", "-C", "--syntax-check", "--list-tasks"} else Hit(_DEPLOY)
        )
    if program in ("gcloud", "az"):
        cloud = {"deploy", "delete", "up", "create", "destroy"}
        if program == "gcloud":
            cloud = {"deploy", "delete"}
        return Hit(_DEPLOY) if set(words[:5]) & cloud and not dry else None
    if program == "aws":
        return _aws(rest)
    if program == "heroku":
        risky = ("apps:destroy", "releases:rollback", "container:release", "pg:reset")
        return Hit(_DEPLOY) if verb in risky or (verb.startswith("ps:") and verb != "ps:") else None
    if program == "supabase":
        remote = words[:2] in (["db", "push"], ["functions", "deploy"], ["functions", "delete"])
        remote = remote or (words[:2] == ["db", "reset"] and "--linked" in options)
        return Hit(_DEPLOY) if remote and not dry else None
    if program == "prisma":
        if words[:2] == ["migrate", "reset"] or options & {"--force-reset", "--accept-data-loss"}:
            return Hit(_DROP)
        return Hit(_DEPLOY) if words[:2] == ["migrate", "deploy"] else None
    if program in ("rails", "rake", "manage.py"):
        wipes = {"db:drop", "db:reset", "db:purge", "flush", "reset_db"}
        return Hit(_DROP) if set(words) & wipes else None
    return None


def _copy(program: str, rest: list[str], words: list[str], dry: bool) -> Hit | None:
    """A copy to another computer: where it goes is the last word."""
    if dry or (program != "scp" and "-n" in rest) or not words:
        return None
    if program == "rclone":
        changes = ("copy", "sync", "move", "copyto", "moveto", "purge", "delete", "deletefile")
        there = words[-1]
        remote = ":" in there and not re.match(r"[A-Za-z]:[\\/]", there)
        return Hit(_FILES) if words[0] in changes and remote else None
    return Hit(_FILES) if re.match(r"rsync://|[^/\\:]{2,}:", words[-1]) else None


def _git(rest: list[str]) -> Hit | None:
    after = _after_options(rest, _GIT_TAKES)
    if not after:
        return None
    verb, args = after[0], after[1:]
    if verb in ("subtree", "lfs", "svn") and args[:1] in (["push"], ["dcommit"]):
        verb, args = "push", args[1:]
    if verb == "send-email":
        return Hit(_SEND) if "--dry-run" not in args else None
    if verb != "push" or "--help" in args or "-h" in args:
        return None
    options = args[: args.index("--")] if "--" in args else args
    if any(a == "--dry-run" or re.fullmatch(r"-[a-zA-Z46]*n[a-zA-Z46]*", a) for a in options):
        return None
    return Hit(_COMMITS)


def _github(rest: list[str]) -> Hit | None:
    words = _first_words(rest, {"-R", "--repo", "--hostname"})
    if not words:
        return None
    group, verb = words[0], words[1] if len(words) > 1 else ""
    risky = {
        "pr": {"create", "merge", "close", "comment", "review", "edit", "ready", "reopen"},
        "mr": {"create", "merge", "close", "note", "approve", "update"},
        "release": {"create", "delete", "upload", "edit", "delete-asset"},
        "repo": {"create", "delete", "rename", "edit", "archive", "fork", "sync"},
        "label": {"create", "delete", "edit", "clone"},
        "issue": {"create", "comment", "close", "edit", "delete", "reopen", "transfer"},
        "gist": {"create", "delete", "edit"},
        "workflow": {"run", "enable", "disable"},
        "run": {"rerun", "cancel", "delete"},
        "secret": {"set", "delete", "remove"},
        "variable": {"set", "delete"},
    }
    if verb in risky.get(group, ()):
        return Hit("it changes what others see on the code host")
    if group != "api":
        return None
    method = _value(rest, ("-X", "--method"))
    fields = any(a.startswith(("-f", "-F", "--field", "--raw-field", "--input")) for a in rest)
    if verb == "graphql":
        return Hit(_HTTP) if any(re.search(r"\bmutation\b", a) for a in rest) else None
    method = (method or ("POST" if fields else "GET")).upper()
    return Hit(_HTTP) if method not in ("GET", "HEAD") else None


def _value(rest: Sequence[str], names: tuple[str, ...]) -> str | None:
    """What an option is given: `-X POST`, `-XPOST` or `--method=POST`."""
    for at, word in enumerate(rest):
        for name in names:
            if word == name:
                return rest[at + 1] if at + 1 < len(rest) else None
            if word.startswith(name + "="):
                return word.partition("=")[2]
            if len(name) == 2 and word.startswith(name) and len(word) > 2:
                return word[2:]
    return None


def _local(urls: Sequence[str]) -> bool:
    """Whether every address is this computer: nothing leaves it."""
    if not urls:
        return False
    for url in urls:
        host = re.sub(r"^[a-zA-Z][\w+.-]*://", "", url).split("/")[0].rpartition("@")[2]
        host = host[1:].partition("]")[0] if host.startswith("[") else host.partition(":")[0]
        if host == "localhost":
            continue
        try:
            address = ipaddress.ip_address(host)
            if not (address.is_loopback or address.is_unspecified):
                return False
        except ValueError:
            return False
    return True


def _urls(rest: Sequence[str]) -> list[str]:
    return [
        w
        for w in rest
        if re.match(r"https?://|localhost[:/]|127\.|\[::1\]", w) and not w.startswith("-")
    ]


_CURL_TAKES = set("oHuAebcDwKmxCEFPQrTXYyzdU")


def _web(program: str, rest: list[str], shell: Shell, there: bool) -> Hit | None:
    sends, method, get = False, "", False
    if program == "wget":
        sends = any(w.startswith(("--post-data", "--post-file", "--body-")) for w in rest)
        method = _value(rest, ("--method",)) or ""
    elif program == "curl":
        at = 0
        while at < len(rest):
            word = rest[at]
            following = rest[at + 1] if at + 1 < len(rest) else ""
            if word.startswith("--"):
                name, eq, value = word.partition("=")
                if name.startswith(("--data", "--form")) or name in ("--json", "--upload-file"):
                    sends = True
                if name == "--request":
                    method = value if eq else following
                get = get or name == "--get"
            elif word.startswith("-") and len(word) > 1:
                for n, letter in enumerate(word[1:], start=1):
                    sends = sends or letter in "dFT"
                    get = get or letter == "G"
                    if letter in _CURL_TAKES:
                        if letter == "X":
                            method = word[n + 1 :] or following
                        if not word[n + 1 :]:
                            at += 1
                        break
            at += 1
        if shell == "powershell" and (hit := _powershell_web(rest, there)):
            return hit  # there, `curl` may be PowerShell's own
    else:
        words = _first_words(rest)
        if words and words[0].upper() in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"):
            method, words = words[0].upper(), words[1:]
        sends = not method and any(re.match(r"[\w.-]+(:=|=)(?!=)", w) for w in words[1:])
    changes = method.upper() in ("POST", "PUT", "PATCH", "DELETE")
    if not (changes or (sends and not get)):
        return None
    return _sent_to(_urls(rest), there)


def _sent_to(urls: list[str], there: bool) -> Hit | None:
    """A request that sends something. To this computer nothing leaves it. The page of TheWorker
    is the exception: there it would answer for the person."""
    if there or not _local(urls):
        return Hit(_HTTP)
    asks = [url for url in urls if re.search(r"/api/(approvals|undo)\b", url)]
    if any(f":{_PAGE_PORT}/" in url for url in asks):
        return Hit("only the person may answer for themselves on the page", never=True)
    # Another port may be the page too, or any app of the person's: they are asked.
    return Hit("it could answer for you on a page on this computer") if asks else None


def _powershell_web(rest: list[str], there: bool) -> Hit | None:
    sends, method = False, ""
    for at, word in enumerate(rest):
        if not word.startswith("-"):
            continue
        name, colon, value = word[1:].partition(":")
        name = name.lower()
        given = value if colon else (rest[at + 1] if at + 1 < len(rest) else "")
        if name in ("body", "infile", "form"):
            sends = True
        elif len(name) >= 3 and ("method".startswith(name) or "custommethod".startswith(name)):
            method = given
    changes = method.lower() in ("post", "put", "patch", "delete", "merge")
    if not (changes or sends):
        return None
    return _sent_to(_urls(rest), there)


def _database(program: str, rest: list[str], command: _Command, there: bool) -> Hit | None:
    host = _value(rest, ("-h", "--host", "-S"))
    if host in ("localhost", "127.0.0.1", "::1") and not there:
        return None
    if program in ("dropdb", "dropuser"):
        return Hit(_DROP)
    words = [w.lower() for w in _first_words(rest, {"-h", "-p", "-n", "-a", "-u", "-P"})]
    if program == "mysqladmin":
        return Hit(_DROP) if "drop" in words else None
    if program == "redis-cli":
        return Hit(_DROP) if {"flushall", "flushdb"} & set(words) else None
    said = " ".join([*rest, *command.bodies, command.piped])
    return Hit(_DROP) if _SQL.search(said) else None


def _aws(rest: list[str]) -> Hit | None:
    takes = {"--profile", "--region", "--output", "--endpoint-url", "--query"}
    words = _first_words(rest, takes)
    if len(words) < 2 or "--dryrun" in rest or "--dry-run" in rest:
        return None
    service, verb = words[0], words[1]
    if service == "s3":
        if verb in ("rm", "rb") or (verb == "mv" and len(words) > 2):
            return Hit(_DEPLOY) if any(w.startswith("s3://") for w in words[2:]) else None
        uploads = verb in ("cp", "sync") and words[-1].startswith("s3://")
        return Hit(_HTTP) if uploads else None
    risky = ("delete", "terminate", "publish", "send-", "deploy", "update-", "create-stack", "put-")
    return Hit(_DEPLOY) if verb.startswith(risky) else None


# --- Asking ---------------------------------------------------------------------------------------


def held(command: str, shell: Shell = "bash", patterns: Sequence[str] = ()) -> Hit | None:
    """What a shell line would do that cannot be undone, or None."""
    try:
        return _Look(patterns).line(command, shell)
    except RecursionError:
        return Hit("it is nested too deeply to be read")


def held_argv(argv: Sequence[str], patterns: Sequence[str] = ()) -> Hit | None:
    """The same for a program that is started without a shell."""
    return _Look(patterns).command(_Command(list(argv)), "bash", 0)
