"""`worker demo`: the whole loop in a temporary folder, with no key and no network.

The model's answers are written in advance. Everything else is the real harness:
storage, the built-in loop, its file tools, the rewind, the check and the schedule.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .output import ERROR, OK, say, style
from .parse import Commands, add

if TYPE_CHECKING:
    from ..home import Home
    from ..native.models import Scripted

RATE_LINE = "Books are taxed at 5 percent. Everything else is taxed at 20 percent."

SHOP = """def total(items):
    \"\"\"items is a list of (kind, price) pairs.\"\"\"
    return round(sum(price * 1.20 for kind, price in items), 2)
"""

# A real conversation has to make room at three quarters of its model's window. This one is short.
LIMIT = 2_500

CHECK = """from shop import total

got = total([("book", 100), ("pen", 100)])
assert got == 225, f"total is {got}, it should be 225: check the tax on books"
"""


def register(commands: Commands) -> None:
    add(
        commands,
        "demo",
        "A scripted story of the harness at work (no key, no network).",
        "worker demo",
        "demo:demo",
    )


def demo(args: argparse.Namespace) -> int:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="worker-demo-", ignore_cleanup_errors=True) as folder:
        return _story(Path(folder))


def _handbook() -> str:
    lines = ["# Shop handbook", ""]
    lines += [
        f"{n}. Shift note {n}: count the till, lock the back door and write down what ran out."
        for n in range(1, 91)
    ]
    lines += ["", "## Tax", RATE_LINE, ""]
    lines += [f"Closing note {n}: cover the shelves and check the lights." for n in range(1, 31)]
    return "\n".join(lines) + "\n"


def _script() -> Sequence[Any]:
    from ..context.messages import ToolCall

    fix = {
        "path": "shop.py",
        "old": "price * 1.20",
        "new": 'price * (1.05 if kind == "book" else 1.20)',
    }
    return [
        # Attempt 1: looks the rate up, then claims success without changing anything.
        ToolCall("c1", "read_file", {"path": "handbook.md"}),
        ToolCall("c2", "read_file", {"path": "shop.py"}),
        "Done. Books are now taxed at 5 percent.\n",
        # Attempt 2: given the failed check, it makes the change.
        ToolCall("c3", "read_file", {"path": "shop.py"}),
        ToolCall("c4", "edit_file", fix),
        "I changed shop.py so that books are taxed at 5 percent.\n",
    ]


def _say_rewind(home: Home, task_id: str, model: Scripted) -> bool:
    """What left the conversation, from the stored events, and what the model was sent after it."""
    from ..store import events

    found = events.after(home.db, home.owner, task_id=task_id)
    removed = [
        e.data["data"]["tokens_removed"]
        for e in found
        if e.type == "note" and e.data["kind"] == "cut"
    ]
    if not removed:
        return False
    say(f"The conversation reached its limit, {LIMIT:,} tokens. That is small, for this demo only:")
    say("the usual limit is three quarters of what the model can read at once.")
    say(f"So about {sum(removed):,} tokens left the conversation. Of the handbook this stayed:")
    kept = next(r.text for m in model.requests[-1] for r in m.results if r.call_id == "c1")
    for line in kept.splitlines():
        say(f"  {line}")
    return True


def _story(root: Path) -> int:
    import asyncio

    from ..core import contracts, tasks
    from ..home import Home
    from ..native.engine import NativeEngine
    from ..native.models import Scripted
    from ..types import CommandCheck
    from . import render, runner

    home = Home.open(root / "data")
    work = root / "shop"
    work.mkdir()
    home.config_file.write_text(f"[context]\nlimit_tokens = {LIMIT}\n", encoding="utf-8")
    (work / "handbook.md").write_text(_handbook(), encoding="utf-8")
    (work / "shop.py").write_text(SHOP, encoding="utf-8")
    (work / "check.py").write_text(CHECK, encoding="utf-8")

    say(style("SCRIPTED DEMO", "bold"))
    say("The model's answers are written in advance. The files, the check, the rewind and")
    say("the schedule are real. No key, no network, nothing outside a temporary folder.")
    say()
    say("A shop taxes books like everything else. The task:")
    say('  worker do "Tax books at the rate in the handbook" --check "python check.py"')
    say('            --protect "check.py" --write')

    contract = contracts.record(
        work, [CommandCheck(argv=[sys.executable, "check.py"])], ["check.py"]
    )
    task_id = tasks.create(
        home,
        home.owner,
        "Tax books at the rate in the handbook",
        work,
        engine="scripted",
        access="workspace_write",
        contract=contract,
    )
    model = Scripted(_script())
    engines = {"scripted": NativeEngine(home, model=model)}

    say()
    say(style("Attempt 1", "bold"))
    asyncio.run(runner.run(home, engines, task_id))
    task = tasks.get(home, home.owner, task_id)
    proofs = tasks.proofs(home, home.owner, task_id)
    if not proofs or proofs[-1].passed or task.wake is None:
        say(style("The demo did not go as written: attempt 1 should have failed.", "red"))
        return ERROR
    say()
    if not _say_rewind(home, task_id, model):
        say(style("The demo did not go as written: attempt 1 should have made room.", "red"))
        return ERROR
    say()
    say(style("The engine said done. The check says no, so it is not done.", "yellow"))
    render.say_checks(proofs[-1].results)
    say(f"Next attempt: {render.clock(task.wake.due_at)}, {render.away(task.wake.due_at)}.")
    say("The demo does not wait for that. It does what `worker wake` does.")

    say()
    say(style("Attempt 2", "bold"))
    tasks.wake_now(home, home.owner, task_id)
    asyncio.run(runner.run(home, engines, task_id))
    task = tasks.get(home, home.owner, task_id)
    say()
    if task.status != "done":
        say(style("The demo did not go as written: the task is not proven.", "red"))
        return ERROR
    say(style("Proven done.", "green") + " These checks passed:")
    render.say_checks(tasks.proofs(home, home.owner, task_id)[-1].results)
    say()
    say("This was a scripted demo. For real work: worker doctor, then worker do.")
    home.db.close()
    return OK
