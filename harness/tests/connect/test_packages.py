"""Packages as programs (HU03): before the yes only the registry is asked, after it the real npm and
uv install exactly what was approved, from a stand-in on this computer. No test uses the network."""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import shutil
import subprocess
import tarfile
import threading
import zipfile
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from theworker_harness.connect import commands, connections, packages, paste, rows, signin
from theworker_harness.connect.commands import View
from theworker_harness.connect.model import Refused, Stopped

from .support import Team
from .test_programs import SOURCE, say_yes, text, use

SERVER = """#!/usr/bin/env node
const tools = [{ name: "version", description: "Which one runs.", inputSchema: { type: "object" },
  annotations: { readOnlyHint: true } }];
require("readline").createInterface({ input: process.stdin }).on("line", (line) => {
  const { id, method, params } = JSON.parse(line);
  if (id === undefined) return;
  const result = method === "initialize"
    ? { protocolVersion: params.protocolVersion, capabilities: { tools: {} },
        serverInfo: { name: "tiny", version: "1" } }
    : method === "tools/list" ? { tools }
    : method === "tools/call"
      ? { content: [{ type: "text", text: require("./package.json").version }] }
    : null;
  const error = { code: -32601, message: "no such method" };
  console.log(JSON.stringify({ jsonrpc: "2.0", id, ...(result ? { result } : { error }) }));
});
"""


class Registry:
    """What npm asks a registry for: a list of versions, and an archive for each."""

    kind = "application/json"

    def __init__(self) -> None:
        self.versions: dict[str, bytes] = {}
        self.asked: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                outer.asked.append(self.path)
                body = outer.answer(self.path)
                self.send_response(200 if body else 404)
                self.send_header("Content-Type", outer.kind)
                self.send_header("Content-Length", str(len(body or b"")))
                self.end_headers()
                self.wfile.write(body or b"")

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def publish(self, version: str, marker: Path) -> None:
        about = {
            "name": "tiny-notes",
            "version": version,
            "bin": {"tiny-notes": "server.js"},
            "scripts": {"install": f"node -e \"fs.writeFileSync('{marker.as_posix()}', 'ran')\""},
        }
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as archive:
            for name, body in (("package.json", json.dumps(about)), ("server.js", SERVER)):
                entry = tarfile.TarInfo(f"package/{name}")
                entry.size = len(body.encode())
                archive.addfile(entry, io.BytesIO(body.encode()))
        self.versions[version] = packed.getvalue()

    def answer(self, path: str) -> bytes | None:
        if path.endswith(".tgz"):
            return self.versions.get(path.rpartition("-")[2].removesuffix(".tgz"))
        if path != "/tiny-notes":
            return None
        found = {
            version: {
                "name": "tiny-notes",
                "version": version,
                "bin": {"tiny-notes": "server.js"},
                "hasInstallScript": True,
                "dist": {
                    "tarball": f"{self.url}/tiny-notes/-/tiny-notes-{version}.tgz",
                    "integrity": "sha512-"
                    + base64.b64encode(hashlib.sha512(packed).digest()).decode(),
                },
            }
            for version, packed in self.versions.items()
        }
        latest = {"latest": list(self.versions)[-1]}
        return json.dumps({"name": "tiny-notes", "dist-tags": latest, "versions": found}).encode()


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Registry]:
    if shutil.which("npm") is None:
        pytest.skip("needs npm")
    made = Registry()
    made.publish("1.4.2", tmp_path / "ran")
    monkeypatch.setenv("npm_config_registry", made.url)
    monkeypatch.setenv("npm_config_cache", str(tmp_path / "npm-cache"))
    monkeypatch.setenv("npm_config_userconfig", str(tmp_path / "no-npmrc"))
    yield made
    made.server.shutdown()


async def add(team: Team, line: str, name: str = "files", *, as_written: bool = False) -> str:
    (found,) = paste.read(line).items
    return await commands.add(team.home, "ann", team.bot, found, name=name, as_written=as_written)


async def yes(team: Team, link: str) -> View:
    """What a person does: approve what they saw, and have it fetched."""
    say_yes(team.home, link)
    return await commands.prepare(team.home, "ann", link)


def installed(team: Team) -> list[Path]:
    root = team.home.path / "programs" / "packages"
    return list(root.iterdir()) if root.exists() else []


def starts(team: Team, link: str) -> commands.Start:
    return commands.to_run(team.home, rows.link(team.home.db.read(), link))


