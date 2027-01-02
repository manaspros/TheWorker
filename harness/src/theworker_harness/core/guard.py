"""Runs one Python step of saved work and watches what it loads (docs/SAVED-WORK.md).

`piece.run` copies this file out of the package and starts it with the person's Python, so it needs
the standard library only: `guard.py CONFIG MODE TARGET [ARGS]`. A file of the person's folder is
executed only if the yes covers it and its bytes, read at that moment, are the approved ones, and
no other program is started. A refusal ends the process, so no script can catch it.

This guards against change, and against code that appears beside a script. It is no sandbox: a
script that is written to get around it can.
"""

from __future__ import annotations

import builtins
import marshal
import os
import sys
from hashlib import sha256
from types import FrameType, ModuleType
from typing import Any, NoReturn

REFUSED = 97  # the exit code of a step that was stopped
_STARTS = frozenset(
    {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile"}
    | {"os.startfile/2", "_winapi.CreateProcess"}
)


def _stop(why: str) -> NoReturn:
    try:
        sys.stdout.flush()
    finally:
        os.write(2, f"TheWorker stopped the saved script: {why}.\n".encode("utf-8", "replace"))
        os._exit(REFUSED)


def _real(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


class _Watch:
    def __init__(self, config: dict[str, Any]) -> None:
        self.root = _real(config["root"])
        self.own = _real(config["own"])
        self.pins = {os.path.normcase(name): digest for name, digest in config["pins"].items()}
        # Installed packages and the standard library are not covered, also in a venv in the folder.
        self.installed = [_real(os.path.dirname(os.__file__))]
        self.installed += [
            _real(p) for p in sys.path if p.endswith(("site-packages", "dist-packages"))
        ]

    def name(self, path: str) -> str | None:
        """Its name in the folder, if it is a file that the yes has to cover."""
        real = _real(path)
        if any(real.startswith(there + os.sep) for there in self.installed):
            return None
        # A link in the folder that leads out is of the folder too.
        for at in (real, os.path.normcase(os.path.abspath(path))):
            if at.startswith(self.root + os.sep):
                return at[len(self.root) + 1 :]
        return None

    def verified(self, path: str) -> bytes:
        """The bytes of a file that may be executed."""
        with open(path, "rb") as file:
            data = file.read()
        name = self.name(path)
        if name is not None and self.pins.get(name) != sha256(data).hexdigest():
            _stop(f"{name} is not a file that your yes covers, or it changed since")
        return data

    def from_folder(self, frame: FrameType | None) -> bool:
        """Whether a file of the folder or of the script asked for this."""
        while frame is not None:
            path = frame.f_code.co_filename
            if not path.startswith("<") and "ctypes" not in path:
                return self.name(path) is not None or _real(path).startswith(self.own + os.sep)
            frame = frame.f_back
        return False

    def hook(self, event: str, args: tuple[Any, ...]) -> None:
        if event == "exec":
            path = getattr(args[0], "co_filename", "")
            if path and not path.startswith("<") and self.name(path) is not None:
                # A template of the folder that an installed package runs is data, not covered.
                source = path.lower().endswith((".py", ".pyw"))
                if source or self.from_folder(sys._getframe(1)):
                    self.verified(path)
        elif event == "import" and args[1]:  # an extension module
            self.verified(args[1])
        elif event == "open" and isinstance(args[0], str) and args[0].endswith(".pyc"):
            if self.name(args[0]) is not None:
                _stop(f"{self.name(args[0])} is a compiled file, which cannot be read")
        elif event in _STARTS:
            _stop("it tried to start another program")
        elif event == "ctypes.dlopen" and self.from_folder(sys._getframe(1)):
            _stop("it tried to load a library with ctypes, which can start another program")


def main() -> None:
    with open(sys.argv[1], "rb") as file:
        config = marshal.load(file)  # noqa: S302 - written by piece.run
    mode, target, rest = sys.argv[2], sys.argv[3], sys.argv[4:]
    watch = _Watch(config)
    # As Python sets it: the folder of the script, or where it runs for `-m` and `-c`.
    del sys.path[0]
    if mode == "file":
        if os.path.isdir(target):
            target = os.path.join(target, "__main__.py")
        first = os.path.dirname(os.path.realpath(target))
    else:
        first = os.getcwd() if mode == "module" else ""
    if config["path"]:
        sys.path.insert(0, first)
    sys.addaudithook(watch.hook)
    if mode == "module":
        import runpy

        sys.argv = [target, *rest]
        runpy.run_module(target, run_name="__main__", alter_sys=True)
        return
    main_module = ModuleType("__main__")
    main_module.__dict__["__builtins__"] = builtins
    if mode == "file":
        path = os.path.abspath(target)
        main_module.__file__ = path
        sys.argv = [target, *rest]
        code = compile(watch.verified(path), path, "exec", dont_inherit=True)
    else:
        sys.argv = ["-c", *rest]
        code = compile(target, "<string>", "exec", dont_inherit=True)
    sys.modules["__main__"] = main_module
    exec(code, main_module.__dict__)  # noqa: S102


if __name__ == "__main__":
    main()
