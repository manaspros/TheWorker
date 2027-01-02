"""Share skills through a plain folder, a git repository or a read-only https address.

    index.json                       signed: publisher, serial, packages, revoked
    packages/<digest>/manifest.json  signed: digest, files, and the publisher's own claims
    packages/<digest>/files/...      the skill folder

One index has one publisher. Everything read from it is hostile until the signature, the sizes,
the names and the digest have been checked.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..connect.person import tell
from ..connect.shown import brief
from ..engines.process import without_secret_keys
from ..engines.redact import Redactor
from ..home import Home
from ..store.db import canonical, now
from ..store.locks import held
from . import package as packages
from . import registry, sign
from .package import MAX_FILES, MAX_TOTAL_BYTES, SkillError

MAX_INDEX_BYTES = 512 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
HTTP_DEADLINE_S = 60
GIT_TIMEOUT_S = 120
_ATTEMPTS = 5

_HEX = r"^[0-9a-f]{64}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Publisher(_Strict):
    name: str
    key: str


class Claims(_Strict):
    """What the publisher says happened on their machine. Shown as a claim, never used."""

    status: str = Field(max_length=20)
    passed_tasks: int = Field(ge=0, le=10**9)
    failed_tasks: int = Field(ge=0, le=10**9)


class Entry(_Strict):
    name: str = Field(max_length=64)
    version: str = Field(max_length=64)
    description: str = Field(max_length=1024)
    digest: str = Field(pattern=_HEX)


class Revocation(_Strict):
    digest: str = Field(pattern=_HEX)
    reason: str = Field(max_length=500)
    at: str = Field(max_length=40)


class Index(_Strict):
    format: int = Field(ge=1, le=1)
    publisher: Publisher
    serial: int = Field(ge=1, le=10**12)
    published_at: str = Field(max_length=40)
    packages: list[Entry] = Field(max_length=500)
    revoked: list[Revocation] = Field(max_length=2000)
    signature: str = Field(max_length=200)


class ListedFile(_Strict):
    path: str
    sha256: str = Field(pattern=_HEX)
    size: int = Field(ge=0, le=packages.MAX_FILE_BYTES)


class Manifest(_Strict):
    format: int = Field(ge=1, le=1)
    publisher: Publisher
    digest: str = Field(pattern=_HEX)
    name: str = Field(max_length=64)
    version: str = Field(max_length=64)
    files: list[ListedFile] = Field(min_length=1, max_length=MAX_FILES)
    claims: Claims
    signature: str = Field(max_length=200)


@dataclass(frozen=True)
class Listing:
    publisher: str
    serial: int
    packages: list[Entry]
    revoked: list[str]  # digests of installed skills that this reading revoked


# --- Where an index lives -------------------------------------------------------------------------


class _Source(Protocol):
    def read(self, path: str, limit: int) -> bytes: ...


def shown_address(text: str) -> str:
    """An address, or an error that holds one, without a token or password in it."""
    text = re.sub(r"(?<=://)[^/?#\s'\"]*@", "[hidden]@", text)
    text = re.sub(r"(://[^\s'\"?#]*)\?[^\s'\"]*", r"\1?[hidden]", text)
    return Redactor().text(text)


def _too_big(path: str) -> SkillError:
    return SkillError(f"{path} in the index is too big. Nothing was taken.")


class _Folder:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def read(self, path: str, limit: int) -> bytes:
        current = self.folder
        try:
            for part in path.split("/"):
                current = current / part
                if packages.is_link(os.lstat(current)):
                    raise SkillError(f"{path} in the index is a link. Nothing was taken.")
            with open(current, "rb") as handle:
                data = handle.read(limit + 1)
        except OSError as error:
            raise SkillError(f"the index at {self.folder} has no readable {path}.") from error
        if len(data) > limit:
            raise _too_big(path)
        return data


class _Https:
    def __init__(self, base: str, transport: httpx.BaseTransport | None) -> None:
        self.base = base.rstrip("/")
        self.transport = transport
        self.deadline = time.monotonic() + HTTP_DEADLINE_S

    def read(self, path: str, limit: int) -> bytes:
        url = f"{self.base}/{quote(path)}"
        said_as = shown_address(url)
        data = bytearray()
        try:
            with (
                httpx.Client(transport=self.transport, follow_redirects=False, timeout=20) as web,
                web.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response,
            ):
                if response.status_code != 200:
                    raise SkillError(f"{said_as} answered {response.status_code}.")
                if response.headers.get("content-encoding", "identity") != "identity":
                    raise SkillError(f"{said_as} sent packed data. Nothing was taken.")
                for chunk in response.iter_raw():
                    data += chunk
                    if len(data) > limit:
                        raise _too_big(path)
                    if time.monotonic() > self.deadline:
                        raise SkillError(f"{said_as} is too slow. Try again later.")
        except httpx.HTTPError as error:
            why = type(error).__name__
            raise SkillError(f"{said_as} could not be fetched ({why}).") from error
        return bytes(data)


class _Git:
    """Reads objects from a bare copy, so nothing is checked out and no line ending changes."""

    def __init__(self, repository: Path) -> None:
        self.repository = repository

    def read(self, path: str, limit: int) -> bytes:
        name = f"HEAD:{path}"
        size = _git(self.repository, "cat-file", "-s", name)
        if int(size) > limit:
            raise _too_big(path)
        return _git(self.repository, "cat-file", "blob", name)


def _git(folder: Path | None, *args: str, settings: Sequence[str] = ()) -> bytes:
    safe = ["protocol.ext.allow=never", "core.autocrlf=false", "core.symlinks=false"]
    command = ["git", *(part for setting in (*safe, *settings) for part in ("-c", setting)), *args]
    try:
        done = subprocess.run(
            command,
            cwd=folder,
            capture_output=True,
            timeout=GIT_TIMEOUT_S,
            env={**without_secret_keys(), "GIT_TERMINAL_PROMPT": "0"},
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SkillError(f"git {args[0]} did not finish. Check that git works here.") from error
    if done.returncode != 0:
        said = shown_address(done.stderr.decode("utf-8", "replace").strip()[-300:])
        raise SkillError(f"git {args[0]} failed: {said}")
    return done.stdout


def _kind(location: str) -> str:
    if location.startswith("-") or "::" in location:
        shown = shown_address(location)
        raise SkillError(f"{shown!r} is not a folder, git repository or https address.")
    if location.startswith("http://"):
        raise SkillError("use https, not http.")
    if location.startswith("https://"):
        return "git" if location.rstrip("/").endswith(".git") else "https"
    if re.match(r"^(ssh|git|file)://|^[\w.-]+@[\w.-]+:", location):
        return "git"
    folder = Path(location)
    bare = (folder / "HEAD").is_file() and (folder / "objects").is_dir()
    return "git" if bare else "folder"


@contextmanager
def _clone(location: str, *options: str) -> Iterator[Path]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        copy = Path(scratch) / "index"
        _git(None, "clone", "--quiet", *options, "--", location, str(copy))
        yield copy


@contextmanager
def _source(location: str, transport: httpx.BaseTransport | None) -> Iterator[_Source]:
    kind = _kind(location)
    if kind == "https":
        yield _Https(location, transport)
    elif kind == "folder":
        yield _Folder(Path(location))
    else:
        with _clone(location, "--bare", "--depth", "1", "--no-local") as copy:
            yield _Git(copy)


# --- Reading --------------------------------------------------------------------------------------


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({k for k, _ in pairs}) != len(pairs):
        raise ValueError("a key is repeated")
    return dict(pairs)


def _document[M: BaseModel](data: bytes, model: type[M], what: str) -> tuple[M, dict[str, Any]]:
    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
        return model.model_validate(raw), raw
    except (ValueError, ValidationError, RecursionError) as error:
        raise SkillError(f"{what} is not in the expected form. Nothing was taken.") from error


def _open_index(home: Home, source: _Source, trust: str | None) -> Index:
    """Signature, pinned key and serial, in that order."""
    index, raw = _document(source.read("index.json", MAX_INDEX_BYTES), Index, "index.json")
    publisher = index.publisher
    if not sign.verify(publisher.key, raw):
        raise SkillError("the signature of index.json is wrong. Nothing was taken.")
    sign.check_pin(home, publisher.name, publisher.key, trust)
    seen = json.loads(home.setting(f"skills.seen.{publisher.name}") or '{"serial": 0}')
    content = hashlib.sha256(canonical(raw).encode()).hexdigest()
    if index.serial < seen["serial"] or (
        index.serial == seen["serial"] and content != seen["hash"]
    ):
        raise SkillError(
            f"this index of {publisher.name!r} is older than one already seen here, or differs "
            "under the same number. It may hide a revocation. Nothing was taken."
        )
    home.set_setting(
        f"skills.seen.{publisher.name}", canonical({"serial": index.serial, "hash": content})
    )
    return index


def _revoked_key(publisher: str) -> str:
    return f"skills.revoked.{publisher}"


def _apply_revocations(home: Home, index: Index) -> list[str]:
    """A publisher can revoke only what came with their own name on it."""
    from ..core import tasks  # it needs the skills itself

    name = index.publisher.name
    known = set(json.loads(home.setting(_revoked_key(name)) or "[]"))
    known |= {r.digest for r in index.revoked}
    home.set_setting(_revoked_key(name), canonical(sorted(known)))
    done: list[str] = []
    with home.db.tx() as conn:
        for item in index.revoked:
            ours = conn.execute(
                "SELECT name FROM skills WHERE digest = ? AND publisher = ?", (item.digest, name)
            ).fetchone()
            if not ours:
                continue
            why = f"{name}: {item.reason}"
            revoked = registry.revoke_in(conn, item.digest, why, "harness")
            done += revoked
            # Whoever reads the place does this, so that no withdrawal goes by unseen.
            for digest in revoked:
                tasks.wake_using(conn, digest, why)
                skill = ours["name"]
                text = f"The skill {skill} ({digest[:8]}) was withdrawn by {brief(name, 64)}:"
                tell(conn, (), "skill", f"{text} {brief(item.reason)}")
    registry.withdraw_placed(home, done)
    return done


def browse(
    home: Home,
    location: str,
    *,
    trust_key: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Listing:
    """What the index offers, applying its revocations. Run it to pick up new revocations."""
    with _source(location, transport) as source:
        index = _open_index(home, source, trust_key)
    revoked = _apply_revocations(home, index)
    gone = {r.digest for r in index.revoked}
    offered = [e for e in index.packages if e.digest not in gone]
    return Listing(index.publisher.name, index.serial, offered, revoked)


def fetch(
    home: Home,
    location: str,
    name: str,
    version: str | None = None,
    *,
    trust_key: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Install one skill and return its digest. It arrives as an unapproved candidate."""
    with _source(location, transport) as source:
        index = _open_index(home, source, trust_key)
        _apply_revocations(home, index)
        matches = [e for e in index.packages if e.name == name and version in (None, e.version)]
        if not matches:
            raise SkillError(f"the index has no skill {name!r} {version or ''}".strip() + ".")
        entry = matches[-1]  # publish appends, so the last one is the latest published
        publisher = index.publisher
        if entry.digest in json.loads(home.setting(_revoked_key(publisher.name)) or "[]"):
            raise SkillError(f"{publisher.name} revoked this version of {name}.")
        base = f"packages/{entry.digest}"
        manifest, raw = _document(
            source.read(f"{base}/manifest.json", MAX_MANIFEST_BYTES), Manifest, "the manifest"
        )
        if manifest.publisher != publisher or not sign.verify(publisher.key, raw):
            raise SkillError("the manifest is not signed by this publisher. Nothing was taken.")
        if (manifest.digest, manifest.name, manifest.version) != (
            entry.digest,
            entry.name,
            entry.version,
        ):
            raise SkillError("the index and the manifest disagree. Nothing was taken.")
        files = _download(source, base, manifest)
    package = packages.from_files(files)
    if (package.digest, package.name) != (entry.digest, entry.name):
        raise SkillError("the files do not match the digest in the index. Nothing was taken.")
    return registry.add_package(
        home,
        package,
        # Where it is from, not how to get in: the place keeps that.
        origin=f"index:{shown_address(location)}",
        publisher=publisher.name,
        signature=manifest.signature,
        claims=manifest.claims.model_dump(),
    )


