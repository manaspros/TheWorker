"""What a registry says about a package: which version, with which checksum, and who published it.

This is all that happens before a person says yes. Only small JSON is read, by this code and not by
npm or uv. Nothing of the package itself is fetched, so nothing that it brings can do anything.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import sys
import sysconfig
import tomllib
import zipfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import url2pathname

from . import packages
from .model import Refused
from .packages import Package
from .shown import brief

if TYPE_CHECKING:
    import httpx

LONGEST_S = 60.0
MOST_BYTES = 30_000_000  # the list of all versions of an old package can be some megabytes
_NPM_LIST = "application/vnd.npm.install-v1+json"
_PYPI_LIST = "application/vnd.pypi.simple.v1+json"
_HERE = ("127.0.0.1", "localhost", "::1")


@dataclass(frozen=True)
class Found:
    version: str
    hashes: tuple[str, ...]  # of the package; each file that is fetched has to have one of them
    source: str  # the host that says so
    publisher: str | None = None
    scripts: bool = False  # it wants to run something while it is installed
    python: str = ""  # of a Python package: the Python on this computer that it fits
    warnings: tuple[str, ...] = ()  # what a person should know before the yes, in sentences


class _NotThere(Exception):
    pass


async def look(package: Package) -> Found:
    """The one version that was asked for, or the newest one, as the registry names it now."""
    wanted = package.name + (f"@{package.version}" if package.version else "")
    try:
        async with asyncio.timeout(LONGEST_S):
            return await (_npm(package) if package.kind == "npm" else _pypi(package))
    except TimeoutError as error:
        raise Refused(f"The registry did not answer in time about {wanted}. Try again.") from error
    except _NotThere:
        raise Refused(f"The registry has no package called {package.name}.") from None
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError) as error:
        raise Refused(f"What the registry says about {wanted} cannot be understood.") from error


# --- npm ------------------------------------------------------------------------------------------


async def _npm(package: Package) -> Found:
    settings = packages.npm_settings()
    scope = package.name.partition("/")[0] if package.name.startswith("@") else ""
    base = settings.get(f"{scope}:registry") if scope else None
    base = (base or settings.get("registry") or packages.NPM).rstrip("/")
    address = f"{base}/{package.name.replace('/', '%2f')}"  # as npm writes it
    ask = _Ask(_npm_sign_in(settings, base), settings.get("cafile"), settings.get("https_proxy"))
    about = await ask.json(address, _NPM_LIST)
    versions: Mapping[str, Any] = about["versions"]
    tags = {str(t): str(v) for t, v in (about.get("dist-tags") or {}).items()}
    asked = package.version or "latest"
    version = tags.get(asked) or (asked if asked in versions else _newest(asked, versions))
    if version is None or version not in versions or not packages.NPM_EXACT.fullmatch(version):
        newest = tags.get("latest")
        raise Refused(
            f"The registry has no single version {asked} of {package.name}."
            + (f" The newest is {newest}." if packages.is_npm_version(newest) else "")
        )
    entry = versions[version]
    wanted = f"{package.name}@{version}"
    parts = [entry.get(k) or {} for k in packages.NPM_PARTS]
    if entry.get("_hasShrinkwrap") or not all(
        packages.from_npm_registry(str(spec)) for part in parts for spec in part.values()
    ):
        raise Refused(f"{wanted} cannot be prepared safely. {packages.NOT_ONLY_REGISTRY}")
    packages.npm_program(package, entry)
    hashes = packages.strong(entry["dist"].get("integrity"))
    if not hashes:
        raise Refused(
            f"{wanted} cannot be prepared safely. The registry gives no single checksum for it."
        )
    publisher, repository = await _npm_makers(ask, f"{address}/{version}")
    warnings = []
    if old := entry.get("deprecated"):
        why = f" They say: {brief(old)}" if isinstance(old, str) else ""
        warnings.append(f"Warning: its makers advise against using this version.{why}")
    if repository:
        warnings.append(
            f"The package says of itself that its code is at {repository}. Nobody checked that."
        )
    return Found(
        version,
        hashes,
        urlsplit(base).hostname or "",
        publisher,
        bool(entry.get("hasInstallScript")),
        warnings=tuple(warnings),
    )


AUTOMATIC = "an automatic workflow"


async def _npm_makers(ask: _Ask, address: str) -> tuple[str | None, str | None]:
    """Who published it, and where the package says that its code is. Only the long form of the
    entry has them, and not every registry gives that."""
    try:
        about = await ask.json(address, "application/json")
        user, code = about.get("_npmUser"), about.get("repository")
    except (_NotThere, Refused, AttributeError, ValueError):
        return None, None
    user = user if isinstance(user, dict) else {}
    name = user.get("name")
    publisher = brief(name, 100) if name and isinstance(name, str) else None
    # npm writes "GitHub Actions" there for every package that comes from a workflow, whoever's it
    # is. No person can have a name with a space.
    if user.get("trustedPublisher") or (publisher and " " in publisher):
        publisher = AUTOMATIC
    url = code.get("url") if isinstance(code, dict) else code
    said = re.fullmatch(
        r"(?:git\+)?(?:https?|ssh|git)://(?:[^@/\s]*@)?([\w.-]+/[\w./~-]+?)(?:\.git)?/?",
        url if isinstance(url, str) else "",
        re.ASCII,
    )
    return publisher, brief(said[1], 100) if said else None


def _newest(wanted: str, versions: Mapping[str, Any]) -> str | None:
    """Of the short forms 1, 1.2, ^1.2.3 and ~1.2.3. Longer ranges name no single version here."""
    found = re.fullmatch(r"([~^]?)(\d+)(?:\.(\d+))?(?:\.(\d+))?", wanted)
    if found is None:
        return None
    given = [int(n) for n in found.groups()[1:] if n is not None]
    low = (*given, 0, 0)[:3]
    if found[1] == "^":  # up to the first number that is not 0
        same = next((at + 1 for at, n in enumerate(given) if n), len(given))
    else:
        same = min(len(given), 2) if found[1] else len(given)
    fitting = [
        numbers
        for version in versions
        if re.fullmatch(r"\d+\.\d+\.\d+", version)
        and (numbers := tuple(int(n) for n in version.split("."))) >= low
        and numbers[:same] == low[:same]
    ]
    return ".".join(map(str, max(fitting))) if fitting else None


def _npm_sign_in(settings: Mapping[str, str], base: str) -> dict[str, str]:
    """npm notes a sign-in beside the address it is for: //host/path/:_authToken"""
    place = re.sub(r"^https?:", "", base) + "/"
    while place.count("/") >= 3:
        own = {
            n[len(place) + 1 :].lower(): v for n, v in settings.items() if n.startswith(place + ":")
        }
        if token := own.get("_authtoken"):
            return {"Authorization": f"Bearer {token}"}
        if both := own.get("_auth"):
            return {"Authorization": f"Basic {both}"}
        if (name := own.get("username")) and (word := own.get("_password")):
            plain = f"{name}:{base64.b64decode(word).decode()}"
            return {"Authorization": f"Basic {base64.b64encode(plain.encode()).decode()}"}
        place = place.rstrip("/").rpartition("/")[0] + "/"
    return {}


