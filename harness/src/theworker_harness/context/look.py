"""Read-only tools over a workspace, for the scout and for an engine that reads by itself."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ..types import ToolContext, ToolError, ToolSpec
from .search import close, grep, matches_glob
from .workspace import list_paths, read_text

MAX_CHARS = 16_000
_MAX_LINES = 400


def look_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            "search_text",
            "Search file contents with a regular expression. Returns path, line number and line."
            " A pattern without capital letters matches any case.",
            schema(
                ["pattern"],
                pattern={"type": "string", "description": "Python regular expression"},
                # Without `path`, models put the folder they had in mind into the pattern.
                path={"type": "string", "description": "Only in this file or folder"},
                glob={"type": "string", "description": "Only these files, for example *.py"},
                ignore_case={"type": "boolean"},
            ),
            "read",
            _search,
        ),
        ToolSpec(
            "read_file",
            f"Read a text file, up to {_MAX_LINES} numbered lines at a time.",
            schema(
                ["path"],
                path={"type": "string"},
                start={"type": "integer", "description": "First line, from 1"},
                end={"type": "integer", "description": "Last line"},
            ),
            "read",
            _read,
        ),
        ToolSpec(
            "list_files",
            "List the files of the workspace. Files that may hold secrets are left out.",
            schema([], glob={"type": "string", "description": "For example src/** or *.md"}),
            "read",
            _list,
        ),
    ]


def describe(name: str, args: Mapping[str, Any]) -> str:
    """One look, in words, for the record of what was searched."""
    if name == "search_text":
        return f"text {args.get('pattern', '')!r}{_where(args)}"
    if name == "read_file":
        return f"file {args.get('path', '')}"
    return f"file names {args.get('glob') or '*'}"


def outcome(name: str, args: Mapping[str, Any], text: str, ok: bool) -> str:
    """One finished look in a line: the tool, what it looked at, and how much came back."""
    if name == "search_text":
        what = f" {args.get('pattern', '')!r}{_where(args)}"
        cut_short = re.search(r"^\(\d+ of (\d+) matching lines\.", text, re.M)
        count = int(cut_short[1]) if cut_short else len(re.findall(r"^\d+\t", text, re.M))
        got = _count(count, "match", "matches")
    elif name == "read_file":
        what = f" {args.get('path', '')}"
        part = re.match(r".*, lines (\d+)-(\d+) of (\d+)", text)
        first, last, total = map(int, part.groups()) if part else (1, 0, 0)
        whole = (first, last) == (1, total)
        got = _count(total, "line", "lines") if whole else f"lines {first}-{last} of {total}"
    elif name == "list_files":
        what = f" {args['glob']}" if args.get("glob") else ""
        cut_short = re.search(r"^\(\d+ of (\d+) files\.", text, re.M)
        names = [] if text.startswith("No files.") else text.split("\n\n")[0].split("\n")
        got = _count(int(cut_short[1]) if cut_short else len(names), "file", "files")
    else:
        what, got = "", "done"
    return f"{name}{what}: {got if ok else 'it failed'}"


def _where(args: Mapping[str, Any]) -> str:
    return "".join(f" in {args[name]}" for name in ("path", "glob") if args.get(name))


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def text_arg(args: Mapping[str, Any], name: str, default: str | None = None) -> str:
    value = args.get(name, default)
    if not isinstance(value, str) or (default is None and not value.strip()):
        raise ToolError(f"{name!r} must be text.")
    return value


def int_arg(args: Mapping[str, Any], name: str, default: int) -> int:
    value = args.get(name)
    if value is None:
        return default
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(f"{name!r} must be a whole number.")
    return value


def schema(required: list[str], **properties: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _search(ctx: ToolContext, args: Mapping[str, Any]) -> str:
    pattern = text_arg(args, "pattern")
    glob, path = (text_arg(args, name) if args.get(name) else None for name in ("glob", "path"))
    exact = args.get("ignore_case")
    ignore_case = None if exact is None else bool(exact)
    hits, count = grep(ctx.workspace, pattern, glob, path=path, ignore_case=ignore_case)
    if not hits:
        near = close(ctx.workspace, pattern, glob, path=path)
        lines = [f"{hit.path}:{hit.line}: {hit.text}" for hit in near]
        return "\n".join(["No line matches." + (" These came close:" if near else ""), *lines])
    out: list[str] = []
    size = shown = 0
    last = ""
    for hit in hits:
        line = (f"{hit.path}\n" if hit.path != last else "") + f"{hit.line}\t{hit.text}"
        size += len(line) + 1
        if size > MAX_CHARS:
            break
        last = hit.path
        shown += 1
        out.append(line)
    if shown < count:
        out.append(f"({shown} of {count} matching lines. Narrow the pattern to see others.)")
    return "\n".join(out)


def _read(ctx: ToolContext, args: Mapping[str, Any]) -> str:
    file = read_text(ctx.workspace, text_arg(args, "path"))
    total = len(file.lines)
    start = max(1, int_arg(args, "start", 1))
    end = min(total, int_arg(args, "end", total), start + _MAX_LINES - 1)
    if total and start > total:
        raise ToolError(f"{file.path} has only {total} lines.")
    out: list[str] = []
    size = 0
    for number in range(start, end + 1):
        line = f"{number}\t{file.lines[number - 1]}"
        size += len(line) + 1
        if size > MAX_CHARS:
            if not out:
                out.append(line[:MAX_CHARS] + "…")
            break
        out.append(line)
    last = start + len(out) - 1
    head = f"{file.path}, lines {start}-{last} of {total}"
    return (
        head
        + (f". Continue with start={last + 1}" if last < total else "")
        + "\n"
        + ("\n".join(out) if out else "(empty)")
    )


def _list(ctx: ToolContext, args: Mapping[str, Any]) -> str:
    glob = args.get("glob") or None
    names = [p for p, _ in list_paths(ctx.workspace) if glob is None or matches_glob(p, glob)]
    if not names:
        return "No files."
    out: list[str] = []
    size = 0
    for name in names:
        size += len(name) + 1
        if size > MAX_CHARS:
            out.append(f"({len(out)} of {len(names)} files. Use glob to narrow.)")
            break
        out.append(name)
    return "\n".join(out)
