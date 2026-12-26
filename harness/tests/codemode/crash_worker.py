"""A harness process for test_crash.py. It goes as far as one place and stops there to be killed.

    python crash_worker.py HOME PLACE [CHAT]

Without CHAT it continues the programs that may go on. With CHAT it is the process of a run: the
engine gives `run_code` a program that writes, in that chat.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any, NoReturn

# Run as a script, so the folder of the repository is not on the path yet.
sys.path.insert(0, str(Path(__file__).parents[2]))

from tests.codemode.support import WRITE_TWICE, runs
from tests.connect.support import Caller
from theworker_harness.codemode import run
from theworker_harness.connect import broker, vault
from theworker_harness.core import chat, links
from theworker_harness.home import Home


def stop_here(*_: Any, **__: Any) -> NoReturn:
    print("reached", flush=True)
    while True:
        time.sleep(60)


def after(function: Any) -> Any:
    def then_stop(*args: Any, **kwargs: Any) -> NoReturn:
        function(*args, **kwargs)
        stop_here()

    return then_stop


def stop_at(place: str) -> None:
    match place:
        case "before the claim":
            run._continue = stop_here
        case "after the claim":
            run._resume = stop_here
        case "before the mark":
            broker._mark_sent = stop_here
        case "after the mark":
            broker._mark_sent = after(broker._mark_sent)
        case "after the answer":
            broker._finish = stop_here
        case "after the result":
            broker._finish = after(broker._finish)
        case "after the record":
            answer = run._answer

            def recorded(*args: Any) -> Any:
                answer(*args)
                stop_here()

            run._answer = recorded  # type: ignore[assignment]
        case "together":
            print("reached", flush=True)
            while not Path(sys.argv[1], "go").exists():
                time.sleep(0.01)
        case "before the report":
            run._tell = stop_here
        case "after the report":
            run._tell = after(run._tell)
        case "after the card":
            run._pause = stop_here
        case "after the dump":
            run._mark = stop_here
        case "while the state is stored":
            seal = vault.seal

            def stored(tx: Any, id_: str, text: str) -> None:
                seal(tx, id_, text)
                if id_.startswith("program/"):
                    stop_here()

            vault.seal = stored
        case "before the state is stored" | "after the state is stored":
            seal = vault.seal

            def sealing(tx: Any, id_: str, text: str) -> None:
                if id_.startswith("program/"):
                    stop_here()
                seal(tx, id_, text)

            if place.startswith("before"):
                vault.seal = sealing
            else:
                run._pause = after(run._pause)
        case "nowhere":
            print("reached", flush=True)


async def main() -> None:
    home, place = Home.open(Path(sys.argv[1])), sys.argv[2]
    stop_at(place)
    if len(sys.argv) > 3:
        engine = Caller(home, runs(WRITE_TWICE))
        async for _ in chat.send(home, {"fake": engine}, "ben", sys.argv[3], "Go"):
            pass
    else:
        await links.programs_go_on(home)


if __name__ == "__main__":
    asyncio.run(main())
