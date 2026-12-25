# Local and hosted: the desktop app and the runner

Researched 25 December 2026. Nothing here was built or tested. It is not legal advice.

Each claim in the evidence section has a mark:

- **[doc]** official documentation, a standard, or a vendor's own page
- **[src]** source code, or a design note kept in the source repository
- **[measured]** somebody observed or investigated it and wrote it up
- **[opinion]** a third party's view or summary, or our own reading (marked "ours")

"Via summary" after a link means I saw it through a search or page summary, not the raw page. Check the wording there before quoting it elsewhere.

## Recommendations

**Q1. How to do the runner.** Hand the laptop a whole task, not single engine turns or tool calls. The server stores an **order** (goal, folder name, engine, access, checks by name). The runner runs it with the local harness that already exists (tick, proofs, approvals, limits, wakes, its own SQLite) and copies status back. The laptop's database is then the journal, work survives a dropped network, and the server never needs a way to say "run this command".

**Q2. Pairing.** A device-code flow. The desktop app says "Add this computer", the browser opens on the server where the person is signed in, they match a short code and say yes, and the laptop then asks once more: "Accept work from NAME at HOST?". The machine makes its own random 256-bit secret and the server keeps only its hash. Keep it in the OS key store. Outgoing HTTPS only. Revoke from either side. A key pair is not needed for version 1: it protects the server from a fake runner, and the larger danger is a fake server.

**Q3. Attacks.** Design as if the server has been taken over. Every limit that matters is checked on the laptop, from a file the server cannot write:

1. Folders by local name. The server never sends a path.
2. Allowed engines and highest access per folder. Read only by default. `full` is never accepted from a server.
3. No commands from the server: no command engine, job, command check, watch, MCP server, skill or environment variable. A check is chosen by name from a list typed on the laptop.
4. Each order is approved on the laptop, showing the exact goal. A standing "yes" can be given for read-only work in one folder.
5. Only the paired person's orders.
6. A local pause switch, and day caps of their own.
7. The desktop window that shows the hosted page gets **no** bridge to the computer.

Say it plainly to the user: **write access plus a test command is the same as letting the other side run code as you**, because the engine can edit what the test runs.

**Q4. Exactly once.** Do not promise it. Promise: *the server never gives one order to two machines, the runner never starts one order twice, and no late report overwrites a newer state.* This needs an order id unique in the laptop's database, a fence number on the order, numbered reports, and one rule: **an accepted order is never offered again** unless the person releases it. No expiring lease between server and laptop. Use long polling.

**Q5. Data.** Up: status, the engine's short final answer, pass or fail per check, usage, engine and model, approval questions. Stays: logins, keys, files, absolute paths, environment, tool calls and their output, full conversation. A per-folder switch can share the conversation.

**Q6. Moving and offline.** A task is "This computer" or "Hosted", fixed when made. Version 1 offers **copy**, not move: a new task with the same goal and a written summary. Local work goes on offline and reports wait in an outbox. Leave out: session transfer, file sync, automatic failover, offline creation of hosted tasks, server-side schedules that target a laptop, team members sending work to someone's machine.

**Before building:** get a written answer from Anthropic on a hosted page that sends tasks to a person's own signed-in Claude Code (see "Terms" below).

## Protocol sketch

### Server tables

- `runners`: id, person, name, secret_hash, last_seen, boot_id, offered folder names and engines, revoked_at.
- `orders`: id, person, runner_id, request_id (unique, so a double click makes one order), payload, state, fence, note, times.
- `order_reports`: unique (order_id, fence, n).

The runner's local database gets `remote_orders`: order_id (primary key), server, fence, local task_id, last_n_sent, last_n_acked, and an outbox of unsent reports.

### Messages

All are `POST`, all go from laptop to server, all but `pair/start` carry `Authorization: Bearer <secret>`.

| Message | Sent | Answer |
|---|---|---|
| `/api/runner/pair/start` | machine name, hash of the secret | user code, address to open, poll interval, expiry (10 minutes) |
| `/api/runner/pair/poll` | secret | pending, or runner id and the person's name; denied; expired |
| `/api/runner/poll` | protocol version, boot id, folder names, engines, held orders `[id, fence, state]`, wait up to 30 s | new orders, cancels, releases. This is also the heartbeat |
| `/api/runner/accept` | order id, fence | 200, or 409 (cancelled or released). Repeating it gives the same answer |
| `/api/runner/report` | order id, fence, reports `[n, type, data]`, under 256 KB | highest `n` stored, or 409 |