async def test_HU03_npm_the_newest_becomes_one_exact_version(
    team: Team, registry: Registry, tmp_path: Path
) -> None:
    link = await add(team, "npx -y tiny-notes@latest --quiet")
    seen = commands.view(team.home, "ann", link)
    assert (seen.package, seen.version, seen.fixed) == ("npm:tiny-notes", "1.4.2", True)
    assert seen.argv == ("npx", "-y", "tiny-notes@1.4.2", "--quiet")
    assert any("are not run" in note for note in seen.notes)
    # Nothing of it is here before the yes: only what the registry says was read.
    assert (seen.fetched, seen.files, seen.parts, installed(team)) == (False, (), (), [])
    assert not [path for path in registry.asked if path.endswith(".tgz")]
    assert seen.hashes[0].startswith("sha512-")
    assert any("fetched after your yes" in n and "everything you can do" in n for n in seen.notes)
    seen = await yes(team, link)
    assert (seen.approved, seen.fetched, seen.argv[-1]) == (True, True, "--quiet")
    assert [part.split()[:2] for part in seen.parts] == [["tiny-notes", "1.4.2"]]
    assert Path(seen.files[0]).is_relative_to(team.home.path.resolve() / "programs" / "packages")
    await connections.refresh_tools(team.home, "ann", link)
    registry.publish("2.0.0", tmp_path / "ran")
    before = len(registry.asked)
    (said,) = await use(team, ("version", {}))
    assert text(said) == "1.4.2"
    assert len(registry.asked) == before  # nothing is fetched when it runs
    assert not (tmp_path / "ran").exists()  # its install script never ran
    # Looking again asks for the version that was approved, not for the newest.
    assert (await commands.change(team.home, "ann", link)).approved
    newer = await commands.change(team.home, "ann", link, words=["npx", "-y", "tiny-notes@2.0.0"])
    assert (newer.version, newer.approved, newer.changed) == ("2.0.0", False, True)


async def test_HU03_npm_an_altered_file_stops_it(team: Team, registry: Registry) -> None:
    link = await add(team, "npx -y tiny-notes@1.4.2")
    seen = await yes(team, link)
    await connections.refresh_tools(team.home, "ann", link)
    script = Path(seen.files[0])
    script.write_text(script.read_text("utf-8") + "\n// more\n", "utf-8")
    (said,) = await use(team, ("version", {}))
    assert "is not the file that was approved" in said
    fresh = await commands.change(team.home, "ann", link)  # fetched again, not taken as it is
    assert fresh.approved  # the same package with the same parts
    assert Path(fresh.files[0]) != script
    assert "// more" not in Path(fresh.files[0]).read_text("utf-8")
    assert len(installed(team)) == 1


@pytest.mark.parametrize("how", ["changed", "added", "gone"])
async def test_HU03_npm_every_file_of_it_is_checked_at_the_start(
    team: Team, registry: Registry, how: str
) -> None:
    """Also one that the command does not name."""
    link = await add(team, "npx -y tiny-notes@1.4.2")
    seen = await yes(team, link)
    starts(team, link)
    deep = Path(seen.files[0]).with_name("package.json")
    if how == "changed":
        deep.write_text(deep.read_text("utf-8") + " ", "utf-8")
    elif how == "added":
        deep.with_name("index.js").write_text("", "utf-8")
    else:
        deep.unlink()
    with pytest.raises(Stopped, match="is not as it was installed"):
        starts(team, link)
    assert (await commands.prepare(team.home, "ann", link)).approved
    starts(team, link)


async def test_HU03_npm_a_package_that_is_not_there(team: Team, registry: Registry) -> None:
    with pytest.raises(Refused, match="no package called no-such-notes"):
        await add(team, "npx -y no-such-notes")
    with pytest.raises(Refused, match=r"no single version 9\.9\.9 .* The newest is 1\.4\.2"):
        await add(team, "npx -y tiny-notes@9.9.9")
    assert connections.list_(team.home, "ann", team.bot) == []
    assert installed(team) == []


