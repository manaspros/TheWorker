"""One program that serves tools over its input and output, and everything it starts.

It is put in a job (Windows) or a process group like an engine, see `engines.process`, and ended
with all of its children. On Windows the system does that also when the harness is killed. On other
systems a killed harness closes the program's input, and a program that keeps to the protocol then
ends by itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio
import mcp_types as types
from mcp.client.client import Client
from mcp.client.session import ClientSession
from mcp.shared.message import SessionMessage

from ..engines.process import _SPAWN_FLAGS, _Tree
from ..home import Home
from . import commands, keep
from .commands import Start
from .model import MissingProgram, Refused, Stopped
from .rows import Link

LINE_LIMIT = 4_000_000
_TAIL = 4_000
_GRACE_S = 1.0  # to end by itself once its input is closed
_CHUNK = 65_536
_log = logging.getLogger(__name__)


class Child:
    """`errors` is the end of what it wrote about itself. It can hold anything: clean it first."""

    def __init__(self, process: asyncio.subprocess.Process, tree: _Tree) -> None:
        self.process = process
        self._tree = tree
        self._errors = bytearray()
        self.over = False
        self._listening = asyncio.create_task(self._listen())

    @classmethod
    async def start(cls, start: Start) -> Child:
        try:
            process = await asyncio.create_subprocess_exec(
                *start.argv,
                cwd=start.folder,
                env=dict(start.env),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=_SPAWN_FLAGS,
                start_new_session=sys.platform != "win32",
            )
        except (OSError, ValueError) as error:
            raise Stopped("not_found", "The program could not be started.") from error
        try:
            return cls(process, _Tree(process.pid))
        except OSError as error:
            process.kill()
            raise Stopped("not_found", "The program could not be started.") from error

    @property
    def errors(self) -> str:
        return self._errors.decode("utf-8", "replace").strip()

    async def read(self, into: anyio.abc.ObjectSendStream[SessionMessage | Exception]) -> None:
        """Its messages, one on each line. Other lines are ignored: many print a greeting."""
        stdout = self.process.stdout
        assert stdout is not None  # noqa: S101
        pending = bytearray()
        async with into:
            with contextlib.suppress(anyio.BrokenResourceError, anyio.ClosedResourceError):
                while chunk := await stdout.read(_CHUNK):
                    *lines, rest = chunk.split(b"\n")
                    for line in lines:
                        pending += line
                        if message := _message(bytes(pending)):
                            await into.send(message)
                        pending.clear()
                    pending += rest
                    if len(pending) > LINE_LIMIT:
                        _log.warning("a program wrote a line that is too long, so it was ended")
                        self._tree.kill()
                        break
        self.over = True

    async def write(self, out: anyio.abc.ObjectReceiveStream[SessionMessage]) -> None:
        stdin = self.process.stdin
        assert stdin is not None  # noqa: S101
        with contextlib.suppress(OSError, anyio.ClosedResourceError):
            async for message in out:
                text = message.message.model_dump_json(by_alias=True, exclude_unset=True)
                stdin.write(text.encode() + b"\n")
                await stdin.drain()

    async def _listen(self) -> None:
        stderr = self.process.stderr
        assert stderr is not None  # noqa: S101
        while chunk := await stderr.read(_CHUNK):
            self._errors += chunk
            del self._errors[:-_TAIL]

    async def end(self) -> None:
        """Always ends the whole tree: its children may go on when it has ended."""
        self.over = True
        try:
            if self.process.stdin is not None:
                self.process.stdin.close()
            deadline = asyncio.get_running_loop().time() + _GRACE_S
            while self.process.returncode is None and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.02)
        finally:
            self._tree.kill()
            self._listening.cancel()
            await asyncio.gather(self._listening, return_exceptions=True)
        # Now nothing holds its pipes any more, so this ends at once.
        with contextlib.suppress(TimeoutError, OSError, ValueError):
            await asyncio.wait_for(self.process.communicate(), 2 * _GRACE_S)


def _message(line: bytes) -> SessionMessage | None:
    if not line.strip().startswith(b"{"):
        return None
    try:
        return SessionMessage(types.jsonrpc_message_adapter.validate_json(line, by_name=False))
    except ValueError:
        return None


type _Streams = tuple[
    anyio.abc.ObjectReceiveStream[SessionMessage | Exception],
    anyio.abc.ObjectSendStream[SessionMessage],
]


@asynccontextmanager
async def _streams(child: Child) -> AsyncIterator[_Streams]:
    into, incoming = anyio.create_memory_object_stream[SessionMessage | Exception](0)
    outgoing, out = anyio.create_memory_object_stream[SessionMessage](0)
    async with anyio.create_task_group() as group, incoming, outgoing, out:
        group.start_soon(child.read, into)
        group.start_soon(child.write, out)
        try:
            yield incoming, outgoing
        finally:
            group.cancel_scope.cancel()


@asynccontextmanager
async def _opened(home: Home, held: Link) -> AsyncIterator[tuple[ClientSession, Child]]:
    if await asyncio.to_thread(commands.unfetched, home, held):  # the first start after the yes
        try:
            await commands.fetch(home, held.id)
        except MissingProgram as error:
            raise Stopped("missing_program", str(error), next_=error.next) from error
        except Refused as error:
            raise Stopped(commands.NOT_FETCHED, str(error)) from error
    start = await asyncio.to_thread(commands.to_run, home, held)
    await asyncio.to_thread(commands.need_unchanged, start)
    child = await Child.start(start)
    begun = False
    swapped: Stopped | None = None
    try:
        async with Client(_streams(child), cache=None, validate_tool_results=False) as client:
            try:  # now it has read its script
                await asyncio.to_thread(commands.need_unchanged, start)
            except Stopped as error:
                swapped = error
                raise
            begun = True
            yield client.session, child
    except Exception as error:
        if begun:
            raise
        if swapped is not None:
            raise swapped from None
        # It ended, or said something else than such a program says.
        await asyncio.sleep(0.1)
        code = child.process.returncode
        how = "did not answer as a service does" if code is None else f"ended at once (code {code})"
        raise Stopped("stopped", f"The program {how}.", child.errors) from error
    finally:
        ending = asyncio.ensure_future(child.end())
        try:
            await asyncio.shield(ending)
        except asyncio.CancelledError:
            await ending
            raise


@asynccontextmanager
async def session(home: Home, held: Link, run_id: str | None) -> AsyncIterator[ClientSession]:
    """The program of this connection. During a run it stays open between calls, so it can keep
    what it has in memory; outside of one it is started for this use alone."""

    def alive(opened: tuple[ClientSession, Child]) -> bool:
        return not opened[1].over and commands.allowed(home, held)

    key = f"{held.id} {held.epoch}"
    async with keep.use(run_id, key, lambda: _opened(home, held), alive) as (found, _):
        yield found