The 256 KB figure is the existing request limit in `web/security.py`.

### Order states on the server

```
queued    -> held        accept (compare-and-set on state and fence)
queued    -> cancelled   person
held      -> done | failed | refused     report with the current fence
held      -> cancelling  person pressed cancel; shown as "not yet received"
cancelling-> cancelled | done            what the laptop actually did
held      -> released    person pressed "give up on that computer"; fence + 1
```

While `held`, the runner also reports a plain sub-state for display: awaiting your yes on the computer, running, waiting until TIME, waiting for you. "Offline" is not a state. It is `last_seen` older than about 90 seconds, shown beside whatever state the order is in.

### Runner steps for one order

1. Check the order against local policy. If it fails, report `refused` with the reason.
2. Insert the order id into `remote_orders`. If it is already there, do not create anything.
3. `accept`. Start only after a 200.
4. Ask the person on the machine, unless a standing rule covers it. The approval covers a hash of the exact payload (rule R4).
5. Create the local task in the same transaction that links it to the order. From here the existing lease, fence, proof and wake logic applies.
6. Write each report to the outbox in the same transaction as the change it describes. Send until acknowledged.

### What happens at each failure

| Failure | What happens |
|---|---|
| Poll answer with a new order is lost | Order is still `queued`. It is offered again. |
| `accept` answer is lost | Runner has the row but no 200. It repeats `accept` and gets the same answer. |
| Runner dies after `accept`, before the task exists | On restart it finds the row with no task and creates it. |
| Runner or laptop dies during a run | The existing local rule applies: run marked `lost`, task retried. The engine may repeat work it had already done. |
| Network drops | Work goes on. Reports queue. Server shows "offline since". |
| Report answer is lost | Sent again. The server ignores an `n` it already has. |
| Laptop sleeps mid-run | Run stops with the machine. On waking, the local sweeper finds an expired lease. Server shows offline meanwhile. Nobody else takes the order. |
| Person cancels while the laptop is offline | Shown as "cancel not yet received". The laptop stops when it next polls. |
| Person releases the order | Fence rises. The old runner's next call gets 409: it stops the run and keeps its local record. Changes already made stay made. |
| Laptop reinstalled, local database lost | Its held orders are not offered again. Server says the computer no longer has them; the person releases them. |
| Secret copied to a second machine | Two boot ids alternate under one runner id. Refuse both and tell the person. |
| Runner revoked | Next call gets 401. It cancels server-made tasks and deletes the secret. |
| Server restored from an old backup | It may show `queued` for an order the laptop has already run. The unique order id on the laptop stops a second start. |
| No contact for over 1 hour | Do not start new runs of server-made tasks. Tasks made on the laptop are not affected. This bounds how long a cancel or revoke can be ignored. |

### Why long polling

GitHub's runner and GitLab's runner both use it. It is ordinary HTTPS, passes proxies, and FastAPI can hold many waiting requests cheaply if no database transaction is open while waiting. A WebSocket or SSE gives faster streaming, which only matters if the hosted page must show the laptop's output live. Keep the wait at 30 s, below the usual proxy read timeout of 60 s (the 60 s figure is from memory, not checked).

### Changes to the rules

- R11 stays true: the hosted server runs no CLI and no command.
- New: *A server may ask; the laptop decides.* Policy lives only on the laptop.
- New: *No agent sends work to a computer.* Only a person's own click creates an order. Proposals from schedules, bots, subtasks or shared chats cannot (the same idea as R18).
- R2 caveat: a proof of a runner task is made by code on the laptop. The server only repeats what the runner says, so label it "proven on NAME".

---

## Evidence

### Q1. How real products connect your own machine

