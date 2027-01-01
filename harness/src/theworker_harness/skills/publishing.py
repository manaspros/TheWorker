"""Publishing a skill and taking it back. What others will see is shown first, and looked at for
keys and for paths of this computer, as it cannot be taken back once somebody has read it."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from ..engines.redact import Redactor
from ..home import Home
from ..store.db import canonical
from . import index, registry, sign
from .package import SkillError

# A user folder of these names would flag ordinary words, so only whole paths count for them.
_ORDINARY = {"user", "users", "admin", "administrator", "root", "home", "owner", "guest", "test"}
# A path with a drive, or one below a folder that holds people's or a project's files.
_PATHS = re.compile(
    r"(?<![\w.])(?:[A-Za-z]:[\\/]|/(?:home|Users|root|srv|mnt|media|Volumes)/)"
    r"[^\s\"'`<>|*?]+"
)
_SYSTEM = ("c:/windows", "c:/program files")


@dataclass(frozen=True)
class Leak:
    file: str
    line: int
    what: str


@dataclass(frozen=True)
class Preview:
    digest: str
    name: str
    version: str
    description: str
    publisher: str
    key_mark: str
    location: str
    files: Mapping[str, str]  # every byte that others will see
    claims: Mapping[str, object]  # counts that travel with it
    leaks: tuple[Leak, ...]
    mark: str  # what a yes is for


def leaks(files: Iterable[tuple[str, str]]) -> list[Leak]:
    """(file, its text). What looks like a key, or names this computer."""
    redactor = Redactor()
    own = Path.home()
    folders = {str(own), os.path.realpath(own)}
    user = own.name.casefold()
    found = []
    for name, text in files:
        hidden = redactor.text(text)
        if hidden != text:
            shown = hidden.split("\n")
            lines = text.split("\n")
            at = next(
                (n for n, line in enumerate(lines) if n >= len(shown) or shown[n] != line), 0
            )
            found.append(Leak(name, at + 1, "a key or a password"))
        for number, line in enumerate(text.split("\n"), 1):
            flat = line.replace("\\\\", "/").replace("\\", "/").casefold()
            if any(f.replace("\\", "/").casefold() in flat for f in folders):
                found.append(Leak(name, number, "the full path of your own folder"))
            elif len(user) >= 3 and user not in _ORDINARY and re.search(
                rf"(?<![A-Za-z0-9]){re.escape(user)}(?![A-Za-z0-9])", line.casefold()
            ):
                found.append(Leak(name, number, "the name of your user folder"))
            elif any(_of_this_computer(p) for p in _PATHS.findall(line)):
                found.append(Leak(name, number, "a full path of this computer"))
    return found


def _of_this_computer(path: str) -> bool:
    flat = path.replace("\\", "/").rstrip(".,:;)]}")
    if flat.casefold().startswith(_SYSTEM):
        return False
    try:
        return len(flat) > 3 and os.path.exists(flat)
    except (OSError, ValueError):
        return False


def preview(home: Home, ref: str, location: str, publisher: str) -> Preview:
    """Exactly what others would see. Nothing is written."""
    skill = registry.show(home, ref)
    if problem := registry.unusable(skill):
        raise SkillError(f"{skill.name} cannot be published: {problem}.")
    package = registry.stored(home, skill.digest)
    files = {path: data.decode("utf-8") for path, data in package.files.items()}
    claims = {
        "status": skill.status,
        "passed_tasks": skill.counts.passed,
        "failed_tasks": skill.counts.failed,
    }
    said = [
        *files.items(),
        ("the description", skill.description),
        ("the name and version", f"{skill.name} {skill.version}"),
        ("the publisher name", publisher),
    ]
    key = sign.public_text(sign.private_key(home))
    what = [skill.digest, location, publisher, skill.version, claims]
    return Preview(
        digest=skill.digest,
        name=skill.name,
        version=skill.version,
        description=skill.description,
        publisher=publisher,
        key_mark=sign.fingerprint(key),
        location=location,
        files=files,
        claims=claims,
        leaks=tuple(leaks(said)),
        mark=hashlib.sha256(canonical(what).encode()).hexdigest(),
    )


def publish(
    home: Home, ref: str, location: str, publisher: str, *, seen: str | None = None
) -> int:
    """`seen`: the mark of the preview that the person confirmed."""
    registry.need_person()
    found = preview(home, ref, location, publisher)
    if found.leaks:
        raise SkillError(_refusal(found.leaks))
    if seen is not None and seen != found.mark:
        raise SkillError("It is not what you saw. Look again, and confirm.")
    return index.publish(home, found.digest, location, publisher)


def _refusal(found: Iterable[Leak]) -> str:
    listed = "; ".join(f"{f.file} line {f.line}: {f.what}" for f in list(found)[:10])
    return f"Nothing was published. {listed}. Take it out and add the skill again."


def unpublish(home: Home, ref: str, location: str, reason: str, publisher: str) -> int:
    """Add the version to the index's list of revoked ones: whoever reads it stops using it."""
    registry.need_person()
    if not reason.strip():
        raise SkillError("Say why, for those who use it.")
    if found := leaks([("the reason", reason)]):
        raise SkillError(_refusal(found))
    digest = ref if re.fullmatch(r"[0-9a-f]{64}", ref) else registry.resolve(home, ref)
    with index._source(location, None) as source:  # noqa: SLF001
        # Our own key: a place of another publisher is refused here, not trusted.
        own = sign.fingerprint(sign.public_text(sign.private_key(home)))
        listed = index._open_index(home, source, own)  # noqa: SLF001
    if digest not in {e.digest for e in listed.packages}:
        raise SkillError("that place does not offer this version. Nothing was changed.")
    return index.revoke_published(home, location, digest, reason.strip(), publisher)
