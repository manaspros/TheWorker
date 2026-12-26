"""Installing a Python package after the yes, so that it writes nothing outside its own folder.

uv makes a program for each entry point that a package names, and takes a path as such a name. So
no package reaches uv as it came. uv only says which packages are needed. This code fetches the
ready-built files, compares their checksums, and writes each one anew, with names that stay inside.
From these uv installs, without an index.
"""

from __future__ import annotations

import asyncio
import configparser
import contextlib
import io
import lzma
import re
import shutil
import stat
import sys
import tomllib
import zipfile
import zlib
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

from ..engines.process import clean_env
from . import lookup, packages
from .model import Refused
from .packages import Made, Package
from .shown import brief, some

_MOST_BYTES = 1_500_000_000  # of all files of one installation
_BROKEN = (
    *(zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, ValueError),
    *(EOFError, zlib.error, lzma.LZMAError),
)
_AT_ONCE = 6
_SHORT_NAME = re.compile(r"~\d+(\.[^.]*)?$")  # such as ENTRY_~1.TXT
_SCRIPTS = ("console_scripts", "gui_scripts")
_SCRIPT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")


async def install(folder: Path, package: Package, hashes: Sequence[str], python: str = "") -> Made:
    if python and not Path(python).is_file():
        raise Refused("The Python that it was chosen for is not there now. Look at it again.")
    wanted = f"{package.name}{package.extras}=={package.version}"
    env, place = clean_env(packages.THEIR_UV), str(folder / "env")
    file = packages.uv_file()
    settings = ["--no-config"] if file is None else ["--config-file", str(file)]
    if not lookup.uv_places().indexes:
        settings.append("--no-index")
    # A version is named, or uv would look for a .python-version in the folders above.
    made = ["--quiet", "--no-project", "--python", python or ">=3.10", "--no-config", place]
    await packages.run(["uv", "venv", *made], folder, wanted, env)
    (folder / "wanted.txt").write_text(wanted, "utf-8")
    listed = folder / "pylock.toml"
    # Only ready-built packages: to build one runs its setup script.
    how = ["--only-binary", ":all:", "--python", place, "--format", "pylock.toml"]
    ask = ["uv", "pip", "compile", "--quiet", *settings, *how, "-o", str(listed)]
    await packages.run([*ask, str(folder / "wanted.txt")], folder, wanted, env)
    came, clean = folder / "came", folder / "clean"
    came.mkdir()
    clean.mkdir()
    chosen = _chosen(wanted, listed, _python(folder / "env"))
    parts = await _fetched(wanted, chosen, came)
    own = {p.partition(" ")[0]: p.split(" ")[2:] for p in parts}.get(_plain(package.name), [])
    if not own or not set(own) <= set(hashes):
        raise Refused(packages.NOT_THE_APPROVED.format(wanted))
    await asyncio.to_thread(_all_anew, came, clean)
    exact = [f"{part['name']}=={part['version']}" for part in chosen]
    # No .pyc files by uv: for that the Python in there would start, and run what was installed.
    only = ["--no-index", "--find-links", str(clean), "--no-deps", "--no-cache", "--no-config"]
    how = ["--only-binary", ":all:", "--no-compile-bytecode", "--link-mode", "copy"]
    await packages.run(
        ["uv", "pip", "install", "--quiet", *only, *how, "--python", place, "--", *exact],
        folder,
        wanted,
        clean_env(),
    )
    for path in (came, clean):
        shutil.rmtree(path)
    listed.unlink()
    await _compile(folder)
    return _read(folder, package, parts)