| Product | Registration and identity | Who may send work | Claim, heartbeat, reconnect | Sleep or loss mid-job |
|---|---|---|---|---|
| GitHub Actions runner | Time-limited registration token; runner makes an RSA key pair; short-lived tokens after that | Workflows of the repository, organisation or enterprise it is registered to | Long poll of about 50 s; job lock renewed every 60 s | Renewal retried until lock expiry plus 5 min, then job abandoned and worker killed |
| Buildkite agent | Long-lived agent token, then a session token per connection and a job token per job | Pipelines of the cluster | Polls or streaming dispatch; heartbeats | Lost after 3 minutes without one; job ends with exit -1 |
| GitLab runner | Runner authentication token in `config.toml` | Instance, group or project scope | Polls, optionally long poll | Not checked |
| Tailscale | Device signs in; node keys expire (180 days by default) | Access rules; with Tailnet Lock, peers need a signature from a key you hold | Not the point here | Not checked |
| VS Code tunnels | Same GitHub or Microsoft account on both ends | That account, one client at a time | Outbound to Microsoft dev tunnels | `--no-sleep` option keeps it awake |
| Claude Code Remote Control | claude.ai login; several short-lived credentials; optional Trusted Devices | Your own account | Outbound HTTPS, polls for work | Reconnects after sleep; server mode exits after about 10 min without network |
| Codex remote | QR pairing per phone and computer, same account, MFA if set | Your paired devices | Relay | Access stops while asleep; pairing stays |
| Cursor "My Machines" | Personal login or key | Only the machine's owner; never falls back to another machine | Outbound, long-lived worker | Page does not say |
| Happy | QR code, keys stay on devices | Whoever is paired | Daemon; a secondary wiki reports a 20 s keep-alive | Not found |
| Omnara | One-time machine token, then a short-lived token for a WebSocket | Projects the machine is granted to | Daemon dials out | Not found |
| Orca | QR or pairing offer (10 minutes for phone, 1 hour for runtimes), lasting until revoked | Paired devices | Relay or LAN | Desktop must be open and awake enough to answer |

Claims:

