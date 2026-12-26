"""One box: each form of paste gives the right candidates, and no value that may be a key (HU01)."""

from __future__ import annotations

import json
import time
from dataclasses import asdict

import pytest

from theworker_harness.connect import paste
from theworker_harness.connect.model import Refused
from theworker_harness.connect.paste import Candidate

KEY = "sk-live-4f9a8b7c6d5e4f3a2b1c0d9e"  # invented
ODD = "zq81Xk2pLm9vTr4wYs7uBn3cHd6f"  # looks like no known kind of key
NOTES = "https://mcp.notes.example/mcp"


def one(text: str) -> Candidate:
    found = paste.read(text)
    assert found.unread == ()
    assert len(found.candidates) == 1
    return found.candidates[0]


def shown(text: str) -> str:
    """Everything of a reading that may go to a page."""
    found = paste.read(text)
    return json.dumps(
        [[asdict(c), c.mark] for c in found.candidates] + [found.unread, found.search]
    ) + repr(found)


def values(text: str) -> dict[str, str]:
    return dict(paste.read(text).items[0].values)


@pytest.mark.parametrize(
    "text", [NOTES, f"  {NOTES}\n", "mcp.notes.example/mcp", "mcp.notes.example"]
)
def test_HU01_an_address(text: str) -> None:
    found = one(text)
    assert (found.kind, found.name, found.key_in, found.problem) == ("remote", "notes", None, None)
    assert found.url is not None
    assert found.url.startswith("https://mcp.notes.example")


@pytest.mark.parametrize("text", ["linear", "Google Drive", "@scope/notes-server", "brave search"])
def test_HU01_a_name_is_to_be_looked_up(text: str) -> None:
    found = paste.read(text)
    assert (found.search, found.items, found.unread) == (text, (), ())


def test_HU01_the_json_that_projects_publish() -> None:
    text = json.dumps(
        {
            "mcpServers": {
                "tickets": {
                    "command": "npx",
                    "args": ["-y", "@acme/mcp-server-tickets@1.4.2", "--region", "eu"],
                    "env": {"TICKETS_KEY": ODD, "TICKETS_URL": "<your url>"},
                },
                "notes": {
                    "type": "http",
                    "url": NOTES,
                    "headers": {"Authorization": f"Bearer {KEY}"},
                },
            }
        }
    )
    program, remote = paste.read(text).candidates
    assert program.kind == "program"
    assert program.command == ("npx", "-y", "@acme/mcp-server-tickets@1.4.2", "--region", "eu")
    assert (program.package, program.version, program.exact) == (
        "@acme/mcp-server-tickets",
        "1.4.2",
        True,
    )
    assert [(v.name, v.given) for v in program.variables] == [
        ("TICKETS_KEY", True),
        ("TICKETS_URL", False),
    ]
    assert (remote.kind, remote.url, remote.key_in) == ("remote", NOTES, "bearer")
    assert values(text) == {"TICKETS_KEY": ODD}


@pytest.mark.parametrize(
    "text",
    [
        '{"servers": {"notes": {"type": "http", "url": "%s"}}}',
        '{"mcp": {"servers": {"notes": {"url": "%s"}}}}',
        '{"mcp": {"notes": {"type": "remote", "url": "%s"}}}',
        '{"notes": {"url": "%s"}}',
        '"notes": {"url": "%s"},',
        'Add this to your settings:\n\n```json\n{\n"mcpServers": {"notes": {"url": "%s"}}}\n```\n',
        '{\n  // the notes\n  "mcpServers": {"notes": {"url": "%s",},},\n}',
        '[mcp_servers.notes]\nurl = "%s"\n',
    ],
)
def test_HU01_other_ways_to_write_the_same(text: str) -> None:
    found = one(text % NOTES)
    assert (found.kind, found.name, found.url) == ("remote", "notes", NOTES)


@pytest.mark.parametrize(
    "line",
    [
        f"claude mcp add --transport http notes {NOTES}",
        f"claude mcp add notes {NOTES} -t http -s user",
        f"$ claude mcp add --transport http \\\n   notes {NOTES}",
        f"codex mcp add notes --url {NOTES}",
        f"""claude mcp add-json notes '{{"type":"http","url":"{NOTES}"}}'""",
        f"npx mcp-remote {NOTES}",
        f"npx -y mcp-remote@latest {NOTES}",
    ],
)
def test_HU01_add_lines_for_an_address(line: str) -> None:
    found = one(line)
    assert (found.kind, found.name, found.url, found.key_in) == ("remote", "notes", NOTES, None)