# --- Python ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Wheel:
    """A ready-built package. `url` is an address, or a path if it lies on this computer."""

    file: str
    url: str
    sha256: str
    about: str = ""  # the checksum of its METADATA, if that can be read alone
    needs_python: str = ""  # such as >=3.10

    @property
    def version(self) -> str:
        return self.file.split("-")[1]


async def _pypi(package: Package) -> Found:
    listed = await _wheels(package.name)
    wheels = listed.wheels
    asked = package.version if package.version != "latest" else None
    wanted = package.name + (f"=={asked}" if asked else "")
    keys = {w.version: _order(w.version) for w in wheels}
    if asked is not None:
        versions = [v for v, key in keys.items() if v == asked or key == _order(asked)][:1]
    else:  # the newest first, and unfinished ones only if there is no other
        known = {v: key for v, key in keys.items() if key is not None}
        final = {v: key for v, key in known.items() if key[2] == _FINAL}
        versions = sorted(final or known, key=lambda v: known[v], reverse=True)
    if not versions:
        raise Refused(
            f"{wanted} could not be installed. The registry has no ready-built package of it, and"
            " to build one runs code of its makers."
        )
    here = pythons()
    for chosen in versions:
        mine = [w for w in wheels if w.version == chosen]
        if python := _python_for(mine, here):
            break
    else:
        raise _not_here(wanted, [w for w in wheels if w.version == versions[0]], here)
    if not all(w.sha256 for w in mine):
        raise Refused(f"{wanted} could not be installed. The registry gives no checksum for it.")
    needs, more = await _metadata_of(mine[0], listed.ask)
    if any("@" in need for need in needs):
        raise Refused(f"{wanted} could not be installed. {packages.NOT_ONLY_REGISTRY}")
    if more:
        mine = [replace(w, needs_python=w.needs_python or more) for w in mine]
        python = _python_for(mine, here)
        if python is None:
            raise _not_here(wanted, mine, here)
    warnings = list(listed.warnings)
    if chosen != versions[0]:
        warnings.append(
            f"There is a newer version, {brief(versions[0], 60)}, but it is not for the Python on"
            " this computer."
        )
    hashes = tuple(sorted({f"sha256-{w.sha256}" for w in mine}))
    return Found(chosen, hashes, listed.source, python=python.program, warnings=tuple(warnings))


