"""A process that runs an endless program, to be killed. Prints the id of the worker."""

from __future__ import annotations

import time

from theworker_harness.codemode.sandbox import Sandbox

with Sandbox((), code="while True: pass") as box:
    time.sleep(3)  # the interpreter has started by then
    print(box.pid, flush=True)
    time.sleep(100)