def test_HU01_add_lines_for_a_program() -> None:
    line = f"claude mcp add --env ACME_KEY={ODD} --env MODE=eu tickets -- npx -y tickets-mcp --all"
    found = one(line)
    assert (found.kind, found.name) == ("program", "tickets")
    assert found.command == ("npx", "-y", "tickets-mcp", "--all")
    assert [v.name for v in found.variables] == ["ACME_KEY", "MODE"]
    assert (found.version, found.exact) == (None, False)
    assert values(line) == {"ACME_KEY": ODD, "MODE": "eu"}
    codex = one("codex mcp add tickets --env MODE=eu -- uvx tickets==2.0")
    assert (codex.name, codex.package, codex.exact) == ("tickets", "tickets", True)


def test_HU01_a_header_in_an_add_line() -> None:
    line = f'claude mcp add -t http notes {NOTES} --header "X-Api-Key: {ODD}"'
    assert one(line).key_in == "header:X-Api-Key"
    assert values(line) == {"X-Api-Key": ODD}


@pytest.mark.parametrize(
    ("line", "command", "name"),
    [
        ("node C:\\tools\\notes\\server.js", ("node", "C:\\tools\\notes\\server.js"), "notes"),
        ('"C:\\My Tools\\notes.exe" --all', ("C:\\My Tools\\notes.exe", "--all"), "notes"),
        ("cmd /c npx -y notes-mcp@1.0.0", ("npx", "-y", "notes-mcp@1.0.0"), "notes"),
        ("uvx mcp-server-notes", ("uvx", "mcp-server-notes"), "notes"),
        (
            "docker run -i --rm -e NOTES_KEY acme/notes",
            ("docker", "run", "-i", "--rm", "-e", "NOTES_KEY", "acme/notes"),
            "notes",
        ),
    ],
)
def test_HU01_a_plain_command(line: str, command: tuple[str, ...], name: str) -> None:
    found = one(line)
    assert (found.kind, found.command, found.problem) == ("program", command, None)
    if "server.js" not in line:
        assert found.name == name


def test_HU01_two_lines_are_two_services() -> None:
    found = paste.read(f"claude mcp add -t http notes {NOTES}\nclaude mcp add tax -- uvx tax-mcp")
    assert [(c.name, c.kind) for c in found.candidates] == [("notes", "remote"), ("tax", "program")]


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("", "Type a name"),
        ('{"mcpServers": {"notes": {"url": "https://n', "stops in the middle"),
        ('{"mcpServers": {"notes" {"url": "x"}}}', "broken at line 1"),
        ('{"a": 1}', "no service is described"),
        ('{"mcpServers": {}}', "is empty"),
        ('{"mcpServers": {"notes": {"args": ["x"]}}}', "no command and no url"),
        ("[mcp_servers.notes]\nurl = 1 2\nx = 3", "TOML is broken at line 2"),
        ("[mcp_servers.notes]\nurl = ", "TOML is broken at its end"),
        ('claude mcp add notes "https://x.example', "quotation mark is not closed"),
        ("claude mcp add notes", "an address or a command"),
        ("claude mcp list", "only `claude mcp add`"),
        ("npx a-server | tee log", "more than one command"),
        ("frobnicate --all things", "not an address"),
    ],
)
def test_HU01_a_broken_paste_gets_a_useful_sentence(text: str, words: str) -> None:
    found = paste.read(text)
    assert found.items == ()
    assert words in " ".join(found.unread)


def test_HU01_what_is_not_understood_stands_beside_the_rest() -> None:
    text = json.dumps({"mcpServers": {"notes": {"url": NOTES}, "odd": {"what": 1}, "worse": 3}})
    found = paste.read(text)
    assert [c.name for c in found.candidates] == ["notes"]
    assert [u.partition(":")[0] for u in found.unread] == ["odd", "worse"]


def test_HU01_too_much_is_refused() -> None:
    with pytest.raises(Refused, match="too long"):
        paste.read("x" * 200_001)
    many = json.dumps({f"s{n}": {"url": NOTES} for n in range(101)})
    with pytest.raises(Refused, match="more than 100"):
        paste.read(many)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("http://notes.example/mcp", "https://"),
        (json.dumps({"notes": {"type": "sse", "url": "https://n.example/sse"}}), "SSE"),
        (f"https://n.example/mcp?key={KEY}&token={ODD}", "more than one key"),
        (f"https://me:{ODD}@n.example/mcp", "more than one key"),
    ],
)
def test_HU01_what_cannot_be_added_says_why(text: str, problem: str) -> None:
    assert problem in (one(text).problem or "")


