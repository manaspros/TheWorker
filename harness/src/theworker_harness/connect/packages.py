"""Packages that a command starts: which one, which version, and installing it without running it.

`npx some-server` fetches whatever is newest today and runs it. Here a person first says yes to one
version with the checksum that the registry gives for it, see `lookup`. Only then `install` fetches
it, into a folder of the harness, and what runs is the file in there.

The yes is for running it, and no reason to let it write elsewhere. So nothing that a package brings
may choose a program, a settings file or a registry. The installer gets settings of ours, with only
the registries, sign-ins and proxies of the person in them. npm cannot start a program at all, and
every part has to come from a registry. For Python packages see `wheels`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import uuid
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from ..autostart import paths
from ..engines import memory
from ..engines.process import ChildProcess, clean_env, resolve_program
from .model import MissingProgram, Refused
from .shown import brief, some

Kind = Literal["npm", "pypi", "image", "other"]
INSTALL_S = 300.0
NPM = "https://registry.npmjs.org"
PYPI = "https://pypi.org/simple"
NPM_PARTS = ("dependencies", "optionalDependencies", "peerDependencies")
_NPM = re.compile(
    # A version, a range or a tag. Not `a@npm:b`, which is b in the folder of a, and no address.
    r"(?P<name>(?:@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*)"
    r"(?:@(?P<v>[0-9A-Za-z.^~<>=|*+ -]+))?"
)
_PYPI = re.compile(
    r"(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)(?P<extras>\[[A-Za-z0-9,._-]+\])?"
    r"(?:(?:==|@)(?P<v>[^=@<>!~,;\s/]+))?"
)
NPM_EXACT = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?")
_PYPI_EXACT = re.compile(r"\d+(?:\.\d+)*(?:[a-z0-9.+!-]*)", re.IGNORECASE)
# Of `docker run`: options that say nothing about which program runs in the container.
_DOCKER_PLAIN = re.compile(r"-[it]{1,2}|--(interactive|tty|rm|init|quiet|read-only)|-q")
_DOCKER_VALUES = frozenset(
    (
        *("-e", "--env", "--name", "--network", "--net", "--network-alias", "-u", "--user", "-l"),
        *("--label", "--platform", "--pull", "-m", "--memory", "--cpus", "-w", "--workdir", "-h"),
        *("--hostname", "--add-host", "--dns", "--cap-drop", "--shm-size", "--ulimit"),
        *("--pids-limit", "--restart", "--log-driver", "--stop-timeout"),
    )
)
# These bring something of this computer into it, or let it out.
_DOCKER_BRINGS = frozenset(
    (
        *("-v", "--volume", "--mount", "--env-file", "--entrypoint", "--device", "--gpus", "-p"),
        *("--publish", "--cap-add", "--security-opt", "--runtime", "--volumes-from", "--tmpfs"),
        *("--pid", "--ipc", "--userns", "--privileged"),
    )
)


@dataclass(frozen=True)
class Package:
    kind: Kind
    name: str
    version: str | None  # as it was asked for; None if nothing was said
    exact: bool  # one version and no other, whenever it is asked for
    entry: str | None = None  # the program inside, if it was named
    extras: str = ""
    args: tuple[str, ...] = ()  # what the program itself gets
    values: tuple[int, ...] = ()  # an image: which words are NAME=value for it
    loose: str = ""  # why it is not exact, although its version is


@dataclass(frozen=True)
class Made:
    """What was installed after the yes."""

    folder: str
    argv: tuple[str, ...]  # what starts it, with full paths
    files: Mapping[str, str]  # path -> hash of those that are looked at once more when it starts
    parts: tuple[str, ...]  # name, version and checksum of everything in it
    whole: str = ""  # of every file in the folder, see `digest_of_all`
    differs: tuple[str, ...] = ()  # to the parts that a person said yes to before

    @classmethod
    def of(cls, raw: Mapping[str, Any]) -> Made:
        lists = {n: tuple(raw[n]) for n in ("argv", "parts", "differs")}
        return cls(**{**raw, **lists})

    @property
    def brings(self) -> str:
        return hashlib.sha256("\n".join(self.parts).encode()).hexdigest()

    def not_the_same(self, before: Sequence[str]) -> tuple[str, ...]:
        """In sentences, what differs from the parts that were there before."""
        old, new = ({p.split(" ")[0]: p for p in parts} for parts in (before, self.parts))

        def version(part: str | None) -> str:
            return brief(part.split(" ")[1], 60) if part else "nothing"

        return tuple(
            f"{brief(name, 80)}: {version(old.get(name))} before, {version(new.get(name))} now"
            for name in sorted({*old, *new})
            if old.get(name) != new.get(name)
        )


def of(words: Sequence[str]) -> Package | None:
    """The package that these words start, or None for a plain program."""
    if not words:
        return None
    runner, rest = plain(words[0]), list(words[1:])
    if runner in ("npx", "bunx", "pnpx"):
        return _npx(rest)
    if (runner, *rest[:1]) in (("npm", "exec"), ("npm", "x"), ("pnpm", "dlx"), ("yarn", "dlx")):
        return _npx(rest[1:])
    if (runner, *rest[:1]) == ("bun", "x"):
        return _npx(rest[1:])
    if runner == "uvx":
        return _uvx(rest, ("--from",))
    if (runner, *rest[:2]) == ("uv", "tool", "run"):
        return _uvx(rest[2:], ("--from",))
    if (runner, *rest[:1]) == ("pipx", "run"):
        return _uvx(rest[1:], ("--spec",))
    if runner in ("docker", "podman"):
        if rest[:1] == ["run"]:
            return _image(words, 2)
        if rest[:2] == ["container", "run"]:
            return _image(words, 3)
        return Package("other", " ".join([runner, *rest[:1]]), None, False)
    return None


def plain(program: str) -> str:
    name = re.split(r"[\\/]", program)[-1].lower()
    return re.sub(r"\.(exe|cmd|bat|ps1)$", "", name)


def _npx(rest: list[str]) -> Package:
    wanted: str | None = None
    while rest and rest[0].startswith("-"):
        option = rest.pop(0)
        if option in ("-y", "--yes", "-q", "--quiet", "--prefer-online", "--no-install", "--"):
            continue
        if option in ("-p", "--package") and rest and wanted is None:
            wanted = rest.pop(0)
        elif option.startswith("--package=") and wanted is None:
            wanted = option.partition("=")[2]
        else:
            return Package("other", " ".join([option, *rest[:1]]), None, False)
    if rest[:1] == ["--"]:
        rest.pop(0)
    entry = None
    if wanted is None:
        if not rest:
            return Package("other", "npx", None, False)
        wanted = rest.pop(0)
    elif rest:
        entry = rest.pop(0)
    if rest[:1] == ["--"]:
        rest.pop(0)
    found = _NPM.fullmatch(wanted)
    if found is None:
        return Package("other", wanted, None, False, args=tuple(rest))
    version = found["v"]
    exact = version is not None and bool(NPM_EXACT.fullmatch(version))
    return Package("npm", found["name"], version, exact, entry, args=tuple(rest))


def _uvx(rest: list[str], sources: tuple[str, ...]) -> Package:
    wanted: str | None = None
    while rest and rest[0].startswith("-"):
        option = rest.pop(0)
        if option in ("-q", "--quiet", "--isolated", "--refresh", "--no-cache"):
            continue
        name, equals, value = option.partition("=")
        if name in sources and wanted is None and (equals or rest):
            wanted = value if equals else rest.pop(0)
        else:  # such as --with, which adds packages that nobody fixed
            return Package("other", " ".join([option, *rest[:1]]), None, False)
    if not rest:
        return Package("other", "uvx", None, False)
    entry = rest.pop(0)
    found = _PYPI.fullmatch(wanted or entry)
    if found is None:
        return Package("other", wanted or entry, None, False, args=tuple(rest))
    version = found["v"]
    exact = version is not None and version != "latest" and bool(_PYPI_EXACT.fullmatch(version))
    return Package(
        "pypi",
        found["name"],
        version,
        exact,
        entry if wanted else None,
        found["extras"] or "",
        tuple(rest),
    )


def _image(words: Sequence[str], at: int) -> Package:
    values: list[int] = []
    brings: list[str] = []
    while at < len(words) and words[at].startswith("-"):
        option, equals, _ = words[at].partition("=")
        if option in ("-e", "--env"):
            values.append(at if equals else at + 1)
        if option in _DOCKER_BRINGS:
            brings.append(option)
        elif option not in _DOCKER_VALUES and not _DOCKER_PLAIN.fullmatch(words[at]):
            # It may take the next word or not, so nobody can say which word is the image.
            return Package("other", f"docker run {option}", None, False, values=tuple(values))
        takes = option in _DOCKER_VALUES or option in _DOCKER_BRINGS - {"--privileged"}
        at += 2 if takes and not equals else 1
    if at >= len(words):
        return Package("other", "docker run", None, False)
    image, args = words[at], tuple(words[at + 1 :])
    name, sign, digest = image.partition("@")
    if sign and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        loose = (
            f"The image is fixed, but {', '.join(dict.fromkeys(brings))} brings something into it"
            " that this app does not check."
            if brings
            else ""
        )
        return Package("image", name, digest, not brings, None, "", args, tuple(values), loose)
    head, colon, tag = name.rpartition(":")
    if colon and "/" not in tag:
        return Package("image", head, tag, False, None, "", args, tuple(values))
    return Package("image", name, None, False, None, "", args, tuple(values))


def why_loose(package: Package) -> str | None:
    """Why this kind of package cannot be fixed to one version, in one sentence, or None."""
    if package.kind in ("npm", "pypi"):
        return None
    if package.kind == "image":
        if package.exact:
            return None
        return package.loose or (
            "A container image can only be fixed with its digest (image@sha256:...)."
        )
    return f"{package.name!r} is fetched again at each start, so no version can be fixed."


# --- What has to be on this computer --------------------------------------------------------------

_NOT_HERE = {
    "npm": "This service needs npm, which is not on this computer: it comes with Node.js from"
    " https://nodejs.org.",
    "uv": "This service needs uv, which is not on this computer: get it from"
    " https://docs.astral.sh/uv.",
}


def program(name: str) -> list[str]:
    """How `name` is started here, also if it was installed after this app was started."""
    try:
        return resolve_program(name, clean_env())
    except FileNotFoundError:
        paths.refresh()
        return resolve_program(name, clean_env())


def need_installer(kind: str, python: str = "") -> None:
    """Looks for what fetches and runs such a package, as the start does, and starts nothing."""
    if python and not Path(python).is_file():
        found = re.search(r"cpython-(3\.\d+)", python)
        which = f"Python {found[1]}" if found else "the Python that it was chosen for"
        raise MissingProgram(
            f"This service needs {which}, which is no longer where it was.",
            "Look at the command again: then another Python is chosen, or you read which to get.",
        )
    needs = "npm" if kind == "npm" else "uv"
    try:
        for name in ("npm", "node") if kind == "npm" else ("uv",):
            program(name)
    except FileNotFoundError as error:
        raise MissingProgram(_NOT_HERE[needs]) from error


# --- Installing -----------------------------------------------------------------------------------


async def install(
    root: Path, package: Package, version: str, hashes: Sequence[str], python: str = ""
) -> Made:
    """Fetches exactly what a person said yes to, and runs nothing of it. If it does not work,
    nothing is left of it."""
    from . import wheels

    need_installer(package.kind, python)
    root.mkdir(parents=True, exist_ok=True)
    folder = root / f"{package.kind}-{uuid.uuid4().hex[:12]}"
    folder.mkdir()
    exact = replace(package, version=version, exact=True)
    try:
        if package.kind == "npm":
            made = await _npm(folder, exact, hashes)
        else:
            made = await wheels.install(folder, exact, hashes, python)
        return replace(made, whole=await asyncio.to_thread(digest_of_all, folder))
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def digest_of_all(folder: Path) -> str:
    """Of every file and link in it, by name. One that is added, changed or gone gives another."""
    found: list[str] = []
    for where, folders, files in os.walk(folder, followlinks=False):
        found += [os.path.join(where, name) for name in files]
        found += [p for name in folders if os.path.islink(p := os.path.join(where, name))]

    def one(path: str) -> str:
        # A link by its target: the target may be the computer's own Python, which is updated.
        what = f"-> {os.readlink(path)}" if os.path.islink(path) else digest_of(path)
        return f"{path[len(str(folder)) :].replace(os.sep, '/')}\0{what}\n"

    with ThreadPoolExecutor(8) as pool:
        lines = sorted(pool.map(one, found))
    return hashlib.sha256("".join(lines).encode("utf-8", "surrogatepass")).hexdigest()


def can_start(made: Made) -> bool:
    """Whether the program outside of it that runs it is still where it was."""
    if not os.path.isfile(made.argv[0]):
        return False
    try:
        about = (Path(made.folder) / "env" / "pyvenv.cfg").read_text("utf-8")
    except OSError:
        return True  # no environment of Python
    home = re.search(r"(?m)^home\s*=\s*(.+?)\s*$", about)
    return home is None or os.path.isdir(home[1])


def intact(made: Made) -> bool:
    try:
        return digest_of_all(Path(made.folder)) == made.whole
    except OSError:
        return False


_STRONG = re.compile(r"sha(?:512|384|256)-[A-Za-z0-9+/]{40,90}={0,2}")
_WEAK = re.compile(r"(?:sha1|md5)-[A-Za-z0-9+/]+={0,2}")  # npm ignores it beside a strong one


def _checksums(integrity: object) -> list[str]:
    return [w.partition("?")[0] for w in str(integrity or "").split()]


def strong(integrity: object) -> tuple[str, ...]:
    """The checksums in it that still prove something, or none if they could mean two files."""
    return tuple(filter(_STRONG.fullmatch, _checksums(integrity))) if _of_one(integrity) else ()


def _of_one(integrity: object) -> bool:
    """npm takes a file that has any one of the checksums, so two of a kind are two files."""
    found = _checksums(integrity)
    kinds = [c.partition("-")[0] for c in found]
    fine = all(_STRONG.fullmatch(c) or _WEAK.fullmatch(c) for c in found)
    return bool(found) and fine and len(kinds) == len(set(kinds))


def _approved(integrity: object, hashes: Sequence[str]) -> bool:
    """Not only one of them: every checksum that npm would accept is one that was approved."""
    found = {c for c in _checksums(integrity) if not _WEAK.fullmatch(c)}
    return bool(found) and found <= set(hashes)


async def run(argv: Sequence[str], folder: Path, what: str, env: Mapping[str, str]) -> None:
    try:
        started = await ChildProcess.start(argv, cwd=folder, env=env, timeout_s=INSTALL_S)
    except FileNotFoundError as error:  # it went away since `need_installer`
        gone = f"This service needs {argv[0]}, which is not on this computer."
        raise MissingProgram(_NOT_HERE.get(argv[0], gone)) from error
    async with started as child:
        async for _ in child.lines():
            pass
        code = await child.wait()
        if child.over_memory:
            raise Refused(f"{what} could not be installed. {memory.over(child.limit_mb)}")
        if code == 0:
            return
        if _MARK in child.stderr_tail:
            raise Refused(f"{what} cannot be prepared safely. {NOT_ONLY_REGISTRY}")
        why = "It took too long." if child.timed_out else _last_words(child.stderr_tail)
        raise Refused(f"{what} could not be installed. {_what_next(child.stderr_tail)} {why}")


def _what_next(errors: str) -> str:
    if re.search(r"\b(E?404|not found|ETARGET|No solution)\b", errors, re.IGNORECASE):
        return "Something it needs is not in the registry. Look for another version."
    if re.search(r"ECONN|ENOTFOUND|ETIMEDOUT|EAI_AGAIN|Connect|network|dns", errors):
        return "The registry could not be reached. Look at your network, then try again."
    if re.search(r"ENOSPC|No space left", errors):
        return "The disk is full. Make room, then try again."
    return "Try again. If it stays so, look for another version."


def _last_words(errors: str) -> str:
    from ..engines.redact import Redactor

    lines = [
        line.strip()
        for line in errors.splitlines()
        if line.strip()
        and not re.match(r"npm (warn|notice)|npm error (A complete log|\d+ Note|$)", line.strip())
    ]
    said = " ".join(" ".join(lines[-3:]).split())
    return (
        f"The installer says: {brief(Redactor().text(said), 300)}" if said else "It gave no reason."
    )


NOT_ONLY_REGISTRY = (
    "A part of it does not come from a registry, but from git, an address or a folder, or it names"
    " its parts in a way of its own. To get that, code of its makers could run while it is only"
    " installed. Look for another version, or add it as it is written, which needs a second yes."
)
NOT_THE_APPROVED = (
    "The registry gives another {} now than the one you said yes to, so it was not installed. Look"
    " at the command again."
)
_MARK = "[not only from a registry]"
# Loaded into npm before its own code. Without install scripts and git it has no reason to start a
# program, so it cannot. A second npm would read the settings that lie in a package.
_GUARD = """\
"use strict";
const stop = () => { throw new Error("MARK"); };
const programs = require("child_process");
for (const name of ["spawn", "spawnSync", "exec", "execSync", "execFile", "execFileSync", "fork"])
  programs[name] = stop;
