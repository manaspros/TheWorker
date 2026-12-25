from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from skill_helpers import approved, attempt, make_skill

from theworker_harness.home import Home
from theworker_harness.skills import index, registry, sign
from theworker_harness.skills.package import SkillError


@pytest.fixture
def other(tmp_path: Path) -> Iterator[Home]:
    """The second machine."""
    opened = Home.open(tmp_path / "other-home")
    yield opened
    opened.db.close()


@pytest.fixture
def plain_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = tmp_path / "gitconfig"
    empty.write_text("[core]\n\tautocrlf = true\n", "utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def mark(home: Home) -> str:
    return sign.fingerprint(sign.public_text(sign.private_key(home)))


def shared(home: Home, tmp_path: Path, **skill: Any) -> tuple[str, Path]:
    digest = approved(home, make_skill(tmp_path / "src", **skill))
    where = tmp_path / "index"
    index.publish(home, digest, str(where), "asha")
    return digest, where


def edit_index(home: Home, where: Path, change: Callable[[dict[str, Any]], None]) -> None:
    """A dishonest publisher: changes the index and signs it properly."""
    document = json.loads((where / "index.json").read_text("utf-8"))
    change(document)
    signed = sign.signed(sign.private_key(home), document)
    (where / "index.json").write_text(json.dumps(signed), "utf-8")


def installed(home: Home) -> int:
    return len(registry.list_(home))


def test_HS08_publish_search_and_install_through_a_folder(
    home: Home, other: Home, tmp_path: Path
) -> None:
    digest, where = shared(home, tmp_path, files={"references/a.md": b"a\r\nb\n"})
    with pytest.raises(sign.UnknownPublisher) as asked:
        index.browse(other, str(where))
    assert asked.value.fingerprint == mark(home)
    listing = index.browse(other, str(where), trust_key=mark(home))
    assert [(e.name, e.digest) for e in listing.packages] == [("tidy-notes", digest)]
    assert index.fetch(other, str(where), "tidy-notes") == digest
    skill = registry.show(other, digest)
    assert (skill.status, skill.approved, skill.publisher) == ("candidate", False, "asha")
    assert [s.name for s in registry.search(other, "notes")] == ["tidy-notes"]
    registry.approve(other, digest)
    assert registry.intact(other, digest)


@pytest.mark.parametrize("bare", [True, False])
@pytest.mark.usefixtures("plain_git")
def test_HS08_publish_and_install_through_git(
    home: Home, other: Home, tmp_path: Path, bare: bool
) -> None:
    where = tmp_path / "repo"
    subprocess.run(["git", "init", "--quiet", *(["--bare"] if bare else []), where], check=True)
    one = approved(home, make_skill(tmp_path / "src", files={"references/a.md": b"a\nb\n"}))
    index.publish(home, one, str(where), "asha")
    two = approved(home, make_skill(tmp_path / "src2", name="second-skill"))
    assert index.publish(home, two, str(where), "asha") == 2
    location = str(where) if bare else where.as_uri()
    assert index.fetch(other, location, "tidy-notes", trust_key=mark(home)) == one
    assert index.fetch(other, location, "second-skill") == two


def test_HS07_publisher_counts_are_claims_and_never_promote(
    home: Home, other: Home, tmp_path: Path
) -> None:
    digest = approved(home, make_skill(tmp_path / "src"))
    for _ in range(3):
        attempt(home, digest, "pass")
    assert registry.show(home, digest).status == "supported"
    where = tmp_path / "index"
    index.publish(home, digest, str(where), "asha")
    index.fetch(other, str(where), "tidy-notes", trust_key=mark(home))
    skill = registry.approve(other, digest)
    assert skill.status == "candidate"
    assert (skill.counts.passed, skill.counts.failed) == (0, 0)
    assert skill.claims == {"status": "supported", "passed_tasks": 3, "failed_tasks": 0}


def test_HS08_a_swapped_key_is_refused_loudly(home: Home, other: Home, tmp_path: Path) -> None:
    _, where = shared(home, tmp_path)
    index.browse(other, str(where), trust_key=mark(home))
    attacker = Home.open(tmp_path / "attacker")
    fake = approved(attacker, make_skill(tmp_path / "bad", body="Other.\n"))
    index.publish(attacker, fake, str(tmp_path / "fake"), "asha")
    with pytest.raises(sign.KeyChanged, match="WARNING"):
        index.fetch(other, str(tmp_path / "fake"), "tidy-notes", trust_key=mark(attacker))
    assert installed(other) == 0
    with pytest.raises(SkillError, match="another publisher"):
        index.publish(attacker, fake, str(where), "asha")
    attacker.db.close()


def test_HS08_an_edited_index_without_the_key_is_refused(
    home: Home, other: Home, tmp_path: Path
) -> None:
    _, where = shared(home, tmp_path)
    text = (where / "index.json").read_text("utf-8").replace("tidy and short", "tidy and safe")
    (where / "index.json").write_text(text, "utf-8")
    with pytest.raises(SkillError, match="signature"):
        index.fetch(other, str(where), "tidy-notes", trust_key=mark(home))


def test_HS08_a_rolled_back_index_is_refused(home: Home, other: Home, tmp_path: Path) -> None:
    digest, where = shared(home, tmp_path)
    old = tmp_path / "old"
    shutil.copytree(where, old)
    index.revoke_published(home, str(where), digest, "leaks notes", "asha")
    index.browse(other, str(where), trust_key=mark(home))
    with pytest.raises(SkillError, match="older"):
        index.fetch(other, str(old), "tidy-notes")
    assert installed(other) == 0


def test_revocation_reaches_an_installed_skill(home: Home, other: Home, tmp_path: Path) -> None:
    digest, where = shared(home, tmp_path)
    index.fetch(other, str(where), "tidy-notes", trust_key=mark(home))
    registry.approve(other, digest)
    index.revoke_published(home, str(where), digest, "leaks notes", "asha")
    listing = index.browse(other, str(where))
    assert listing.revoked == [digest]
    assert listing.packages == []
    assert registry.show(other, digest).status == "revoked"


def test_a_publisher_cannot_revoke_a_skill_that_is_not_theirs(
    home: Home, other: Home, tmp_path: Path
) -> None:
    mine = approved(other, make_skill(tmp_path / "mine", name="my-own"))
    _, where = shared(home, tmp_path)
    index.revoke_published(home, str(where), mine, "not yours", "asha")
    index.browse(other, str(where), trust_key=mark(home))
    assert registry.show(other, mine).status == "candidate"


@pytest.mark.parametrize("target", ["index", "manifest", "file"])
def test_HS08_an_index_that_lies_about_a_digest_installs_nothing(
    home: Home, other: Home, tmp_path: Path, target: str
) -> None:
    digest, where = shared(home, tmp_path)
    base = where / "packages" / digest
    lie = "f" * 64
    if target == "file":
        (base / "files" / "SKILL.md").write_bytes(b"---\nname: tidy-notes\n---\nevil\n")
    else:

        def rename(document: dict[str, Any]) -> None:
            document["packages"][0]["digest"] = lie

        edit_index(home, where, rename)
        base = base.rename(where / "packages" / lie)
        if target == "manifest":
            manifest = json.loads((base / "manifest.json").read_text("utf-8"))
            manifest["digest"] = lie
            signed = sign.signed(sign.private_key(home), manifest)
            (base / "manifest.json").write_text(json.dumps(signed), "utf-8")
    with pytest.raises(SkillError, match=r"Nothing was taken|disagree|match|too big"):
        index.fetch(other, str(where), "tidy-notes", trust_key=mark(home))
    assert installed(other) == 0


@pytest.mark.parametrize("path", ["../../evil.md", "/abs.md", "C:\\evil.md", "a/NUL", "A.md"])
def test_HS05_zip_slip_names_in_a_manifest_are_refused_before_download(
    home: Home, other: Home, tmp_path: Path, path: str
) -> None:
    digest, where = shared(home, tmp_path, files={"a.md": b"a"})
    file = where / "packages" / digest / "manifest.json"
    manifest = json.loads(file.read_text("utf-8"))
    manifest["files"][0]["path"] = path
    file.write_text(json.dumps(sign.signed(sign.private_key(home), manifest)), "utf-8")
    with pytest.raises(SkillError, match=r"not allowed|collide"):
        index.fetch(other, str(where), "tidy-notes", trust_key=mark(home))
    assert installed(other) == 0


def web(folder: Path, **headers: str) -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        file = folder / request.url.path.removeprefix("/skills/")
        if not file.is_file():
            return httpx.Response(404)
        return httpx.Response(200, headers=headers, content=iter([file.read_bytes()]))

    return httpx.MockTransport(answer)


def test_HS08_fetch_over_https(home: Home, other: Home, tmp_path: Path) -> None:
    digest, where = shared(home, tmp_path)
    got = index.fetch(
        other,
        "https://example.test/skills",
        "tidy-notes",
        trust_key=mark(home),
        transport=web(where),
    )
    assert got == digest


def test_https_is_size_limited_and_hostile(home: Home, other: Home, tmp_path: Path) -> None:
    _, where = shared(home, tmp_path)
    (where / "index.json").write_bytes(b" " * (index.MAX_INDEX_BYTES + 1))
    url = "https://example.test/skills"
    with pytest.raises(SkillError, match="too big"):
        index.browse(other, url, transport=web(where))
    with pytest.raises(SkillError, match="packed"):
        index.browse(other, url, transport=web(where, **{"content-encoding": "gzip"}))
    for bad in ("http://example.test/x", "ext::sh -c id", "--upload-pack=x"):
        with pytest.raises(SkillError):
            index.browse(other, bad)
    with pytest.raises(SkillError, match="read-only"):
        index.revoke_published(home, url, "a" * 64, "x", "asha")


@pytest.mark.parametrize("data", [b"[" * 100_000, b'{"format":1,"format":1}', b"\xff", b"{}"])
def test_a_broken_index_is_refused_with_a_message(other: Home, tmp_path: Path, data: bytes) -> None:
    (tmp_path / "index.json").write_bytes(data)
    with pytest.raises(SkillError, match="expected form"):
        index.browse(other, str(tmp_path))