def test_HU01_blanks_have_to_be_filled_in() -> None:
    found = one('{"files": {"command": "npx", "args": ["files@1.0.0", "${input:folder}"]}}')
    assert found.asks == ("input-folder",)


SECRETS = [
    f"https://n.example/mcp?api_key={ODD}",
    f"https://n.example/s/{ODD}/mcp",
    f"https://me:{ODD}@n.example/mcp",
    f"https://n.example/mcp?key={ODD}&token={KEY}",
    json.dumps({"n": {"url": NOTES, "headers": {"Authorization": f"Bearer {ODD}"}}}),
    json.dumps({"n": {"url": NOTES, "headers": {"Authorization": f"Basic {ODD}"}}}),
    json.dumps({"n": {"url": NOTES, "headers": {"X-One": ODD, "X-Two": KEY}}}),
    json.dumps({"n": {"command": "npx", "args": ["n"], "env": {"PLAIN_NAME": ODD}}}),
    json.dumps({"n": {"command": "npx", "args": ["n", "--api-key", ODD]}}),
    json.dumps({"n": {"command": "npx", "args": ["n", f"--token={ODD}"]}}),
    json.dumps({"n": {"command": "npx", "args": ["n", ODD]}}),
    json.dumps({"n": {"command": "npx", "args": ["n", f"postgres://me:{ODD}@db.example/x"]}}),
    json.dumps({"n": {"command": "npx", "args": ["n", "--header", f"X-Key: {ODD}"]}}),
    json.dumps({"n": {"command": "docker", "args": ["run", "-e", f"K={ODD}", "acme/n"]}}),
    json.dumps({"n": {"command": ["npx", "n", "--password", ODD]}}),
    f"npx mcp-remote {NOTES} --header 'Authorization: Bearer {ODD}'",
    f"npx mcp-remote https://n.example/mcp?token={ODD}",
    f"claude mcp add -e NAME={ODD} n -- npx n",
    f"NAME={ODD} npx n",
    f"claude mcp add n --what={ODD} https://n.example",
    f"claude mcp add n -k{ODD} https://n.example",
    f"what is {ODD} https://n.example/{ODD}",
    f'{{"n": {{"url": "https://n.example/{ODD}',
    f'{{"mcpServers": {{"n": {ODD}}}}}',
    f"[mcp_servers.n]\nurl = {ODD}",
    f'claude mcp add n "https://n.example/{ODD}',
    json.dumps({"mcpServers": {"n": {"secret": ODD}}}),
]


@pytest.mark.parametrize("text", SECRETS)
def test_HU01_a_value_that_may_be_a_key_is_never_shown(text: str) -> None:
    seen = shown(text)
    assert ODD not in seen
    assert KEY not in seen


def test_HU01_a_key_in_a_command_is_named_and_kept_apart() -> None:
    text = json.dumps({"n": {"command": "npx", "args": ["n@1.0.0", "--api-key", ODD, "--all"]}})
    found = one(text)
    assert found.command == ("npx", "n@1.0.0", "--api-key", "${API_KEY}", "--all")
    assert [(v.name, v.given) for v in found.variables] == [("API_KEY", True)]
    assert values(text) == {"API_KEY": ODD}


def test_HU01_a_key_in_an_address_leaves_a_place() -> None:
    text = f"https://n.example/mcp?region=eu&api_key={ODD}"
    found = one(text)
    assert (found.url, found.key_in) == ("https://n.example/mcp?region=eu&api_key={key}", "address")
    assert values(text) == {"api_key": ODD}


def test_HU01_the_mark_names_what_was_shown() -> None:
    first, same = one("npx n@1.0.0"), one("npx n@1.0.0")
    assert first.mark == same.mark
    assert first.mark != one("npx n@1.0.1").mark


def test_HU01_the_time_for_one_reading_is_not_the_time_for_what_follows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What comes after a reading, such as installing the package, may take longer."""
    paste.read("npx n@1.0.0")
    with pytest.raises(Refused):
        paste.read(json.dumps({"mcpServers": {str(n): {"url": NOTES} for n in range(200)}}))
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now + 60)
    assert list(paste.hide(["npx", "n@1.0.0"])[0]) == ["npx", "n@1.0.0"]
