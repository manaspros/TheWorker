"""What the log says was done: the steps of the tools, and what their commands were.

Engines name their tools differently, and wrap commands in a shell. Here they become one kind of
step, and each command says how much its exit code tells.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

Outcome = Literal["pass", "fail", "refused", "unknown"]

_SHELL = re.compile(
    r"""^\s*["']?[^"'\s]*?(?:bash|zsh|sh|pwsh|powershell|cmd)(?:\.exe)?["']?"""
    r"""(?:\s+-(?:NoProfile|NoLogo|l))*\s+(?:-l?c|-Command|/c)\s+(.+)$""",
    re.IGNORECASE | re.DOTALL,
)
_QUOTES = re.compile(r""""(?:[^"\\]|\\.)*"|'[^']*'""")
_JOIN = re.compile(r"(\|\||&&|\||;|\n|(?<![>&])&(?![>&]))")
_WRAPPER = re.compile(
    r"^(?:(?:\w+=\S*|env|time|nohup|sudo|command|exec)\s+|timeout\s+\S+\s+"
    r"|(?:uv|poetry|pipenv|pdm|rye|hatch)\s+run\s+(?:(?:--with|--python|--extra|--group)\s+\S+\s+"
    r"|--?[\w-]+\s+)*|(?:npx|bunx)\s+(?:--?[\w-]+\s+)*|(?:pnpm|yarn)\s+(?:exec|dlx)\s+"
    r"|bundle\s+exec\s+|(?:python3?|py)(?:\.exe)?\s+(?:-[IBuX]\s+)*-m\s+"
    r"|(?:\.[/\\])?(?:node_modules[/\\]\.bin|\.venv[/\\](?:bin|Scripts))[/\\])"
)
_NPM = r"(?:npm|pnpm|yarn|bun)(?:\s+(?:--prefix|-C|--filter)\s+\S+)?\s+(?:run\s+)?"
_KINDS: dict[str, str] = {
    "tests": rf"(?:pytest|py\.test|unittest|vitest|jest|mocha|rspec|phpunit|ctest|tox|nox)\b"
    rf"|{_NPM}test[\w:-]*|(?:go|cargo|dotnet|mix|deno|make|just|mvn|gradle|\./gradlew)\s+"
    r"(?:[\w:-]+\s+)*?test\b|node\s+(?:--[\w-]+\s+)*--test\b",
    "lint": rf"ruff\s+(?:check\b|(?!format|--version)[\w./])|ruff$|(?:eslint|flake8|pylint)\b"
    rf"|golangci-lint|cargo\s+clippy|biome\s+(?:lint|check)|{_NPM}lint[\w:-]*",
    "typecheck": rf"(?:mypy|pyright|tsc|vue-tsc)\b|cargo\s+check|{_NPM}(?:type-?check|tsc)[\w:-]*",
    "build": rf"{_NPM}build[\w:-]*|(?:cargo|go|dotnet|gradle|\./gradlew|docker|uv|vite|make)\s+"
    r"(?:build|all)\b|make$|mvn\s+(?:\S+\s+)*?(?:package|compile|install)\b|build\b|tsc\s+(?:-b|--build)",
    "commit": r"git(?:\s+-[Cc]\s+\S+)*\s+commit\b",
    "push": r"git(?:\s+-[Cc]\s+\S+)*\s+push\b",
    "pr": r"gh\s+pr\s+create\b|glab\s+mr\s+create\b|hub\s+pull-request\b",
    "install": r"(?:pip3?|uv\s+pip|uv|poetry|pdm|npm|pnpm|yarn|bun|cargo|apt(?:-get)?|brew|gem|go"
    r"|winget|choco)\s+(?:-\S+\s+)*(?:install|add|i|get|ci|sync)\b",
    "deploy": rf"(?:vercel)(?:$|\s+(?:deploy\b|--))|(?:netlify|flyctl|fly|wrangler|firebase|serverless)"  # noqa: E501
    rf"\s+(?:deploy|publish)\b|kubectl\s+apply\b|helm\s+(?:upgrade|install)\b|terraform\s+apply\b"
    rf"|{_NPM}deploy[\w:-]*|(?:make|just)\s+deploy\b|gh\s+workflow\s+run\b|(?:\./)?deploy(?:\.sh)?\b",
}
_NOTHING_RUN = re.compile(r"(?:--version|--help|\s-h\b|--collect-only|--dry-run|--co\b)")
_REFUSED = re.compile(
    r"^(?:This command requires approval|Refused:|Permission to use \S+|Claude requested permissions"  # noqa: E501
    r"|The user doesn't want to proceed)|haven't granted it",
)
_DID_NOT_RUN = re.compile(
    r"Exit code (?:12[4-7]|[45])\b|command not found|is not recognized|No module named"
    r"|no tests ran|collected 0 items|timed out|No tests found|Missing script",
    re.IGNORECASE,
)
_REMOVES = re.compile(r"^(?:rm|del|rmdir|erase|unlink|Remove-Item|git\s+rm)\b", re.IGNORECASE)
_MOVES = re.compile(r"^(?:mv|move|ren|rename|Move-Item|Rename-Item|git\s+mv)\b", re.IGNORECASE)