programs.ChildProcess.prototype.spawn = stop;
const modules = require("module");
modules.syncBuiltinESMExports();
// npm-package-arg says what a dependency is. This is asked before anything is contacted.
const known = new Map();
const checked = (ask, kinds) => (...given) => {
  const found = ask(...given);
  return kinds.includes(found.type) ? stop() : found;
};
const load = modules._load;
modules._load = function (name, ...more) {
  const found = load.call(this, name, ...more);
  if (name !== "npm-package-arg" || typeof found !== "function") return found;
  if (!known.has(found)) {
    const near = ["git", "file", "directory"];
    const mine = Object.assign(checked(found, near), found);
    if (found.resolve) mine.resolve = checked(found.resolve, [...near, "remote"]);
    known.set(found, mine);
  }
  return known.get(found);
};
""".replace("MARK", _MARK)
_THEIR_NPM = re.compile(  # of the person's settings, those that say where packages come from
    r"(@[^:/]+:)?registry|//[^=]+:(_authtoken|_auth|username|_password|certfile|keyfile)|cafile|ca"
    r"|(https?-)?proxy|noproxy|strict-ssl|cache|offline|prefer-offline|fetch-[a-z-]+",
    re.IGNORECASE,
)


def _npm_env(folder: Path) -> dict[str, str]:
    """As variables: they go before every settings file, also for an npm that npm starts."""
    guard = folder / "guard.cjs"
    guard.write_text(_GUARD, "utf-8")
    ours = {
        "userconfig": str(folder / "no-settings-of-a-person"),
        "globalconfig": str(folder / "no-settings-of-all"),
        "git": str(folder / "no-git"),
        "ignore_scripts": "true",
        "global": "false",
        "location": "project",
        "omit": "dev",
        "audit": "false",
        "fund": "false",
        "update_notifier": "false",
        "logs_max": "0",
    }
    settings = {"registry": f"{NPM}/", **npm_settings(), **ours}
    env = {f"npm_config_{name}": value for name, value in settings.items()}
    return clean_env(extra={**env, "NODE_OPTIONS": f'--require "{guard.as_posix()}"'})


def npm_settings() -> dict[str, str]:
    """Without them a package of a company would be asked for at the public registry."""
    given = {
        name[len("npm_config_") :].replace("_", "-").lower(): value
        for name, value in os.environ.items()
        if name.lower().startswith("npm_config_") and value
    }
    if sys.platform == "win32":
        shared = Path(os.environ.get("APPDATA", "")) / "npm" / "etc" / "npmrc"
    else:
        node = shutil.which("node")
        shared = Path(node).resolve().parents[1] / "etc" / "npmrc" if node else Path("/etc/npmrc")
    found: dict[str, str] = {}
    for path in (given.get("globalconfig", shared), given.get("userconfig", "~/.npmrc")):
        found |= dict(_npmrc(Path(path).expanduser()))
    wanted = {n: v for n, v in {**found, **given}.items() if _THEIR_NPM.fullmatch(n)}
    return {n if n.startswith(("/", "@")) else n.replace("-", "_"): v for n, v in wanted.items()}


def _npmrc(path: Path) -> Iterator[tuple[str, str]]:
    try:
        lines = path.read_text("utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):
        return
    for line in lines:
        name, equals, value = line.partition("=")
        if equals and not name.lstrip().startswith(("#", ";")):
            plain_ = value.strip().strip("\"'")
            yield (
                name.strip().strip("\"'"),
                re.sub(r"\$\{([^${}]+)\}", lambda m: os.environ.get(m[1], m[0]), plain_),
            )


async def _npm(folder: Path, package: Package, hashes: Sequence[str]) -> Made:
    (folder / "package.json").write_text('{"private": true}', "utf-8")
    wanted = f"{package.name}@{package.version}"
    env = _npm_env(folder)
    here = ["--ignore-scripts", "--prefix", str(folder)]
    # First only the list of parts, then the parts of that list.
    await run(
        ["npm", "install", "--package-lock-only", "--save-exact", *here, "--", wanted],
        folder,
        wanted,
        env,
    )
    locked = _locked(folder, package)
    _need_registry(wanted, locked)
    own = locked.get(f"node_modules/{package.name}") or {}
    if own.get("version") != package.version or not _approved(own.get("integrity"), hashes):
        raise Refused(NOT_THE_APPROVED.format(wanted))
    await run(["npm", "ci", *here], folder, wanted, env)
    return _read_npm(folder, package, locked)


def _locked(folder: Path, package: Package) -> dict[str, dict[str, Any]]:
    try:
        found = json.loads((folder / "package-lock.json").read_text("utf-8"))["packages"]
        return {str(where): dict(entry) for where, entry in found.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise Refused(f"{package.name} was not installed as npm says it is.") from error


def _need_registry(wanted: str, locked: Mapping[str, Mapping[str, Any]]) -> None:
    """Every part is an archive of a registry, whose content the list already names."""
    for where, entry in locked.items():
        parts = [entry.get(kind) or {} for kind in NPM_PARTS]
        fine = all(from_npm_registry(str(spec)) for part in parts for spec in part.values())
        if where and not entry.get("inBundle"):
            address = str(entry.get("resolved") or "")
            fine = (
                fine and bool(re.match(r"https?://", address)) and _of_one(entry.get("integrity"))
            )
        if not fine or entry.get("link") or entry.get("hasShrinkwrap"):
            raise Refused(f"{wanted} cannot be prepared safely. {NOT_ONLY_REGISTRY}")


def from_npm_registry(spec: str) -> bool:
    """A version, a range or a tag, also behind another name: npm:@scope/name@^1.2.0."""
    return bool(re.fullmatch(r"(npm:(@[^@:/\\]+/)?[^@:/\\]+(@[^:/\\]*)?)|[^:/\\]*", spec))


def _read_npm(folder: Path, package: Package, locked: Mapping[str, Mapping[str, Any]]) -> Made:
    inside = folder / "node_modules" / package.name
    try:
        about = json.loads((inside / "package.json").read_text("utf-8"))
        same = (about["name"], about["version"]) == (package.name, package.version)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refused(f"{package.name} was not installed as npm says it is.") from error
    if not same:
        raise Refused(f"What the registry has as {package.name} calls itself something else.")
    script = (inside / npm_program(package, about)).resolve()
    if not script.is_relative_to(folder.resolve()) or not script.is_file():
        raise Refused(f"The program of {package.name} is not where the package says.")
    files = (str(script), str(folder / "package-lock.json"))
    parts = {
        f"{part.get('name') or where.rpartition('node_modules/')[2]} {part.get('version')}"
        f" {part.get('integrity') or 'inside another part'}"
        for where, part in locked.items()
        if where
    }
    return Made(
        str(folder),
        (*program("node"), str(script)),
        {path: digest_of(path) for path in files},
        tuple(sorted(parts)),
    )


def npm_program(package: Package, about: Mapping[str, Any]) -> str:
    """The file that starts it, as its package.json or the registry's copy of that says."""
    bins = about.get("bin") or {}
    if isinstance(bins, str):
        bins = {package.name.rpartition("/")[2]: bins}
    entry = package.entry or package.name.rpartition("/")[2]
    if entry not in bins and len(bins) == 1 and package.entry is None:
        entry = next(iter(bins))
    if entry not in bins:
        raise Refused(
            f"{package.name} has no program called {entry}."
            + (f" It has: {some(sorted(bins))}." if bins else " It cannot be started.")
        )
    return str(bins[entry])


