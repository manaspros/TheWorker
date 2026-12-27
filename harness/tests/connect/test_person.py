"""Who typed a command: a person at a terminal, or a program that an agent started there."""

from __future__ import annotations

import os

import pytest

from theworker_harness.connect import person

AGENTS = {
    "CLAUDECODE": "1",
    "CLAUDE_CODE_SESSION_ID": "s",
    "CODEX_CI": "1",
    "CODEX_THREAD_ID": "t",
    "CODEX_SOMETHING_NEW": "1",
    "AI_AGENT": "x",
    "AGENT": "amp",
    "CURSOR_AGENT": "1",
    "GEMINI_CLI": "1",
    "OPENCODE": "1",
}


@pytest.fixture(autouse=True)
def terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A terminal, and none of the variables that the one who runs the tests may have."""
    monkeypatch.setattr(person, "_terminal", lambda: True)
    for name in list(os.environ):
        if name in AGENTS or name.startswith(("CODEX_", "CLAUDE_CODE_")) or "AGENT" in name:
            monkeypatch.delenv(name)


@pytest.mark.parametrize("name", AGENTS)
def test_an_agent_with_a_terminal_is_no_person(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    assert person.at_a_terminal()
    monkeypatch.setenv(name, AGENTS[name])
    assert not person.at_a_terminal()


def test_the_settings_of_a_person_make_nobody_an_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH", "SSH_AGENT_PID"):
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("AI_AGENT", "")
    assert person.at_a_terminal()
    assert person.agent_of() == "another program"


@pytest.mark.parametrize(
    ("names", "provider"),
    [
        ({"CLAUDECODE"}, "anthropic"),
        ({"CLAUDECODE", "AI_AGENT", "CLAUDE_CODE_SESSION_ID"}, "anthropic"),
        ({"CODEX_CI"}, "openai"),
        ({"CLAUDECODE", "CODEX_CI"}, "another program"),  # one started the other, but which?
        ({"CLAUDECODE", "GEMINI_CLI"}, "another program"),
        ({"CODEX_THREAD_ID", "CURSOR_AGENT"}, "another program"),
        ({"GEMINI_CLI"}, "another program"),
        ({"AI_AGENT"}, "another program"),
    ],
)
def test_the_provider_is_known_only_if_the_variables_name_one(
    names: set[str], provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in names:
        monkeypatch.setenv(name, "1")
    assert person.agent_of() == provider
