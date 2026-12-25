"""A harness process that is killed while a chat's engine waits for a call that may be made.

python crash_chat.py HOME CHAT
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any, NoReturn

sys.path.insert(0, str(Path(__file__).parents[2]))

from tests.connect.support import Caller, adds
from theworker_harness.connect import broker
from theworker_harness.core import chat
from theworker_harness.home import Home


def stop_here(*_: Any, **__: Any) -> NoReturn:
    print("reached", flush=True)
    while True:
        time.sleep(60)


async def main() -> None:
    home = Home.open(Path(sys.argv[1]))
    broker._mark_sent = stop_here
    engine = Caller(home, adds("once"))
    async for _ in chat.send(home, {"fake": engine}, "ben", sys.argv[2], "Go"):
        pass


if __name__ == "__main__":
    asyncio.run(main())
