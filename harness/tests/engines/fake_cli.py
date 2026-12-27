"""A stand-in for `claude`, `codex` or any command: `fake_cli.py <behaviour> <folder> [args...]`.

It records what it was given in <folder>/seen.json, then behaves as asked.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

behaviour, folder = sys.argv[1], Path(sys.argv[2])
if sys.argv[3:] == ["features", "list"]:  # Codex names what can be switched off
    known = folder / "features.txt"
    with (folder / "asked.txt").open("a") as asked:
        asked.write("x")
    if not known.exists():
        sys.exit("error: unrecognized subcommand 'features'")
    print(known.read_text("utf-8"))
    sys.exit()
sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
prompt = sys.stdin.buffer.read().decode("utf-8")
args = sys.argv[3:]

seen = {"args": args, "prompt": prompt, "env": dict(os.environ), "cwd": os.getcwd()}
if "--mcp-config" in args:
    seen["mcp"] = json.loads(Path(args[args.index("--mcp-config") + 1]).read_text("utf-8"))
if "--settings" in args:
    seen["settings"] = json.loads(Path(args[args.index("--settings") + 1]).read_text("utf-8"))
if "--append-system-prompt-file" in args:
    path = args[args.index("--append-system-prompt-file") + 1]
    seen["system"] = Path(path).read_text("utf-8")
if "--system-prompt-file" in args:
    path = args[args.index("--system-prompt-file") + 1]
    seen["whole_system"] = Path(path).read_text("utf-8")
seen["there"] = os.listdir()
for value in args:
    if value.endswith("prompt.md"):
        seen["prompt_file"] = Path(value).read_text("utf-8")
(folder / "seen.json").write_text(json.dumps(seen), "utf-8")


def say(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def grandchild() -> None:
    """A process of our own that inherits stdout and outlives us unless the tree is killed."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    (folder / "grandchild.pid").write_text(str(child.pid), "utf-8")


replay = folder / "replay.jsonl"
lines = replay.read_text("utf-8").splitlines(keepends=True) if replay.exists() else []

if behaviour == "replay":
    say("".join(lines))
elif behaviour == "linger":
    grandchild()
    say("".join(lines))
elif behaviour == "die":
    say("".join(lines[: len(lines) // 2]) + '{"type":"assist')
    sys.stderr.write("fatal: key " + os.environ.get("ANTHROPIC_API_KEY", "none") + " rejected\n")
    sys.stderr.flush()
    os._exit(3)
elif behaviour == "garbage":
    say('not json\n[1,2]\n{"type":"assistant"}\n{"type":"from_the_future"}\n\xff\xfe\n')
    say('{"type":"item.completed","item":5}\n' + "x" * 300_000 + "\n")
    say("".join(lines))
elif behaviour == "hang":
    grandchild()
    say("".join(lines[:2]))
    time.sleep(60)
elif behaviour == "hog":
    say("".join(lines))
    take = "import time; held = bytearray(b'x') * (400 << 20); time.sleep(60)"
    child = subprocess.Popen([sys.executable, "-c", take])
    (folder / "grandchild.pid").write_text(str(child.pid), "utf-8")
    time.sleep(60)
elif behaviour == "slow":
    say("".join(lines))
    time.sleep(0.6)
elif behaviour == "silent":
    pass
elif behaviour == "fail":
    say("".join(lines))
    sys.stderr.write((folder / "stderr.txt").read_text("utf-8"))
    sys.stderr.flush()
    os._exit(int((folder / "exit.txt").read_text("utf-8")))
else:
    sys.exit(f"unknown behaviour {behaviour}")