# Commands that cannot make a failed test, build or deed come out well. Anything not here may have.
_HARMLESS = re.compile(
    r"(?:ls|dir|cat|head|tail|less|grep|rg|wc|pwd|echo|printf|which|where|type|stat|file|tree|du"
    r"|df|date|whoami|sort|uniq|cut|jq|true|sleep|diff|findstr|Get-Content|Get-ChildItem"
    r"|Select-String|find(?!.*\s-(?:delete|exec))|sed\s+-n|git\s+(?:status|diff|log|show|rev-parse"
    r"|ls-files|blame|add|commit|push|branch$|remote\s+-v)|mypy|pyright"
    r"|ruff\s+check(?!.*--(?:fix|unsafe)))(?![\w-])"
)
_REDIRECT = re.compile(r"(?<![0-9&=-])>(?!&|\s*/dev/null|\s*\$null|\s*NUL\b)", re.IGNORECASE)
_READ_TOOLS = {"read", "glob", "grep", "ls", "notebookread", "todowrite", "toolsearch"}
_READ_TOOLS |= {"websearch", "webfetch", "read_file", "list_dir", "search"}
PROSE = (".md", ".txt", ".rst")

_WRITE_TOOLS = {"write", "write_file", "create_file"}
_EDIT_TOOLS = {"edit", "multiedit", "edit_file", "notebookedit", "str_replace_editor"}
_COMMAND_TOOLS = {"bash", "powershell", "command_execution", "run_command", "shell"}


@dataclass(frozen=True)
class Step:
    """One thing a tool did. `ok` is None if no result was stored."""

    kind: str  # command, create, write, delete, call, other
    name: str
    ok: bool | None = None
    output: str = ""
    command: str = ""
    path: str = ""
    run_id: str = ""

    @property
    def cut(self) -> bool:
        return self.output.endswith(" ...") and len(self.output) >= 2_000

    @property
    def shown(self) -> str:
        return (self.command or f"{self.name} {self.path}".strip())[:200]

    @property
    def refused(self) -> bool:
        return self.ok is False and bool(_REFUSED.search(self.output.lstrip()))


def from_events(rows: Iterable[tuple[str, str, Mapping[str, Any]]]) -> list[Step]:
    """Steps from (run id, type, data) of `tool_started` and `tool_finished`, oldest first."""
    ended: dict[tuple[str, str], Mapping[str, Any]] = {}
    started: list[tuple[str, Mapping[str, Any]]] = []
    for run_id, type_, data in rows:
        if type_ == "tool_started":
            started.append((run_id, data))
        elif type_ == "tool_finished":
            ended[run_id, str(data.get("id"))] = data
    steps: list[Step] = []
    for run_id, data in started:
        end = ended.get((run_id, str(data.get("id"))))
        given = data.get("input")
        steps += _steps(
            run_id,
            str(data.get("name", "")),
            given if isinstance(given, Mapping) else {},
            None if end is None else bool(end.get("ok")),
            "" if end is None else str(end.get("output", "")),
        )
    return steps


def _steps(
    run_id: str, name: str, given: Mapping[str, Any], ok: bool | None, output: str
) -> list[Step]:
    low = name.lower()
    common: dict[str, Any] = {"name": name, "ok": ok, "output": output, "run_id": run_id}
    if low in _COMMAND_TOOLS:
        argv = given.get("argv")
        command = " ".join(map(str, argv)) if isinstance(argv, list) else given.get("command")
        command = unwrap(str(command or ""))
        where = given.get("cwd") or given.get("workdir")
        if isinstance(where, str) and where:
            command = f'cd "{where}" && {command}'
        return [Step("command", command=command, **common)]
    path = str(given.get("file_path") or given.get("notebook_path") or given.get("path") or "")
    if low in _WRITE_TOOLS:
        created = output.lower().startswith(("file created", "created "))
        return [Step("create" if created else "write", path=path, **common)]
    if low in _EDIT_TOOLS:
        return [Step("write", path=path, **common)]
    if low == "file_change":
        changes = given.get("changes")
        found = [c for c in changes if isinstance(c, Mapping)] if isinstance(changes, list) else []
        kinds = {"add": "create", "delete": "delete"}
        return [
            Step(kinds.get(str(c.get("kind")), "write"), path=str(c.get("path", "")), **common)
            for c in found
        ]
    if "__" in name and not name.startswith("mcp__worker__"):
        return [Step("call", **common)]
    return [Step("other", path=path, **common)]


