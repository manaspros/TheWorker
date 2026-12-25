"""Public MCP addresses of known services, from docs/research/harness-shared-auth.md (2026-12-25).

None of these was tried with a real account: `tried` stays False until docs/evidence shows it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    name: str  # also the connection's first name
    title: str
    url: str
    self_register: bool  # False: an admin must register an app with the service first
    scopes: tuple[str, ...]  # suggested; empty means what the service asks for
    needs: str  # what the admin has to do, in plain words
    note: str
    tried: bool = False


PRESETS: tuple[Preset, ...] = (
    Preset(
        "linear",
        "Linear",
        "https://mcp.linear.app/mcp",
        True,
        ("read", "write"),
        "Nothing. Linear lets the harness register by itself. A Linear API key also works.",
        "https://mcp.linear.app/mcp/readonly has only the reading tools.",
    ),
    Preset(
        "notion",
        "Notion",
        "https://mcp.notion.com/mcp",
        True,
        (),
        "Nothing. Notion lets the harness register by itself.",
        "A sign-in lasts at most 180 days, then it has to be made again.",
    ),
    Preset(
        "github",
        "GitHub",
        "https://api.githubcopilot.com/mcp/",
        False,
        (),
        "A GitHub App or OAuth app with its client id and secret, or a personal access token"
        " given as a key.",
        "GitHub announces no way to revoke a sign-in from here. Remove it in GitHub's settings.",
    ),
    Preset(
        "slack",
        "Slack",
        "https://mcp.slack.com/mcp",
        False,
        (),
        "A Slack app of your own workspace, or one from the Slack Marketplace, with its client id"
        " and secret. A workspace admin may have to approve it.",
        "Slack suggests dozens of scopes. Choose the few you need.",
    ),
    Preset(
        "gmail",
        "Gmail",
        "https://gmailmcp.googleapis.com/mcp/v1",
        False,
        (),
        "A web client in Google Cloud, marked for use by AI agents, with its client id and secret.",
        "Choose the scopes: without them Google offers full access to all mail. The sign-in may be"
        " refused, because Google names another address in its answer than the one it is asked at."
        " An app in Google's testing state is signed out after 7 days.",
    ),
    Preset(
        "google-drive",
        "Google Drive",
        "https://drivemcp.googleapis.com/mcp/v1",
        False,
        (),
        "A web client in Google Cloud, marked for use by AI agents, with its client id and secret.",
        "Choose the scopes. The same limits as for Gmail.",
    ),
    Preset(
        "google-calendar",
        "Google Calendar",
        "https://calendarmcp.googleapis.com/mcp/v1",
        False,
        (),
        "A web client in Google Cloud, marked for use by AI agents, with its client id and secret.",
        "Choose the scopes. The same limits as for Gmail.",
    ),
)