@dataclass(frozen=True)
class _Listed:
    wheels: list[Wheel]
    source: str
    ask: _Ask
    warnings: tuple[str, ...] = ()


async def _wheels(name: str) -> _Listed:
    """From the first of the person's places that has this package, as uv does it."""
    places = uv_places()
    ask = _Ask({}, os.environ.get("SSL_CERT_FILE"), None)
    if near := [w for folder in places.folders for w in _in_folder(folder, name)]:
        return _Listed(near, "a folder on this computer", ask)
    plain = re.sub(r"[-_.]+", "-", name).lower()
    for index in places.indexes:
        try:
            listed = await ask.json(f"{index.rstrip('/')}/{plain}/", _PYPI_LIST)
        except _NotThere:
            continue
        found = [
            _listed(f, f"{index.rstrip('/')}/{plain}/")
            for f in listed["files"]
            if str(f["filename"]).endswith(".whl") and not f.get("yanked")
        ]
        return _Listed(
            [w for w in found if _fits(w.file, plain)],
            urlsplit(index).hostname or "",
            ask,
            _status(name, listed.get("project-status")),
        )
    if places.folders:
        return _Listed([], "", ask)
    raise _NotThere


def _status(name: str, said: object) -> tuple[str, ...]:
    """PEP 792: what the index says about the whole project."""
    said = said if isinstance(said, dict) else {}
    status, reason = said.get("status"), said.get("reason")
    why = f" The reason given: {brief(reason)}" if reason else ""
    if status == "quarantined":
        raise Refused(f"The registry holds {name} back, because it may be harmful.{why}")
    if status == "archived":
        return (f"Warning: its makers have archived it, so no more fixes will come.{why}",)
    if status == "deprecated":
        return (f"Warning: its makers advise against using it.{why}",)
    return ()


def _listed(file: Mapping[str, Any], base: str) -> Wheel:
    about = file.get("core-metadata")
    sha256 = str((file.get("hashes") or {}).get("sha256") or "").lower()
    return Wheel(
        str(file["filename"]),
        urljoin(base, str(file["url"])),
        sha256 if re.fullmatch(r"[0-9a-f]{64}", sha256) else "",
        str(about.get("sha256") or "") if isinstance(about, dict) else "",
        str(file.get("requires-python") or ""),
    )


def _in_folder(folder: Path, name: str) -> Iterator[Wheel]:
    """The person's own folder of packages. The files are only hashed."""
    plain = re.sub(r"[-_.]+", "-", name).lower()
    for path in sorted(folder.glob("*.whl")):
        if _fits(path.name, plain):
            yield Wheel(path.name, str(path), packages.digest_of(str(path)), "here")


def _fits(file: str, plain: str) -> bool:
    parts = file.removesuffix(".whl").split("-")
    return len(parts) in (5, 6) and re.sub(r"[-_.]+", "-", parts[0]).lower() == plain