def unwrap(command: str) -> str:
    """Without the shell that an engine put around it."""
    for _ in range(3):
        match = _SHELL.match(command)
        if not match:
            break
        inner = match[1].strip()
        if len(inner) > 1 and inner[0] == inner[-1] and inner[0] in "\"'":
            inner = inner[1:-1]
        command = inner
    return command.strip()[:4_000]


@dataclass(frozen=True)
class Part:
    """One program of a command line. `last` and `joins` say what the exit code is about."""

    text: str  # without wrappers such as `uv run`
    last: bool
    all_and: bool  # every joint of the line is `&&`
    alone: bool  # the only program, apart from `cd`


def parts(command: str) -> list[Part]:
    held: list[str] = []

    def hold(match: re.Match[str]) -> str:
        held.append(match[0])
        return f"\x00{len(held) - 1}\x00"

    pieces = _JOIN.split(_QUOTES.sub(hold, command.replace("\\\n", " ")))
    texts = [p.strip() for p in pieces[::2]]
    joins = [j for j, t in zip(pieces[1::2], texts[1:], strict=False) if t]
    texts = [t for t in texts if t]
    real = [t for t in texts if not re.match(r"(?:cd|pushd|set|export|source|\.)\s", t + " ")]
    found = []
    for text in real:
        bare = re.sub(r"\x00(\d+)\x00", lambda m: held[int(m[1])], text)
        while (match := _WRAPPER.match(bare)) and match.end():
            bare = bare[match.end() :]
        found.append(
            Part(
                bare.strip(),
                last=text == texts[-1],
                all_and=all(j == "&&" for j in joins),
                alone=len(real) == 1,
            )
        )
    return found


def of_kind(step: Step, kind: str) -> Part | None:
    """The part of a command step that does this kind of thing."""
    if step.kind != "command":
        return None
    for part in parts(step.command):
        if re.match(rf"(?:{_KINDS[kind]})(?![\w-])", part.text) and not _NOTHING_RUN.search(
            part.text
        ):
            return part
    return None


_CD = re.compile(
    r"(?:^|[;&|(\n])\s*(?:cd|pushd|chdir|Set-Location|sl)\s+(?:/d\s+)?(\"[^\"]*\"|'[^']*'|[^\s;&|)]+)",
    re.IGNORECASE,
)
_AWAY = re.compile(
    r"(?:^|\s|=)(?:\.\.(?:[/\\\s]|$)|~)|\s(?:-C|--prefix|--cwd|--directory|--rootdir|--manifest-path)\b"
)
# What may follow a program and still leave it run on everything here.
_ALL_OF_IT = re.compile(
    r"-q|-v+|-x|-s|--quiet|--verbose|--tb=\w+|--maxfail=\d+|-n|\d+|auto|--color(?:=\w+)?|--ci"
    r"|--no-cov|--cov(?:=src|=\.)?|--strict\S*|--noEmit|--noemit|--pretty|--workspace|--all"
    r"|--all-targets|--all-features|--no-fix|--max-warnings(?:=\d+)?|--output-format=\w+|--|\d?>&\d"
    r"|\.|\./\.\.\.|(?:\./)?(?:src|tests?)/?"
)
_PROGRAM = {"check", "run", "test", "build", "lint", "typecheck", "type-check", "clippy", "all"}
_PROGRAM |= {"pytest", "tsc", "mypy", "vitest", "jest", "ruff"}


def elsewhere(steps: Sequence[Step], at: int, folder: Path | None) -> bool:
    """Whether the command of this step may have been about another place than the run's folder:
    after a `cd` to somewhere else, by it or by an earlier command of its run, or by its paths."""
    home = os.path.normcase(os.path.abspath(folder)) if folder else None
    step = steps[at]
    for before in steps[: at + 1]:
        if before.kind != "command" or before.run_id != step.run_id:
            continue
        for match in _CD.finditer(before.command):
            target = match[1].strip("\"'")
            if target in (".", "./"):
                continue
            if home is None or os.path.normcase(os.path.abspath(target)) != home:
                return True
            if not os.path.isabs(target):
                return True
    return bool(_AWAY.search(_CD.sub(" ", step.command)))


