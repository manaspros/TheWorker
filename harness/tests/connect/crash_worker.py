"""A harness process for test_once.py. It makes the waiting calls, and stops at one place to be
killed there.

    python crash_worker.py HOME PLACE [SESSION CALLBACK]
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any, NoReturn

from theworker_harness.connect import broker, rows, signin
from theworker_harness.home import Home


def stop_here(*_: Any, **__: Any) -> NoReturn:
    print("reached", flush=True)
    while True:
        time.sleep(60)


def main() -> None:
    home, place = Home.open(Path(sys.argv[1])), sys.argv[2]
    match place:
        case "before the mark":
            broker._mark_sent = stop_here
        case "after the mark":
            mark = broker._mark_sent

            def marked(*args: Any) -> bool:
                mark(*args)
                stop_here()

            broker._mark_sent = marked  # type: ignore[assignment]
        case "after the answer":
            broker._finish = stop_here
        case "before the sign-in is noted":
            rows.record_sign_in = stop_here
            back = signin.finish(home, "ben", sys.argv[3], session_id="browser-ben")
            asyncio.run(back)
        case "nowhere":
            print("reached", flush=True)
    asyncio.run(broker.step(home))


if __name__ == "__main__":
    main()
