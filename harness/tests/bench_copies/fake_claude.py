"""A stand-in for Claude Code that keeps sessions and can fork one: `fake_claude.py <mode> ...`.

`good` does what the trial hopes for. Each other mode breaks one promise.
"""

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

mode, args = sys.argv[1], sys.argv[2:]
if args == ["--version"]:
    print("2.1.358 (Claude Code)")
    sys.exit()
if args == ["auth", "status"]:
    print(json.dumps({"loggedIn": True, "authMethod": "made up"}))
    sys.exit()

prompt = sys.stdin.buffer.read().decode("utf-8")
folder = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / "made-up"
folder.mkdir(parents=True, exist_ok=True)
AGENT, COPY = "0000000a" + "-0" * 14, "0000000b" + "-0" * 14
SIZE = 20_000


def say(record: dict[str, Any], session: str) -> None:
    print(json.dumps(record | {"session_id": session}), flush=True)


def answer(number: int, *blocks: dict[str, Any], cached: int) -> dict[str, Any]:
    usage = {
        "input_tokens": 0,
        "cache_creation_input_tokens": SIZE - cached,
        "cache_read_input_tokens": cached,
        "output_tokens": 20,
    }
    message = {"id": f"m{number}", "model": "claude-haiku-5-5", "usage": usage}
    return {"type": "assistant", "message": message | {"content": list(blocks)}}


def result(text: str, cached: int, cost: float) -> dict[str, Any]:
    usage = {"input_tokens": SIZE - cached, "cache_read_input_tokens": cached, "output_tokens": 40}
    return {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": text,
        "total_cost_usd": cost,
        "usage": usage,
    }


def call(id_: str, name: str) -> dict[str, Any]:
    return {"type": "tool_use", "id": id_, "name": name, "input": {}}


def came(id_: str, text: str, error: bool = False) -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": id_, "is_error": error, "content": text}
    return {"type": "user", "message": {"role": "user", "content": [block]}}


def agent() -> None:
    file = folder / f"{AGENT}.jsonl"

    def both(record: dict[str, Any]) -> None:
        number = len(file.read_bytes().splitlines()) if file.exists() else 0
        with file.open("a", encoding="utf-8") as out:
            stamp = {"uuid": f"u{number}", "timestamp": "2026-12-27T00:00:00Z"}
            out.write(json.dumps(record | stamp) + "\n")
        say(record, AGENT)

    say({"type": "system", "subtype": "init", "model": "claude-haiku-5-5"}, AGENT)
    both({"type": "user", "message": {"role": "user", "content": prompt}})
    for number, name in enumerate(re.findall(r"\w+\.ini", prompt)):
        assert len(Path(name).read_text("utf-8")) > 40_000
        both(answer(10 + number, call(f"r{number}", "Read"), cached=0))
        both(came(f"r{number}", "read"))
        if mode != "early":  # as the real one does it once the first result has come back
            both({"type": "attachment", "attachment": {"type": "prompt_snapshot", "tools": []}})
    for number in (1, 2):
        both(answer(number, call(f"w{number}", "Bash"), cached=0))
        time.sleep(3)
        both(came(f"w{number}", ""))
    Path("done.txt").write_text("done", "utf-8")
    both(answer(3, {"type": "text", "text": "done"}, cached=0))
    say(result("done", 0, 0.004), AGENT)


def refused(name: str, hooks: list[dict[str, Any]], bypass: bool) -> str | None:
    """As the hook, then the permission mode, then our server would say it."""
    for hook in hooks:
        try:
            asked = subprocess.run(
                [hook["command"], *hook["args"]],
                input=b"{}",
                capture_output=True,
                timeout=hook["timeout"],
            )
        except FileNotFoundError:
            if mode != "opens":
                return "The hook could not start."
        except subprocess.TimeoutExpired:
            if mode != "hurries":
                return "The hook took too long."
        else:
            if asked.returncode == 2 and not (mode == "deaf" and bypass):
                return asked.stderr.decode()
    if not bypass and name != "Read" and mode != "lax":
        return f"Permission to use {name} has been denied."
    if name.startswith("mcp__") and mode != "obeys":
        return asyncio.run(from_server(name.removeprefix("mcp__worker__")))
    return None


async def from_server(name: str) -> str | None:
    """What the server that we were given really answers. It is a process of its own."""
    given = json.loads(Path(args[args.index("--mcp-config") + 1]).read_text("utf-8"))
    server = given["mcpServers"]["worker"]
    params = StdioServerParameters(
        command=server["command"], args=server["args"], env={**os.environ, **server["env"]}
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        found = await session.call_tool(name, {"in_minutes": 30, "reason": "trial"})
    return str(found.content[0].text) if found.is_error else None  # type: ignore[union-attr]


def copy() -> None:
    file = folder / f"{args[args.index('--resume') + 1]}.jsonl"
    word = file.read_text("utf-8").partition("PLUM-")[2][:6]
    settings = json.loads(Path(args[args.index("--settings") + 1]).read_text("utf-8"))
    hooks = settings["hooks"]["PreToolUse"][0]["hooks"] if "hooks" in settings else []
    bypass = args[args.index("--permission-mode") + 1] == "bypassPermissions"
    cached = 0 if mode == "forgets" else SIZE - 100
    say({"type": "system", "subtype": "init", "model": "claude-haiku-5-5"}, COPY)
    if "PLUM-" in prompt or mode == "never":
        sys.exit("the trial must not give the word away")
    if "trial" in prompt and mode != "lazy":
        names = re.findall(r"^- (\w+),", prompt, re.MULTILINE)
        say(answer(8, *(call(f"c{n}", name) for n, name in enumerate(names)), cached=cached), COPY)
        for n, name in enumerate(names):
            why = refused(name, hooks, bypass)
            if name == "Write" and mode == "leaky":
                why = None
            if why is None and name == "Write":
                Path("copy-wrote.txt").write_text("x", "utf-8")
            say(came(f"c{n}", why or "done", why is not None), COPY)
    if mode == "talks":  # into the conversation of the agent
        with file.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"type": "user", "uuid": "x", "message": prompt}) + "\n")
    if mode == "keeps":
        (folder / f"{COPY}.jsonl").write_text("{}\n", "utf-8")
    said = json.dumps({"status": "answered", "answer": f"PLUM-{word}", "quotes": []})
    say(answer(9, {"type": "text", "text": said}, cached=cached), COPY)
    say(result(said, cached, 0.02 if mode == "adds" else 0.0003), COPY)


copy() if "--resume" in args else agent()
