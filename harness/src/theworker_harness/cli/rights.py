"""What an engine can really do on this computer, said plainly.

Only limits an engine enforces are promised. Whatever can run commands does so as the person,
and nothing in the harness can stop that.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..types import Access, Contract, Engine

AS_YOU = (
    "runs as your own computer user, so it could do anything you can, "
    "including running `worker approve`."
)
ENGINES_WARNING = (
    "Command engines, and Claude Code or Codex when they may run commands, run as your own "
    "computer user. They could do anything you can, including running `worker approve`."
)


def _kind(engine: Engine) -> str:
    from ..engines.claude import ClaudeEngine
    from ..engines.codex import CodexEngine

    if isinstance(engine, ClaudeEngine):
        return "claude"
    if isinstance(engine, CodexEngine):
        return "codex"
    # The built-in loop says it is not local only unless it may run commands.
    if engine.name == "native":
        return "native"
    return "command"


def cannot_measure(engine: Engine) -> set[str]:
    """The limits that cannot be kept with this engine: it does not report what they count."""
    kind = _kind(engine)
    if kind == "command":
        return {"max_tokens", "max_microusd"}
    return {"max_microusd"} if kind == "codex" else set()


def runs_as_you(engine: Engine) -> bool:
    """Whether this engine can ever act with the person's own rights."""
    return _kind(engine) != "native" or engine.probe().local_only


def describe(name: str, engine: Engine, access: Access, contract: Contract | None) -> list[str]:
    """What `engine` can do with this access, and a warning when that includes acting as you."""
    kind = _kind(engine)
    label = {"claude": "Claude Code", "codex": "Codex", "native": "The built-in engine"}.get(
        kind, name
    )
    checks = contract is not None and any(c.kind == "command" for c in contract.checks)
    if kind == "command":
        return [
            f"The harness cannot limit what {name} reads or changes.",
            f"{name} {AS_YOU}",
        ]
    commands = kind == "native" and engine.probe().local_only
    if access == "full":
        return [f"Once you approve it, {label} can do anything here.", f"{label} {AS_YOU}"]
    if access == "read_only":
        said = {
            "claude": "Claude Code can read files here, but not change them or run commands.",
            "codex": "Codex runs in its own read-only sandbox, so it cannot change files.",
            "native": "The built-in engine can read files here, but not change them.",
        }[kind]
        return [f"{said} Add --write to let it."]
    said = f"{label} can change files in this folder."
    if kind == "codex":
        said = "Codex can change files and run commands, inside its own sandbox."
        return [said, f"{label} {AS_YOU}"]
    if checks:
        # The checks run code from the folder, which the engine may have just written.
        return [said + " The check commands run what it wrote.", f"{label} {AS_YOU}"]
    if commands:
        return [said + " It can also run commands.", f"{label} {AS_YOU}"]
    return [said]