def _plain(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _python(env: Path) -> int:
    """The second number of its version: 12 of 3.12.1."""
    text = (env / "pyvenv.cfg").read_text("utf-8")
    found = re.search(r"(?m)^version(?:_info)?\s*=\s*3\.(\d+)", text)
    if found is None:
        raise Refused("uv made an environment without a version of Python.")
    return int(found[1])


def _chosen(wanted: str, listed: Path, python: int) -> list[dict[str, Any]]:
    """Each package with its files for this computer. uv takes the one that fits best."""
    out = []
    for part in tomllib.loads(listed.read_text("utf-8")).get("packages", []):
        files = [w for w in part.get("wheels", []) if "url" in w]
        fitting = [w for w in files if lookup.may_fit(_file(w["url"]), python)]
        if not fitting:
            if files:
                name = brief(part.get("name"), 80)
                raise Refused(f"{name}, which {wanted} needs, is not for this computer.")
            raise Refused(f"{wanted} cannot be prepared safely. {packages.NOT_ONLY_REGISTRY}")
        out.append({"name": _plain(part["name"]), "version": part["version"], "wheels": fitting})
    return out


def _file(url: str) -> str:
    return unquote(urlsplit(url).path).rpartition("/")[2]


async def _fetched(wanted: str, chosen: Sequence[Mapping[str, Any]], came: Path) -> tuple[str, ...]:
    """Each file into the folder, with the checksum that the list has for it. Returns the parts."""
    room = lookup.Room(_MOST_BYTES, wanted)
    gate = asyncio.Semaphore(_AT_ONCE)
    names = [_file(w["url"]) for part in chosen for w in part["wheels"]]
    if len({n.lower() for n in names}) < len(names):
        raise Refused(f"{wanted} was not installed: two files of it have one name.")

    async def one(wheel: Mapping[str, Any]) -> str:
        path = came / _file(wheel["url"])
        said = brief(path.name, 80)
        known = str(wheel.get("hashes", {}).get("sha256") or "").lower()
        async with gate:
            if urlsplit(wheel["url"]).scheme == "file":
                near = url2pathname(unquote(urlsplit(wheel["url"]).path))
                await asyncio.to_thread(shutil.copyfile, near, path)
                room.take(path.stat().st_size)
                found = await asyncio.to_thread(packages.digest_of, str(path))
            elif known:
                found = await lookup.download(wheel["url"], path, room)
            else:
                raise Refused(f"{wanted} was not installed: {said} has no checksum.")
        if known and found != known:
            raise Refused(f"{wanted} was not installed: {said} is not what was announced.")
        return f"sha256-{found}"

    work = [[asyncio.create_task(one(w)) for w in part["wheels"]] for part in chosen]
    tasks = [task for part in work for task in part]
    try:
        await asyncio.gather(*tasks)
    except BaseException:  # the others end before the folder is taken away
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    return tuple(
        sorted(
            " ".join([part["name"], part["version"], *sorted(t.result() for t in sums)])
            for part, sums in zip(chosen, work, strict=True)
        )
    )


def _all_anew(came: Path, clean: Path) -> None:
    with ThreadPoolExecutor(_AT_ONCE) as pool:
        list(pool.map(lambda path: _write_anew(path, clean / path.name), sorted(came.iterdir())))


async def _compile(folder: Path) -> None:
    """Python files are compiled once here, because the starts later write nothing.

    By the Python that the environment was made with, apart from it (-I -S): so nothing in the
    package is imported and no .pth file is read. Compiled files that a package brought are gone
    already, so each one is made here from the source beside it. Python compares the two at each
    import (checked-hash), and the hash of all files is made after this. A file that cannot be
    compiled stays as it is, so it does not matter if this fails."""
    env = folder / "env"
    said = re.search(r"(?m)^home\s*=\s*(.+?)\s*$", (env / "pyvenv.cfg").read_text("utf-8"))
    windows = sys.platform == "win32"
    base = Path(said[1]) / "python.exe" if said and windows else (env / "bin/python").resolve()
    alone = [str(base), "-I", "-S", "-B", "-m", "compileall", "-qq", "-f", "-j", "4"]
    how = ["--invalidation-mode", "checked-hash", *map(str, _sites(env))]
    with contextlib.suppress(Refused):
        await packages.run([*alone, *how], folder, "it", clean_env())


def _sites(env: Path) -> list[Path]:
    if sys.platform == "win32":
        return [env / "Lib" / "site-packages"]
    return sorted(env.glob("lib/*/site-packages"))


def _write_anew(source: Path, target: Path) -> None:
    """The same files in a new archive, or `Refused`. Two programs can read a crooked archive in
    two ways, so the one that was looked at here is the one that uv gets."""

    def bad(why: str) -> Refused:
        return Refused(f"{brief(source.name, 80)} was not installed, because {why}.")

    seen: set[str] = set()
    total = 0
    try:
        with (
            zipfile.ZipFile(source) as old,
            zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as new,
        ):
            for info in old.infolist():
                name = info.filename
                if not _stays_inside(info.orig_filename) or not _stays_inside(name):
                    raise bad("a file in it would lie outside its folder")
                if name in seen or stat.S_ISLNK(info.external_attr >> 16):
                    raise bad("it has links, or two files with one name")
                seen.add(name)
                total += info.file_size
                if total > 2 * _MOST_BYTES:
                    raise bad("it is too large")
                if info.is_dir() or "__pycache__" in name.lower().split("/"):
                    continue  # a compiled file need not be what the source beside it says
                fresh = zipfile.ZipInfo(name, info.date_time)
                fresh.external_attr, fresh.create_system = info.external_attr, info.create_system
                fresh.file_size = info.file_size
                with old.open(info) as given, new.open(fresh, "w") as out:
                    if re.fullmatch(r"[^/]+\.dist-info/entry_points\.txt", name, re.IGNORECASE):
                        given = io.BytesIO(_points(given.read(1_000_000), bad))
                    shutil.copyfileobj(given, out, 1 << 20)
    except _BROKEN as error:
        raise bad("its archive is broken") from error


def _stays_inside(name: str) -> bool:
    parts = name.removesuffix("/").split("/")
    if any(_SHORT_NAME.search(p) for p in parts):  # on Windows it can mean another file there
        return False
    return not re.search(r"[\\:\x00-\x1f]", name) and all(
        p not in ("", ".", "..") and not p.endswith((" ", ".")) for p in parts
    )


def _points(raw: bytes, bad: Any) -> bytes:
    """entry_points.txt, written anew once it was understood. No name of a program is a path."""
    said = configparser.ConfigParser(
        delimiters=("=",), interpolation=None, strict=False, default_section="\0"
    )
    said.optionxform = str  # type: ignore[assignment,method-assign]
    clean = configparser.ConfigParser(delimiters=("=",), interpolation=None, default_section="\0")
    clean.optionxform = str  # type: ignore[assignment,method-assign]
    try:
        said.read_string(raw.decode("utf-8-sig"))
        for section in said.sections():
            group = section.strip()
            if not re.fullmatch(r"[\w.-]+", group):
                raise bad("the list of its programs is not as it should be")
            if not clean.has_section(group):
                clean.add_section(group)
            for name, value in said.items(section):
                if group.lower() in _SCRIPTS and not (
                    _SCRIPT.fullmatch(name)
                    and re.fullmatch(r"[\w.]+\s*(:\s*[\w.]+\s*)?(\[.*\])?", value)
                ):
                    raise bad("the name of one of its programs is not only a name")
                clean.set(group, name, " ".join(value.split()))
    except (configparser.Error, UnicodeDecodeError) as error:
        raise bad("nobody can read the list of its programs") from error
    out = io.StringIO()
    clean.write(out)
    return out.getvalue().encode()


def _read(folder: Path, package: Package, parts: tuple[str, ...]) -> Made:
    env = folder / "env"
    windows = sys.platform == "win32"
    found = next(
        (
            d
            for d in metadata.distributions(path=[str(s) for s in _sites(env)])
            if _plain(d.metadata["Name"] or "") == _plain(package.name)
        ),
        None,
    )
    if found is None:
        raise Refused(f"{package.name} was not installed as uv says it is.")
    names = sorted(e.name for e in found.entry_points if e.group == "console_scripts")
    entry = package.entry or package.name
    if entry not in names and package.entry is None:
        entry = next(
            (n for n in names if _plain(n) == _plain(package.name)),
            names[0] if len(names) == 1 else "",
        )
    script = env / ("Scripts" if windows else "bin") / (f"{entry}.exe" if windows else entry)
    if entry not in names or not script.is_file():
        raise Refused(
            f"{package.name} has no program called {package.entry or package.name}."
            + (f" It has: {some(names)}." if names else " It cannot be started.")
        )
    return Made(str(folder), (str(script),), {str(script): packages.digest_of(str(script))}, parts)
