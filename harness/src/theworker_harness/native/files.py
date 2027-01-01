"""Tools that change the workspace or run programs in it. Which exist depends on the access."""

from __future__ import annotations

import asyncio
import contextlib
import os
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ..context import clean
from ..context.look import int_arg, look_tools, schema, text_arg
from ..context.workspace import MAX_FILE_BYTES, locate, read_text
from ..engines import memory
from ..engines.process import ChildProcess, clean_env
from ..types import Access, ToolContext, ToolError, ToolSpec

COMMAND_SECONDS = 120
_MAX_COMMAND_SECONDS = 900
_OUTPUT_CHARS = 12_000


Gate = Callable[[ToolContext, Sequence[str]], str | None]


def file_tools(
    access: Access,
    *,
    commands: bool = False,
    stop: threading.Event | None = None,
    gate: Gate | None = None,
) -> list[ToolSpec]:
    """Reading always; writing unless read-only; commands only when asked for and not read-only.

    A command is a program with arguments, run without a shell. Unlike the file tools it is not
    confined to the workspace. Setting `stop` kills a running command and all it started. `gate`
    may refuse a command: it returns why, or None.
    """
    tools = look_tools()
    if access == "read_only":
        return tools
    tools += [
        ToolSpec(
            "write_file",
            "Create a file or replace all of it. To change part of a file, use edit_file.",
            schema(["path", "text"], path={"type": "string"}, text={"type": "string"}),
            "write",
            _write,
        ),
        ToolSpec(
            "edit_file",
            "Replace one exact piece of text in a file. Read those lines first, and include"
            " enough of the text around the change for it to occur only once.",
            schema(
                ["path", "old", "new"],
                path={"type": "string"},
                old={"type": "string"},
                new={"type": "string"},
            ),
            "write",
            _edit,
        ),
    ]
    if commands:
        halt = stop or threading.Event()

        def run(ctx: ToolContext, args: Mapping[str, Any]) -> str:
            argv, seconds = _command(args)
            if gate is not None and (why := gate(ctx, argv)):
                raise ToolError(why)
            return asyncio.run(_run(ctx.workspace, argv, seconds, halt))

        tools.append(
            ToolSpec(
                "run_command",
                "Run a program in the workspace, without a shell: no pipes, no wildcards.",
                schema(
                    ["argv"],
                    argv={
                        "type": "array",
                        "items": {"type": "string"},
                        "description": 'For example ["python", "-m", "pytest", "-q"]',
                    },
                    timeout_s={
                        "type": "integer",
                        "description": f"Default {COMMAND_SECONDS}, at most {_MAX_COMMAND_SECONDS}",
                    },
                ),
                "write",
                run,
            )
        )
    return tools


def _write(ctx: ToolContext, args: Mapping[str, Any]) -> str:
    text = _any_text(args, "text")
    real, relative = locate(ctx.workspace, text_arg(args, "path"))
    if real.is_dir():
        raise ToolError(f"{relative!r} is a folder.")
    existed = real.exists()
    if existed and clean.HIDDEN in text:
        _keep_keys(relative, real.read_bytes().decode("utf-8", "replace"))
    _save(real, text)
    return f"{'Replaced' if existed else 'Created'} {relative} ({len(text)} characters)."


def _edit(ctx: ToolContext, args: Mapping[str, Any]) -> str:
    old, new = text_arg(args, "old"), _any_text(args, "new")
    real, relative = locate(ctx.workspace, text_arg(args, "path"))
    read_text(ctx.workspace, relative)  # refuses what is not a readable text file
    raw = real.read_bytes()
    text = raw.decode("utf-8")
    if clean.HIDDEN in new or (clean.HIDDEN in old and old not in text):
        _keep_keys(relative, text)
    if "\r\n" in text and "\r\n" not in old:
        old, new = old.replace("\n", "\r\n"), new.replace("\r\n", "\n").replace("\n", "\r\n")
    count = text.count(old)
    if count != 1:
        problem = "is not in" if count == 0 else f"occurs {count} times in"
        raise ToolError(f"The old text {problem} {relative}. Read the file and copy it exactly.")
    _save(real, text.replace(old, new))
    return f"Changed {relative}."


def _keep_keys(relative: str, text: str) -> None:
    """The model sees a mark where a key is. Written back, the mark would replace the key."""
    if clean.has_key(text):
        raise ToolError(
            f"{relative} holds a key, which is hidden from you as {clean.HIDDEN}. Writing that"
            " mark would destroy the key. Use edit_file on the text around it, without the mark."
        )


def _any_text(args: Mapping[str, Any], name: str) -> str:
    """Text that may be empty, but not left out."""
    if not isinstance(args.get(name), str):
        raise ToolError(f"{name!r} must be text.")
    return str(args[name])


def _save(real: Path, text: str) -> None:
    data = text.encode("utf-8", "replace")
    if len(data) > MAX_FILE_BYTES:
        raise ToolError(f"A file may hold at most {MAX_FILE_BYTES:,} bytes.")
    try:
        real.parent.mkdir(parents=True, exist_ok=True)
        # Replaced in one step, so a crash leaves the old file or the new one, never half.
        handle, name = tempfile.mkstemp(dir=real.parent, prefix=".worker-")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(data)
            mode = real.stat().st_mode if real.exists() else 0o644
            os.chmod(name, mode)
            os.replace(name, real)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(name)
            raise
    except OSError as error:
        raise ToolError(f"{real.name} could not be written: {error.strerror}.") from None


def _command(args: Mapping[str, Any]) -> tuple[list[str], int]:
    argv = args.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ToolError('argv must be a list of texts, for example ["git", "status"].')
    seconds = int_arg(args, "timeout_s", COMMAND_SECONDS)
    return argv, min(max(seconds, 1), _MAX_COMMAND_SECONDS)


async def _run(cwd: Path, argv: Sequence[str], seconds: int, stop: threading.Event) -> str:
    try:
        child = await ChildProcess.start(argv, cwd=cwd, env=clean_env(), timeout_s=seconds)
    except OSError as error:
        raise ToolError(f"{argv[0]} could not be started: {error}") from None
    async with child:
        watcher = asyncio.create_task(_kill_on(stop, child))
        kept: list[str] = []
        size = 0
        try:
            async for line in child.lines():
                kept.append(line.text)
                size += len(line.text) + 1
                while size > _OUTPUT_CHARS and len(kept) > 1:
                    size -= len(kept.pop(0)) + 1
            code = await child.wait()
        finally:
            watcher.cancel()
        out = "\n".join(kept)[-_OUTPUT_CHARS:]
        ended = f"stopped after {seconds} seconds" if child.timed_out else f"exit code {code}"
        if child.over_memory:
            ended = memory.over(child.limit_mb)
        text = f"{ended}\n{out}"
        return f"{text}\n[errors]\n{child.stderr_tail}" if child.stderr_tail else text


async def _kill_on(stop: threading.Event, child: ChildProcess) -> None:
    # A plain poll: the event is set from another thread, in another event loop.
    while not stop.is_set():
        await asyncio.sleep(0.1)
    child.kill()