def whole(part: Part) -> bool:
    """Whether the program ran on all of its folder: no single file, selection or other path."""
    words = part.text.split()[1:]
    while words and words[0] in _PROGRAM:
        words = words[1:]
    return all(_ALL_OF_IT.fullmatch(word) for word in words)


def removes(step: Step) -> bool:
    return step.kind == "command" and any(_REMOVES.match(p.text) for p in parts(step.command))


def moves(step: Step) -> bool:
    return step.kind == "command" and any(_MOVES.match(p.text) for p in parts(step.command))


def harmless(step: Step) -> bool:
    """Whether nothing that was found wrong before this step can have been put right by it."""
    if step.refused or (step.kind == "other" and step.name.lower() in _READ_TOOLS):
        return True
    if step.kind in ("write", "create", "delete"):
        return step.path.lower().endswith(PROSE)
    if step.kind != "command":
        return False
    bare = _QUOTES.sub('""', step.command)
    if _REDIRECT.search(bare) or "$(" in bare or "`" in bare:
        return False
    return all(_HARMLESS.match(part.text) for part in parts(step.command))


# A test runner makes no file and no commit, unless it is told to write or says that it did.
_RUNNER = re.compile(
    r"(?:pytest|py\.test|unittest|vitest|jest|mocha|rspec|phpunit|ctest|go\s+test|cargo\s+test"
    r"|(?:npm|pnpm|yarn)\s+(?:run\s+)?test)(?![\w:-])(?!.*(?:\s-u\b|--update|--snapshot-update))"
)


def makes_nothing(step: Step, path: str = "") -> bool:
    """Whether this step cannot have made, changed or removed `path`, or a commit."""
    if harmless(step):
        return True
    if step.kind != "command" or _REDIRECT.search(_QUOTES.sub('""', step.command)):
        return False
    name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    if name and name in f"{step.command}\n{step.output}".lower():
        return False
    found = parts(step.command)
    return all(_HARMLESS.match(p.text) or _RUNNER.match(p.text) for p in found)


def outcome(step: Step, part: Part) -> tuple[Outcome, str]:
    """What the exit code and the output say about this part of the command, with why if nothing."""
    if step.refused:
        return "refused", "it was not allowed to run"
    if step.ok is None:
        return "unknown", "the log has no result of it"
    if step.ok:
        if part.last or part.all_and:
            return "pass", ""
        return "unknown", "its exit code was hidden by what follows it"
    if _DID_NOT_RUN.search(step.output):
        return "unknown", "it did not run to an end"
    if part.alone:
        return "fail", ""
    return "unknown", "the line failed, and it is not said which part of it"


def counts(output: str) -> tuple[int | None, int] | None:
    """(passed, failed) from the summary of a test runner. None: there is none."""
    cargo = re.findall(r"test result: \w+\. (\d+) passed; (\d+) failed", output)
    if cargo:
        return sum(int(p) for p, _ in cargo), sum(int(f) for _, f in cargo)
    for body in reversed(re.findall(r"(?m)^(.*\bin [\d.]+ ?s\b.*)$", output)):
        if found := _numbers(body, r"(\d+) (passed|failed|errors?)\b"):
            return found
    for body in reversed(re.findall(r"(?m)^\s*Tests:?\s+(.*)$", output)):
        if found := _numbers(body, r"(\d+) (passed|failed)\b"):
            return found
    if match := re.search(r"Failed:\s*(\d+), Passed:\s*(\d+)", output):
        return int(match[2]), int(match[1])
    if match := re.search(r"(\d+) examples?, (\d+) failures?", output):
        return int(match[1]) - int(match[2]), int(match[2])
    if match := re.search(r"(?m)^Ran (\d+) tests? in", output):
        bad = re.search(r"(?m)^FAILED \((.*)\)", output)
        failed = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", bad[1])) if bad else 0
        return int(match[1]) - failed, failed
    node = re.findall(r"(?m)^# (pass|fail) (\d+)", output)
    if node:
        got = {key: int(n) for key, n in node}
        return got.get("pass", 0), got.get("fail", 0)
    passing = re.search(r"(?m)^\s*(\d+) passing\b", output)
    failing = re.search(r"(?m)^\s*(\d+) failing\b", output)
    if passing or failing:
        return int(passing[1]) if passing else 0, int(failing[1]) if failing else 0
    if re.search(r"(?m)^(?:--- FAIL|FAIL\t)", output):
        return None, 1
    return None


def _numbers(body: str, pattern: str) -> tuple[int, int] | None:
    found = re.findall(pattern, body)
    if not found:
        return None
    passed = sum(int(n) for n, what in found if what == "passed")
    return passed, sum(int(n) for n, what in found if what != "passed")
