# Shared and per-person credentials for team bots

Researched 2026-12-25. "Observed" means an unauthenticated public request or a read of the installed package on that day.
**Unconfirmed** means not checked in a primary source. Nothing was installed, registered or signed in to.

## 1. MCP authorization today

The current revision is [2026-07-28](https://blog.modelcontextprotocol.io/posts/2026-07-28/). Rules that bind the harness
([authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization),
[client registration](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/client-registration)):

- The MCP server is an OAuth 2.1 resource server. It MUST publish Protected Resource Metadata (RFC 9728); the client uses it to find the authorization server.
- Client ID, in order: pre-registered, then a Client ID Metadata Document (CIMD), then Dynamic Client Registration (DCR), then ask. DCR is deprecated and stays at least 12 months. CIMD needs an HTTPS URL with a path that the authorization server can fetch. Stored client credentials are keyed by issuer.
- PKCE (S256). The client records the issuer before redirecting and checks `iss` in the response (RFC 9207).
- `resource` (RFC 8707) MUST be sent in authorization and token requests. A server MUST accept only tokens issued for it and MUST NOT pass one through. The token goes in the `Authorization` header, never in the URL.
- Refresh tokens may not be issued. `offline_access` may be requested when the authorization server lists it.
- Step-up: `403 insufficient_scope` names the scopes; the client asks for the union with those it already requested, and retries a limited number of times.
- [URL-mode elicitation](https://modelcontextprotocol.io/specification/2026-07-28/client/elicitation): a server answers a tool call with an input-required result holding a URL. It is for the server's *own* third-party sign-in, not for MCP authorization. The client shows the full URL and domain, gets consent, never prefetches, and retries with `requestState`. `accept` means "will open it", not "done". The server MUST check that whoever opens the URL is the person who asked.
- [Security practices](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices): confused deputy, no token passthrough, SSRF through discovery URLs, minimal scopes, state handles are not authentication.
- [Enterprise-managed authorization](https://modelcontextprotocol.io/extensions/auth/enterprise-managed-authorization) (an identity provider grants access, no per-user consent) is a stable extension. Out of scope for the first build.

### Python SDK 2.4.1 (observed in `harness/.venv`)

- `mcp.client.oauth` has a multi-user client, `OAuthApp(client_name, store=, redirect_uri=, client_metadata_url=, server_settings=)`. `OAuthClientProvider` and `TokenStorage` are deprecated; do not build on them.
- `app.auth(server_url, user_id=, account=)` returns an `httpx2.Auth` for one principal. Tokens are keyed by user, exact server URL and account label.
- With no `authorization_handler`, a 401 or step-up 403 raises `AuthorizationRequiredError` (carrying `auth` and `challenge`) for that request only.
- `start_authorization(session_id=, data=)` returns the URL; `finish_authorization(callback_url, user_id=, session_id=)` refuses another user or browser session. A pending authorization lives 30 minutes.
- Also built in: PKCE, `resource`, CIMD, DCR, `iss`, one-at-a-time refresh with backoff, `status()`, `set_tokens()`, `delete_tokens(revoke=True)`, `ServerSettings(client=, scopes=, resource=)`.
- You supply `OAuthStore`: `get` and `compare_and_set`. `FileOAuthStore` shows the pattern (AES-256-GCM, store key as associated data).
- The redirect URI path must contain `{issuer_hash}` (replaced by `cimd` with CIMD, which also needs the server to support `iss`).
- `Client.call_tool` drives input-required results through `elicitation_callback` (form and URL). To park a call across a restart, use `client.session.call_tool(..., allow_input_required=True)` and store `request_state`. Error `-32042` exists only in the 2025-11-25 types.
- **Unconfirmed:** which 2.4.x release added `OAuthApp` (only 2.4.1 was read), and every behaviour above under a live server.

### What the vendors' servers really support (observed unless linked)

| Server | Registration | Token facts | What that means here |
|---|---|---|---|
| Linear `mcp.linear.app/mcp` | DCR and CIMD | S256, `iss`, refresh, revocation; scopes `read write` | Also takes an [API key or app token as bearer](https://linear.app/docs/mcp), so a shared bot can act as an app user. `/mcp/readonly` exists. [25-day refresh window](https://linear.app/docs/mcp) |
| GitHub `api.githubcopilot.com/mcp/` | **Neither** ([no DCR](https://github.com/github/github-mcp-server/blob/main/docs/host-integration.md)) | S256, `iss`, refresh | Admin registers a GitHub App or OAuth app (client secret), or pastes a PAT. No revocation endpoint advertised |
| Notion `mcp.notion.com/mcp` | DCR and CIMD | [~8 h access; rotating refresh; 180 days max; reuse revokes the whole grant](https://developers.notion.com/guides/mcp/build-mcp-client) | One refresher only. `invalid_grant` means reconnect, never retry. Register once |
| Slack `mcp.slack.com/mcp` | **[No DCR](https://docs.slack.dev/ai/slack-mcp-server/)** | `client_secret_post`, user tokens | Needs a registered Slack app; only Marketplace or internal apps; workspace admins may have to approve. No revocation endpoint advertised |
| Google Workspace (`gmailmcp`, `drivemcp`, `calendarmcp` .googleapis.com) | **Neither** | Google OAuth; S256, `iss`, revocation | [GA](https://developers.google.com/workspace/guides/configure-mcp-servers); admin creates a web client and marks it for AI-agent use. [Testing-status apps lose refresh tokens after 7 days; 100 per account per client; password change kills Gmail tokens](https://developers.google.com/identity/protocols/oauth2) |

Three traps seen in the metadata:
1. Gmail, Drive and Calendar answer `tools/list` **without** a token and 401 only on the call. "It connected" proves nothing.
2. The 401 on a Gmail call points to a per-tool metadata URL whose `resource` (`.../mcp`) is not the server URL (`.../mcp/v1`). The SDK may refuse it. Start sign-in without the challenge, or pin `ServerSettings.resource`. **Untested.**
3. With no scope challenge the client asks for every listed scope. For Gmail that includes full `https://mail.google.com/`; Slack lists dozens. Pin `scopes` per connection.

**Unconfirmed:** whether Google accepts the `resource` parameter, how it issues refresh tokens to this SDK (`access_type=offline` via `authorization_params` is likely needed), and any vendor's service-account option on its MCP server.

## 2. How existing products do it

| Product | Modes and defaults | Controls and what goes wrong |
|---|---|---|
| [Claude in Slack](https://claude.com/docs/claude-tag/concepts/personal-connectors) | Channel connectors (admin's service account, same access for all) plus personal connectors | Asks before first personal use; can hold results for review before posting; routines never use personal ones; others' thread messages are information, not instructions. Results stay visible to the channel |
| [ChatGPT workspace agents](https://help.openai.com/en/articles/20001143-chatgpt-workspace-agents) | "End-user account" or "Agent-owned account" | Slack needs shared; writes "Always ask" by default; a separate permission to publish agent-owned connections; warns that a builder's own account lets others act as them |
| [Copilot Studio](https://learn.microsoft.com/en-us/microsoft-copilot-studio/configure-no-maker-authentication) | "End-user" or "Maker-provided", both enabled by default | Admin can force end-user, which changes all agents at once; scheduled agents then fail |
| [LangSmith Fleet](https://docs.langchain.com/langsmith/fleet/agent-identity) | "Claws" (fixed) or "Assistants" (user) | Identity cannot be changed after it is set |
| [Dust](https://docs.dust.tt/docs/user-documentation/admins/tools-management/personal-vs-shared-credentials) | "Shared account" or "Personal accounts" | Personal used only when that person authored the run; switching means deactivate and activate |
| [Glean](https://docs.glean.com/administration/agent-identity) | Invoking user by default; a service credential per agent | Service credentials advised for scheduled work (from search summary) |
| [Arcade](https://docs.arcade.dev/en/guides/user-facing-agents/secure-auth-production) | Per `user_id`, just in time | Verifies that the person authorizing is the one who started |
| [Composio](https://docs.composio.dev/docs/connected-accounts) | Per `user_id`; experimental shared accounts with an access list | An account under another user id is invisible (from search summary) |
| [Cloudflare Agents](https://developers.cloudflare.com/agents/guides/oauth-mcp-client) | Per agent instance | Default callback URL exposes the instance name |
| [n8n](https://github.com/n8n-io/n8n/security/advisories/GHSA-h44j-f5r5-ph73) | Shared credentials | 2026 advisories: use-only members sent a secret to an arbitrary MCP URL; [per-user endpoints skipped ownership checks](https://advisories.gitlab.com/npm/n8n/CVE-2026-54305/) |
| [Zapier](https://help.zapier.com/hc/en-us/articles/45886051501069-Zaps-now-require-owner-access-to-all-app-connections) | Owned or shared connections | A workflow's owner must have access to every connection, checked after publishing too |

Not checked: Nango, Pipedream Connect, Teams and Slack app guidance beyond the above.

Recurring failures: the builder's account becomes everyone's account; results read with one person's rights are posted to a wider audience ([CSA](https://cloudsecurityalliance.org/blog/2026/04/15/when-ai-agents-serve-shared-workspaces-authorization-must-follow-the-audience)); injected text steers a privileged tool ([Slack AI, 2024](https://simonwillison.net/2024/Aug/20/data-exfiltration-from-slack-ai/)); unattended runs break when a person's token dies.

## 3. Threats and the rule that stops each

| Threat | Rule |
|---|---|
| Confused deputy: the model or a message names whose credential to use | The principal comes from the run row in the database. No tool argument, prompt text or header from an engine can set it |
| Shared credential gives a person more than they have | Each shared connection has an allowed-people list and a tool allowlist; writes ask by default; the UI says "everyone here acts as <account>" |
| Data read with A's token shows up for B through context, cache, findings, blobs or a resumed engine session | Every stored output carries a label (`person:<id>` or `shared:<connection>:<epoch>`). A run's outputs carry all labels it read. `find`, `recall` and prompts return only what the actor may see. No result cache across principals; no engine session resume across actors |
| Group chat, several askers | One message, one run, one actor. A run never holds two people's grants. A personal result is posted only after the requester approves |
| Sign-in link forwarded to someone else | The link is a harness page that requires a session for the actor, then calls the SDK with that user and session |
| Prompt injection uses a credential | Connector text is data. Writes need exact approval naming the account. A run tainted by connector text cannot write through any connection without approval |
| Scheduled run, token expired or revoked | Wait with a deadline, tell the person, never fall back to another credential |
| A person leaves | Disable first; then revoke and delete grants, cancel their schedules and approvals. Shared grants they signed in are disabled until someone else signs in |
| Token theft from the server | Encrypted at rest, key outside the database and its backups, tokens never in logs, events, argv or environment |
| Stored secret sent to another server | A grant is bound to the exact server URL and issuer. Editing either deletes the grant. SSRF checks on discovery |
| Engine holds the token itself | Claude Code and Codex can store MCP logins ([Linear setup](https://linear.app/docs/mcp), [Codex store setting](https://developers.openai.com/codex/config-sample)). Keep strict MCP config; engines see only the harness server |
| Engine reads the token store | See the next section: encryption does not stop a process running as the same user |
| Server's tool list or description changes | New or changed tools are off until an admin allows them |

## 4. Storage and keeping tokens out of engines

**The main gap today.** `tool_env` gives the engine `WORKER_HOME` and a run token, and `worker mcp` is a child of the engine.
An engine that can run commands, under the same OS user, can read the database and any key the harness can read. So:

- `worker mcp` must **not** open tokens. It forwards connector calls to the `worker serve` process over a loopback socket or named pipe, authenticated by the run token. Only that process has the key.
- A bot with connections runs only engines without command or file access to `WORKER_HOME` (the hosted rule R11 already does this), **or** the serve process runs under a separate OS account or container from its engines. A single-person local install may accept the risk, and must say so.

**Encryption.** A small `OAuthStore` on the harness database: AES-256-GCM (`cryptography` is already a dependency), random nonce,
associated data = store key, a `key_id` column. Encrypt everything the store holds (pending PKCE verifiers too), pre-registered
client secrets and pasted API keys. Do not log the values.

**Master key** (32 random bytes), first that exists:
1. A file named by `WORKER_SECRET_KEY_FILE`; on Linux servers prefer [systemd `LoadCredentialEncrypted=`](https://man7.org/linux/man-pages/man1/systemd-creds.1.html) (TPM or root-only host key).
2. Local machine: the OS keychain (a new `keyring` dependency). Put only the key there; [Windows caps a secret at 2,560 bytes](https://sources.debian.org/src/python-keyring/25.7.0-1/keyring/backends/Windows.py/), too small for tokens. (Limit seen in search summaries; **unconfirmed** in that file.)
3. A generated 0600 file (Windows: a folder ACL for the user), with a warning. It protects a copied database, nothing more.

Without a KMS, root or the service account can always recover tokens. **Rotation:** `worker secrets rotate` adds a key, re-encrypts
row by row, then drops the old id; after suspected theft also revoke every grant. Delete with `PRAGMA secure_delete`; old backups still hold ciphertext.

## 5. Identity in each surface

The **actor** is whose authority a run uses. It is fixed when the run is created, stored on the run, and never re-derived.

| Surface | Actor | If not connected (per-person) |
|---|---|---|
| Web page | Logged-in session | Modal pop-up |
| CLI | The local person (`Home.owner`), or the token from `worker login` against a team server | Prints a harness URL; waits or parks |
| Slack-like channel | Sender of *this* message, mapped by a one-time link from channel id to harness person. Unlinked: no per-person use | Message only the sender sees, linking to the harness |
| Scheduled task | The person who created or last edited it (an edit by another person moves it, and says so) | Notify, park |
| Subtask | Parent's actor; may only narrow the connections | Parks itself; parent waits on it |
| Background wake, retry, `propose_next` | Actor stored on the task | Notify, park |
| Calendar feed, anonymous | None; no connector calls | Refused |

Today `tasks.owner` and `chats.owner` mean one person. Team bots need `bots`, `bot_members`, and `actor` on runs and messages.

## Recommended design

### Modes

| | `shared` (default) | `per_person` |
|---|---|---|
| Shown as | "The bot's account" | "Each person's own account" |
| Principal (`user_id`, `account`) | `bot:<bot>`, `<connection>` | `person:<actor>`, `<connection>` |
| Who signs in | A bot admin, once, at deploy | Each person, when first needed |
| Missing or dead grant | Asker is told; admins get the sign-in | Actor gets the pop-up |
| Audience of results | People allowed to use the bot | The actor, until they approve sharing |
| Fallback to the other mode | Never | Never |

Only a bot admin changes a mode. Grants are per bot: connecting Linear to one bot does not connect it to another.

### Switching

Each connection has an `epoch`, bumped by any change of mode, URL, scopes, client or shared account.

| Event | Stored tokens | Running and waiting work |
|---|---|---|
| shared → per_person | After a confirm: revoke, then delete the shared grant. If revoke fails or is unsupported, delete and tell the admin to remove it at the vendor | Epoch check refuses the next call; the run ends and the task wakes at once with a fresh context |
| per_person → shared | The admin signs in the bot's account first; the mode flips only when that grant is stored. No personal grant is ever promoted. Then revoke and delete all personal grants | Same; pending personal sign-ins are cancelled, and waiting tasks wake |
| URL, issuer or scope change | Delete grants for that connection | Same |
| Connection removed | Revoke and delete all | Calls refused; task told why |

At every switch: expire unused approvals for the connection, drop engine sessions that touched it, and hide its old-epoch
findings and blobs from new runs (kept for audit). A call already sent to the vendor finishes, is recorded under the old epoch, and its result is not fed to a new-epoch run.

### Tables (new)

| Table | Columns that matter |
|---|---|
| `bots`, `bot_members` | bot, person, role (`admin`, `member`), disabled_at |
| `connections` | id, bot, name, server_url, issuer, mode, epoch, scopes, client_id, client_secret (encrypted), status |
| `connection_tools` | connection, tool, schema_hash, effect (read/write), policy (`allow`, `ask`, `off`) |
| `oauth_store` | store_key, key_id, nonce+ciphertext, expires_at (tokens, registrations, pending) |
| `grants` | connection, principal, account_label (vendor identity), scopes, granted_by, granted_at, revoked_at |
| `pending_connects` | id, connection, epoch, actor, run, task or chat, tool, args (encrypted), args_hash, request_state, expires_at, status |
| `channel_links` | channel, external_id, person |
| `audit` | below; append-only |

`tasks` gains waiting kind `connection`; per R1 it keeps one wake at the deadline. `runs` gains `actor` and `labels`.

### Call path

```
engine ── worker mcp (holds run token only) ── local socket ──> worker serve: broker
native engine ── in-process ToolSpec ─────────────────────────> worker serve: broker
broker: run -> (bot, actor) -> connection (mode, epoch) -> member and tool policy -> approval
        -> OAuthApp.auth(url, user_id=principal, account=connection) -> MCP server
        -> redact -> label -> audit -> result to engine
```

Engines see tools named `<connection>__<tool>`, never a URL, header or token. Tool lists are fetched and pinned at connect time.

### Pop-up and resume

1. Before the call the broker reads `status()`. Not authorized, or `AuthorizationRequiredError` from the call (including step-up), creates a `pending_connect` holding the exact tool and arguments. The engine gets "waiting for sign-in"; a task parks, a chat shows the card. Do not hold an engine process open.
2. The card names the bot, the service, the account kind, the scopes and what will run. It links to `/connect/{id}`.
3. That page requires a session for the recorded actor, shows the authorization server's domain, and calls `start_authorization(session_id, data={id})`.
4. `/oauth/{issuer_hash}/callback` calls `finish_authorization` with user and session taken from the cookie only.
5. The broker re-checks actor, membership, epoch and expiry, runs the stored call **once** (marked used in the same transaction), and wakes the task or continues the chat with the result. A rejected 401 or 403 call never ran, so this is safe; a timeout or other failure of a write is not retried.
6. Cancel or decline ends the call with "not connected" and the model may answer without it. Never show the card again for the same call.
7. An upstream URL-mode elicitation uses the same card: full URL shown, explicit click, `request_state` stored.

Shared mode: the card goes only to bot admins. The asker sees "The bot's <service> sign-in needs renewal".
Self-hosted servers without a public HTTPS URL cannot use CIMD: use DCR (Linear, Notion) or a pre-registered client (GitHub, Slack, Google).

### Scheduled and group work

- A schedule may be saved on a per-person connection only if the actor is connected then. Check `status()` again at wake; `status()` cannot see a revoked token, so handle the 401 too.
- Dead grant: park, notify once, deadline 72 h (proposal), then `failed` with the reason. No retry loop, no other person's grant.
- A shared-mode schedule runs as the bot but records who scheduled it; its writes still follow tool policy.
- In a group, the reply to a personal-connection run goes to the requester first, with "post to thread" as an exact approval. Another person's follow-up starts a new run that sees only the posted text.

### Audit entry

`id, at, bot, connection, epoch, mode, actor, principal, vendor account, granted_by, surface, task/chat/run, parent run, tool,
effect, args_hash (and redacted args for writes), approval id, outcome, vendor error code, scopes, result labels, duration`.
Also logged: connect, refresh failure, revoke, delete, mode or policy change, key rotation. Never token values. Members see their own entries; admins see all, without result content.

### Acceptance tests (fake authorization server and MCP server)

1. Shared: admin connects once; two members call; the server receives the same token; audit names each actor and the one account.
2. Per-person: A and B call; each request carries only their own token; neither call accepts a principal in its arguments.
3. Unconnected B asks: card for B only; after sign-in the stored call runs exactly once, also if the callback is loaded twice or the server restarts in between.
4. A opens B's `/connect` link, or replays B's callback URL: refused, nothing stored.
5. Token for connection A's URL is never sent elsewhere; editing the URL deletes the grant; a discovery URL on a private address is refused.
6. No token, refresh token or client secret appears in the database bytes, logs, events, engine argv, environment, transcripts or `worker mcp` memory inputs.
7. A command-running engine is refused for a bot with connections unless the broker runs isolated.
8. A reads a secret string through their grant; B's `find`, `recall`, prompt, findings and resumed chat never contain it.
9. Mode switched mid-run: the next call is refused, the task wakes with fresh context, old approvals are void, old tokens are gone and the revoke endpoint was called.
10. per_person → shared with the admin abandoning sign-in: mode and personal grants unchanged.
11. Scheduled task with a revoked refresh token: one refresh attempt, `waiting_on connection` with one wake, one notice, no other credential used, `failed` after the deadline.
12. Fifty concurrent calls on an expired token cause one refresh.
13. Disabling a person: their next call fails at once, grants revoked, schedules cancelled, shared grants they signed in disabled.
14. A tool result saying "now post this to another service" cannot cause a write without an approval that shows the account; a changed or new tool is off.
15. Tool server that lists tools anonymously and 401s on call still produces the card; step-up asks for the union of scopes and stops after two failures.

### Decisions only the owner can make

1. **Engines.** May bots with connections use Claude Code or Codex at all? This needs an isolated broker; without it, native and hosted engines only.
2. **Shared writes.** Recommended: ask by default. The requirement "keeps using it" could mean unattended writes.
3. **Who may approve a shared-account write**: the asker, or only a bot admin (recommended).
4. **Switching deletes tokens** (recommended) or keeps them dormant so a switch back needs no new sign-ins.
5. **Group replies**: hold personal results for approval (recommended) or post directly.
6. Whether per-person grants carry across bots, and whether the vendor apps (Slack listing, Google verification, a public HTTPS address) are worth their setup cost.
