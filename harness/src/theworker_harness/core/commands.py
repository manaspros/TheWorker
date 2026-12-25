"""Command lines as a person types them: split the way this computer does, without a shell."""

from __future__ import annotations

import sys

_SHELL = ("&&", "||", "|", ";", ">", ">>", "<")


def split_command(text: str) -> list[str]:
    """Raises `ValueError` with words for the person."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        split = ctypes.windll.shell32.CommandLineToArgvW
        split.restype = ctypes.POINTER(wintypes.LPWSTR)
        count = ctypes.c_int()
        found = split(text, ctypes.byref(count)) if text.strip() else None
        argv = [found[i] for i in range(count.value)] if found else []
        if found:
            ctypes.windll.kernel32.LocalFree(found)
    else:
        import shlex

        try:
            argv = shlex.split(text)
        except ValueError as error:
            raise ValueError(f"--check {text!r}: {error}") from error
    if not argv:
        raise ValueError("--check needs a command.")
    if any(a in _SHELL for a in argv):
        raise ValueError(
            "--check runs one command without a shell. Use --check once per command, "
            "or put the steps in a script."
        )
    return argv


def join_command(argv: list[str]) -> str:
    """The line that `split_command` turns back into `argv` on this computer."""
    if sys.platform == "win32":
        import subprocess

        return subprocess.list2cmdline(argv)
    import shlex

    return shlex.join(argv)
