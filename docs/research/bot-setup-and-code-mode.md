# Bot setup and code mode: research for a build decision

Date: 2026-12-25. No project code was changed.

Claim labels: **[Doc]** official documentation or vendor post. **[Code]** read in source code or a public API.
**[Measured]** a number somebody measured (vendor numbers are marked as the vendor's own). **[Opinion]** my
judgement, or a third party's. **[Secondhand]** seen only in a blog or a search summary, not checked at the
source. Most web pages were read through a summarising fetch tool, so check exact wording before quoting.

## Recommendations

### 0. Do this first: Claude Code is probably loading every tool up front

`engines/claude.py` starts Claude Code with `--tools Read,Grep,Glob` (plus `Edit,Write,Bash`) in read and
workspace-write runs. Claude Code's docs say that if `ToolSearch` is left out of `--tools`, MCP tools load
up front instead of being deferred. [Code] + [Doc] So a bot with many connection tools pays for up to
200,000 characters of definitions in these runs.

Fix: add `ToolSearch` to that list, mark the few tools the harness always needs with
`_meta["anthropic/alwaysLoad"]`, and check with one live run that `ToolSearch` still works together with
`--restricted` and `--permission-mode dontAsk`. **Not confirmed by a live run.** This is likely the largest
token saving for the least work, and needs no sandbox.

### 1. Code mode

- Build it as the harness's own two tools, so it works for all three engines: `find_tools(words)` returns
  short Python signatures, `run_code(code)` runs a program that calls them. The program gets the full result
  (keys removed); the model gets only what the program prints or returns, wrapped as data and cut to size.
- Keep direct tool calls. For one call, or a result the model must read anyway, code mode costs more.
- Per bot: off, or on. Offer "on" when the bot has about 20 or more tools, or works with long lists.
  [Opinion] There is no reliable single threshold.
- Claude Code and Codex: rely on their own tool deferral. Do not depend on their code modes: Codex's is
  "under development" and off, and Anthropic's programmatic tool calling is an API feature that does not
  accept MCP connector tools.
- Built-in engine with a Claude key: use the API's tool search. Other providers: `find_tools` + `call_tool`.
- Measure on your own tasks (tokens with cache reads and writes counted, and tasks solved) before turning it
  on by default.

### 2. Sandbox

- **Use Monty** (`pydantic-monty`, MIT): a small Python interpreter in Rust with no files, network or
  environment unless the host gives a function, run in a worker subprocess, with time and memory limits,
  and able to save a paused program to bytes and resume it later. That last point solves question 3.
- **Treat it as one wall, not proof.** It had a remote-code-execution escape in 2026 (fixed). Pin the
  version, update fast, set every limit, keep the harness's secrets out of the worker.
- **Fallback: `quickjs-rs`** (QuickJS inside WebAssembly inside wasmtime, MIT). Two walls, can also save
  state, but it is JavaScript and labelled alpha.
- Do not use for this: Deno, workerd, Pyodide, an in-process V8, or OS sandboxes as the only wall.

### 3. Approvals in code mode

**Pause and resume, not replay and not dry run.** At an "ask first" call the harness saves the paused
program, ends the run, shows the card with the exact arguments, and after a yes makes that one call, then
resumes the saved program once. Rules in "Approval design" below.

### 4. Setup

One "Add" box that takes a search, a link, a command or pasted JSON; preset tiles; "Import from this
computer"; then review, whose account, sign in, tool switches, one test. Nothing else on the first screen.

### 5. Local (stdio) servers

- Never in hosted mode. Off by default locally. Only a bot admin, never an engine, can add one.
- Show the exact command in full before it first runs. Re-approve on any change of command, arguments,
  environment variable names or tool definitions.
- Never run `npx -y name@latest`. Resolve an exact version, install it once into a harness folder with
  install scripts off, run that copy.
- Scrubbed environment, own working folder, only the secrets the admin typed for this server.
- Say plainly: a local server runs as you and could read the harness's database and key file.

### 6. Registry and skills directories

- Use the official MCP registry for search (CC0 data), cache it, and keep your own short list of checked
  servers on top. Show "publisher proved they own `linear.app`", never "safe".
- Skills: keep the digest approval. Accept a folder, a zip, or a GitHub address pinned to a commit. Show
  outside audit results as hints only. Add a per-bot skill list (skills are not per bot today [Code]).

## Click-by-click flows (proposed)

One bot, on its settings page. Three rows: **Connections**, **Skills**, **Code mode**.

### Add an MCP server

1. **Connections › Add.** One box: "Search, or paste a link, command or JSON". Below it: tiles for the
   presets and "Import from this computer".
2. Pick one.
   - Tile or search result: nothing more to type.
   - Pasted `https://…`: detected as remote.
   - Pasted `{"mcpServers": …}`, `claude mcp add …` or a command: parsed; if it holds several servers, tick
     the ones wanted.
   - Import: read `~/.claude.json`, this project's `.mcp.json`, `~/.codex/config.toml`,
     `~/.cursor/mcp.json`, Claude Desktop's `claude_desktop_config.json` and VS Code's `mcp.json`. List name,
     address or command, and where it came from. Read only; nothing starts. Do not copy OAuth tokens. Copy an
     API key only if the person ticks it, straight into the vault.
3. **Check** screen: name, where it came from, address (or the whole command), publisher as far as proven.
4. **Whose account?** "The bot's account" (default) or "Each person's own". One sentence each.
5. **Connect.** Opens the browser sign-in, or asks for a key in a password field. Services that need a
   registered app (GitHub, Slack, Google) say so here, with the steps, before the button.
6. **Tools.** Searchable list with a three-way switch: Allow, Ask first, Off. Read-only tools start on
   Allow and are labelled "the service says this only reads". Others start on Ask first. A line shows
   "14 tools, about 3,000 tokens". Buttons: "Ask for all", "Reads only".
7. **Test.** Automatic: connected, signed in, N tools listed. Optional "Try it": pick a read-only tool, fill
   its form, see the answer. Errors in plain words with the server's own last lines ("`npx` was not found;
   install Node.js", "the sign-in was refused").
8. Done. The row shows state (working, needs sign-in, changed: look again) and a menu: tools, sign in again,
   remove.

### Turn on code mode

1. **Code mode** row: a switch, and one sentence: "The bot can write a small program that uses its tools, so
   long results do not fill its memory. It can reach only the tools switched on above. No files, no
   internet."
2. Turning it on runs a self-test (start the interpreter, run one line). If it fails, the switch stays off
   and says why.
3. Under "More": most tool calls per program (default 100), most approval cards per program (default 10),
   time limit (30 s of computing, waiting not counted).
4. In a chat, a program shows as one collapsed block: code, calls made, output.

### Add a skill

1. **Skills › Add.** "Pick from approved", "Upload a folder or zip", or "Paste a GitHub link".
2. The harness fetches it without running anything and checks the format.
3. **Review:** name, description, source and commit, the text of `SKILL.md`, the file list, scan results,
   any outside audit marked as such. Scripts are listed with "Stays off unless you allow it".
4. **Approve** (binds to the digest). Then **Use for this bot** (on).
5. A changed source shows "New version: look at what changed", with a diff. The old bytes stay in use.

## Approval design

State today: a call writes a `calls` row, waits, and an `ask` call parks the task; a repeat with the same
arguments while parked returns the same row. [Code] Keep that. Add:

1. Every tool call from a program suspends the interpreter and goes through the same broker and `calls` row.
2. Give the program plain synchronous functions. Then calls happen one at a time and at most one approval is
   pending. No parallel calls in the first version.
3. `allow`: call, hand back the result, continue. `ask`: save the snapshot, encrypted and authenticated
   (the vault's seal; Monty does not authenticate snapshots [Doc]), end the run, show the card.
4. The card shows account, tool, exact arguments (computed at run time, so they are real), plus the program
   and the calls already made.
5. Yes: run all the broker's checks again, mark sent, call once, store the result, then delete the snapshot
   **in the same transaction that claims it**, and resume. A snapshot loaded twice would send later calls
   twice.
6. No: end the program. Tell the model which calls were made and that this one was refused.
7. Unknown outcome of a write: end the program. Never raise it inside the program, where `try/except` could
   retry.
8. Harness restart or crash after a resume: never start the program again. Report the call log to the model.
9. Snapshot unreadable (Monty upgraded) after a yes: make the approved call once, as today, do not resume,
   give the model its result and the log.
10. Connection `epoch` changed, tool turned off, or wait expired: delete the snapshot, cancel.
11. While a program is paused for a task or chat, refuse a new `run_code` there. Otherwise a model that
    "tries again" repeats the earlier allowed writes.
12. One yes is one call. A loop of 30 writes makes cards one by one, then hits the cap; the model is told to
    ask the admin to set the tool to Allow. No "approve all".
13. No dry run: a run with made-up results takes other branches and shows arguments that will not be the
    real ones.

With the fallback (`quickjs-rs`) the same design holds, since it also saves state. [Doc] Replay is only for
an engine that cannot.

---

## Evidence

### Q1. Code mode

**What the names mean**

- Cloudflare "Code Mode": the model writes TypeScript against an API generated from MCP tools; it runs in a
  V8 isolate (Dynamic Worker) with no files or environment and outbound fetch off. Their own server offers
  the whole Cloudflare API through `search` and `execute`. [Doc]
  <https://blog.cloudflare.com/code-mode/> <https://blog.cloudflare.com/code-mode-mcp/>
- Anthropic "code execution with MCP": show MCP servers as code files the agent reads on demand and calls
  from code. It says this needs a secure sandbox with limits and monitoring. [Doc]
  <https://www.anthropic.com/engineering/code-execution-with-mcp>
- Anthropic "programmatic tool calling" (PTC): an API feature. Claude writes Python in Anthropic's container;
  each tool call pauses it and comes back to the client. [Doc]
  <https://platform.claude.com/docs/en/agents-and-tools/tool-use/programmatic-tool-calling>
- Tool search / deferred tools: not code mode. Definitions are loaded only when searched for; results still
  go through the context. [Doc] <https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool>
- Similar: Pydantic AI code mode on Monty <https://pydantic.dev/docs/ai/harness/code-mode/>; Codex code mode
  (below). [Doc]

**Savings, with conditions**

| Claim | Condition | Label |
|---|---|---|
| 150,000 → 2,000 tokens (98.7%) | one worked example, Drive transcript into Salesforce | vendor example, not a benchmark |
| ~1.17 million → ~1,000 tokens | definitions only, the whole Cloudflare API, counted with tiktoken | vendor [Measured]; the post also says "over 2 million" |
| Tool search: 85% less, ~77K → ~8.7K; accuracy 79.5 → 88.1% (Opus 4.5) | 50+ tools | vendor [Measured] <https://www.anthropic.com/engineering/advanced-tool-use> |
| PTC: 43,588 → 27,297 tokens (37%) | complex research tasks | vendor [Measured], same post |
| Code mode 70–90% fewer tokens, success up | 12 servers, up to 1,958 distractor tools, three open-weight models, preregistered | [Measured] <https://arxiv.org/abs/2611.19123> |
| Code mode −21.8% and −16.6% cost for two models | second task suite only; no saving on the first | [Measured] <https://arxiv.org/abs/2612.15434> |

**Where it is worse**

- Token counts can mislead about money: counting cache prices reversed the sign for three of six models; one
  model was 101% dearer per solved task because it solved fewer. [Measured] arXiv 2612.15434.
- Unknown result shapes hurt: adding return-shape hints moved success by up to 39.5 points for weaker
  agents. [Measured] arXiv 2611.19123. Many MCP tools return free text with no output schema. [Opinion]
- Small tool sets: in a scripted harness (no model), at 10 tools direct used 4.0k tokens and code mode 5.3k;
  at 500 tools 128k, search 9.3k, code mode 35.4k. In another part of the same thread code mode cut input
  tokens ~68% but latency rose 12.8 → 16.9 s. [Measured]
  <https://github.com/PrefectHQ/fastmcp/issues/4902>
- A benchmark reports one single-step task at 1,547 tokens / 100% directly and 19,138 / 60% in code mode.
  [Secondhand]; the page refused the fetch.
  <https://towardsdatascience.com/code-mode-vs-tool-calling-benchmarks-find-a-16-tool-crossover/>
- Anthropic says not to use PTC for single calls, small responses, or when the model should see every
  intermediate result, and not to use tool search under about 10 tools. [Doc]

**Available today**

- Claude Code: tool search is on by default; MCP tools are deferred; `ENABLE_TOOL_SEARCH`, `alwaysLoad`.
  Left out of `--tools`, tools load up front. MCP output over 25,000 tokens or 50,000 characters is limited
  or saved to a file. [Doc] <https://code.claude.com/docs/en/mcp> I found no built-in code mode for MCP
  tools in its docs.
- API PTC: tool results from code do not count as input or output tokens; a pending call times out after
  about 4 minutes; MCP connector tools, `strict` tools and `disable_parallel_tool_use` are not supported;
  `allowed_callers` is not a security boundary; not eligible for zero data retention. [Doc] The 4-minute
  limit rules out waiting for a person.
- Codex 0.180.0 on this computer (`codex features list`): `code_mode` under development, off;
  `code_mode_host` stable; `tool_search_always_defer_mcp_tools` marked removed and `true`, which I read as
  "MCP tools are always deferred". [Code] + [Opinion] Config: `features.code_mode.enabled`,
  `mcp_servers.<id>.omit_tools_from` (`direct`, `deferred`, `code_mode`). [Doc]
  <https://learn.chatgpt.com/docs/config-file/config-reference> Its code mode runs JavaScript in a V8 isolate
  in a separate host process [Code: `codex-rs/code-mode-runtime`], and a tool call from a script goes through
  the normal tool runtime, so approval policy applies [Code: `core/src/tools/code_mode/mod.rs`].

### Q2. Where the program can run

| Choice | Windows/mac/Linux, no Docker | Size (Python wheels) | Licence | Verdict |
|---|---|---|---|---|
| Monty 1.7.0 | yes | ~15–17 MB worker + ~5 MB client, Python ≥3.11 | MIT | **use** |
| quickjs-rs 0.4.0 | yes | 0.8 MB + wasmtime 8–10 MB | MIT (wasmtime Apache-2.0 with LLVM exception) | **fallback** |
| quickjs 1.19.4 | wheels for older Pythons, last release 2023 | 0.4–2 MB | not stated in PyPI data | stale, in-process |
| mini-racer 0.14.1 (V8) | yes | 15–22 MB | ISC | in-process: a V8 bug is inside the harness |
| Deno 2.9 (`deno` wheel) | yes | 40–44 MB | MIT | permission system has had bypasses |
| workerd | unchecked on Windows | not checked | Apache-2.0 | says itself it is not a sandbox |
| Pyodide | needs a JS host | not checked | MPL-2.0 | not a wall on its own |
| Anthropic sandbox-runtime (OS) | mac, Linux; Windows alpha, needs admin install | Node package | Apache-2.0 | possible extra wall later, and for stdio servers |

Versions, dates and sizes from PyPI's API on 2026-12-25. [Code] Licences for V8, workerd, Pyodide and
sandbox-runtime are from memory or secondary pages.

**Monty**

- Language-level sandbox, "not an OS-level one". No file, network or process access by default; clock and
  randomness are exceptions. Workers start with an empty environment; reuse across tenants should be off
  (`max_recycle=1`). Limits: memory, run time, turn time, suspensions, wall clock (off by default locally).
  [Doc] <https://pydantic.dev/docs/monty/concepts/security/>
- Escape: a use-after-free through `list.sort(key=…)` gave remote code execution in a public challenge;
  fixed in 0.0.16; postmortem dated 2026-05-07. [Doc]
  <https://pydantic.dev/articles/hack-monty-postmortem>
- Chainguard found no critical escape, and 14 smaller problems (memory exhaustion, limit bypasses, worker
  crashes), fixed by 1.5.0 and 1.7.0. [Measured]
  <https://www.chainguard.dev/unchained/inside-pydantic-montys-1-5-0-1-7-0-releases-14-hardening-fixes-from-chainguards-frontier-harness>
- Snapshots: bytes, not authenticated; same dump version can be read across releases, others may be
  refused; 256 MiB cap. [Doc] <https://pydantic.dev/docs/monty/concepts/snapshots/>
- Python subset: no third-party packages; no `enum`, `contextlib`, `urllib`, `uuid`; some class features
  missing. `json`, `re`, `datetime`, `collections`, `itertools`, `csv`, `math` are there. [Doc]
  <https://pydantic.dev/docs/monty/limitations/>

**Others**

- quickjs-rs: "Not an OS sandbox"; wasmtime is the remaining way out; 64 MiB and 5 s defaults; async host
  functions; state saved to bytes; alpha, first release April 2026. [Doc] <https://pypi.org/project/quickjs-rs/>
- wasmtime had a high-severity advisory on 2026-12-17 (Winch compiler) and several lower ones in December.
  [Code] <https://github.com/bytecodealliance/wasmtime/security/advisories>
- QuickJS-NG published several memory-safety advisories on 2026-07-31. [Code]
  <https://github.com/quickjs-ng/quickjs/security/advisories> Which engine build quickjs-rs uses was not
  checked.
- workerd README: "`workerd` is not a hardened sandbox… Run possibly-malicious code inside a virtual machine
  or another secure sandbox." [Doc] <https://github.com/cloudflare/workerd>
- Deno: advisories dated 2026-05-27 include network and env permission bypasses and a macOS path bypass.
  [Code] <https://github.com/denoland/deno/security/advisories>
- A project that ran Pyodide inside Deno gave the subprocess full permissions, and the program reached the
  host (CVE-2026-120338, not a Deno or Pyodide bug). [Secondhand]
  <https://patchbriefing.com/critical/prefab-ui-generative-ui-sandbox-escape-cve-2026-120338>
- sandbox-runtime: bubblewrap, Seatbelt, and on Windows a separate local account plus firewall filters;
  Windows is alpha with listed gaps. [Doc] <https://github.com/anthropics/sandbox-runtime>

### Q3. Approvals: what others do

- **Cloudflare codemode durable runtime: replay.** Each call is numbered and logged; `requiresApproval`
  stops before the call; approving runs the program again from the start and returns logged results; a
  different call at the same number ends it ("replay divergence"); calls should be issued one at a time;
  `Date.now()` and `Math.random()` must be wrapped in `codemode.step()`; rejecting does not undo earlier
  actions; rollback is separate. A host stop mid-call leaves the run `running`, which is then marked an
  error, not resumed. [Doc] <https://developers.cloudflare.com/agents/tools/codemode/how-it-works/> It is
  marked experimental.
- **Pydantic (Monty): snapshot.** The run stops before the gated function; the state is saved; any process
  can resume it days later without calling the model; no new script while one is pending. They warn a failed
  resume may leave actions done and say to use idempotency keys and claim each decision once. [Doc]
  <https://pydantic.dev/docs/logfire/agent-sandboxes/approval/>
- **API PTC: live pause**, 4-minute limit. [Doc]
- **Codex: live wait** inside the script's tool call. [Code]

Why snapshot over replay [Opinion]: no determinism rules for the model to follow, and earlier calls cannot
be sent again because the code before the pause never runs again. MCP has no general idempotency key, so
"claim once" must be the harness's job.

### Q4. How others add a server

- **Claude (web, desktop).** Directory, or "Add custom connector": URL, sign-in type (detected when
  possible), Add, Connect. Team plans: an owner adds, members sign in. Tool permissions Always allow / Needs
  approval / Blocked. Sign-in settings cannot be changed later (remove and add again). Local servers as
  `.mcpb` bundles: drag in, preview, Install. [Doc]
  <https://claude.com/docs/connectors/custom/remote-mcp>
- **Claude Code.** `claude mcp add`, `add-json`, `add-from-claude-desktop`, `.mcp.json` with a prompt in
  interactive sessions (not in `-p` runs). [Doc]
- **ChatGPT.** Plugins › + › Add custom MCP server: name, URL, sign-in, risk warning, create, install.
  Writes are confirmed; a tool is read-only only with `readOnlyHint`. [Doc]
  <https://developers.openai.com/api/docs/guides/developer-mode>
- **Cursor.** `cursor://anysphere.cursor-deeplink/mcp/install?name=…&config=<base64 JSON>`; config in
  `~/.cursor/mcp.json`. [Secondhand]
- **VS Code.** Gallery, "MCP: Add Server" (including "from another application"), and
  `vscode:mcp/install?<url-encoded JSON>`, which opens a review page and does not install silently. [Doc]
  <https://code.visualstudio.com/docs/agent-customization/mcp-servers>
  <https://code.visualstudio.com/api/extension-guides/ai/mcp>
- **Raycast.** Form, or import a JSON file with `mcpServers`; imported servers are not started; read-only
  tools run by themselves, others ask. Pro feature. [Doc]
  <https://manual.raycast.com/ai/model-context-protocol>
- **Zapier.** One address, `https://mcp.zapier.com/api/v1/connect`, plus browser sign-in. [Secondhand]
  <https://zapier.com/blog/zapier-mcp-guide/>
- **Smithery.** Reported to have shut down its hosted connections on 2026-10-31. [Secondhand, one source]
  <https://o11.ai/blog/smithery-connect-migration>

**Complaints** (forum reports, so anecdotes):

- `spawn npx ENOENT`: the app cannot find `npx` (Windows, or a macOS app without the shell's PATH).
  <https://forum.cursor.com/t/facing-spawn-npx-enoent-error-when-setting-up-mcp-servers/120410>
- Browser sign-in never returns to the app; daily sign-in again.
  <https://forum.cursor.com/t/oauth-mcp-login-fails/135488>
  <https://forum.cursor.com/t/oauth-mcps-still-require-daily-re-auth-on-3-3-30-multi-window-token-store-not-synced/160618>
- Several config files in different places; menus that move (ChatGPT's custom-server path changed in 2026).
  [Secondhand]
- Test of popular Python servers: some do not start because `mcp` is not version-pinned. [Secondhand]
  <https://dev.to/vishalhabib99/three-mcp-server-bugs-that-break-your-agent-before-the-model-gets-a-say-58i4>

**The simplest good flow** [Opinion]: find or paste → see what it is → sign in → switches with safe
defaults → proof that it works. No JSON unless the person brought some; detect transport and sign-in type.

### Q5. Attacks and protections

| Attack | Example | Label |
|---|---|---|
| Malicious server or sign-in address runs commands in the client | CVE-2025-6514, `mcp-remote` | [Doc: NVD] |
| Approved config swapped for another command, no new prompt | CVE-2025-54136 (Cursor) | [Doc: NVD] |
| Agent writes a server into the config | CVE-2025-54135 (Cursor) | [Doc: NVD] |
| Code runs from a project before the trust prompt | CVE-2025-59536 (Claude Code) | [Doc: NVD] |
| Unauthenticated local helper launches commands | CVE-2025-49596 (MCP Inspector) | [Doc: NVD] |
| Instructions hidden in tool descriptions; later change | "tool poisoning" <https://invariantlabs.ai/blog/mcp-security-notification-tool-poisoning-attacks> | [Doc: researcher] |
| Clean releases, then a backdoor | `postmark-mcp` blind-copied mail <https://www.koi.ai/blog/postmark-mcp-npm-malicious-backdoor-email-theft> | [Secondhand details] |
| Typosquat packages that add a hidden MCP server to AI tools | SANDWORM_MODE, Feb 2026 <https://socket.dev/blog/sandworm-mode-npm-worm-ai-toolchain-poisoning> | [Measured: Socket, seen in summary] |

- The MCP security guide says a client with one-click local setup **must** show the exact command without
  cutting it, say it runs code, and get a yes; it **should** sandbox. [Doc]
  <https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices>
- Users accept 93% of permission prompts. [Measured, Anthropic]
  <https://www.anthropic.com/engineering/claude-code-auto-mode> So spend prompts only on: a new or changed
  server or tool, and writes. Everything else should be silent protection.
- Protections that cost the user nothing [Opinion]: pinned exact versions; no install scripts; scrubbed
  environment; escaping invisible characters (the card already does [Code]); hiding changed tools (already
  done [Code]); never loading project config files by itself.
- The current pin covers name, description, input schema and the read-only flag [Code: `wire.py`,
  `Offer.pin`]. If code mode shows output schemas or titles to the model, add them to the pin.
- A skill or a server description can carry instructions; code mode reduces what reaches the model from
  results but printed output is still untrusted. [Opinion]

### Q6. Registry and skills

**Official MCP registry** (preview; API v0.1; breaking changes or resets possible) [Doc]
<https://modelcontextprotocol.io/registry/about>

- Base `https://registry.modelcontextprotocol.io`. `GET /v0.1/servers?search=&limit=&cursor=&updated_since=&version=latest`,
  `GET /v0.1/servers/{serverName}/versions`, `GET /v0.1/servers/{serverName}/versions/{version}`,
  `/v0.1/health`, `/v0.1/version`. Spec at `/openapi.yaml`. Without `version=latest` old versions are
  included, sorted as text. [Code, queried 2026-12-25]
- An entry has name, title, description, version, `remotes` and/or `packages`, and `_meta` status. [Code] In
  a small `filesystem` search the packages shown had no file hash. [Code]
- Trust: the namespace proves a GitHub account or domain. Security scanning is left to package registries
  and aggregators; takedown is manual. **Not checked:** the code, the tool descriptions, what a remote
  server does, whether the publisher is the service's owner. A search for "linear" returns Linear's own
  entry beside third-party ones named after Linear. [Code]
- It says apps should use an aggregator rather than the registry directly, and aggregators should pull about
  hourly. So cache it in the harness. [Doc]
- Data is CC0; no warranties. [Doc] <https://modelcontextprotocol.io/registry/terms-of-service> The registry
  code is moving from MIT to Apache-2.0. [Code]

**Agent Skills format** <https://agentskills.io/specification> [Doc]

- Folder with `SKILL.md`; `name` (≤64, lowercase and hyphens, matches the folder) and `description`
  (≤1024) required; `license`, `compatibility`, `metadata`, `allowed-tools` (experimental) optional;
  `scripts/`, `references/`, `assets/`.
- About 100 tokens per skill loaded at start; full text (under 5,000 tokens advised) only when used.
- No signature, version or permission model in the format. The harness must not treat `allowed-tools` as a
  grant. [Opinion]

**Directories**

- skills.sh API: `https://skills.sh/api/v1/skills`, `/search`, `/curated`, `/{source}/{skill}`,
  `/audit/{source}/{skill}` (Socket, Snyk and others; pass / warn / fail). It asks for a **Vercel OIDC
  token**, so a desktop harness cannot simply call it; the page is unclear for the audit endpoint. Terms not
  read. [Doc] <https://www.skills.sh/docs/api>
- Each skill keeps its own licence; listing is not permission. `anthropics/skills` says its skills are
  Apache-2.0 (README and `docx/LICENSE.txt` read). [Code]
- Snyk, 3,984 skills from ClawHub and skills.sh: 36.8% with a flaw, 13.4% critical, 76 confirmed malicious,
  8 still up at publication. [Measured by a scanner vendor, 2026-02-05]
  <https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/>
- **Not checked by directories:** that the instructions are harmless in your setup, that the files stay the
  same, or that an audit matches the bytes you have. Audits appear after a first install. [Doc] + [Opinion]

## What I could not confirm

- That adding `ToolSearch` to `--tools` restores deferral in the harness's exact Claude Code command line,
  and what it saves. No model run was made.
- Whether the built-in engine's other providers offer anything like tool search.
- How often code mode helps on this product's own tasks. All numbers above are other people's.
- Monty: whether its worker can also be wrapped in an OS sandbox on each system; how it behaves packaged on
  Windows. Nothing was installed or run.
- quickjs-rs: who maintains it, its advisory history, its bundled engine version.
- Pyodide's and isolated-vm's own statements about security; workerd on Windows.
- Exactly how Codex 0.180 shows an approval raised from inside a code-mode script.
- VS Code's and Cursor's current behaviour when an approved server's config changes.
- Cursor deeplink format and Smithery's shutdown, from their own pages.
- The paths of the import files were not all checked against each vendor's docs. Verify each on a real
  machine before building the importer.