def _download(source: _Source, base: str, manifest: Manifest) -> dict[str, bytes]:
    """Names and sizes are checked before a single file is asked for."""
    paths = [f.path for f in manifest.files]
    packages.check_names(paths)
    if len(set(paths)) != len(paths) or sum(f.size for f in manifest.files) > MAX_TOTAL_BYTES:
        raise SkillError("the manifest lists too much, or a file twice. Nothing was taken.")
    files: dict[str, bytes] = {}
    for listed in manifest.files:
        data = source.read(f"{base}/files/{listed.path}", listed.size)
        if hashlib.sha256(data).hexdigest() != listed.sha256:
            raise SkillError(f"{listed.path} does not match the manifest. Nothing was taken.")
        files[listed.path] = data
    return files


# --- Publishing -----------------------------------------------------------------------------------


def publish(home: Home, ref: str, location: str, publisher: str) -> int:
    """Put an approved skill in the index and return the new serial number."""
    skill = registry.show(home, ref)
    if problem := registry.unusable(skill):
        raise SkillError(f"{skill.name} cannot be published: {problem}.")
    package = registry.stored(home, skill.digest)
    key = sign.private_key(home)
    who = {"name": publisher, "key": sign.public_text(key)}
    manifest = sign.signed(
        key,
        {
            "format": 1,
            "publisher": who,
            "digest": package.digest,
            "name": skill.name,
            "version": skill.version,
            "files": [
                {"path": p, "sha256": hashlib.sha256(d).hexdigest(), "size": len(d)}
                for p, d in package.files.items()
            ],
            "claims": {
                "status": skill.status,
                "passed_tasks": skill.counts.passed,
                "failed_tasks": skill.counts.failed,
            },
        },
    )
    entry = {
        "name": skill.name,
        "version": skill.version,
        "description": skill.description,
        "digest": package.digest,
    }

    def change(folder: Path, index: dict[str, Any]) -> None:
        if any(r["digest"] == package.digest for r in index["revoked"]):
            raise SkillError("this version was revoked in the index. Publish a new version.")
        base = folder / "packages" / package.digest
        for path, data in package.files.items():
            _write(base / "files" / path, data)
        _write(base / "manifest.json", canonical(manifest).encode())
        # Published again, it keeps its place: the order says which is newer.
        listed = [e["digest"] for e in index["packages"]]
        if package.digest in listed:
            index["packages"][listed.index(package.digest)] = entry
        else:
            index["packages"].append(entry)

    return _rewrite(home, location, who, change, f"publish {skill.name} {skill.version}")


