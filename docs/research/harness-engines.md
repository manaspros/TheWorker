# Harness engines: headless interfaces, protocols, terms

Checked 2026-12-25 on Windows 11, Python 3.12.9, Node 22.14.0. Tags used below:
**[local]** from `--help` or a free command here, **[live]** seen in a real call here, **[docs]** official page, **[3rd]** third-party source, **[untested]** not run.

| Engine | Here | Version | Login | Binary |
|---|---|---|---|---|
| Claude Code | yes | 2.1.358 | claude.ai, Team plan | `claude.exe` |
| Codex | yes | 0.180.0 | ChatGPT | `codex.exe` |
| Gemini CLI | yes | 0.13.0 (registry has 0.74.1) | not checked | `gemini.cmd` (npm shim) |
| Ollama | yes | 0.13.5, server not running | n/a | `ollama.exe` |
| opencode, goose, pi, amp, cursor-agent, copilot, aider | no | | | |

Command lines are written for Git Bash and map one-to-one to a Python argv list. **Do not paste them into Windows PowerShell 5.1:** it drops empty `""` arguments and strips the inner quotes of `-c key="value"`. The full commands combine flags that were checked separately; the live calls used a smaller set.

## Claude Code

```bash
# prompt on stdin; set the working directory with the process cwd (there is no --cwd flag)
claude -p --output-format stream-json --verbose --include-partial-messages \
  --model haiku --effort low --permission-mode dontAsk --permission-prompts none \
  --tools "Read,Grep,Glob" --allowedTools "Read,Grep,Glob,mcp__harness" \
  --mcp-config C:/run/mcp.json --strict-mcp-config --setting-sources "" \
  --append-system-prompt-file C:/run/system.md --max-turns 30 --max-budget-usd 2 < prompt.txt
```

| Need | Flag or behaviour |
|---|---|
| Session | `session_id` on every event. `--session-id <uuid>` to choose it, `--resume <id>`, `--continue`, `--fork-session` (new id), `--no-session-persistence` [local] |
| Model, effort | `--model` (alias or full name), `--effort low\|medium\|high\|xhigh\|max`, `--fallback-model` [local] |
| Permissions | `--permission-mode manual\|dontAsk\|acceptEdits\|auto\|plan\|bypassPermissions`; `--tools ""` removes built-ins; `--allowedTools`, `--disallowedTools`; `--restricted` [local] |
| Limits | `--max-turns` [docs], `--max-budget-usd` [local] |
| System prompt | `--append-system-prompt` [local], `--append-system-prompt-file` [docs] |
| Structured output | `--json-schema '<schema>'` gives `result.structured_output` [live] |
| Streaming input | `--input-format stream-json` keeps one process for many turns |
| Isolation | `--setting-sources ""` plus `--strict-mcp-config` gave `tools: []`, no MCP servers, no user hooks [live]. `--bare` is stricter but accepts only `ANTHROPIC_API_KEY`/`apiKeyHelper`, and skips hooks |

Without `--bare`, `-p` runs the working directory's `.claude/settings.json` hooks and `.mcp.json` servers with no trust prompt [docs](https://code.claude.com/docs/en/headless). Treat every target repo as able to run code.

| Event (`type`/`subtype`) | Carries |
|---|---|
| `system/init` | `session_id`, `model`, `tools`, `mcp_servers`, `mcp_server_errors`, `permissionMode`, `apiKeySource`, `capabilities` |
| `system/status`, `system/thinking_tokens`, `system/api_retry` | progress; retry has `attempt`, `error`, `retry_delay_ms` |
| `stream_event` | raw API events (`content_block_delta` text) with `--include-partial-messages` |
| `assistant` | `message.content[]`: `text`, `thinking`, `tool_use`; `parent_tool_use_id` marks subagents |
| `user` | `tool_result` blocks |
| `rate_limit_event` | `status`, `utilization`, `resetsAt`, `rateLimitType` |
| `system/permission_denied` | a denied call [docs] |
| `result` | `subtype`, `is_error`, `result`, `structured_output`, `num_turns`, `total_cost_usd`, `usage`, `modelUsage`, `permission_denials`, `terminal_reason`, `errors` |

Redacted samples [live], cheapest model (`haiku` resolved to `claude-haiku-5-5`):

