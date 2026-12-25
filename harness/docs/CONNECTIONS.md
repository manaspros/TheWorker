# Bots, connections and whose sign-in is used

Reasons and sources: `docs/research/harness-shared-auth.md` in the repository root.

## The idea

A **bot** is something a team can talk to and give tasks: a name, instructions, an engine, members, and
**connections** to other services over MCP (for example Linear).

Each connection has one setting that matters: whose account it uses.

| | `shared` (default) | `per_person` |
|---|---|---|
| Shown as | The bot's account | Each person's own account |
| Signs in | A bot admin, once | Each person, the first time they need it |
| No valid sign-in | Admins get the sign-in card; the asker is told | The asker gets the sign-in card |
| Falls back to the other | Never | Never |

The **actor** is the owner of the chat or task that a run belongs to. Nothing an engine says can change it.
A subtask and a scheduled run have the same actor as the task they come from.

## Rules

- **R13 The right account or none.** A call uses the sign-in that the setting names for this actor, or it
  waits. It never uses another person's sign-in, and never falls back.
- **R14 Tokens stay in the harness.** No token, refresh token or client secret reaches an engine, a tool
  result, an event, a log, a command line or the page. They are stored encrypted.
- **R15 One request, one call.** A call that waited for a sign-in or an approval runs once, with exactly the
  arguments that were shown. A write whose outcome is unknown is not repeated; the person is told.

## A call

1. The engine calls `<connection>__<tool>`. `worker mcp` and the built-in loop only write a row in `calls`.
   The harness process that owns the run does the rest, as `core/trials.py` does for `try_checks`.
2. The broker checks: the run is live; the actor is a member; the bot, connection and tool are on; the
   connection's `epoch` is the one the run started with.
3. Tool policy: `allow`, `ask` or `off`. Tools the server marks read-only start as `allow`, all others as
   `ask`. The mark is the server's claim, so the admin sees it when connecting. A new tool, or one whose
   schema or description changed, is `off` until an admin looks at it.
4. `ask`: in `per_person` the actor approves; in `shared` a bot admin does. The card shows the account, the
   tool and the exact arguments. An admin can set a tool to `allow` to let it run unattended.
5. Sign-in missing, refused or lacking a scope: the call waits, and a sign-in card appears. The run ends and
   the task becomes `waiting_on` `connection` with a reminder (72 h, then it asks the person what to do). A
   chat shows the card in the conversation.
6. After the sign-in the harness checks everything in 2 again, runs the stored call once, and continues the
   task or chat with its result.
7. The result is cut to size, cleaned of keys, wrapped as data, and belongs to this chat or task only: it is
   never offered to another chat, task or person as a finding.

## Sign-in

- OAuth through the `mcp` package's own multi-user client (`OAuthApp`), with our encrypted store. PKCE,
  resource indicators and issuer checks are its job; do not write them again.
- A sign-in belongs to one principal (`person:<id>` or `bot:<id>`) at one server with one client. A second
  bot that uses the same server and client asks the person to allow it, with one click and no new sign-in.
- `/connect/{id}` works only for the person it was made for, shows the bot, service, account kind, scopes
  and what will run, and starts the sign-in. The callback takes the person from the cookie, never from the
  address.
- Local: the browser returns to `127.0.0.1`. Hosted: `--public-url https://…` is required.
- A plain key instead of OAuth: typed into the page or a hidden CLI prompt, stored the same way.
- Server addresses are chosen by a bot admin. Private addresses are refused in hosted mode, also after a
  redirect and in discovery documents.

## Changing the setting

A change of setting, address, client or scopes raises the connection's `epoch`:

- shared to per person: the bot's sign-in is revoked at the vendor if it can be, and deleted.
- per person to shared: the admin signs in the bot's account first; only then does the setting change. No
  person's sign-in is ever used as the bot's. Personal sign-ins that no other bot uses are revoked and deleted.
- Waiting calls and approvals of that connection are cancelled. Tasks that used it wake and start with a fresh
  context; chats drop their engine session. Stored results of the old setting can no longer be recalled.

## People

- Hosted: the operator makes the first admin. A bot admin adds members, by invite if they are new.
- Removing a member or disabling a person: their next call fails at once, their sign-ins for that bot are
  deleted, their schedules on it stop with a reason, and shared sign-ins they made are flagged to the admins.
- Everybody sees their own entries in the record of calls. Admins see all entries, without results.
- Local: one person, who is the admin of every bot. `shared` and `per_person` then differ only in what is
  deleted when the setting changes, and the page says so.

## Honest limits

- An engine that may run commands on this computer is the same computer user and could read the database and
  the key file. Hosted mode has no such engines. Locally the sign-ins are your own.
- GitHub, Slack and Google need an app registered with them by an admin. Linear and Notion can register by
  themselves. Only what `docs/evidence` shows was tried for real.
