"""The same tasks with and without code mode (docs/CODE-MODE.md, HM08).

    uv run python -m bench.codemode              a scripted stand-in model: free, sizes only
    uv run python -m bench.codemode --save       the same, stored and printed as it is published
    uv run python -m bench.codemode --live MODEL  a real model, with --base-url and a key

The scripted model makes the calls a capable model would make. Its table shows how big the requests
are and how many there are. It does not show whether a real model finds the tools, writes a program
that works, or gets the task right: that is what `--live` is for, and it costs money.

The built-in engine, the broker, the sandbox and a local stand-in service are the real ones. Tokens
are the harness's estimate of the text sent, and "cached" is the part that repeats the start of the
request before it, which a provider may or may not charge less for.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from starlette.responses import Response

from tests.connect.standin import Standin
from tests.connect.support import Team
from theworker_harness.codemode import switch
from theworker_harness.context.messages import Message, ToolCall, message_tokens, tokens
from theworker_harness.core import chat
from theworker_harness.engines import registry
from theworker_harness.home import Home
from theworker_harness.native.models import ChatModel, OpenAICompatible, Scripted
from theworker_harness.types import ToolSpec

FEW, MANY = 0, 55  # tools on top of the four the tasks use


@dataclass(frozen=True)
class Task:
    name: str
    prompt: str
    rows: int  # lines in the list
    detail: int  # characters in one record
    direct: list[Any]  # what the scripted model does with the direct tools
    code: str  # and the program it writes instead
    done: Callable[[list[str]], bool]  # is this what had to be written?


def _ids(rows: int) -> list[int]:
    return [n for n in range(rows) if n % 40 == 7]


def _call(n: int, name: str, **args: Any) -> ToolCall:
    return ToolCall(str(n), f"notes__{name}", args)


def _wrote(wanted: str) -> Callable[[list[str]], bool]:
    return lambda notes: notes == [wanted]


def _tasks() -> list[Task]:
    short = Task(
        "one short call",
        "Say what the status of the service is.",
        0,
        0,
        [_call(1, "status"), "It is fine."],
        "print(notes__status())",
        lambda notes: notes == [],
    )
    tasks = [short]
    for rows in (20, 400):
        wanted = "overdue: " + " ".join(f"inv-{n}" for n in _ids(rows))
        tasks.append(
            Task(
                f"filter a list of {rows} rows",
                "Write one note 'overdue: ' followed by the ids of all overdue invoices.",
                rows,
                0,
                [_call(1, "list_invoices"), _call(2, "add_note", text=wanted), "Done."],
                "rows = notes__list_invoices()\n"
                "late = [r['id'] for r in rows if r['state'] == 'overdue']\n"
                "notes__add_note(text='overdue: ' + ' '.join(late))\n"
                "print(len(rows), 'rows,', len(late), 'overdue')",
                _wrote(wanted),
            )
        )
    for detail in (200, 4000):
        total = sum(n * 3 for n in range(10))
        tasks.append(
            Task(
                f"10 records of {detail:,} characters, then a sum",
                "Read invoices 0 to 9 one by one and write one note 'total: N' with their sum.",
                10,
                detail,
                [
                    [_call(n, "get_invoice", id=f"inv-{n}") for n in range(10)],
                    _call(11, "add_note", text=f"total: {total}"),
                    "Done.",
                ],
                "total = 0\n"
                "for n in range(10):\n"
                "    total += notes__get_invoice(id=f'inv-{n}')['amount']\n"
                "notes__add_note(text=f'total: {total}')\n"
                "print(total)",
                _wrote(f"total: {total}"),
            )
        )
    return tasks


class Invoices(Standin):
    """The stand-in service, with the tools these tasks need."""

    rows = 0
    detail = 0

    def _tools(self) -> list[dict[str, Any]]:
        def tool(name: str, said: str, read: bool, **args: str) -> dict[str, Any]:
            schema = {
                "type": "object",
                "properties": {k: {"type": v} for k, v in args.items()},
                "required": list(args),
            }
            found = {"name": name, "description": said, "inputSchema": schema}
            return found | ({"annotations": {"readOnlyHint": True}} if read else {})

        others = [
            tool(
                f"report_{n}",
                f"Build report number {n} of the account for a period, as a table of amounts.",
                True,
                start="string",
                end="string",
                currency="string",
                limit="integer",
            )
            for n in range(self.knobs.extra_tools)
        ]
        return [
            tool("status", "Says whether the service is working.", True),
            tool("list_invoices", "All invoices with their state.", True),
            tool("get_invoice", "One invoice with everything on it.", True, id="string"),
            tool("add_note", "Write a note.", False, text="string"),
            *others,
        ]

    async def _call(
        self, id_: Any, params: dict[str, Any], account: str, scopes: list[str], header: str
    ) -> Response:
        name, args = params["name"], params.get("arguments") or {}
        self.calls.append({"tool": name, "account": account, "args": args})
        if name == "list_invoices":
            late = set(_ids(self.rows))
            said = json.dumps(
                [
                    {"id": f"inv-{n}", "state": "overdue" if n in late else "paid", "amount": n * 3}
                    for n in range(self.rows)
                ]
            )
        elif name == "get_invoice":
            n = int(str(args["id"]).removeprefix("inv-"))
            said = json.dumps({"id": args["id"], "amount": n * 3, "history": "x" * self.detail})
        elif name == "add_note":
            self.notes.append({"account": account, "text": args["text"]})
            said = "done"
        else:
            said = "working"
        return self._answer(id_, {"content": [{"type": "text", "text": said}]})


@dataclass
class Measured:
    requests: list[tuple[int, int]] = field(default_factory=list)  # input and cached tokens
    output: int = 0
    seconds: float = 0
    right: bool = False
    _before: list[Message] = field(default_factory=list)

    def look(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> None:
        fixed = tokens(system) + sum(
            tokens(t.name + t.description + json.dumps(dict(t.schema))) for t in tools
        )
        sizes = [message_tokens(m) for m in messages]
        same = 0
        for old, new, size in zip(self._before, messages, sizes, strict=False):
            if old != new:
                break
            same += size
        self.requests.append((fixed + sum(sizes), fixed + same if self._before else 0))
        self._before = list(messages)


def _script(task: Task, code: bool, measured: Measured) -> ChatModel:
    if code:
        words = "invoice note status"
        steps: list[Any] = [
            ToolCall("1", "find_tools", {"words": words}),
            ToolCall("2", "run_code", {"code": task.code}),
            "Done.",
        ]
    else:
        steps = list(task.direct)

    def watched(step: Any) -> Any:
        def give(system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> Any:
            measured.look(system, messages, tools)
            said = Message("agent", step) if isinstance(step, str) else None
            calls = (step,) if isinstance(step, ToolCall) else step
            said = said or Message("agent", calls=tuple(calls))
            measured.output += message_tokens(said)
            return step

        return give

    return Scripted([watched(step) for step in steps])


async def _one(
    folder: Path, task: Task, code: bool, extra: int, live: ChatModel | None
) -> Measured:
    service = Invoices()
    service.rows, service.detail, service.knobs.extra_tools = task.rows, task.detail, extra
    service.start()
    home = Home.open(folder / "home")
    try:
        team = Team(home, folder, service)
        await team.connect("shared")
        await team.sign_in("ann", "team")
        team.allow("add_note")
        if code:
            switch.set_enabled(home, "ann", team.bot, True)
        measured = Measured()
        model = live or _script(task, code, measured)
        engine = registry._native(home, {"model": model}, None)
        began = time.monotonic()
        async for _ in chat.send(home, {"native": engine}, "ben", team.chat("ben"), task.prompt):
            pass
        measured.seconds = time.monotonic() - began
        measured.right = task.done([note["text"] for note in service.notes])
        if live is not None:
            # A real model's own count, as the run recorded it.
            used = json.loads(home.db.read().execute("SELECT usage FROM runs").fetchone()["usage"])
            measured.requests = [(used["input_tokens"], used["cached_tokens"])]
            measured.output = used["output_tokens"]
        return measured
    finally:
        home.db.close()
        service.stop()


async def measure(live: ChatModel | None = None) -> list[tuple[str, str, str, Measured]]:
    found = []
    for task in _tasks():
        for extra, many in ((FEW, "4 tools"), (MANY, f"{4 + MANY} tools")):
            for code in (False, True):
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                    measured = await _one(Path(folder), task, code, extra, live)
                found.append((task.name, many, "code" if code else "direct", measured))
    return found


def table(found: list[tuple[str, str, str, Measured]], live: bool) -> str:
    requests = "" if live else " requests | largest request |"
    lines = [
        f"| task | tools | arm |{requests} input tokens | of them cached |"
        " output | seconds | right |",
        "|" + " --- |" * (8 if live else 10),
    ]
    for task, many, arm, m in found:
        counted = "" if live else f" {len(m.requests)} | {max(a for a, _ in m.requests):,} |"
        lines.append(
            f"| {task} | {many} | {arm} |{counted} {sum(a for a, _ in m.requests):,} |"
            f" {sum(c for _, c in m.requests):,} | {m.output:,} | {m.seconds:.1f} |"
            f" {'yes' if m.right else 'no'} |"
        )
    return "\n".join(lines)


STORED = Path(__file__).parent / "results" / "codemode.json"


def as_stored(found: list[tuple[str, str, str, Measured]]) -> list[dict[str, Any]]:
    return [
        {
            "task": task.replace("filter a list of", "filter").removesuffix(", then a sum"),
            "tools": int(many.split()[0]),
            "arm": arm,
            "requests": len(m.requests),
            "input": sum(a for a, _ in m.requests),
            "cached": sum(c for _, c in m.requests),
            "output": m.output,
            "seconds": round(m.seconds, 1),
            "right": m.right,
        }
        for task, many, arm, m in found
    ]


def shown(column: str, value: float) -> str:
    return f"{value:.1f}" if column == "seconds" else f"{value:,}"


def line(direct: dict[str, Any], code: dict[str, Any]) -> str:
    """One row of the published table. Bold: where code mode is worse."""

    def cell(column: str) -> str:
        said = shown(column, code[column])
        worse = column != "cached" and code[column] > direct[column]
        return f"{shown(column, direct[column])} / " + (f"**{said}**" if worse else said)

    columns = ("requests", "input", "cached", "output", "seconds")
    cells = [code["task"], str(code["tools"]), *map(cell, columns)]
    return f"| {' | '.join(cells)} |"


def published(rows: list[dict[str, Any]]) -> str:
    """The table of docs/CODE-MODE.md: each cell is direct / code mode."""
    head = "| Task | Tools | Requests | Input tokens | of them cached | Output tokens | Seconds |"
    pairs = zip(rows[::2], rows[1::2], strict=True)
    return "\n".join([head, "|---|---|---|---|---|---|---|", *(line(*pair) for pair in pairs)])


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--live", metavar="MODEL", help="a real model. It costs money.")
    parser.add_argument("--save", action="store_true", help="store the scripted measurement")
    parser.add_argument("--base-url", default="https://api.sarvam.ai/v1")
    parser.add_argument("--key-env", default="SARVAM_API_KEY")
    given = parser.parse_args()
    live = None
    if given.live:
        if not os.environ.get(given.key_env):
            raise SystemExit(f"Set {given.key_env} to the key of the model's provider.")
        live = OpenAICompatible(given.live, given.base_url, key_env=given.key_env)
        print("A real model. Every arm of every task is one paid conversation.")
    found = asyncio.run(measure(live))
    if given.save and live is None:
        rows = as_stored(found)
        STORED.write_text(json.dumps({"rows": rows}, indent=1) + "\n", "utf-8", newline="\n")
        print(published(rows))
        return
    print(table(found, live is not None))
    if live is None:
        print("\nScripted model: sizes and request counts. It says nothing about success.")


if __name__ == "__main__":
    main()