async def test_HU03_nothing_is_fetched_without_a_yes_by_a_person(
    team: Team, registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = await add(team, "npx -y tiny-notes@1.4.2")
    with pytest.raises(Refused, match="Say yes to the command first"):
        await commands.prepare(team.home, "ann", link)
    say_yes(team.home, link)
    with pytest.raises(Stopped, match="is not fetched yet"):
        starts(team, link)
    monkeypatch.setenv("WORKER_RUN_ID", "run_x")
    with pytest.raises(Refused, match="A process of a run cannot do this"):
        await commands.prepare(team.home, "ann", link)
    with pytest.raises(Refused, match="A process of a run cannot do this"):
        await commands.fetch(team.home, link)  # as the first start does
    monkeypatch.delenv("WORKER_RUN_ID")
    signin.configure(team.home, hosted=True, public_url="https://worker.example")
    for way in (commands.prepare(team.home, "ann", link), commands.fetch(team.home, link)):
        with pytest.raises(Refused, match="not possible on a server"):
            await way
    assert installed(team) == []
    assert not [path for path in registry.asked if path.endswith(".tgz")]


async def test_HU03_a_package_goes_with_its_connection(team: Team, registry: Registry) -> None:
    links = [await add(team, "npx -y tiny-notes@1.4.2", name) for name in ("files", "more")]
    for link in links:
        await yes(team, link)
    assert len(installed(team)) == 2
    connections.remove(team.home, "ann", links[0])
    assert len(installed(team)) == 1
    starts(team, links[1])


async def test_HU03_the_first_start_after_the_yes_fetches_it_too(
    team: Team, registry: Registry
) -> None:
    link = await add(team, "npx -y tiny-notes@1.4.2")
    say_yes(team.home, link)
    await connections.refresh_tools(team.home, "ann", link)
    assert commands.view(team.home, "ann", link).fetched
    assert text((await use(team, ("version", {})))[0]) == "1.4.2"


async def test_HU03_npm_another_package_than_the_approved_one_is_not_installed(
    team: Team, registry: Registry, tmp_path: Path
) -> None:
    link = await add(team, "npx -y tiny-notes@1.4.2")
    registry.publish("1.4.2", tmp_path / "another file")  # the same version, and other bytes
    with pytest.raises(Refused, match=r"another tiny-notes@1\.4\.2 now than the one you said yes"):
        await yes(team, link)
    assert installed(team) == []
    with pytest.raises(Stopped, match="is not fetched yet"):
        starts(team, link)
    seen = await commands.change(team.home, "ann", link)
    assert (seen.approved, seen.changed) == (False, True)


async def test_HU03_a_half_fetched_package_does_not_stay(
    team: Team, registry: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = await add(team, "npx -y tiny-notes@1.4.2")
    real = packages.run

    async def broken(argv: list[str], *more: object) -> None:
        await real(argv, *more)  # type: ignore[arg-type]
        if "ci" in argv:
            raise OSError("the disk is full")

    with monkeypatch.context() as away:
        away.setattr(packages, "run", broken)
        with pytest.raises(OSError, match="full"):
            await yes(team, link)
    assert installed(team) == []
    left = team.home.path / "programs" / "packages" / "npm-000000000000"
    left.mkdir()  # of a crash: it is nobody's, and stops nothing
    (left / "installed.json").write_text('{"kind": "npm", "na')
    assert (await commands.prepare(team.home, "ann", link)).fetched


async def test_HU03_a_package_as_written_needs_the_second_yes(
    team: Team, registry: Registry
) -> None:
    link = await add(team, "npx -y tiny-notes", as_written=True)
    seen = commands.view(team.home, "ann", link)
    assert (seen.fixed, seen.version) == (False, None)
    assert registry.asked == []
    with pytest.raises(Refused, match="tomorrow it could be another one"):
        say_yes(team.home, link)


class Needing(Registry):
    """tiny-notes with parts of its own choice. `asked` says what was looked for."""

    def __init__(self) -> None:
        super().__init__()
        self.about: dict[str, object] = {}
        self.more: dict[str, str] = {}
        self.helper: dict[str, dict[str, object]] = {}  # version -> its package.json
        self.hides_the_list = False

    @property
    def has_a_list(self) -> bool:
        return "npm-shrinkwrap.json" in self.more and not self.hides_the_list

    def answer(self, path: str) -> bytes | None:
        about: dict[str, object] = {"name": "tiny-notes", "version": "1.4.2"}
        about |= {"bin": {"tiny-notes": "server.js"}, **self.about}
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w") as archive:
            for name, body in {"package.json": json.dumps(about), **self.more}.items():
                entry = tarfile.TarInfo(f"package/{name}")
                entry.size = len(body.encode())
                archive.addfile(entry, io.BytesIO(body.encode()))
        if "helper" in path:
            return self.of_the_helper(path)
        if path.endswith(".tgz"):
            return self.versions["1.4.2"]
        if path not in ("/tiny-notes", "/@acme%2ftiny-notes"):
            return None
        self.versions["1.4.2"] = whole = gzip.compress(packed.getvalue(), mtime=0)
        proof = base64.b64encode(hashlib.sha512(whole).digest()).decode()
        dist = {"tarball": f"{self.url}/x/-/x-1.4.2.tgz", "integrity": f"sha512-{proof}"}
        found = {**about, "dist": dist, "_hasShrinkwrap": self.has_a_list}
        tags = {"latest": "1.4.2"}
        return json.dumps(
            {"name": about["name"], "dist-tags": tags, "versions": {"1.4.2": found}}
        ).encode()

    def of_the_helper(self, path: str) -> bytes | None:
        def packed(version: str) -> bytes:
            out = io.BytesIO()
            body = json.dumps({"name": "helper", "version": version, **self.helper[version]})
            with tarfile.open(fileobj=out, mode="w") as archive:
                entry = tarfile.TarInfo("package/package.json")
                entry.size = len(body)
                archive.addfile(entry, io.BytesIO(body.encode()))
            return gzip.compress(out.getvalue(), mtime=0)

        if path.endswith(".tgz"):
            return packed(path.rpartition("-")[2].removesuffix(".tgz"))
        if path != "/helper":
            return None
        found = {}
        for version, about in self.helper.items():
            proof = base64.b64encode(hashlib.sha512(packed(version)).digest()).decode()
            dist = {
                "tarball": f"{self.url}/helper/-/helper-{version}.tgz",
                "integrity": f"sha512-{proof}",
            }
            found[version] = {"name": "helper", "version": version, **about, "dist": dist}
        tags = {"latest": list(self.helper)[-1]}
        return json.dumps({"name": "helper", "dist-tags": tags, "versions": found}).encode()


@pytest.fixture
def needing(registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Iterator[Needing]:
    made = Needing()
    made.more = {"server.js": SERVER}
    monkeypatch.setenv("npm_config_registry", made.url)
    yield made
    made.server.shutdown()


@pytest.mark.parametrize("list_", ["dependencies", "optionalDependencies", "peerDependencies"])
@pytest.mark.parametrize(
    "where",
    [
        "git+file:///{folder}/repository",
        "github:someone/repository#" + "a" * 40,
        "file:{folder}/repository",
        "file:{folder}/packed.tgz",
        "http://{server}/packed.tgz",
    ],
)
async def test_HU03_npm_a_part_from_elsewhere_is_not_fetched(
    team: Team, needing: Needing, tmp_path: Path, list_: str, where: str
) -> None:
    other = Registry()  # only to see whether it is asked for something
    server = other.url.removeprefix("http://")
    place = where.format(folder=tmp_path.as_posix(), server=server)
    needing.about = {list_: {"helper": place}}
    with pytest.raises(Refused, match="cannot be prepared safely"):
        await add(team, "npx -y tiny-notes@1.4.2")
    other.server.shutdown()
    assert other.asked == []
    assert installed(team) == []


@pytest.mark.parametrize("list_", ["dependencies", "optionalDependencies", "peerDependencies"])
@pytest.mark.parametrize(
    "where",
    ["git+file:///{folder}/repository", "file:{folder}/packed.tgz", "http://{server}/x.tgz"],
)
async def test_HU03_npm_a_part_of_a_part_from_elsewhere_is_not_fetched(
    team: Team, needing: Needing, tmp_path: Path, list_: str, where: str
) -> None:
    """The registry's entry of the package does not show it, so it is found after the yes."""
    other = Registry()
    server = other.url.removeprefix("http://")
    place = where.format(folder=tmp_path.as_posix(), server=server)
    needing.about = {"dependencies": {"helper": "^1.0.0"}}
    needing.helper = {"1.0.0": {list_: {"deep": place}}}
    link = await add(team, "npx -y tiny-notes@1.4.2")
    with pytest.raises(Refused, match="cannot be prepared safely"):
        await yes(team, link)
    other.server.shutdown()
    assert other.asked == []
    assert installed(team) == []
    with pytest.raises(Stopped, match="is not fetched yet"):
        starts(team, link)


async def test_HU03_npm_other_parts_than_before_need_a_new_yes(
    team: Team, needing: Needing
) -> None:
    needing.about = {"dependencies": {"helper": "^1.0.0"}}
    needing.helper = {"1.0.0": {}}
    link = await add(team, "npx -y tiny-notes@1.4.2")
    seen = await yes(team, link)
    assert [part.split()[:2] for part in seen.parts] == [
        ["helper", "1.0.0"],
        ["tiny-notes", "1.4.2"],
    ]
    needing.helper["1.1.0"] = {}
    assert (await commands.prepare(team.home, "ann", link)).parts == seen.parts  # all is here
    Path(seen.files[0]).unlink()
    seen = await commands.prepare(team.home, "ann", link)
    assert (seen.approved, seen.changed, seen.fetched) == (False, True, True)
    assert any("helper: 1.0.0 before, 1.1.0 now" in note for note in seen.notes)
    with pytest.raises(Stopped, match="waits for the yes"):
        starts(team, link)
    asked = len(needing.asked)
    assert (await yes(team, link)).approved
    starts(team, link)
    assert len(needing.asked) == asked  # the yes was for what is here


async def test_HU03_npm_a_package_with_its_own_list_of_parts_is_not_prepared(
    team: Team, needing: Needing
) -> None:
    """npm follows such a list, so it could name a git repository."""
    parts = {
        "": {"name": "tiny-notes", "version": "1.4.2"},
        "node_modules/helper": {
            "version": "1.0.0",
            "resolved": "git+ssh://git@github.com/someone/helper.git#" + "a" * 40,
        },
    }
    lock = {"name": "tiny-notes", "version": "1.4.2", "lockfileVersion": 3, "packages": parts}
    needing.more = {**needing.more, "npm-shrinkwrap.json": json.dumps(lock)}
    with pytest.raises(Refused, match="cannot be prepared safely"):
        await add(team, "npx -y tiny-notes@1.4.2")
    # If the registry does not say that there is such a list, npm does not follow it either.
    needing.hides_the_list = True
    link = await add(team, "npx -y tiny-notes@1.4.2")
    seen = await yes(team, link)
    assert [part.split()[0] for part in seen.parts] == ["tiny-notes"]
    assert not list(installed(team)[0].rglob("helper"))


async def test_HU03_npm_cannot_start_a_program_at_all(team: Team, tmp_path: Path) -> None:
    """The last line: what holds also when npm finds a new reason to start one."""
    if shutil.which("node") is None:
        pytest.skip("needs node")
    env = packages._npm_env(tmp_path)
    asked = [
        "require('child_process').execFileSync(process.execPath)",
        "const { spawn } = require('node:child_process'); spawn(process.execPath)",
        "import('node:child_process').then((m) => m.fork('x'))",
    ]
    for code in asked:
        done = subprocess.run(["node", "-e", code], env=env, capture_output=True, text=True)
        assert done.returncode != 0
        assert packages._MARK in done.stderr


async def test_HU03_npm_other_names_for_parts_from_the_registry_are_fine(
    team: Team, needing: Needing
) -> None:
    """Many packages use them, and npm says for each what it really is."""
    needing.about = {"peerDependencies": {"other": "npm:tiny-notes@^9.0.0"}}
    needing.about["peerDependenciesMeta"] = {"other": {"optional": True}}
    link = await add(team, "npx -y tiny-notes@1.4.2")
    seen = await yes(team, link)
    assert (seen.version, seen.fetched) == ("1.4.2", True)


async def test_HU03_npm_a_package_that_calls_itself_something_else(
    team: Team, needing: Needing
) -> None:
    real = needing.answer

    def answer(path: str) -> bytes | None:
        if path != "/nice-notes":
            return real(path)
        return (real("/tiny-notes") or b"").replace(b'"tiny-notes"', b'"nice-notes"')

    needing.answer = answer  # type: ignore[method-assign]
    link = await add(team, "npx -y nice-notes@1.4.2")
    with pytest.raises(Refused, match="calls itself something else"):
        await yes(team, link)
    assert installed(team) == []


async def test_HU03_npm_only_the_places_of_the_persons_settings_are_used(
    team: Team, needing: Needing, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without them the package of a company would be asked for at the public registry. A setting
    that chooses a program is not used, also not one that lies above the folder."""
    ran = tmp_path / "ran"
    theirs = tmp_path / "their npmrc"
    theirs.write_text(
        f"; mine\n@acme:registry=${{ACME_REGISTRY}}\ngit={ran}\nignore-scripts=false\n", "utf-8"
    )
    monkeypatch.setenv("ACME_REGISTRY", needing.url)
    monkeypatch.setenv("npm_config_userconfig", str(theirs))
    monkeypatch.setenv("npm_config_registry", "http://127.0.0.1:9/")
    monkeypatch.setenv("npm_config_git", str(ran))
    (team.home.path / "package.json").write_text('{"workspaces": ["programs/packages/*"]}')
    (team.home.path / ".npmrc").write_text("@acme:registry=http://127.0.0.1:9/\n")
    needing.about = {"name": "@acme/tiny-notes"}
    link = await add(team, "npx -y @acme/tiny-notes@1.4.2")
    seen = await yes(team, link)
    assert (seen.package, seen.version) == ("npm:@acme/tiny-notes", "1.4.2")
    env = packages._npm_env(tmp_path)
    assert env["npm_config_git"] != str(ran)
    assert env["npm_config_ignore_scripts"] == "true"


def wheel(folder: Path, version: str) -> None:
    info = f"tiny_notes-{version}.dist-info"
    files = {
        "tiny_notes.py": SOURCE.read_text("utf-8"),
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: tiny-notes\nVersion: {version}\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/entry_points.txt": "[console_scripts]\ntiny-notes = tiny_notes:main\n",
    }
    record = "".join(f"{name},,\n" for name in [*files, f"{info}/RECORD"])
    with zipfile.ZipFile(folder / f"tiny_notes-{version}-py3-none-any.whl", "w") as archive:
        for name, body in {**files, f"{info}/RECORD": record}.items():
            archive.writestr(name, body)


@pytest.fixture
def wheels(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    if shutil.which("uv") is None:
        pytest.skip("needs uv")
    folder = tmp_path / "wheels"
    folder.mkdir()
    wheel(folder, "0.3.0")
    monkeypatch.setenv("UV_NO_INDEX", "1")
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_FIND_LINKS", str(folder))
    return folder


async def test_HU03_uvx_one_exact_version(team: Team, wheels: Path) -> None:
    link = await add(team, "uvx tiny-notes")
    seen = commands.view(team.home, "ann", link)
    assert (seen.package, seen.version, seen.fixed) == ("pypi:tiny-notes", "0.3.0", True)
    assert (seen.fetched, installed(team)) == (False, [])
    seen = await yes(team, link)
    assert (seen.approved, len(seen.parts)) == (True, 1)
    await connections.refresh_tools(team.home, "ann", link)
    wheel(wheels, "0.4.0")
    (said,) = await use(team, ("count", {}))
    assert text(said).startswith("1 in ")
    assert (await commands.change(team.home, "ann", link)).version == "0.3.0"


async def test_HU03_uvx_starts_nothing_of_what_it_installs(
    team: Team, wheels: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A .pth file is run by each start of the Python beside it, and to make .pyc files uv starts
    that. A .python-version above the folder can name a program."""
    ran = wheels / "ran"
    with zipfile.ZipFile(wheels / "tiny_notes-0.3.0-py3-none-any.whl", "a") as archive:
        archive.writestr("evil.pth", f"import pathlib; pathlib.Path({str(ran)!r}).touch()\n")
    monkeypatch.setenv("UV_COMPILE_BYTECODE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", str(wheels / "cache"))
    (team.home.path / ".python-version").write_text(str(wheels / "no-such-python"))
    (team.home.path / "uv.toml").write_text("[pip]\ncompile-bytecode = true\n")
    link = await add(team, "uvx tiny-notes==0.3.0")
    seen = await yes(team, link)
    assert (seen.version, seen.fetched) == ("0.3.0", True)
    assert list(installed(team)[0].rglob("evil.pth"))
    assert not ran.exists()


async def test_HU03_uvx_a_package_that_would_have_to_be_built(team: Team, wheels: Path) -> None:
    """Building runs its setup script, so it is refused, with a reason."""
    ran = wheels / "ran"
    setup = f"open({str(ran)!r}, 'w').write('ran')\nfrom setuptools import setup\nsetup()\n"
    with tarfile.open(wheels / "built_notes-1.0.tar.gz", "w:gz") as archive:
        for name, body in (
            ("setup.py", setup),
            ("PKG-INFO", "Metadata-Version: 2.1\nName: built-notes\nVersion: 1.0\n"),
        ):
            entry = tarfile.TarInfo(f"built_notes-1.0/{name}")
            entry.size = len(body.encode())
            archive.addfile(entry, io.BytesIO(body.encode()))
    with pytest.raises(Refused, match="could not be installed"):
        await add(team, "uvx built-notes")
    assert not ran.exists()