- **[doc]** GitHub drops a job back in the queue if the runner does not pick it up in 60 s, and fails it after 24 h queued. [Self-hosted runners reference](https://docs.github.com/en/actions/reference/runners/self-hosted-runners) (via summary)
- **[doc]** A runner offline for more than 14 days is removed (1 day for ephemeral). [Removing runners](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/remove-runners)
- **[doc]** The long poll holds for 50 s. [Communicating with self-hosted runners](https://docs.github.com/en/enterprise-server@3.13/actions/concepts/runners/communicating-with-self-hosted-runners) (via summary)
- **[src]** Registration token, RSA key pair on disk (DPAPI on Windows), per-job token, job message encrypted to the runner. [actions/runner auth.md](https://github.com/actions/runner/blob/main/docs/design/auth.md)
- **[src]** Lock renewal every 60 s; later failures retried until `LockedUntil` plus 5 minutes, then the worker is cancelled. [JobDispatcher.cs](https://raw.githubusercontent.com/actions/runner/main/src/Runner.Listener/JobDispatcher.cs) (via summary)
- **[measured]** Lock seen to be about ten minutes ahead. [Depot, runner listener](https://depot.dev/blog/github-actions-runner-architecture-part-1-the-listener)
- **[doc]** Buildkite: lost after three minutes without heartbeat. [Agent lifecycle](https://buildkite.com/docs/agent/lifecycle). Tokens, and revoking a token alone leaves connected agents running: [Agent tokens](https://buildkite.com/docs/agent/v3/tokens)
- **[doc]** GitLab long polling and runner scopes: [long polling](https://docs.gitlab.com/ci/runners/long_polling/), [scopes](https://docs.gitlab.com/ci/runners/runners_scope/)
- **[doc]** Tailscale: [key expiry](https://tailscale.com/docs/features/access-control/key-expiry), [Tailnet Lock](https://tailscale.com/docs/features/tailnet-lock)
- **[doc]** [VS Code tunnels](https://code.visualstudio.com/docs/remote/tunnels)
- **[doc]** Claude Code: "makes outbound HTTPS requests only and never opens inbound ports", "registers with the Anthropic API and polls for work", transcripts including tool activity are stored on Anthropic's servers; server mode gives up after about 10 minutes offline. [Remote Control](https://code.claude.com/docs/en/remote-control)
- **[doc]** Codex: "If that computer sleeps, loses network access, or closes the app, remote access stops". [Remote connections](https://learn.chatgpt.com/docs/remote-connections)
- **[doc]** Cursor: the machine must belong to the user who triggered the request. The page I was redirected to is branded "Grok Build". [My Machines](https://docs.grok.com/build/agents-window/cloud-agent/self-hosted/my-machines.md)
- **[opinion]** Happy details come from the [repository README](https://github.com/slopus/happy) and [DeepWiki](https://deepwiki.com/slopus/happy-cli/6-backend-communication), a generated wiki. I did not read its source.
- **[doc]** Omnara: [machines API](https://docs.omnara.com/api-reference/machines), marked unstable there (via summary)
- **[doc]** Orca: [mobile companion](https://orca.dev/docs/mobile). "A paired phone can read workspace files, send terminal input, and control agents", and pairing "is not an enterprise read-only or per-repository sandbox".

### Q2. Pairing

- **[doc]** RFC 8628, the device authorization grant: rate-limit code guesses, give codes enough randomness and a short life, tell people they are authorising a device because of remote phishing, and obey the polling interval. [RFC 8628](https://www.rfc-editor.org/rfc/rfc8628)
- **[opinion, ours]** Phishing runs both ways here. Approving a stranger's code would attach their machine to your account and send them your tasks. Pairing your laptop to a stranger's server would let them send you work. Hence a yes on both sides, each showing the other's name.
- **[opinion, ours]** Codes: 8 characters from an alphabet without look-alikes, 10 minutes, single use, a few tries per account.
- **[doc]** Revocation should close live connections and not wait for the other side. Orca: host-side revocation "removes the authorization and closes connections". [Orca mobile](https://orca.dev/docs/mobile) (via summary)
- **[doc]** GitLab warns that a copied runner token lets a clone take jobs. [Runner security](https://docs.gitlab.com/runner/security/)

### Q3. Attacks and limits

**What vendors warn about**

- **[doc]** GitHub: self-hosted runners "can be persistently compromised by untrusted code in a workflow" and "should almost never be used for public repositories", "because any user can open pull requests against the repository and compromise the environment". [Secure use](https://docs.github.com/en/actions/reference/security/secure-use)
- **[doc]** Same page: "automatic redaction is not guaranteed".
- **[doc]** GitLab: "High-security risks exist to your runner host and network when running builds with the `shell` executor". [Runner security](https://docs.gitlab.com/runner/security/)
- **[doc]** Buildkite offers limits set on the agent's side: no command evaluation, plugin allow lists, hooks that check the repository and command, signed pipelines. [Securing the agent](https://buildkite.com/docs/agent/v3/securing)
- **[measured]** In late 2025 the Shai-Hulud 2.0 npm worm registered infected developer machines as self-hosted runners and used them as a remote command channel over github.com. [Sysdig](https://www.sysdig.com/blog/how-threat-actors-are-using-self-hosted-github-actions-runners-as-backdoors), [Datadog](https://securitylabs.datadoghq.com/articles/shai-hulud-2.0-npm-worm/) (via summary). An outbound-only agent is exactly as powerful as what it will run.
- **[doc]** Claude Code: "Bash sandboxing isn't a security boundary", it can read most files including many credentials, it does not limit the file tools, hooks or local MCP servers, and it does not run on native Windows. [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- **[doc]** Codex has read-only, workspace-write and danger-full-access; Windows uses its own native sandbox. [Sandboxing](https://learn.chatgpt.com/docs/sandboxing) (via summary)
- **[doc]** Electron: "Under no circumstances should you load and execute remote code with Node.js integration enabled", sandbox every renderer, check the sender of every IPC message, limit navigation. [Security](https://www.electronjs.org/docs/latest/tutorial/security). The same idea applies to any other desktop shell; I did not check Tauri's rules.
- **[opinion]** An agent with private data, untrusted content and a way to send data out can be steered into leaking it. [Willison, the lethal trifecta](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/)

**Each attack against the limits** (all our reading)

| Attack | What holds | What does not |
|---|---|---|
| Taken-over server sends commands to every laptop | No raw shell, local folder list, local approval, no `full`, window has no bridge | A person who says yes to a bad goal. A standing write rule with a test command |
| Team member sends work to my machine | Order's person must equal the paired person; only my click makes orders | The person check is worthless if the server lies. Local approval is what remains |
| Prompt injection from a shared chat | Chat text never becomes an order by itself; the person sees the exact goal; read only by default | Injected text already inside a file or web page the engine reads |
| Secrets reach the server | Send no tool output or transcript; redact known keys | Redaction misses transformed values; the final answer can quote a secret |
| Hostile engine approves its own request | Little, if it has a shell. `docs/GUIDE.md` already says so | Local approval stops a bad server, not a bad engine with a shell |
| Engine plants something that runs later (git hooks, `.claude` settings, project scripts) | Read only by default | Write access. Protected-file checks could watch these paths |

### Q4. Exactly once

- **[doc]** SetThreadExecutionState can stop idle sleep, but "cannot be used to prevent the user from putting the computer to sleep", and closing the lid is respected. [Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-setthreadexecutionstate). Keep the machine awake only while a run is active.
- **[opinion]** A process can pause past its lease, so writes need a number that only increases, checked by whatever stores them. [Kleppmann](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)
- **[doc, draft only]** The `Idempotency-Key` header draft suggests 409 for a retry while the first request is running and 422 for a reused key with a different body. It is not a standard. [IETF draft](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/) (via summary)
- **[opinion, ours]** A lease exists so that another worker can take over. Here there is no other worker: an order names one machine. Automatic expiry would only create duplicates, so takeover is a person's decision.
- **[opinion, ours]** The fence protects the server's records only. It cannot undo a file edit or a sent request on the laptop. Harness rule HB14 (a write whose answer was lost is not sent again) is the right habit for those.
- Read in this repository: `core/tick.py` already claims with a lease and fence, and a worker that lost them can store nothing. I did not check what happens to a running engine process across a real sleep. Test that on Windows.

### Q5. Data

| To the server | Stays on the laptop |
|---|---|
| Order state, times, "waiting until" | Claude and Codex logins, API keys, the secret |
| Folder names you chose | Absolute paths, user name, file contents |
| Engine, version, model, exit status, usage (R12) | Environment variables |
| Pass or fail per check, check name | Check command lines and their output |
| Short final answer (switch off per folder) | Tool calls, tool output, full conversation (share per folder) |
| Approval questions, with the exact thing asked | Diffs, blobs, findings, local tasks not made from an order |

- **[opinion, ours]** Filter before sending, on the laptop, but treat the filter as a safety net only.
- **[opinion, ours]** Do not let the hosted page answer a laptop approval in version 1. Otherwise a taken-over server says yes for you.
- **[doc]** For comparison, Claude Code's Remote Control uploads the whole transcript so devices stay in step ([Remote Control](https://code.claude.com/docs/en/remote-control)), and Cursor runs the agent loop in its cloud with tool calls on your machine ([My Machines](https://docs.grok.com/build/agents-window/cloud-agent/self-hosted/my-machines.md)). Ours would send less, so the hosted page will show less.

### Q6. Moving and offline

- **[doc]** Claude Code's handoff between cloud and terminal is one-way: you can pull a cloud session down, not push a running terminal session up. It needs a clean git state, the same repository and account, and a pushed branch; the copy then diverges. [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web)
- **[doc]** Same page: the upload of a local repository can include uncommitted changes, and on native Windows that includes tracked files that hold secrets. Moving files is its own security problem.
- **[opinion, ours]** A hosted task today is read only, uses the built-in engine and has no access to your files. Most local tasks could not run there at all, so a real "move" would mislead. Offer copy only for a task that is not running, and say what will not come along.

### Terms

- **[doc]** Anthropic: "Anthropic does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users." Also: "Nor does it prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription", and advertised limits "assume ordinary, individual usage". [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- **[doc]** OpenAI's terms bar making your account available to anyone else; see [harness-engines.md](harness-engines.md#terms-subscription-logins-versus-api-keys).
- **[opinion, ours]** A runner that starts the person's own unmodified CLI, with their own login that never leaves the laptop, for their own orders only, looks like the permitted side. A hosted product queuing work onto subscription logins, around the clock, is not clearly covered. Ask in writing. Let an API key be used instead.

## What I could not confirm

- Whether Anthropic or OpenAI allow this exact arrangement on subscription logins.
- How Happy, Omnara and Orca handle sleep or a lost machine mid-task. Happy's and Orca's encryption was not checked in source.
- GitHub's exact behaviour and message when a runner sleeps mid-job, beyond the renewal code above.
- Cursor's heartbeat and reconnect rules.
- How Windows Modern Standby affects a background runner.
- How Claude Code and Codex behave on waking from sleep mid-turn.
- Whether the Codex Windows sandbox is strong enough to rely on. A search turned up open bug reports that I did not open.
- I found no published incident of a taken-over relay running commands through a coding-agent companion app. That is not evidence that there has been none.
