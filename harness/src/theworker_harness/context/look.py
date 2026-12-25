"""Read-only tools over a workspace, for the scout and for an engine that reads by itself."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..types import ToolContext, ToolError, ToolSpec
from .search import grep, matches_glob
from .workspace import list_paths, read_text

MAX_CHARS = 16_000
_MAX_LINES = 400


def look_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            "search_text",
            "Search file contents with a regular expression. Returns path, line number and line.",
            schema(
                ["pattern"],
                pattern={"type": "string", "description": "Python regular expression"},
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
        where = f" in {args['glob']}" if args.get("glob") else ""
        return f"text {args.get('pattern', '')!r}{where}"
    if name == "read_file":
        return f"file {args.get('path', '')}"
    return f"file names {args.get('glob') or '*'}"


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
    hits, count = grep(
        ctx.workspace, pattern, args.get("glob") or None, ignore_case=bool(args.get("ignore_case"))
    )
    if not hits:
        return "No line matches."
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
