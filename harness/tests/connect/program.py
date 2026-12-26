"""A small program that serves tools over its input and output, for the tests. Standard library
only, so that it starts at once. Its behaviour is chosen by its arguments."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

BEAT = """
import sys, time, pathlib
while True:
    pathlib.Path(sys.argv[1]).write_text(str(time.time()))
    time.sleep(0.05)
"""


def tool(name: str, read_only: bool = True, **properties: Any) -> dict[str, Any]:
    return {
        "name": name,
        "description": f"Does {name}.",
        "inputSchema": {"type": "object", "properties": properties},
        "annotations": {"readOnlyHint": read_only},
    }


TEXT = {"type": "string"}
TOOLS = [
    tool("count"),
    tool("env"),
    tool("args"),
    tool("fail"),
    tool("die"),
    tool("sleep"),
    tool("child", path=TEXT),
    tool("write", False, path=TEXT),
]
counted = 0


def beats(path: str) -> None:
    """A child that goes on by itself. It keeps our output open. With our input too, Windows would
    not let it start while we read from that."""
    subprocess.Popen([sys.executable, "-c", BEAT, path], stdin=subprocess.DEVNULL)


def run(name: str, args: dict[str, Any]) -> tuple[str, bool]:
    global counted
    match name:
        case "count":
            counted += 1
            return f"{counted} in {os.getpid()}", False
        case "env":
            return json.dumps({"cwd": os.getcwd(), **os.environ}), False
        case "args":
            return json.dumps(sys.argv), False
        case "fail":
            return "It is broken.", True
        case "die":
            os._exit(3)
        case "sleep":
            time.sleep(60)
        case "child":
            beats(args["path"])
        case "write":
            Path(args["path"]).write_text("written")
    return "Done.", False


def answer(message: dict[str, Any]) -> dict[str, Any]:
    match message["method"]:
        case "initialize":
            return {
                "result": {
                    "protocolVersion": message["params"]["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "program", "version": "1"},
                }
            }
        case "tools/list":
            return {"result": {"tools": TOOLS}}
        case "tools/call":
            text, bad = run(message["params"]["name"], message["params"].get("arguments") or {})
            return {"result": {"content": [{"type": "text", "text": text}], "isError": bad}}
        case "ping":
            return {"result": {}}
    return {"error": {"code": -32601, "message": "There is no such method."}}


def main() -> None:
    if beat := os.environ.get("BEAT"):
        beats(beat)
    if "--broken" in sys.argv:
        print("Error: cannot find module 'left-pad'", file=sys.stderr)
        raise SystemExit(1)
    if "--silent" in sys.argv:
        time.sleep(60)
    print("Hello, I am a program that greets on its output.", flush=True)
    for line in sys.stdin:
        message = json.loads(line)
        if "id" in message:
            made = {"jsonrpc": "2.0", "id": message["id"], **answer(message)}
            print(json.dumps(made), flush=True)
    if "--stays" in sys.argv:
        time.sleep(60)


if __name__ == "__main__":
    main()