async def _metadata_of(wheel: Wheel, ask: _Ask) -> tuple[list[str], str]:
    """What it needs and for which Python it is, where that can be read without the package. If
    not, it is seen later."""
    try:
        if wheel.about == "here":
            text = await asyncio.to_thread(_metadata, wheel.url)
        elif wheel.about:
            raw = await ask.get(f"{wheel.url}.metadata", "*/*")
            if hashlib.sha256(raw).hexdigest() != wheel.about.lower():
                return [], ""
            text = raw.decode("utf-8", "replace")
        else:
            return [], ""
    except (_NotThere, OSError, zipfile.BadZipFile, KeyError):
        return [], ""
    head = re.split(r"\r?\n\r?\n", text, maxsplit=1)[0]
    python = re.search(r"(?mi)^Requires-Python:[ \t]*([^\r\n]*)", head)
    return re.findall(r"(?mi)^Requires-Dist:\s*([^;\r\n]*)", head), python[1] if python else ""


def _metadata(path: str) -> str:
    with zipfile.ZipFile(path) as archive:
        name = next(n for n in archive.namelist() if re.fullmatch(r"[^/]+\.dist-info/METADATA", n))
        with archive.open(name) as file:
            return file.read(1_000_000).decode("utf-8", "replace")


@dataclass(frozen=True)
class Python:
    program: str
    version: tuple[int, int, int]


def pythons() -> list[Python]:
    """Those that are surely here, without starting one: uv's own, and the one that runs this app.
    The kind that runs this app comes first, then the newest."""
    if given := os.environ.get("UV_PYTHON_INSTALL_DIR"):
        root = Path(given)
    elif sys.platform == "win32":
        root = Path(os.environ.get("APPDATA", "")) / "uv" / "python"
    else:
        data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        root = Path(data) / "uv" / "python"
    found = []
    for folder in sorted(root.glob("cpython-3.*")) if root.is_absolute() else []:
        said = re.match(r"cpython-(3)\.(\d{1,3})\.(\d{1,3})-", folder.name)
        program = folder / ("python.exe" if sys.platform == "win32" else "bin/python3")
        if said and int(said[2]) >= 10 and program.is_file():
            found.append(Python(str(program), (int(said[1]), int(said[2]), int(said[3]))))
    own = Python(str(getattr(sys, "_base_executable", sys.executable)), sys.version_info[:3])
    found.sort(key=lambda p: p.version, reverse=True)
    return sorted([*found, own], key=lambda p: p.version[1] != own.version[1])


def _python_for(wheels: list[Wheel], here: list[Python]) -> Python | None:
    fitting = (
        p
        for p in here
        for w in wheels
        if fits_python(w.needs_python, p.version) and may_fit(w.file, p.version[1])
    )
    return next(fitting, None)


def _not_here(wanted: str, wheels: list[Wheel], here: list[Python]) -> Refused:
    needs = next((w.needs_python for w in wheels if w.needs_python), "")
    if needs and not any(fits_python(needs, p.version) for p in here):
        known = ", ".join(dict.fromkeys(".".join(map(str, p.version)) for p in here))
        return Refused(
            f"{wanted} does not run here. It needs Python {brief(needs, 60)}, and this app found"
            f" {known}. Get that Python with `uv python install`, which is part of uv"
            " (https://docs.astral.sh/uv), or take another version."
        )
    return Refused(f"{wanted} does not run here. It has no ready-built package for this computer.")


def fits_python(needs: str, have: tuple[int, int, int]) -> bool:
    """For Requires-Python. What cannot be read counts as fitting: uv looks at it again."""
    for one in needs.split(","):
        said = re.match(r"\s*(>=|<=|==|!=|~=|>|<)\s*(\d{1,4}(?:\.\d{1,4}){0,2})(\.\*)?", one)
        if said is None:
            continue
        given = tuple(int(n) for n in said[2].split("."))
        want = (*given, 0, 0)[:3]
        same = have[: len(given)] == given if said[3] else have == want
        near = have[: max(len(given) - 1, 1)] == given[: max(len(given) - 1, 1)]
        fine = {
            ">=": have >= want,
            "<=": have <= want,
            ">": have > want,
            "<": have < want,
            "==": same,
            "!=": not same,
            "~=": have >= want and near,
        }[said[1]]
        if not fine:
            return False
    return True


