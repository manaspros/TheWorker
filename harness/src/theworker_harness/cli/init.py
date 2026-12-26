"""`worker init`: a commented config file, the starter skills, and what to type next."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from typing import TYPE_CHECKING

from .context import load_engines, open_home
from .output import OK, CliError, say
from .parse import Commands, add

if TYPE_CHECKING:
    from ..home import Home

_HEAD = """# Settings for `worker`. Lines that start with # do nothing.
# Keys are never written here, only the name of the environment variable that holds one.

# Claude Code and Codex are used when they are installed and signed in. To change one:
# [engines.claude]
# enabled = false
# model = "haiku"

# Any command can be an engine. It runs with your own rights.
# [engines.mytool]
# argv = ["mytool", "--headless"]

# A run that uses more memory than this, with all that it starts, is stopped. The first value is
# half of this computer's memory, and never more than 8.
# [limits]
# memory_gb = 8
"""

_NATIVE = {
    "SARVAM_API_KEY": """[engines.native]
model = "sarvam"

[models.sarvam]
api = "openai"
model = "sarvam-105b"
base_url = "https://api.sarvam.ai/v2"
key_env = "SARVAM_API_KEY"
max_tokens = 4000
extra = { reasoning_effort = "none" }
price = { input = 0.11, cached = 0.003, output = 0.28 }  # US dollars per million tokens
""",
    "ANTHROPIC_API_KEY": """[engines.native]
model = "claude"

[models.claude]
api = "anthropic"
model = "claude-opus-5-6"
key_env = "ANTHROPIC_API_KEY"
# Add price = { input = .., cached = .., output = .. } to use --max-usd with it.
""",
}


_HOW_TO_ADD = """To run real tasks, add an engine. Install and sign in to Claude Code or Codex, set
SARVAM_API_KEY or ANTHROPIC_API_KEY, or add a command of your own to
{config}:

  [engines.mytool]
  argv = ["python", "C:/path/to/mytool.py"]

The command runs in the task's folder, with your account's rights. It reads the prompt on stdin
and prints what it did. To say more, it ends with one of these lines:

  ASK: your question            the task waits for `worker answer`
  NEXT: 2 h waiting for a build     it continues after that time (m, h or d)
  CANNOT: the reason            the task waits for you

Your checks decide whether the task is done, not the command."""


def register(commands: Commands) -> None:
    add(
        commands,
        "init",
        "Set up: write a commented config.toml and add the starter skills.",
        "worker init",
        "init:init",
    )


def config_text(chosen: str | None) -> str:
    """The config file, with the model for `chosen` switched on and the others commented out."""
    parts = [_HEAD]
    parts.append(
        "\n# The built-in engine needs a model, billed to your own key. Once one is on,\n"
        "# `--engine auto` uses the built-in engine.\n"
    )
    for variable, block in _NATIVE.items():
        if variable == chosen:
            parts.append("\n" + block)
        else:
            parts.append("\n" + "".join(f"# {line}\n" for line in block.splitlines() if line))
    return "".join(parts)


def _offer_model() -> str | None:
    """Ask only what cannot be found out: whether to spend money on a key that is there."""
    present = [name for name in _NATIVE if os.environ.get(name)]
    if not present:
        say(
            "Built-in engine: no model key found. To use one, set SARVAM_API_KEY or "
            "ANTHROPIC_API_KEY for your user account and uncomment its lines in the file."
        )
        return None
    for name in present:
        if sys.stdin.isatty():
            reply = input(f"{name} is set. Use it for the built-in engine (billed to you)? [y/N] ")
            if reply.strip().lower() == "y":
                return name
        else:
            say(f"{name} is set. Uncomment its lines in the file to use the built-in engine.")
    return None


def _write_config(home: Home) -> None:
    path = home.config_file
    if path.exists():
        say(f"Kept your config, unchanged: {path}")
        return
    text = config_text(_offer_model())
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(text)
    except FileExistsError:
        say(f"Kept your config, unchanged: {path}")
    except OSError as error:
        raise CliError(f"Cannot write {path}: {error}") from error
    else:
        say(f"Wrote {path}")


def _add_starters(home: Home) -> None:
    from ..skills import registry
    from ..skills.package import SkillError

    try:
        digests = registry.add_starters(home)
    except (SkillError, OSError) as error:
        say(f"The starter skills could not be added: {error}")
        return
    drafts = [s for s in map(lambda d: registry.show(home, d), digests) if not s.approved]
    if drafts:
        names = ", ".join(s.name for s in drafts)
        say(f"Starter skills, unused until you approve them: {names}")
        say("  `worker skills show NAME`, then `worker skills approve DIGEST`")


def init(args: argparse.Namespace) -> int:
    home = open_home(args)
    _write_config(home)
    _add_starters(home)
    ready = [e.probe().name for e in load_engines(home).values() if e.probe().available]
    say(f"Engines ready: {', '.join(ready) or 'none yet (`worker engines` says why)'}")
    if not shutil.which("git"):
        say("git was not found. Subtasks need it.")
    say()
    say("Next, type:")
    if ready:
        say('  worker do "describe the goal" --check "a command that proves it" --write')
    else:
        say("  worker demo")
        say()
        say(_HOW_TO_ADD.format(config=home.config_file))
    return OK
