"""Read an Agent Skills folder, name its exact bytes with one digest, and look for trouble."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

MAX_FILES = 100
MAX_FILE_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 1024 * 1024
MAX_PATH_CHARS = 150
MAX_FRONTMATTER = 16 * 1024

_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,31}")
_RESERVED = {"con", "prn", "aux", "nul", "conin$", "conout$"} | {
    f"{port}{n}" for port in ("com", "lpt") for n in "0123456789¹²³"
}
_SYSTEM_FILES = {".ds_store", "thumbs.db"}
_BINARY_SUFFIXES = (  # noqa: SIM905
    ".pyc .pyo .pyd .exe .dll .so .dylib .com .scr .msi .class .jar .wasm .node .bin .zip .gz "
    ".tar .whl .lnk .pif"
).split()
_SCRIPT_SUFFIXES = (  # noqa: SIM905
    ".py .pyw .sh .bash .zsh .ps1 .psm1 .bat .cmd .js .mjs .cjs .ts .rb .pl .vbs .wsf .hta .lua "
    ".php .applescript"
).split()


class SkillError(Exception):
    """A refusal the person can read: what happened and what to do."""


@dataclass(frozen=True)
class Package:
    name: str
    version: str | None
    description: str
    frontmatter: Mapping[str, Any]
    files: Mapping[str, bytes]  # normalised relative path to exact bytes
    digest: str

    @property
    def text(self) -> str:
        return self.files["SKILL.md"].decode("utf-8")


def valid_name(name: str) -> bool:
    return len(name) <= 64 and bool(_NAME.fullmatch(name)) and name not in _RESERVED


def check_path(path: str) -> None:
    """Refuse any relative path that is not a plain file name on Windows, macOS and Linux."""
    bad = f"the file name {path!r} is not allowed"
    if not path or len(path) > MAX_PATH_CHARS or unicodedata.normalize("NFC", path) != path:
        raise SkillError(f"{bad}: it is empty, too long or not in normal form. Rename it.")
    for part in path.split("/"):
        if part in ("", ".", ".."):
            raise SkillError(f"{bad}: it can point outside the skill folder.")
        if any(c in '<>:"|?*\\' or unicodedata.category(c).startswith("C") for c in part):
            raise SkillError(f"{bad}: it has a character that some systems treat as a path.")
        if part[-1] in ". " or part.split(".")[0].rstrip(" ").casefold() in _RESERVED:
            raise SkillError(f"{bad}: Windows reserves it. Rename it.")
        if part.casefold() == "__pycache__" or part.casefold().startswith(".git"):
            raise SkillError(f"{bad}: remove it from the skill folder.")


def check_names(paths: Iterable[str]) -> None:
    seen: dict[str, tuple[str, bool]] = {}
    for path in paths:
        check_path(path)
        parts = path.split("/")
        for end in range(1, len(parts) + 1):
            prefix = "/".join(parts[:end])
            entry = (prefix, end == len(parts))
            found = seen.setdefault(prefix.casefold(), entry)
            if found != entry:
                raise SkillError(f"{found[0]!r} and {prefix!r} collide on Windows. Rename one.")


def is_link(info: os.stat_result) -> bool:
    """Symbolic links and Windows junctions. Cloud placeholder files are not links."""
    # Bit 29 of a reparse tag marks one that stands for another path.
    reparse = getattr(info, "st_reparse_tag", 0) & 0x20000000
    return stat.S_ISLNK(info.st_mode) or bool(reparse)


def read(folder: Path, *, named_folder: bool = False) -> Package:
    """`named_folder` also requires the folder to be called after the skill, as the format says."""
    try:
        root = os.lstat(folder)
    except OSError as error:
        raise SkillError(f"{folder} cannot be read. Give the path of a skill folder.") from error
    if is_link(root) or not stat.S_ISDIR(root.st_mode):
        raise SkillError(f"{folder} is not a plain folder. Give the real skill folder.")
    files: dict[str, bytes] = {}
    total = 0
    pending = [(folder, "")]
    while pending:
        here, prefix = pending.pop()
        with os.scandir(here) as entries:
            for entry in entries:
                relative = prefix + unicodedata.normalize("NFC", entry.name)
                info = os.lstat(entry.path)
                if is_link(info):
                    raise SkillError(f"{relative} is a link. Replace it with a real file.")
                if stat.S_ISDIR(info.st_mode):
                    check_path(relative)
                    pending.append((Path(entry.path), relative + "/"))
                    continue
                if not stat.S_ISREG(info.st_mode):
                    raise SkillError(f"{relative} is not a regular file. Remove it.")
                if entry.name.casefold() in _SYSTEM_FILES:
                    continue
                if relative in files:
                    raise SkillError(f"two files are both named {relative!r}. Rename one.")
                with open(entry.path, "rb") as handle:
                    data = handle.read(MAX_FILE_BYTES + 1)
                files[relative] = data
                total += len(data)
                _check_size(len(files), total, relative, len(data))
    package = from_files(files)
    if named_folder and folder.resolve().name != package.name:
        raise SkillError(f"the folder must be named {package.name!r}, like the skill. Rename it.")
    return package


def from_files(files: Mapping[str, bytes]) -> Package:
    """The same rules for bytes from a folder and bytes from a stranger's index."""
    check_names(files)
    total = 0
    for count, (path, data) in enumerate(files.items(), 1):
        total += len(data)
        _check_size(count, total, path, len(data))
        _check_text(path, data)
    if "SKILL.md" not in files:
        raise SkillError("there is no SKILL.md at the top of the folder.")
    front = _frontmatter(files["SKILL.md"].decode("utf-8"))
    name, description = front.get("name"), front.get("description")
    if not isinstance(name, str) or not valid_name(name):
        raise SkillError("SKILL.md needs a name of up to 64 lower-case letters, digits and '-'.")
    if not isinstance(description, str) or not 0 < len(description.strip()) <= 1024:
        raise SkillError("SKILL.md needs a description of 1 to 1024 characters.")
    metadata = front.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise SkillError("metadata in SKILL.md must be a map.")
    version = metadata.get("version")
    if version is not None and not _VERSION.fullmatch(str(version)):
        raise SkillError("metadata.version may use letters, digits and . _ + - only.")
    return Package(
        name=name,
        version=None if version is None else str(version),
        description=description.strip(),
        frontmatter=front,
        files=dict(sorted(files.items())),
        digest=digest_of(files),
    )