```json
{"type":"system","subtype":"init","cwd":"C:\\Users\\<user>\\...","session_id":"<sid1>","tools":[],"mcp_servers":[],"model":"claude-haiku-5-5","permissionMode":"dontAsk","apiKeySource":"none","claude_code_version":"2.1.358"}
{"type":"stream_event","event":{"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"ok"}},"session_id":"<sid1>","parent_tool_use_id":null}
{"type":"rate_limit_event","rate_limit_info":{"status":"allowed_warning","resetsAt":1798455600,"rateLimitType":"seven_day","utilization":0.85},"session_id":"<sid1>"}
{"type":"result","subtype":"success","is_error":false,"num_turns":1,"result":"ok","session_id":"<sid1>","total_cost_usd":0.00067269,"usage":{"input_tokens":2,"cache_creation_input_tokens":3320,"cache_read_input_tokens":649,"output_tokens":4},"permission_denials":[],"terminal_reason":"completed"}
```

Resume with `--fork-session --json-schema` [live]: the model saw one tool, `StructuredOutput`, and the run took 2 turns.

```json
{"type":"assistant","message":{"content":[{"type":"tool_use","id":"toolu_<id>","name":"StructuredOutput","input":{"answer":"ok"}}]},"session_id":"<sid2>"}
{"type":"result","subtype":"success","num_turns":2,"result":"{\"answer\":\"ok\"}","structured_output":{"answer":"ok"},"session_id":"<sid2>","total_cost_usd":0.00167069}
```

