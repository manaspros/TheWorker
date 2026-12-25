"""The `mcp` package and its HTTP client take seconds to import, and most of what the harness does
never talks to a service. So the modules here that the core imports load them where they use them.
"""

from __future__ import annotations

import asyncio
from importlib import import_module


async def load() -> None:
    """In a thread, so that the rest goes on meanwhile. After it, importing them costs nothing."""
    await asyncio.to_thread(import_module, f"{__package__}.wire")