def is_npm_version(text: object) -> bool:
    return isinstance(text, str) and NPM_EXACT.fullmatch(text) is not None


THEIR_UV = (  # the same for uv: where packages come from, and which Python there is
    *("UV_INDEX*", "UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS", "UV_NO_INDEX"),
    *("UV_OFFLINE", "UV_CACHE_DIR", "UV_KEYRING_PROVIDER", "UV_NATIVE_TLS", "UV_SYSTEM_CERTS"),
    *("UV_HTTP_TIMEOUT", "UV_INSECURE_HOST", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_DOWNLOADS"),
    *("UV_PYTHON_PREFERENCE", "UV_EXCLUDE_NEWER"),
)


def uv_file() -> Path | None:
    """The person's own settings of uv if there are any, for their company's index. Never those
    that lie in or above the folder where a package is installed."""
    if sys.platform == "win32":
        places = [os.environ.get("APPDATA", ""), os.environ.get("PROGRAMDATA", "")]
    else:
        places = [os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"), "/etc"]
    files = [Path(p) / "uv" / "uv.toml" for p in places if os.path.isabs(p)]
    if named := os.environ.get("UV_CONFIG_FILE"):
        files.insert(0, Path(named))
    return next((f for f in files if f.is_file()), None)


def digest_of(path: str) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()
