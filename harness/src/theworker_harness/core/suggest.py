"""Agent schedules that keep doing the same thing, and the job that would replace each (HP12).

Code reads the tool steps that the engines recorded and calls no model. Where a step does not say
what was run, it says that it cannot tell, and suggests nothing.
"""

from __future__ import annotations

import json
import re
import shlex
import sqlite3
from dataclasses import dataclass
from typing import Any

from ..home import Home
from ..types import Contract
from . import jobs, schedules

RUNS = 5
# What Claude Code, Codex and the built-in loop call the tools that run a command or write a file.
_COMMANDS = {"Bash", "PowerShell", "command_execution", "run_command"}
_WRITES = {"Write", "Edit", "MultiEdit", "NotebookEdit", "file_change", "write_file", "edit_file"}
_READS = {"Read", "Grep", "Glob", "LS", "read_file", "list_files", "search", "find", "read"}
_READS |= {"outline", "try_checks", "request_done", "propose_next", "schedule"}
# Claude's to-do list: notes to itself, which change nothing of the work.
_READS |= {"TodoWrite", "TodoRead", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet"}
# Commands that only look. An agent often looks first, and a job need not.
_LOOKS = {"ls", "cat", "pwd", "head", "tail", "wc", "dir", "type"}
_LOOKS |= {"get-childitem", "get-content", "get-location"}
_GIT_LOOKS = {"status", "diff", "log", "show"}
# With these git writes a file or runs a program.
_NOT_A_LOOK = ("--output", "--ext-diff", "--textconv")
_MAY_WRITE = re.compile(r"[;&|<>`]|\$\(")
# A backslash before a letter, digit or dot is part of a Windows path, not an escape.
_PATH_BACKSLASH = re.compile(r"('[^']*')|(\\\\)|\\(?=[A-Za-z0-9_.~-])")
# These change the shell for the steps after them, or are words of it and no program.
_SHELL_BUILTINS = frozenset(
    {"cd", "chdir", "sl", "set-location", "pushd", "popd", "push-location", "pop-location"}
    | {"export", "source", ".", "!", "set", "unset", "setx", "set-variable", "set-item", "alias"}
    | {"set-alias", "new-alias", "eval", "exec", "shopt", "umask", "ulimit", "declare", "local"}
)
_SHELL = {"&&", "||", "|", ";", ">", ">>", "<", "&", "2>&1"}
_WRAPPERS = {"bash", "sh", "zsh", "powershell", "pwsh", "powershell.exe", "pwsh.exe"}


@dataclass(frozen=True)
class Suggestion:
    task_id: str
    title: str
    rule: str
    commands: tuple[str, ...]  # empty when no job can be named
    why_not: str  # what keeps it from being one, or ""
    tokens: int | None  # of the runs that were compared
    unreported: int
    contract: Contract


def find(home: Home, owner: str) -> list[Suggestion]:
    """One for each agent schedule whose last proven runs did the same, or nearly."""
    found = []
    conn = home.db.read()
    for schedule in schedules.list_(home, owner):
        if schedule.kind == "job" or schedule.state in ("ended", "proposed"):
            continue
        if one := _look(conn, schedule):
            found.append(one)
    return found


def _look(conn: sqlite3.Connection, schedule: schedules.Schedule) -> Suggestion | None:
    task = schedule.task
    ids = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM tasks WHERE parent_id = ? AND status = 'done' AND engine <> ?"
            " ORDER BY rowid DESC LIMIT ?",
            (task.id, jobs.JOB, RUNS),
        )
    ]
    if len(ids) < RUNS:
        return None
    marks = ",".join("?" * len(ids))
    spent = conn.execute(
        f"SELECT coalesce(sum({schedules._TOKENS}), 0) AS tokens,"  # noqa: S608
        f" coalesce(sum({schedules._UNREPORTED}), 0) AS unreported"
        f" FROM runs WHERE task_id IN ({marks})",
        ids,
    ).fetchone()

    def said(commands: tuple[str, ...], why_not: str) -> Suggestion:
        tokens = None if spent["unreported"] and not spent["tokens"] else spent["tokens"]
        return Suggestion(
            task.id,
            task.title,
            schedule.rule,
            commands,
            why_not,
            tokens,
            spent["unreported"],
            task.contract,
        )

    runs = []
    for run_id in ids:
        steps = _steps(conn, run_id, str(task.workspace))
        if isinstance(steps, str):
            return said((), steps)
        runs.append(steps)
    if len({tuple(map(tuple, r)) for r in runs}) == 1:
        commands = tuple(shlex.join(argv) for argv in runs[0])
        if not commands:
            return None  # the engine did the work by reading alone: there is nothing to run
        if any(part in _SHELL for argv in runs[0] for part in argv):
            return said((), "they use a shell. Put the commands in a script, and --run that")
        return said(commands, "")
    if difference := _one_part(runs):
        return said((), difference)
    return None


