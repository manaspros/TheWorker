"""The owner's own Claude Code and Codex sessions, read from their files and never changed."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from core_support import git_in, start_repo
from session_support import AGENT_ID, CLAUDE_ID, CODEX_ID, Claude, Codex, repository

from theworker_harness.context.record import MAX_TOKENS
from theworker_harness.sessions import claude, codex, places
from theworker_harness.sessions.form import CannotRead
from theworker_harness.sessions.places import Sessions

BECAUSE = "I chose port 4117, because 4000 is taken by the printer."


@pytest.fixture
def there(tmp_path: Path) -> Sessions:
    return Sessions(tmp_path / "claude", tmp_path / "codex")


def talk(cwd: Path) -> Claude:
    made = Claude(cwd)
    made.person("Move the server.", origin={"kind": "human"})
    made.person("<system-reminder>rules of the house</system-reminder>", isMeta=True)
    made.calls("Read", {"file_path": str(cwd / "ports.ini")}, out="what the file says")
    made.says(BECAUSE, thinking="a private thought")
    made.queued("Use IPv6 too.", "coordinator")
    made.queued("a result of another agent", "task-notification")
    made.person("a summary of before", isCompactSummary=True)
    made.calls("Bash", {"command": "npm test"}, out=None)
    return made


def test_a_claude_session_is_told_said_and_did(tmp_path: Path, workspace: Path) -> None:
    path = talk(workspace).write(tmp_path)
    found = claude.read(path)
    text = found.record.view("", MAX_TOKENS)
    for there in ("Move the server.", BECAUSE, "Use IPv6 too.", "Bash: npm test", "ports.ini"):
        assert there in text
    for gone in (
        "what the file says",
        "private thought",
        "rules of the house",
        "result of another",
        "summary of before",
    ):
        assert gone not in text
    assert found.record.steps == 2
    assert found.record.open_tool == "Bash: npm test"
    assert found.record.quoted(1, BECAUSE)
    assert not found.record.connections
    assert found.folders == {str(workspace)}


def test_a_half_written_line_is_not_read(tmp_path: Path, workspace: Path) -> None:
    path = talk(workspace).write(tmp_path)
    before = claude.read(path).record
    with path.open("a", encoding="utf-8") as file:
        file.write('{"type":"assistant","message":{"content":[{"type":"text","text":"hal')
    assert claude.read(path).record.lines == before.lines


@pytest.mark.parametrize(
    "record",
    [
        {"type": "assistant", "message": {"content": [{"type": "hologram", "data": "?"}]}},
        {"type": "assistant", "message": "just words"},
        {"type": "user", "message": {"content": 7}},
        {"type": "talk", "message": {"role": "assistant", "content": "in a new form"}},
    ],
)
def test_an_unknown_form_is_not_guessed_at(
    tmp_path: Path, workspace: Path, record: dict[str, object]
) -> None:
    made = talk(workspace)
    made.records.append(record)
    with pytest.raises(CannotRead, match="cannot read this version"):
        claude.read(made.write(tmp_path))


def test_a_new_kind_of_note_does_not_matter(tmp_path: Path, workspace: Path) -> None:
    made = talk(workspace)
    made.records.append({"type": "colour-of-the-day", "value": "blue"})
    made.records.append({"type": "api-request-blob", "message": {"content": "the same again"}})
    assert claude.read(made.write(tmp_path)).record.steps == 2


def test_a_file_that_is_something_else_is_not_read(tmp_path: Path) -> None:
    path = tmp_path / "x.jsonl"
    for text in ("", "not json\n", '{"a": 1}\n', "[1, 2]\n"):
        path.write_text(text, "utf-8")
        for read in (claude.read, codex.read):
            with pytest.raises(CannotRead):
                read(path)


@pytest.mark.parametrize("name", ["mcp__mail__read", "mcp__worker-ask__ask"])
def test_a_service_taints_the_session_and_all_its_agents(
    there: Sessions, workspace: Path, name: str
) -> None:
    main, sub = talk(workspace), Claude(workspace, agent=AGENT_ID)
    sub.person("Look around.")
    sub.calls(name, {"id": "7"})
    sub.meta(there.claude, "look around")
    if name == "mcp__worker-ask__ask":  # connected is not used
        mark = "mcp__mail__marker_only_not_a_tool_call"
        main.records.append({"type": "tools-used", "tools": ["Read", mark]})
    main.write(there.claude)
    foreign = name == "mcp__mail__read"
    (session,) = [s for s in there.near(workspace) if s.agent is None]
    (agent,) = [s for s in there.near(workspace) if s.agent]
    assert there.read(session).record.connections == foreign
    assert there.read(agent).record.connections == foreign


PEER = {"kind": "peer", "from": "s2", "name": "other", "body": "x", "msg_id": "m1"}
OWN = {"kind": "peer", "from": "x", "name": "look around", "body": "x", "senderTaskId": AGENT_ID}


def noted(made: Claude, *names: str) -> None:
    made.records.append({"type": "tools-used", "tools": list(names)})


def called_and_noted(made: Claude, name: str, *others: str) -> None:
    made.calls(name, {})
    noted(made, name, *others)


@pytest.mark.parametrize(
    ("add", "foreign"),
    [
        (lambda made: made.calls("ReadMcpResourceTool", {"server": "mail", "uri": "m://7"}), True),
        (lambda made: made.calls("ListMcpResourcesTool", {}), True),
        (lambda made: made.calls("Mail__search", {"query": "x"}), True),
        (lambda made: made.calls("SomethingNew", {}), True),
        (lambda made: made.records.append({"type": "tools-used", "tools": ["Mail__search"]}), True),
        (lambda made: made.attached("mcp_resource", server="mail", content="secret"), True),
        (lambda made: made.person("<command-name>/mcp__mail__digest</command-name>"), True),
        (lambda made: made.calls("Agent", {"prompt": "x"}), False),
        (lambda made: made.calls("WebSearch", {"query": "x"}), False),
        # A skill can come from a connected server, and then its name begins with that server's.
        (lambda made: made.calls("Skill", {"skill": "review"}), False),
        (lambda made: made.calls("Skill", {"skill": "tools-of-mine:plan", "args": "x"}), False),
        (lambda made: made.calls("Skill", {"skill": "mail:digest"}), True),
        (lambda made: made.calls("Skill", {"skill": "mcp__mail__digest"}), True),
        (lambda made: made.calls("Skill", {"skill": 5}), True),
        (lambda made: made.calls("Skill", {}), True),
        (lambda made: made.calls("SlashCommand", {"command": "/mail:digest today"}), True),
        (lambda made: made.calls("SlashCommand", {"command": "/review a:b"}), False),
        (lambda made: made.person("<command-name>/mail:digest</command-name>"), True),
        (lambda made: made.person("<command-name>/tools-of-mine:plan</command-name>"), False),
        (lambda made: made.person("<command-name>/review</command-name>"), False),
        # What another session was told can come from a service that this one never used.
        (lambda made: made.person("<cross-session-message>x", origin=PEER), True),
        (lambda made: made.attached("queued_command", prompt="x", origin=PEER), True),
        (lambda made: made.attached("queued_command", prompt="x", origin=OWN), False),
        # An agent that this session does not have belongs to another one.
        *(
            (lambda made, id_=id_: made.person("x", origin={**OWN, "senderTaskId": id_}), True)
            for id_ in ("a1", AGENT_ID[:-1], "", 5)
        ),
        (lambda made: made.person("x", origin={"kind": "something new"}), True),
        (lambda made: made.person("x", origin="odd"), True),
        (lambda made: made.calls("SendMessage", {"to": "s2", "message": "x"}), False),
        # This name stands in the notes of sessions that never called it. That it was not called is
        # believed only if the file holds the calls of the other tools in the notes.
        (lambda made: called_and_noted(made, "Bash", "ReadMcpResourceTool"), False),
        (lambda made: noted(made, "Skill"), True),
        (lambda made: noted(made, "ReadMcpResourceTool"), True),
        (lambda made: noted(made, "Read", "ReadMcpResourceTool"), True),
        (lambda made: noted(made, "Grep", "ReadMcpResourceTool"), True),
        (lambda made: noted(made, "mcp__mail__ReadMcpResourceTool"), True),
        (lambda made: noted(made, "mcp__mail__a_marker_only_not_a_tool_call"), True),
        (lambda made: noted(made, "mcp__mail__marker_only_not_a_tool_call"), False),
        (lambda made: made.records.append({"type": "tools-used", "tools": "odd"}), True),
    ],
)
def test_what_is_not_known_to_be_local_counts_as_a_service(
    there: Sessions, workspace: Path, add: Callable[[Claude], None], foreign: bool
) -> None:
    """In the session itself, and in one of its agents."""
    plugins = there.claude / "plugins" / "installed_plugins.json"
    plugins.parent.mkdir(parents=True)
    plugins.write_text('{"version": 2, "plugins": {"tools-of-mine@market": []}}', "utf-8")
    main, sub = talk(workspace), Claude(workspace, agent=AGENT_ID)
    sub.person("Look around.")
    add(main)
    main.write(there.claude)
    sub.meta(there.claude, "look around")
    assert [there.read(s).record.connections for s in there.near(workspace)] == [foreign] * 2
    main, sub = talk(workspace), Claude(workspace, agent=AGENT_ID)
    sub.person("Look around.")
    add(sub)
    main.write(there.claude)
    sub.meta(there.claude, "look around")
    assert [there.read(s).record.connections for s in there.near(workspace)] == [foreign] * 2


def test_without_a_list_of_plugins_no_skill_with_a_prefix_is_local(
    there: Sessions, workspace: Path
) -> None:
    made = talk(workspace)
    made.calls("Skill", {"skill": "tools-of-mine:plan"})
    made.write(there.claude)
    (session,) = there.near(workspace)
    plugins = there.claude / "plugins" / "installed_plugins.json"
    plugins.parent.mkdir(parents=True)
    for text in ("", "[]", '{"plugins": 5}', '{"plugins": {"other@market": []}}'):
        plugins.write_text(text, "utf-8")
        assert there.read(session).record.connections


def test_what_an_agent_called_is_found_for_the_notes_of_its_session(
    there: Sessions, workspace: Path
) -> None:
    main, sub = talk(workspace), Claude(workspace, agent=AGENT_ID)
    noted(main, "Bash", "WebFetch", "ReadMcpResourceTool")
    sub.person("Look around.")
    main.write(there.claude)
    sub.meta(there.claude, "look around")
    assert all(there.read(s).record.connections for s in there.near(workspace))
    sub.calls("WebFetch", {"url": "https://example.com"})
    sub.write(there.claude)
    assert not any(there.read(s).record.connections for s in there.near(workspace))


@pytest.mark.parametrize(
    ("add", "foreign"),
    [
        (lambda made: made.add("response_item", type="function_call", name="mail_search"), True),
        (lambda made: made.add("response_item", type="function_call", name="wait"), False),
        (
            lambda made: made.add(
                "response_item", type="function_call", name="read_mcp_resource", arguments="{}"
            ),
            True,
        ),
        (
            lambda made: made.add(
                "response_item",
                type="custom_tool_call",
                name="exec",
                input="tools.read_mcp_resource({server: 'mail'})",
            ),
            True,
        ),
        (lambda made: made.item("Extension", kind="web.search", query="x"), False),
        (lambda made: made.item("Extension", kind="mail.search", query="x"), True),
    ],
)
def test_what_codex_is_not_known_to_do_here_counts_as_a_service(
    tmp_path: Path, workspace: Path, add: Callable[[Codex], None], foreign: bool
) -> None:
    made = Codex(workspace)
    made.person("Go.")
    add(made)
    assert codex.read(made.write(tmp_path)).record.connections == foreign


def test_a_codex_session_is_told_said_and_did(tmp_path: Path, workspace: Path) -> None:
    made = Codex(workspace)
    made.person("Move the server.")
    made.add("response_item", type="message", role="user", content=[{"text": "the same again"}])
    made.item("Reasoning", summary_text=["a private thought"], raw_content=[])
    made.runs("npm", "test")
    made.says(BECAUSE)
    made.changes(workspace / "ports.ini")
    found = codex.read(made.write(tmp_path))
    text = found.record.view("", MAX_TOKENS)
    for there in ("Move the server.", BECAUSE, "npm test", "ports.ini"):
        assert there in text
    for gone in ("private thought", "secret diff", "what it printed", "the same again"):
        assert gone not in text
    assert found.record.wrote(workspace) == ["ports.ini"]
    assert found.record.quoted(1, BECAUSE)
    assert not found.record.connections
    made.item("McpToolCall", server="mail", tool="read", arguments={}, status="completed")
    assert codex.read(made.write(tmp_path)).record.connections


def test_a_service_called_from_code_counts_too(tmp_path: Path, workspace: Path) -> None:
    made = Codex(workspace)
    made.person("Go.")
    made.add("response_item", type="custom_tool_call", name="exec", input="tools.mcp__mail__read()")
    assert codex.read(made.write(tmp_path)).record.connections


def test_an_old_codex_session_is_not_guessed_at(tmp_path: Path, workspace: Path) -> None:
    made = Codex(workspace, version="0.146.0")
    made.add("event_msg", type="user_message", message="Move the server.")
    with pytest.raises(CannotRead, match="cannot read this version"):
        codex.read(made.write(tmp_path))
    made = Codex(workspace)
    made.item("Hologram", data="?")
    with pytest.raises(CannotRead):
        codex.read(made.write(tmp_path))


def test_sessions_of_the_same_repository_are_found_and_others_are_not(
    there: Sessions, tmp_path: Path
) -> None:
    repo = start_repo(tmp_path / "repo", {"a.txt": "a\n"})
    tree = tmp_path / "tree"
    git_in(repo, "worktree", "add", "-q", str(tree))
    (repo / "src").mkdir()
    other = repository(tmp_path / "other")
    for number, cwd in enumerate((repo / "src", tree, other)):
        made = Claude(cwd, f"{number}1111111-2222-4333-8444-555555555555")
        made.person("Go.")
        made.write(there.claude)
    Codex(tree).write(there.codex)
    found = there.near(repo)
    assert {s.id for s in found} == {
        "01111111-2222-4333-8444-555555555555",
        "11111111-2222-4333-8444-555555555555",
        CODEX_ID,
    }
    assert places.same(repo, tree)
    assert not places.same(repo, other)
    assert not places.same(tmp_path, repo)


def test_a_session_that_went_elsewhere_belongs_to_no_place(there: Sessions, tmp_path: Path) -> None:
    repo, other = repository(tmp_path / "repo"), repository(tmp_path / "other")
    made = Claude(repo)
    made.person("Go.")
    made.cwd = other
    made.says("I am elsewhere now.")
    made.cwd = repo
    made.says("And back.")
    made.write(there.claude)
    (session,) = there.near(repo)
    assert not there.read(session).all_in(repo)
    made.records = [r for r in made.records if r.get("cwd") != str(other)]
    made.cwd = repo / "src"
    made.says("Only deeper.")
    made.write(there.claude)
    assert there.read(session).all_in(repo)


def test_a_live_session_has_a_name_and_the_keys_are_never_opened(
    there: Sessions, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = talk(workspace)
    made.write(there.claude)
    made.live(there.claude, "port mover")
    sub = Claude(workspace, agent=AGENT_ID)
    sub.person("Look.")
    sub.meta(there.claude, "find the printer")
    opened: list[str] = []
    real = Path.open

    def spy(self: Path, mode: str = "r", *rest: object, **more: object) -> object:
        opened.append(f"{mode} {self.name}")
        return real(self, mode, *rest, **more)  # type: ignore[call-overload]

    files = [p for p in there.claude.rglob("*") if p.is_file()]
    before = {p: p.read_bytes() for p in files}
    monkeypatch.setattr(Path, "open", spy)
    names = {(s.agent, s.name, s.busy) for s in there.near(workspace)}
    assert names == {(None, "port mover", True), (AGENT_ID, "find the printer", None)}
    for session in there.near(workspace):
        there.read(session)
    assert opened
    assert not [o for o in opened if ".key" in o or o.split()[0] not in ("r", "rb")]
    assert before == {p: p.read_bytes() for p in there.claude.rglob("*") if p.is_file()}


def test_one_is_found_by_id_name_or_start(there: Sessions, workspace: Path) -> None:
    made = talk(workspace)
    made.write(there.claude)
    made.live(there.claude, "port mover")
    sub = Claude(workspace, agent=AGENT_ID)
    sub.person("Look.")
    sub.meta(there.claude, "find the printer")
    for wanted in (CLAUDE_ID, CLAUDE_ID[:8], "port mover"):
        found = there.look(wanted, None, workspace)
        assert found is not None
        assert found.agent is None
        for agent in (AGENT_ID, AGENT_ID[:6], "find the printer"):
            one = there.look(wanted, agent, workspace)
            assert one is not None
            assert one.agent == AGENT_ID
    for wrong in ("nobody", "", "111", "../x"):
        assert there.look(wrong, None, workspace) is None
    # Elsewhere, only the whole id will do.
    assert there.look("port mover", None, workspace.parent) is None
    assert there.look(CLAUDE_ID, None, workspace.parent) is not None


def test_names_of_an_unreadable_side_file_do_not_matter(there: Sessions, workspace: Path) -> None:
    talk(workspace).write(there.claude)
    folder = there.claude / "sessions"
    folder.mkdir()
    (folder / "1.json").write_text("{", "utf-8")
    (folder / "2.json").write_text(json.dumps([1]), "utf-8")
    assert len(there.near(workspace)) == 1