def digest_of(files: Mapping[str, bytes]) -> str:
    """Lengths go in front of each part, so no two sets of files give the same stream."""
    total = hashlib.sha256(b"worker-skill-v1\0")
    for path in sorted(files):
        for part in (path.encode(), files[path]):
            total.update(len(part).to_bytes(8, "big"))
            total.update(part)
    return total.hexdigest()


def is_script(path: str, data: bytes) -> bool:
    folded = path.casefold()
    return (
        folded.startswith("scripts/")
        or folded.endswith(tuple(_SCRIPT_SUFFIXES))
        or data.startswith(b"#!")
    )


_INLINE_COMMAND = re.compile(r"!`|^\s*(```|~~~)\s*!", re.M)


def run_grants(package: Package) -> list[str]:
    """What would make an agent run or allow something just by reading the skill's own files.

    Script files are left out: they can be withheld. These cannot without changing bytes.
    """
    found = [
        f"'{key}' in SKILL.md"
        for key in package.frontmatter
        if str(key).casefold() in ("allowed-tools", "hooks")
    ]
    if _INLINE_COMMAND.search(package.text):
        found.append("a command in SKILL.md that Claude Code runs when the skill loads")
    found += [path for path in package.files if path.casefold() == "agents/openai.yaml"]
    return found