def _steps(conn: sqlite3.Connection, run_id: str, folder: str) -> list[list[str]] | str:
    """The commands of a run in their order, or why they cannot stand for it."""
    rows = _without_wrappers(
        conn.execute(
            "SELECT type, data FROM events WHERE task_id = ? AND type IN"
            " ('tool_started', 'tool_finished') ORDER BY seq",
            (run_id,),
        ).fetchall()
    )
    if not rows:
        return "cannot tell: the engine recorded no tool steps"
    commands = []
    for row in rows:
        data = json.loads(row["data"])
        name, given = str(data["name"]).removeprefix("mcp__worker__"), data["input"]
        if name in _COMMANDS:
            argv = _argv(given, folder)
            if argv == []:
                return (
                    "they use a shell: a step is more than one plain command. Put the commands in a"
                    " script, and --run that"
                )
            if argv is None:
                return f"cannot tell: a `{name}` step does not say what it ran"
            if not _only_looks(argv):
                commands.append(argv)
        elif name in _WRITES:
            return "the engine changed files itself, not only through commands"
        elif name not in _READS:
            return f"cannot tell what the step `{name}` did"
    return commands


def _without_wrappers(rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """The started steps. Codex has an `exec` step around the commands and tools that it runs, each
    of which it reports too. One with nothing inside stays: what it did is not known."""
    events = [(row, json.loads(row["data"])) for row in rows]
    started = []
    for index, (row, data) in enumerate(events):
        if row["type"] != "tool_started":
            continue
        if data["name"] == "exec":
            inside = []
            for later, other in events[index + 1 :]:
                if later["type"] == "tool_finished" and other["id"] == data["id"]:
                    break
                if later["type"] == "tool_started":
                    inside.append(other)
            if inside:
                continue
        started.append(row)
    return started


def _only_looks(argv: list[str]) -> bool:
    if any(_MAY_WRITE.search(part) or part.startswith(_NOT_A_LOOK) for part in argv):
        return False
    program = argv[0].lower()
    if program == "git":
        return len(argv) > 1 and argv[1] in _GIT_LOOKS
    return program in _LOOKS


def _split(text: str) -> list[str]:
    kept = _PATH_BACKSLASH.sub(lambda m: m[1] or m[2] or "\\\\", text)
    return shlex.split(kept, posix=True)


_QUOTED = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*\"""")
_NOT_PLAIN = re.compile(r"[\n\r;&|<>`*?\[\]{}#~$()]")
_ASSIGNS = re.compile(r"[A-Za-z_]\w*=")


def _is_plain(text: str) -> bool:
    """Whether a shell would start one program with exactly these arguments: no second line or
    command, no pipe, redirect, glob, variable or substitution."""
    for found in _QUOTED.findall(text):
        if found[0] == '"' and ("$" in found or "`" in found):
            return False
    return not _NOT_PLAIN.search(_QUOTED.sub("q", text.strip()))


def _argv(given: Any, folder: str) -> list[str] | None:
    """The program and arguments of a step. None: it does not say. []: it is not one plain command,
    and a shorter form of it would be a different one."""
    if not isinstance(given, dict):
        return None
    if isinstance(argv := given.get("argv"), list) and argv:
        parts = [str(part) for part in argv]
        if _wraps(parts):
            return _argv({"command": parts[-1]}, folder)
        return parts
    text = given.get("command")
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        parts = _split(text)
        if _wraps(parts):
            text = parts[-1]
            parts = _split(text)
    except (ValueError, IndexError):
        return None
    # Engines often go to the folder first, where the job runs anyway.
    if parts[:1] == ["cd"] and parts[2:3] == ["&&"] and parts[1].rstrip("/") == folder:
        parts = parts[3:]
        text = text.split("&&", 1)[1]
    if not parts:
        return None
    changes_shell = parts[0].lower() in _SHELL_BUILTINS
    if not _is_plain(text) or changes_shell or _ASSIGNS.match(parts[0]):
        return []
    return parts


def _wraps(parts: list[str]) -> bool:
    """A shell that is given the command as one text."""
    if len(parts) < 3:
        return False
    wrapper = parts[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    return wrapper in _WRAPPERS and parts[-2].lower() in ("-c", "-lc", "-command")


def _one_part(runs: list[list[list[str]]]) -> str:
    """If the runs differ in one argument only, such as a date, say which."""
    shapes = {tuple(len(argv) for argv in run) for run in runs}
    if len(shapes) != 1:
        return ""
    (shape,) = shapes
    places = [
        (c, p)
        for c, length in enumerate(shape)
        for p in range(length)
        if len({run[c][p] for run in runs}) > 1
    ]
    if len(places) != 1:
        return ""
    ((command, part),) = places
    seen = ", ".join(dict.fromkeys(run[command][part] for run in runs[::-1]))
    return (
        f"only one part differs, in command {command + 1}: {seen}. A job runs the same each time,"
        " so let the command work that part out itself"
    )


def command_line(found: Suggestion) -> str:
    """The `worker schedule add` that would do the same."""
    from .when import describe_rule

    def quoted(text: str) -> str:
        return '"' + text.replace('"', '\\"') + '"'

    words = describe_rule(found.rule).removeprefix("every ")
    parts = ["worker schedule add", quoted(found.title), "--every", quoted(words)]
    for command in found.commands:
        parts += ["--run", quoted(command)]
    for check in found.contract.checks:
        if check.kind == "command":
            parts += ["--check", quoted(shlex.join(check.argv))]
        elif check.kind == "file":
            text = f"{check.path}:{check.contains}" if check.contains else check.path
            parts += ["--file-check", quoted(text)]
    parts += ["--replaces", found.task_id[:12]]
    return " ".join(parts)


def first_time(home: Home, task_id: str) -> bool:
    """Whether the hint for this schedule is still to be shown; from now on it has been."""
    key = f"hint.job.{task_id}"
    if home.setting(key):
        return False
    home.set_setting(key, "shown")
    return True