- **Cost accounting:** on resume, `total_cost_usd` and `modelUsage` include earlier runs; `usage` is this run only [live, docs]. Subtract the previous total. Cost is a client-side estimate.
- **Exit codes:** 0 success, non-zero on failure [docs]; bad flag 1, unknown `--resume` id 1 [local]; SIGTERM 143 [docs]. A bad resume still prints a `result` with `subtype:"error_during_execution"`, `startup_failure_reason:"resume_target_not_found"`. An API error can give `subtype:"success"` with `is_error:true`, so check `is_error`.
- **Limits:** piped stdin is capped at 10 MB [docs].
- **Cancel:** send SIGINT or the SDK `interrupt()` before killing; SIGTERM leaves the turn unrecorded [docs]. On Windows use the Python Agent SDK's `interrupt()`, or kill the tree (see Windows). CTRL_BREAK behaviour is [untested].
- **Sandbox:** Bash sandboxing runs on macOS, Linux and WSL2, not native Windows [docs](https://code.claude.com/docs/en/sandboxing). Permission rules are the only gate here. Deny `PowerShell` as well as `Bash`.

## Codex

```bash
# fresh run; "-" means read the prompt from stdin
codex exec --json -C C:/work/repo --sandbox read-only --skip-git-repo-check --ignore-user-config \
  -m gpt-6-luna --effort low -c 'approval_policy="never"' \
  -c 'mcp_servers.harness.command="python"' -c 'mcp_servers.harness.args=["-m","theworker.mcp"]' \
  -c 'mcp_servers.harness.required=true' -c 'mcp_servers.harness.default_tools_approval_mode="approve"' - < prompt.txt
# resume: --sandbox and -C go BEFORE `resume`
codex exec --sandbox read-only -C C:/work/repo resume --json --skip-git-repo-check --ignore-user-config \
  -c 'approval_policy="never"' <thread_id> - < prompt.txt
```

`theworker.mcp` is a placeholder module name. The `-c` MCP keys parse (`codex mcp list` showed the server) [local]; a run that calls an MCP tool is [untested].

| Need | Flag or behaviour |
|---|---|
| Session | `thread.started.thread_id`. `exec resume <id\|--last>`, `exec fork <id>`, `--ephemeral` [local] |
| Model, effort | `-m`, `--effort`. `codex debug models` lists ids and efforts (current: `gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6.1-terra`, `gpt-6-luna`; up to `ultra`) |
| Permissions | `--sandbox read-only\|workspace-write\|danger-full-access`, `--add-dir`, `approval_policy`. Exec cannot answer approvals: it rejects them [live stderr] |
| Limits | no max-turns or budget flag in `exec --help`; enforce in the harness [local] |
| System prompt | no flag. Use `AGENTS.md`, `-c developer_instructions=...` [untested], or app-server thread parameters |
| Structured output | `--output-schema <file>`, `-o <file>` for the last message |
| Config isolation | `--ignore-user-config` (auth still from `CODEX_HOME`), `--ignore-rules`, `--strict-config` |

| Event | Carries |
|---|---|
| `thread.started` | `thread_id` |
| `turn.started` / `turn.completed` | `usage`: `input_tokens`, `cached_input_tokens`, `cache_write_input_tokens`, `output_tokens`, `reasoning_output_tokens`. No cost field |
| `turn.failed` | `error.message` |
| `item.started` / `item.updated` / `item.completed` | `item.{id,type,...}`; types include `agent_message`, `command_execution`, file changes, MCP calls, reasoning, web search, plan |
| `error` | `message` |

Sources: [events.ts](https://github.com/openai/codex/blob/main/sdk/typescript/src/events.ts), [non-interactive](https://learn.chatgpt.com/docs/non-interactive-mode).

Redacted samples [live], first run then resume with `--output-schema`:

```json
{"type":"thread.started","thread_id":"<tid>"}
{"type":"turn.started"}
{"type":"item.completed","item":{"id":"item_0","type":"agent_message","text":"ok","phase":"final_answer"}}
{"type":"turn.completed","usage":{"input_tokens":12760,"cached_input_tokens":9856,"cache_write_input_tokens":0,"output_tokens":5,"reasoning_output_tokens":0}}
{"type":"item.completed","item":{"id":"item_0","type":"agent_message","text":"{\"answer\":\"ok\"}","phase":"final_answer"}}
{"type":"turn.completed","usage":{"input_tokens":26595,"cached_input_tokens":22637,"cache_write_input_tokens":0,"output_tokens":20,"reasoning_output_tokens":0}}
```

- **Usage is cumulative on resume** (12760 then 26595, one observation). Store the previous totals and subtract. `item.id` also restarts at `item_0`.
- **Approval trap:** with `--ignore-user-config` and no `approval_policy`, the first run printed a warning that the thread asks a human and exec will reject. Always set `approval_policy="never"`. `-c` is marked deprecated for legacy keys, so pin the Codex version.
- **Exit codes:** 0 success; unknown thread 1; bad flag 2 [local]. Error text goes to stderr, not JSON, for a bad resume id. The docs do not list codes.
- **Cancel:** `exec` has no interrupt; kill the tree. `app-server` has `turn/interrupt`.
- **Windows sandbox:** `windows.sandbox` = `mxc`, `elevated` or `unelevated` [docs](https://learn.chatgpt.com/docs/windows/windows-sandbox.md). `--ignore-user-config` drops the user's choice, so pass it with `-c` and test a command run before relying on the sandbox [untested].
- **Richer path:** `codex app-server` (experimental, JSON-RPC over stdio, one JSON per line): `initialize`, `thread/start|resume|fork`, `turn/start|steer|interrupt`, `thread/tokenUsage/updated`, `account/rateLimits/read`. `codex app-server generate-json-schema --experimental --out <dir>` emits the exact schema [local].

## Gemini CLI

```bash
# installed 0.13.0: positional prompt or stdin; no resume flag in this build
node "C:\Program Files\nodejs\node_modules\@google\gemini-cli\dist\index.js" --output-format stream-json -m <model> --approval-mode default < prompt.txt
```

Events [docs](https://geminicli.com/docs/cli/headless/): `init` (session id, model), `message`, `tool_use`, `tool_result`, `error`, `result` (stats, per-model tokens). Exit 0, 1, 42 (bad input), 53 (turn limit). Local flags: `--sandbox`, `--approval-mode default|auto_edit|yolo`, `--allowed-tools`, `--allowed-mcp-server-names`, `--experimental-acp` (newer builds: `--acp`). MCP is configured through `gemini mcp add` or settings, with no per-run config flag. Consumer (free, Pro, Ultra) access stopped on 2026-06-18; paid API keys and enterprise licences still work [Google](https://developers.googleblog.com/en/an-important-update-transitioning-gemini-cli-to-antigravity-cli/). The successor is Antigravity CLI (`agy`), not examined.

## Other engines (none installed, all [untested])

| Engine | Headless command | Stream events | Session, model, MCP, limits | ACP |
|---|---|---|---|---|
| opencode [source](https://github.com/anomalyco/opencode/blob/dev/packages/cli/src/commands/commands.ts) | `opencode run --format json --model p/m#variant "<msg>"` | `text`, `reasoning`, `tool_use`, step start/finish; each has `timestamp`, `sessionID` | `--session`, `--continue`, `--fork`, `--auto` (approve). Shares a background server unless `--standalone` | `opencode acp` |
| goose [docs](https://goose-docs.ai/docs/guides/goose-cli-commands) | `goose run -i - --output-format stream-json` | `message`, `notification`, `error`, `complete` (tokens, `cost_usd`) [source](https://github.com/block/goose/blob/main/crates/goose-cli/src/session/mod.rs) | `--resume`, `--name`, `--no-session`, `--provider`, `--model`, `--max-turns`, `--system`, `--with-extension "<stdio cmd>"` (MCP) | `goose acp` |
| pi [docs](https://docs.earendil.com/pi/latest/cli) | `pi --mode json "<msg>"` (`--mode rpc` for long-lived) | `session` header, `agent_start`, `turn_start`, `message_start/update/end`, `tool_execution_start/update/end`, `turn_end`, `agent_end`, `agent_settled` | `--session`, `--fork`, `--continue`, `--model`, `--thinking`, `--tools`, `--no-tools`, `--append-system-prompt`, `--no-approve` | adapter `pi-acp` |
| amp [docs](https://ampcode.com/docs/cli/streaming-json) | `amp -x "<msg>" --stream-json` (or stdin) | Claude-Code-like `system/init`, `user`, `assistant`, `result` | `amp threads continue -x ... --stream-json`, `--stream-json-input`, `--mcp-config`. Exit 1 on failure or unapproved tool. Windows: docs say WSL | adapter `amp-acp` |
| cursor-agent | unverified: cursor.com CLI doc URLs now 308-redirect to docs.grok.com | | | `cursor` in ACP registry |
| Grok Build [docs](https://docs.grok.com/build/cli/headless-scripting) | `grok --no-auto-update -p "<msg>" --output-format streaming-json` | shapes not captured | `--session-id`, `--resume`, `--continue`, `--cwd`, `--model`, `--always-approve` | `grok agent stdio` |
| Copilot CLI [docs](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference) | `copilot -p "<msg>" --output-format json` | JSONL, shapes not documented | `--resume`, `--continue`, `-C`, `--model`, `--effort`, `--additional-mcp-config`, `--allow-tool`, `--deny-tool`, `--no-ask-user`, `--max-autopilot-continues` | `copilot --acp --stdio` |
| aider [docs](https://aider.chat/docs/scripting.html) | `aider --message-file task.md --yes` | none: plain text | no JSON or documented exit codes; use as text-in, git-diff-out | none listed |

**Ollama** is a model server, not a coding agent. `ollama run <model> --format json --think=low` returns text. To get an agent over local models, use `codex --oss --local-provider ollama` or point opencode, goose or pi at it.

## Agent Client Protocol (ACP)

JSON-RPC over stdio between a client (us) and an agent. [Spec](https://agentclientprotocol.com/protocol/v1/overview), [agent list](https://agentclientprotocol.com/overview/agents) (61 entries), [registry](https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json) (46 entries on 2026-12-25).

- **Status:** v1 is stable; v2 is in Preview since 2026-11-20 [updates](https://agentclientprotocol.com/updates). Stabilised in v1: `session/resume|close|delete|list`, config options (model, effort), usage and cumulative cost updates, client system prompts, extra workspace roots, request cancellation. `session/fork` is still an RFD.
- **Methods:** `initialize`, `authenticate`, `session/new` (`cwd`, `mcpServers`), `session/load|resume`, `session/prompt`, `session/cancel`; agent to client: `session/update`, `session/request_permission`.
- **Support:** native in Gemini CLI, Copilot CLI, opencode, goose, Grok Build, Cursor, Qwen Code, Kiro, OpenHands and others. Claude Code through [`claude-agent-acp`](https://github.com/agentclientprotocol/claude-agent-acp) 0.119.2 (wraps the Agent SDK; reuses an installed CLI via `CLAUDE_CODE_EXECUTABLE`). Codex through [`codex-acp`](https://github.com/agentclientprotocol/codex-acp) 2.18.0 (wraps app-server; `CODEX_PATH`, `CODEX_API_KEY`).
- **Can one adapter cover many engines?** Yes for the generic path: one Python ACP client handles sessions, streaming, permissions, cancel and MCP injection. It does not remove per-engine differences in auth, model ids, sandboxing and which optional capabilities exist, so negotiate at `initialize`. Claude and Codex go through Node adapters that add a dependency and can lag the CLI. MCP (tools for agents) is complementary; ACP does not replace it.

## Terms: subscription logins versus API keys

Not legal advice. Read the linked pages before shipping.

### Claude Code ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance))

- "**Developers** building products or services that interact with Claude's capabilities, including those using the Agent SDK, should use API key authentication [...] Anthropic does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users."
- Running Claude Code inside a product needs the Commercial Terms, an unmodified binary with no auth method disabled, and: "Customers may not pay for, resell, or intermediate Claude usage on their end users' behalf. Each end user must authenticate with their own Anthropic API key, Claude subscription plan credentials, or 3P inference provider credential".
- A user may still sign in to the unmodified binary with their own subscription, including on a hosting platform. We may not collect or store their claude.ai tokens.
- [Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview): "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products".
- [Consumer terms](https://www.anthropic.com/legal/consumer-terms) bar automated access "Except when you are accessing our Services via an Anthropic API Key or where we otherwise explicitly permit it".

**For us:** local tool driving the user's own `claude`: fine for ordinary individual use. Hosted service: each user brings their own key or signs in through Anthropic's flow. **A hosted product that runs the Claude Code binary for others on our key appears to be barred** by the "intermediate" sentence, although the SDK page says Commercial Terms cover products for end users. Get a written answer from Anthropic before building that. Also: do not use "Claude Code" in our product or feature names.

### Codex

- [app-server docs](https://learn.chatgpt.com/docs/app-server): "App-server authentication has never been permitted for commercial or hosted services. We launched Sign in with ChatGPT to support these use cases".
- [Auth docs](https://learn.chatgpt.com/docs/auth): "API keys are still the recommended default for automation." and "Don't expose Codex execution in untrusted or public environments."
- [Sign in with ChatGPT](https://developers.openai.com/siwc/token-sharing-open-source): plan usage is for open-source and locally hosted apps; "If you're interested in offering it in a paid or remotely hosted app, complete the interest form". [Preview limits](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations) apply (no hosted MCP, no `tool_search`).
- [Terms of use](https://openai.com/policies/terms-of-use/): "You may not share your account credentials or make your account available to anyone else".
- [Services agreement](https://openai.com/policies/services-agreement/) (API): allows Customer Applications for End Users; no transferring API keys with third parties; no reselling account access.

**For us:** local use with the user's own ChatGPT login is fine. Hosted: use API keys (ours, server-side, or the user's own), or get approved for Sign in with ChatGPT. Using our key to serve others fits the API agreement (our reading); keep the key out of the environment that runs repository code [docs](https://learn.chatgpt.com/docs/non-interactive-mode).

## Giving engines our tools, and intercepting theirs

Write one stdio MCP server in Python and attach it per run.

| Engine | Attach MCP | Intercept tool calls |
|---|---|---|
| Claude | `--mcp-config <file\|json> --strict-mcp-config`; names are `mcp__harness__<tool>` | `PreToolUse` hook via `--settings`; `--permission-prompt-tool`; SDK `canUseTool` |
| Codex exec | `-c mcp_servers.<n>.command/args/env`; `required`, `enabled_tools`, `tool_timeout_sec` (default 60) [docs](https://learn.chatgpt.com/docs/extend/mcp.md) | sandbox, `approval_policy`, `default_tools_approval_mode` (`auto\|prompt\|approve`), `PreToolUse` hooks |
| Codex app-server | same config, or experimental `dynamicTools` answered through `item/tool/call` | `item/commandExecution/requestApproval`, `item/fileChange/requestApproval` (`accept\|acceptForSession\|decline\|cancel`) |
| ACP agents | `mcpServers` in `session/new` | `session/request_permission` (only for calls the agent chooses to ask about) |

**Claude hooks** [docs](https://code.claude.com/docs/en/hooks): stdin JSON has `session_id`, `cwd`, `tool_name`, `tool_input`, `tool_use_id`. Deny with exit 2 (reason on stderr) or:

```json
{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"why"}}
```

Silence is "no decision", not approval. Other non-zero exits do not block unless `"onFailure": "block"`. Hooks see every call; the permission prompt tool only sees calls that would prompt, so it is never consulted for pre-allowed tools, and `--permission-prompts none` skips it. Its reply shape follows the SDK: `{"behavior":"allow","updatedInput":{...}}` or `{"behavior":"deny","message":"..."}` [untested].

**Codex hooks** [docs](https://learn.chatgpt.com/docs/hooks): same deny JSON, in `hooks.json` or `[hooks]`. Covers shell, `apply_patch`, MCP and local tools, not hosted `WebSearch`. `permissionDecision:"ask"` fails open. Untrusted hooks are silently skipped until trusted (`/hooks`), or need `--dangerously-bypass-hook-trust`. `commandWindows` overrides `command`. The docs call hooks a guardrail, not a complete boundary.

## Windows traps

1. **`.cmd` shims** (`gemini`, most npm CLIs): Windows may run them through `cmd.exe`, which re-parses arguments, and Python does not escape them ([docs](https://docs.python.org/3.12/library/subprocess.html#security-considerations)). Resolve with `shutil.which`; if it ends in `.cmd`/`.bat`, launch `node <entry.js>` directly. `claude` and `codex` are real `.exe` files.
2. **Prompts on stdin, always.** argv is limited to about 32k characters and is visible in process listings. Put system prompts and MCP config in files. Close stdin after writing, or Codex and Claude wait.
3. **Encoding:** pass `encoding="utf-8"` to subprocess; the console default here is cp1252 and failed on a non-ASCII character during this research.
4. **Process trees:** `proc.kill()` leaves MCP servers and shells running. Put each engine in a Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`; fallback `taskkill /PID <pid> /T /F`. For a soft stop first, start with `CREATE_NEW_PROCESS_GROUP` and send `CTRL_BREAK_EVENT`, wait, then kill the job [untested per engine].
5. **Inherited environment:** a harness launched from inside Claude Code inherits `CLAUDECODE` and `CLAUDE_CODE_*`. The live calls here removed them. Build an explicit environment per engine, and note that a stray `ANTHROPIC_API_KEY` or `CODEX_API_KEY` changes who is billed.
6. **Claude `command` hooks** run through Git Bash, or PowerShell with `"shell":"powershell"`; exec form cannot spawn `.cmd` files.

## Adapter contract we recommend

```python
class Engine(Protocol):
    name: str
    def probe(self) -> Capabilities: ...   # path, version, auth mode, resume/fork/schema/mcp/hooks/interrupt
    async def run(self, req: RunRequest) -> AsyncIterator[Event]: ...
    async def cancel(self, run_id: str) -> None: ...

@dataclass(frozen=True)
class RunRequest:
    prompt: str; cwd: Path
    session_id: str | None = None; fork: bool = False
    model: str | None = None; effort: str | None = None
    access: Literal["read_only", "workspace_write", "full"] = "read_only"
    mcp_servers: Mapping[str, McpStdio] = field(default_factory=dict)
    system_append: str | None = None; output_schema: dict | None = None
    max_turns: int | None = None; max_usd: float | None = None; timeout_s: float = 900
    credential: Credential | None = None   # explicit: api_key or the user's own local login
```

Events: `Started(session_id, model)`, `TextDelta`, `Message`, `ToolStarted(id, name, input)`, `ToolFinished(id, ok, output)`, `PermissionAsked`, `RateLimit`, `Finished(status, text, structured, usage_delta, cost_usd | None, exit_code)`, and `Raw(dict)` for anything unknown.

Rules:

1. Three adapters: `ClaudeEngine` (CLI stream-json, or the Python Agent SDK when we need interrupt and `canUseTool`), `CodexEngine` (`exec --json` first; app-server when we need approvals or interrupt), `AcpEngine` for the rest. Add a text-only subprocess adapter only for aider-like tools.
2. Exactly one `Finished` per run, synthesised if the process dies. Status comes from `is_error`/`turn.failed`, the exit code and our own cancel or timeout flag, never the exit code alone.
3. Report usage as per-run deltas (both CLIs accumulate on resume). `cost_usd` is `None` when the engine gives no figure; never invent one.
4. Enforce wall-clock, turn and budget limits in the harness, since Codex has no flags for them.
5. Isolate by default: ignore user config, explicit MCP list, explicit environment, one working directory (a worktree or container for write access). Do not rely on engine sandboxes on Windows without testing them; hosted runs need a container or VM per tenant.
6. Ignore unknown events and fields; record the engine version with every run; keep the samples above as parser fixtures.
7. Hosted mode refuses subscription credentials that the harness would have to hold.

**Still to test:** MCP tool call plus approval mode in Codex exec; Claude permission-prompt tool round trip; hook denial on both; Codex Windows sandbox under `--ignore-user-config`; soft cancel on Windows; any ACP handshake.