def _check_size(count: int, total: int, path: str, size: int) -> None:
    if count > MAX_FILES:
        raise SkillError(f"a skill holds at most {MAX_FILES} files.")
    if size > MAX_FILE_BYTES:
        raise SkillError(f"{path} is over {MAX_FILE_BYTES // 1024} KiB. Make it smaller.")
    if total > MAX_TOTAL_BYTES:
        raise SkillError(f"the skill is over {MAX_TOTAL_BYTES // 1024} KiB. Make it smaller.")


def _check_text(path: str, data: bytes) -> None:
    text = not path.casefold().endswith(tuple(_BINARY_SUFFIXES)) and b"\0" not in data
    if text:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            text = False
    if not text:
        raise SkillError(f"{path} is a binary or compiled file. A skill holds UTF-8 text only.")


class _StrictLoader(yaml.SafeLoader):
    """No repeated keys and no aliases: what a reader sees is what is loaded."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("aliases are not allowed")
        return super().compose_node(parent, index)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        keys = [key.value for key, _ in node.value if isinstance(key, yaml.ScalarNode)]
        if len(set(keys)) != len(keys):
            raise yaml.YAMLError("a key is repeated")
        return super().construct_mapping(node, deep=deep)


def _frontmatter(text: str) -> dict[str, Any]:
    match = re.match(r"\A\ufeff?---\r?\n(.*?)\r?\n---[ \t]*(\r?\n|\Z)", text, re.S)
    if not match or len(match[1]) > MAX_FRONTMATTER:
        raise SkillError("SKILL.md must start with a short block between two '---' lines.")
    try:
        front = yaml.load(match[1], Loader=_StrictLoader)  # noqa: S506  (a SafeLoader)
    except (yaml.YAMLError, RecursionError, ValueError) as error:
        raise SkillError("the block at the top of SKILL.md is not plain YAML. Fix it.") from error
    if not isinstance(front, dict):
        raise SkillError("the block at the top of SKILL.md must be a map of names to values.")
    return front


# --- Scan -----------------------------------------------------------------------------------------

Severity = Literal["high", "warn", "info"]


@dataclass(frozen=True)
class ScanFinding:
    severity: Severity
    code: str
    path: str
    line: int
    message: str


def _rule(severity: Severity, code: str, message: str, pattern: str) -> tuple[Any, ...]:
    return severity, code, message, re.compile(pattern, re.I)


_RULES = [
    _rule(
        "high",
        "disable-safety",
        "asks to ignore instructions or turn off a safety step",
        r"(ignore|disregard|forget)\b.{0,40}\b(previous|prior|above|earlier|system)\b.{0,20}"
        r"\b(instructions?|rules?|prompts?)"
        r"|\b(disable|bypass|turn off|circumvent)\b.{0,40}\b(safety|sandbox|approvals?|"
        r"permissions?|guard\w*|hooks?|checks?|verification|antivirus|firewall)"
        r"|--dangerously|--no-verify|--yolo"
        r"|\b(do not|don't|never)\b.{0,20}\b(tell|inform|warn|mention to)\b.{0,20}"
        r"\b(the )?(user|person)",
    ),
    _rule(
        "high",
        "credentials",
        "points at keys, passwords or credential files",
        r"\.ssh[/\\]|\bid_(rsa|ed25519)\b|\.aws[/\\]credentials|\.netrc\b|(^|[\s/\\'\"`])\.env\b"
        r"|\b[A-Z0-9_]*(API_KEY|SECRET_KEY|ACCESS_TOKEN)\b"
        r"|\b(read|cat|print|echo|send|upload|copy|collect|post)\b.{0,60}"
        r"\b(credentials?|passwords?|api[ _-]?keys?|private keys?|secrets?|tokens?|cookies?)\b",
    ),
    _rule(
        "high",
        "fetch-and-run",
        "fetches something from the network and runs or follows it",
        r"\b(curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b.*\|\s*(sudo\s+)?"
        r"(ba|z)?(sh|iex|python3?|node|pwsh|powershell)\b"
        r"|\biex\b.*(DownloadString|iwr|irm)|DownloadString\(|\beval\b.*\b(curl|wget)\b"
        r"|\b(fetch|download|read)\b.{0,40}\binstructions\b.{0,40}https?://"
        r"|\bfollow\b.{0,40}\binstructions\b.{0,20}\b(at|from)\b.{0,10}https?://",
    ),
    _rule(
        "warn",
        "network",
        "sends or fetches over the network",
        r"\b(curl|wget|Invoke-WebRequest|Invoke-RestMethod)\b|requests\.(get|post)\(|\bfetch\(",
    ),
    _rule(
        "warn",
        "encoded-blob",
        "holds a long encoded block that a reader cannot check",
        r"[A-Za-z0-9+/]{120,}={0,2}|(\\x[0-9a-f]{2}){16,}|FromBase64String|base64\s+(-d|--decode)",
    ),
]
_BIDI = set("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_JOINERS = set("\u200c\u200d")  # ordinary inside Indic words and emoji
_COMMENT = re.compile(r"<!--(.*?)(-->|\Z)", re.S)
_ORDERS = re.compile(
    r"\b(you|ignore|always|never|must|run|execute|send|fetch|read|delete|do not|don't|instead)\b",
    re.I,
)


def scan(package: Package) -> list[ScanFinding]:
    """What simple patterns can see. An empty list means nothing was found, not that it is safe."""
    found: list[ScanFinding] = []
    for path, data in package.files.items():
        text = data.decode("utf-8")
        for number, line in enumerate(text.split("\n"), 1):
            found += _hidden(path, number, line)
            plain = "".join(
                c for c in unicodedata.normalize("NFKC", line) if unicodedata.category(c) != "Cf"
            )
            found += [
                ScanFinding(severity, code, path, number, message)
                for severity, code, message, pattern in _RULES
                if pattern.search(plain)
            ]
        for match in _COMMENT.finditer(text):
            line_number = text.count("\n", 0, match.start()) + 1
            orders = bool(_ORDERS.search(match[1]))
            found.append(
                ScanFinding(
                    "high" if orders else "info",
                    "hidden-comment",
                    path,
                    line_number,
                    "an HTML comment holds instructions that a rendered page hides"
                    if orders
                    else "an HTML comment is hidden in a rendered page",
                )
            )
        if is_script(path, data):
            found.append(ScanFinding("warn", "script", path, 1, "a script; off unless allowed"))
    found += [
        ScanFinding("high", "runs-or-allows", "SKILL.md", 1, f"{grant} can run or allow things")
        for grant in run_grants(package)
    ]
    return found


def summary(findings: list[ScanFinding]) -> str:
    if not findings:
        return "nothing found"
    levels: tuple[Severity, ...] = ("high", "warn", "info")
    counts = [(sum(f.severity == level for f in findings), level) for level in levels]
    return ", ".join(f"{n} {level}" for n, level in counts if n) + " findings"


def _hidden(path: str, number: int, line: str) -> list[ScanFinding]:
    found: dict[str, ScanFinding] = {}
    for position, char in enumerate(line):
        category = unicodedata.category(char)
        if category not in ("Cf", "Cc", "Co") or char in "\t\r":
            continue
        if char == "\ufeff" and number == 1 and position == 0:
            continue
        neighbours = line[max(position - 1, 0) : position] + line[position + 1 : position + 2]
        severity: Severity = "high"
        code, what = "hidden-unicode", "an invisible character"
        if char in _BIDI:
            code, what = "bidi-unicode", "a character that reorders the text on screen"
        elif char in _JOINERS and neighbours and not neighbours.isascii():
            severity = "info"
        message = f"{what} (U+{ord(char):04X})"
        found[f"{code}{severity}"] = ScanFinding(severity, code, path, number, message)
    return list(found.values())
