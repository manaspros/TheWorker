"""A piece of saved work: a skill whose SKILL.md code writes, with the commands to run.

The commands are a list, never a line for a shell. `metadata.worker-run` of SKILL.md holds them as
JSON, as the Agent Skills format allows only text there. So the digest of the skill covers the
commands, the names of the variables and inputs, and the hash of every file of the folder that the
commands name: what the person says yes to is exactly what runs.

It runs from the stored bytes, copied to a folder of its own right before, and never from the
folder where it was made.
"""

from __future__ import annotations

import json
import marshal
import os
import re
import shlex
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from ..context import clean
from ..skills import package as packages
from ..skills.package import Package, SkillError
from ..store.db import canonical
from . import contracts, guard, jobs, pins
from .errors import Refused

KEY = "worker-run"
MAX_FILES = 10
MAX_FILE = 64 * 1024
MAX_TOTAL = 256 * 1024
MAX_STEPS = 10
MAX_PARTS = 40
MAX_PART = 2_000
MAX_NAMES = 10
MAX_LINE = 200
MAX_VALUE = 2_000
MAX_COMMANDS = 8_000  # characters of all commands, so that SKILL.md stays small
# Text that an interpreter or the script itself reads. No shell scripts: a shell parses again.
KINDS = frozenset(
    {".py", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php"}
    | {".json", ".txt", ".md", ".csv", ".tsv", ".toml", ".yaml", ".yml", ".sql", ".html", ".css"}
)
_SHELLS = frozenset(
    {"sh", "bash", "zsh", "dash", "fish", "ksh", "csh", "cmd", "powershell", "pwsh"}
)
_SHELL_MARKS = frozenset({"&&", "||", "|", ";", ">", ">>", "<", "&", "2>&1", "2>"})
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_LONG_VALUE = 3


@dataclass(frozen=True)
class Manifest:
    steps: tuple[tuple[str, ...], ...]
    env: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()
    reads: tuple[tuple[str, str], ...] = ()  # files of the folder that a command names, with hashes
    does: str = ""


def variable(name: str) -> str:
    return f"WORKER_INPUT_{name.upper()}"


def is_shell(argv: Sequence[str]) -> bool:
    program = argv[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    return program.removesuffix(".exe") in _SHELLS or any(part in _SHELL_MARKS for part in argv)


def make(
    name: str,
    workspace: Path,
    *,
    steps: Sequence[Sequence[str]],
    files: Mapping[str, str],
    env: Sequence[str] = (),
    inputs: Mapping[str, str] | None = None,
    does: str = "",
) -> Package:
    """Check what a run or code wants to save, and make the skill. Raises `Refused`.
    `inputs`: the names that the job has, with the values of this run."""
    given = dict(inputs or {})
    _check_files(files)
    _check_commands(steps)
    names = _check_names(env, given)
    does = " ".join(does.split())[:MAX_LINE]
    texts = {**{f"the file {n}": t for n, t in files.items()}, "what it does": does}
    texts["the command"] = "\n".join(" ".join(argv) for argv in steps)
    for where, text in texts.items():
        if clean.has_key(text):
            raise Refused(
                f"There is a key or password in {where}. Take it out, and read it from a variable"
                " that you name in `env`."
            )
        if _holds_folder(text, workspace):
            raise Refused(f"{where} has the full path of the folder. Use a path relative to it.")
        for input_name, value in given.items():
            if _written(value, text):
                raise Refused(
                    f"The value of the input {input_name} is written into {where}. Read it from"
                    f" {variable(input_name)}, as it changes from run to run."
                )
    everything = "\n".join([*files.values(), texts["the command"]])
    for input_name in given:
        if variable(input_name) not in everything:
            raise Refused(
                f"The script must read the input {input_name} from {variable(input_name)}."
            )
    manifest = Manifest(
        tuple(tuple(argv) for argv in steps),
        names,
        tuple(sorted(given)),
        tuple(sorted(pins.pins(workspace, steps, _bytes(files)).items())),
        does,
    )
    return _package(name, manifest, files)


def _check_files(files: Mapping[str, str]) -> None:
    if len(files) > MAX_FILES:
        raise Refused(f"At most {MAX_FILES} files.")
    total = 0
    for name, text in files.items():
        try:
            packages.check_path(name)
        except SkillError as error:
            raise Refused(str(error)) from error
        if name.casefold() == "skill.md":
            raise Refused("SKILL.md is written by TheWorker. Give the scripts only.")
        if PurePosixPath(name).suffix.lower() not in KINDS:
            raise Refused(
                f"{name}: this kind of file is not saved. Kinds: {', '.join(sorted(KINDS))}."
            )
        if "\0" in text:
            raise Refused(f"{name} is not text.")
        size = len(text.encode("utf-8", "replace"))
        total += size
        if size > MAX_FILE or total > MAX_TOTAL:
            raise Refused(
                f"Too large: at most {MAX_FILE // 1024} KiB for a file and {MAX_TOTAL // 1024} KiB"
                " in all."
            )


def _check_commands(steps: Sequence[Sequence[str]]) -> None:
    if not steps or len(steps) > MAX_STEPS:
        raise Refused(f"Give 1 to {MAX_STEPS} commands.")
    for argv in steps:
        if not argv or len(argv) > MAX_PARTS or not argv[0].strip():
            raise Refused('A command is a list of its parts, such as ["python", "report.py"].')
        if any(len(part) > MAX_PART or "\0" in part for part in argv):
            raise Refused("A part of the command is too long.")
        if is_shell(argv):
            raise Refused(
                "No shell: the command is started directly. Put the steps in a Python script."
            )
    if sum(len(part) for argv in steps for part in argv) > MAX_COMMANDS:
        raise Refused("The commands are too long. Put the text in a script.")


def _check_names(env: Sequence[str], inputs: Mapping[str, str]) -> tuple[str, ...]:
    names = tuple(dict.fromkeys(env))
    if len(names) > MAX_NAMES:
        raise Refused(f"At most {MAX_NAMES} variables.")
    for name in names:
        if not NAME.fullmatch(name) or name.upper().startswith("WORKER_"):
            raise Refused("`env` holds the names of variables only, never a value.")
        if name.upper().startswith(("PYTHON", "NODE_OPTIONS", "NODE_PATH")):
            raise Refused(f"{name} changes what is loaded, so a saved script cannot be given it.")
    jobs.check_names(names)
    return names


def _holds_folder(text: str, workspace: Path) -> bool:
    folder = workspace.resolve()
    forms = {str(folder), folder.as_posix(), str(folder).replace("\\", "\\\\")}
    if folder.drive.endswith(":"):  # as Git Bash writes it
        forms.add(f"/{folder.drive[0].lower()}{folder.as_posix()[2:]}")
    if sys.platform == "win32":
        text, forms = text.casefold(), {form.casefold() for form in forms}
    # A folder at the top of a drive is in every path, so it says nothing.
    return len(folder.parts) > 2 and any(form in text for form in forms)


def _written(value: str, text: str) -> bool:
    value = value.strip()
    if not value:
        return False
    if len(value) >= _LONG_VALUE:
        return value.casefold() in text.casefold()
    return f'"{value}"' in text or f"'{value}'" in text  # "3" is in nearly every script


def _bytes(files: Mapping[str, str]) -> dict[str, bytes]:
    return {name: text.encode("utf-8", "replace") for name, text in files.items()}


def _placed(folder: Path, part: str, files: Mapping[str, object]) -> str:
    name = pins.own(part, files)
    return part if name is None else str(folder / name)


def _watched(
    argv: list[str], workspace: Path, manifest: Manifest, own: Path, beside: Path
) -> list[str]:
    """A Python step, started through guard.py. No PYTHON* variable is read and no compiled file of
    the folder is used."""
    call = pins.python_call(argv)
    if call is None:
        return argv
    options, mode, target, rest = call
    launcher, config = beside / "guard.py", beside / "config"
    launcher.write_bytes(Path(guard.__file__).read_bytes())
    safe = any(
        o.startswith("-") and not o.startswith(("-X", "-W")) and set(o) & {"I", "P"}
        for o in options
    )  # Python then puts no folder of the script on the path
    told = {"root": str(workspace.resolve()), "own": str(own.resolve()), "path": not safe}
    config.write_bytes(marshal.dumps(told | {"pins": dict(manifest.reads)}))
    quiet = ["-E", "-B", "-X", "utf8", "-X", f"pycache_prefix={beside / 'pycache'}"]
    return [argv[0], *options, *quiet, str(launcher), str(config), mode, target, *rest]


def _package(name: str, manifest: Manifest, files: Mapping[str, str]) -> Package:
    def quoted(text: str) -> str:
        return "'" + text.replace("'", "''") + "'"

    does = manifest.does or "Does the work of one job."
    body = [
        "---",
        f"name: {name}",
        f"description: {quoted('Saved work of one job on this computer. ' + does)}",
        "metadata:",
        f"  {KEY}: {quoted(canonical(asdict(manifest)))}",
        "---",
        "",
        does,
        "",
        f"Run it with `worker skills run {name}`, in the folder of the job. The commands:",
        "",
        *(f"    {shlex.join(argv)}" for argv in manifest.steps),
        "",
    ]
    made = {path: text.encode("utf-8", "replace") for path, text in files.items()}
    made["SKILL.md"] = "\n".join(body).encode("utf-8", "replace")
    try:
        return packages.from_files(made)
    except SkillError as error:
        raise Refused(str(error)) from error


def read(package: Package) -> Manifest | None:
    """The commands of a skill, or None if it has none or they are not what we write."""
    metadata = package.frontmatter.get("metadata") or {}
    try:
        data = json.loads(metadata[KEY])
        manifest = Manifest(
            tuple(tuple(str(p) for p in argv) for argv in data["steps"]),
            tuple(str(n) for n in data.get("env", ())),
            tuple(str(n) for n in data.get("inputs", ())),
            tuple((str(n), str(h)) for n, h in data.get("reads", ())),
            str(data.get("does", "")),
        )
        _check_commands(manifest.steps)
        _check_names(manifest.env, {})
    except (KeyError, ValueError, TypeError, Refused):
        return None
    return manifest if all(NAME.fullmatch(n) for n in manifest.inputs) else None


def changed(workspace: Path, manifest: Manifest, files: Mapping[str, bytes]) -> str | None:
    """Why what the commands run in the folder is not what it was at the yes, or None. Everything is
    found again, so that a new file which would now be loaded counts too."""
    try:
        now = pins.pins(workspace, manifest.steps, files)
    except pins.NotPinnable as error:
        return str(error).removesuffix(".")
    was = dict(manifest.reads)
    for name in sorted({*was, *now}):
        if was.get(name) != now.get(name):
            return f"{name} is not as it was when you said yes"
    return None


async def run(
    package: Package,
    manifest: Manifest,
    workspace: Path,
    values: Mapping[str, str],
    timeout_s: float,
) -> tuple[bool, str]:
    """Run the commands from these bytes, as a job runs: no shell, no keys but those it names by
    name, and nothing it starts outlives it. Returns whether each ended with 0, and what it said."""
    named = {name: os.environ[name] for name in manifest.env if name in os.environ}
    if missing := [n for n in manifest.env if n not in named]:
        return False, f"Not set where it runs: {', '.join(missing)}."
    if absent := [n for n in manifest.inputs if n not in values]:
        return False, f"No value for the input {', '.join(absent)}."
    plain = {variable(name): values[name] for name in manifest.inputs}
    said = ""
    with (
        tempfile.TemporaryDirectory(prefix="worker-piece-", ignore_cleanup_errors=True) as folder,
        tempfile.TemporaryDirectory(prefix="worker-watch-", ignore_cleanup_errors=True) as beside,
    ):
        own = Path(folder)
        for path, data in package.files.items():
            target = own / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        plain["WORKER_PIECE"] = folder
        for step in manifest.steps:
            # Right before each step: an earlier one may have written what this one runs.
            if why := changed(workspace, manifest, package.files):
                return False, f"{said}\n{why}, so {shlex.join(step)} was not started.".strip()
            argv = [_placed(own, part, package.files) for part in step]
            try:
                argv = _watched(argv, workspace, manifest, own, Path(beside))
                code, tail, _ = await contracts.run_program(
                    argv, workspace, timeout_s, env=named, plain=plain
                )
            except Exception as error:
                why = f"{shlex.join(step)} could not run: {error}".replace(folder, "<piece>")
                return False, f"{said}\n{clean.text(why)}".strip()[-3_000:]
            said = f"{said}\n{tail}".strip().replace(folder, "<piece>")[-3_000:]
            if code != 0:
                return False, f"{said}\n{shlex.join(step)} exited with {code}.".strip()
    return True, said
