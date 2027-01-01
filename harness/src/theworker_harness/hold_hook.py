"""The hook that Claude Code asks before it runs a command (docs/UNDO.md).

Claude Code gives it the call as JSON on stdin. Exit code 0 lets it run, and exit code 2 refuses it,
with the words on stderr for the agent. It is started as `python -I -m theworker_harness.hold_hook
HOME RUN_ID`. Only a command that is on the list opens the database.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def decide(home_path: str, run_id: str, call: dict[str, Any]) -> str | None:
    """Why the call is refused, or None."""
    from .engines import outward

    given = call.get("tool_input")
    command = given.get("command") if isinstance(given, dict) else None
    if not isinstance(command, str):
        return None
    shell: outward.Shell = "powershell" if call.get("tool_name") == "PowerShell" else "bash"
    from .home import Home

    home = Home(Path(home_path), None)  # type: ignore[arg-type]  # the settings need no database
    hit = outward.held(command, shell, outward.settings(home).patterns)
    if hit is None:
        return None
    from .core import hold

    return hold.refusal(Home.open(Path(home_path)), run_id, hit, command, str(call.get("cwd", "")))


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    try:
        why = decide(sys.argv[1], sys.argv[2], json.loads(sys.stdin.read()))
    except Exception as error:  # what cannot be checked is not run
        why = f"Refused: TheWorker could not check this command ({type(error).__name__})."
    if why is None:
        return 0
    sys.stderr.write(why)
    return 2


if __name__ == "__main__":
    sys.exit(main())