def revoke_published(home: Home, location: str, digest: str, reason: str, publisher: str) -> int:
    """Add a digest to the index's revocation list, so that people who sync stop using it."""
    who = {"name": publisher, "key": sign.public_text(sign.private_key(home))}
    if not re.fullmatch(_HEX, digest):
        raise SkillError("give the full 64 character digest.")

    def change(folder: Path, index: dict[str, Any]) -> None:
        index["packages"] = [e for e in index["packages"] if e["digest"] != digest]
        index["revoked"] = [r for r in index["revoked"] if r["digest"] != digest]
        index["revoked"].append({"digest": digest, "reason": reason[:500], "at": now()})

    return _rewrite(home, location, who, change, f"revoke {digest[:12]}")


class _Moved(SkillError):
    """Somebody else wrote the index while this was writing it."""


def _rewrite(
    home: Home,
    location: str,
    who: Mapping[str, str],
    change: Any,
    message: str,
) -> int:
    """Read, change and sign again. A folder is locked, also against other processes, and read
    once more right before the write. A git repository refuses the push of what is not built on
    its last state. Either way it starts over, so that a publish cannot undo a revocation."""
    if not packages.valid_name(who["name"]):
        raise SkillError("a publisher name uses lower-case letters, digits and '-'.")
    kind = _kind(location)
    if kind == "https":
        raise SkillError("an https address is read-only here. Publish to a folder or git.")
    seen_key = f"skills.published.{who['name']}"

    def write_index(folder: Path) -> int:
        path = folder / "index.json"
        index: dict[str, Any] = {"packages": [], "revoked": [], "serial": 0}
        before = None
        if path.exists():
            before = _Folder(folder).read("index.json", MAX_INDEX_BYTES)
            _, index = _document(before, Index, "index.json")
            if index["publisher"] != who or not sign.verify(who["key"], index):
                raise SkillError(
                    "this index belongs to another publisher or was altered. Use your own."
                )
        change(folder, index)
        serial = max(index["serial"], int(home.setting(seen_key, "0") or 0)) + 1
        document = sign.signed(
            sign.private_key(home),
            {
                "format": 1,
                "publisher": dict(who),
                "serial": serial,
                "published_at": now(),
                "packages": index["packages"],
                "revoked": index["revoked"],
            },
        )
        _write(folder / "packages" / ".gitattributes", b"* -text\n")
        after = _Folder(folder).read("index.json", MAX_INDEX_BYTES) if path.exists() else None
        if after != before:
            raise _Moved("the index changed while it was written. Try again.")
        _write(path, canonical(document).encode())
        return serial

    def attempt() -> int:
        if kind == "folder":
            folder = Path(location)
            folder.mkdir(parents=True, exist_ok=True)
            try:
                with held(folder / ".publish-lock", 60):
                    serial = write_index(folder)
                    if (folder / ".git").exists():
                        _commit(folder, message)
            except TimeoutError as error:
                raise SkillError("somebody else is writing this index. Try again.") from error
            return serial
        with _clone(location) as copy:
            serial = write_index(copy)
            _commit(copy, message)
            try:
                _git(copy, "push", "--quiet", "origin", "HEAD")
            except SkillError as error:
                raise _Moved(str(error)) from error
        return serial

    for left in reversed(range(_ATTEMPTS)):
        try:
            serial = attempt()
            break
        except _Moved:
            if not left:
                raise
    home.set_setting(seen_key, str(serial))
    return serial


def _commit(folder: Path, message: str) -> None:
    ours = ["index.json", "packages"]
    _git(folder, "add", "--force", "--", *ours)
    identity = ["-c", "user.name=worker", "-c", "user.email=worker@localhost"]
    _git(folder, *identity, "commit", "--quiet", "-m", message, "--", *ours)


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)