def may_fit(file: str, python: int) -> bool:
    """By the marks in its name: which Python, and which system. Rather one too many."""
    if not re.fullmatch(r"[A-Za-z0-9_.+!-]+\.whl", file):
        return False
    pythons, abis, systems = (p.split(".") for p in file.removesuffix(".whl").split("-")[-3:])
    exactly, stable = f"cp3{python}", "abi3" in abis
    lasting = stable or "none" in abis  # then a later Python takes it too

    def takes(mark: str) -> bool:
        number = re.fullmatch(r"(?:py|cp)3(\d+)", mark)
        older = number is not None and int(number[1]) <= python
        return mark in ("py3", exactly) or (older and lasting)

    if not any(map(takes, pythons)) or not (lasting or exactly in abis):
        return False
    own = {"win32": "win", "darwin": "macosx"}.get(sys.platform, "linux")
    machine = re.split(r"[-]", sysconfig.get_platform())[-1].removeprefix("win_")
    return any(
        s == "any"
        or (own in s and (s.endswith((machine, "universal2")) or (own == "win" and s == machine)))
        for s in systems
    )


_FINAL = (1, 0)
type _Key = tuple[int, tuple[int, ...], tuple[int, int], int]


def _order(version: str) -> _Key | None:
    """For versions as PEP 440 writes them; None for one that cannot be compared."""
    found = re.fullmatch(
        r"v?(?:(\d+)!)?(\d+(?:\.\d+)*)(?:[-_.]?(a|alpha|b|beta|c|rc|pre|preview)[-_.]?(\d*))?"
        r"(?:(?:[-_.]?(?:post|rev|r)[-_.]?|-)(\d*))?(?:[-_.]?(dev)[-_.]?\d*)?(?:\+[a-z0-9.]+)?",
        version.lower(),
    )
    if found is None:
        return None
    numbers = [int(n) for n in found[2].split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    early = _FINAL
    if found[3]:
        early = ({"a": -3, "b": -2}.get(found[3][0], -1), int(found[4] or 0))
    if found[6]:
        early = (-9, 0)
    return int(found[1] or 0), tuple(numbers), early, int(found[5] or 0) + (found[5] is not None)


@dataclass(frozen=True)
class Places:
    indexes: tuple[str, ...]  # in the order in which uv asks them
    folders: tuple[Path, ...]


def uv_places() -> Places:
    """Where the person's own settings of uv say that packages come from."""
    file = packages.uv_file()
    try:
        said = tomllib.loads(file.read_text("utf-8-sig")) if file else {}
    except (OSError, ValueError):
        said = {}
    said = {**said, **(said.get("pip") or {})}
    env = os.environ
    listed = [i for i in said.get("index") or [] if isinstance(i, dict) and not i.get("explicit")]
    # Each may have a name in front: mine=https://...
    first = [re.sub(r"^[\w.-]+=(?=https?:)", "", w) for w in (env.get("UV_INDEX") or "").split()]
    first += (env.get("UV_EXTRA_INDEX_URL") or "").split()
    first += [str(i["url"]) for i in listed if i.get("url") and not i.get("default")]
    first += [str(u) for u in said.get("extra-index-url") or []]
    last = (
        env.get("UV_DEFAULT_INDEX")
        or env.get("UV_INDEX_URL")
        or next((str(i["url"]) for i in listed if i.get("url") and i.get("default")), None)
        or said.get("index-url")
        or packages.PYPI
    )
    none = (env.get("UV_NO_INDEX") or "").lower() in ("1", "true") or said.get("no-index") is True
    if near := env.get("UV_FIND_LINKS"):
        links = [near] if _folder(near) else re.split(r"[,\s]+", near)
    else:
        links = [str(link) for link in said.get("find-links") or []]
    folders = [found for link in links if (found := _folder(link)) is not None]
    return Places(() if none else (*first, str(last)), tuple(folders))


def _folder(link: str) -> Path | None:
    if link.startswith("file:"):
        link = url2pathname(unquote(urlsplit(link).path))
    path = Path(link).expanduser()
    return path if "://" not in link and path.is_dir() else None


# --- Asking ---------------------------------------------------------------------------------------


class _Ask:
    """Small answers only, from an address with https or on this computer. It follows no other
    address that an answer names, so a sign-in goes nowhere else."""

    def __init__(self, sign_in: Mapping[str, str], cafile: str | None, proxy: str | None) -> None:
        self._sign_in = dict(sign_in)
        self._cafile = cafile
        self._proxy = proxy

    async def json(self, url: str, kind: str) -> Any:
        raw = await self.get(url, kind)
        try:
            return await asyncio.to_thread(json.loads, raw)
        except ValueError as error:
            raise Refused(
                f"{_host(url)} does not answer in the form that this app reads (JSON). Add the"
                " command as it is written, which needs a second yes."
            ) from error

    async def get(self, url: str, kind: str) -> bytes:
        import httpx

        need_safe(url)
        try:
            async with (
                self.client() as client,
                client.stream("GET", url, headers={"Accept": kind, **self._sign_in}) as answer,
            ):
                if answer.status_code == 404:
                    raise _NotThere
                if answer.status_code != 200:
                    raise Refused(f"{_host(url)} answered with an error ({answer.status_code}).")
                raw = bytearray()
                async for chunk in answer.aiter_bytes():
                    raw += chunk
                    if len(raw) > MOST_BYTES:
                        raise Refused(f"What {_host(url)} says about this package is too long.")
                return bytes(raw)
        except (httpx.HTTPError, httpx.InvalidURL, OSError) as error:
            raise Refused(
                f"{_host(url)} could not be asked about this package. Look at your network, then"
                " try again."
            ) from error

    def client(self, *, follow: bool = False) -> httpx.AsyncClient:
        import httpx

        return httpx.AsyncClient(
            timeout=20, follow_redirects=follow, proxy=self._proxy, verify=self._trust()
        )

    def _trust(self) -> Any:
        if not self._cafile or not Path(self._cafile).is_file():
            return True
        import ssl

        return ssl.create_default_context(cafile=self._cafile)


class Room:
    """How much may still come, for all files of one installation together."""

    def __init__(self, most: int, wanted: str) -> None:
        self._left, self._wanted = most, wanted

    def take(self, size: int) -> None:
        self._left -= size
        if self._left < 0:
            raise Refused(f"{self._wanted} was not installed: it is too large with all it needs.")


async def download(url: str, path: Path, room: Room) -> str:
    """A file of a package into `path`. Returns its checksum, for the caller to compare."""
    import httpx

    need_safe(url)
    sign_in = next(
        (
            httpx.BasicAuth(unquote(index.username), unquote(index.password or ""))
            for index in map(urlsplit, uv_places().indexes)
            if index.username and index.netloc.rpartition("@")[2] == urlsplit(url).netloc
        ),
        None,
    )
    total = hashlib.sha256()
    ask = _Ask({}, os.environ.get("SSL_CERT_FILE"), None)
    try:
        async with (
            asyncio.timeout(packages.INSTALL_S),
            ask.client(follow=True) as client,
            client.stream("GET", url, auth=sign_in) as answer,
        ):
            for step in (*answer.history, answer):
                need_safe(str(step.url))
            if answer.status_code != 200:
                raise Refused(f"{_host(url)} answered with an error ({answer.status_code}).")
            with path.open("xb") as file:
                async for chunk in answer.aiter_bytes():
                    room.take(len(chunk))
                    total.update(chunk)
                    file.write(chunk)
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError) as error:
        raise Refused(
            f"{brief(path.name, 80)} could not be fetched from {_host(url)}. Try again."
        ) from error
    return total.hexdigest()


def need_safe(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in _HERE):
        raise Refused(f"{_host(url)} is not asked for packages, because its address has no https.")


def _host(url: str) -> str:
    return brief(urlsplit(url).hostname or "The registry", 100)
