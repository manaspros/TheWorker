# Harness research: running all day on few tokens

Researched 2026-12-25. Companion to [harness-context-reward.md](harness-context-reward.md), which covers context cuts, search offload and reward. External numbers are the sources' own and were not reproduced; most pages were read through a summarising fetch tool. "Unverified" marks what was not checked at source. "Inference" marks my reasoning. "Measured" means counted offline from this repo's code on 2026-12-25, with no paid call.

## Short answer

- Our idle harness already spends **0 model tokens**. The cost is in what a due wake does: it always starts the worker, even if nothing changed.
- The two-layer reading holds, with one change. The always-on layer should be **code, not a second agent**: `core/tick.py` is already most of it. The worker harness is the existing engines, started per task. A cheap model is an optional third step between them, for events that code cannot classify.

## 1. Where the tokens go

### Outside numbers

| Source | Measured |
|---|---|
| Coding agents, SWE-bench ([2604.22750](https://arxiv.org/html/2604.22750v3)) | Re-read cached context is the largest token and cost item in every phase. Same problem varies up to 30x between runs |
| Hermes v0.6.0, 6 request dumps ([issue 4379](https://github.com/NousResearch/hermes-agent/issues/4379)) | Tool definitions 8,759 and system prompt 5,176 of about 17-23k per call (73% fixed; a commenter says caching makes the billed share much smaller) |
| OpenClaw heartbeat, user reports (unverified) | [About 150k tokens a beat, 2M a day with no user activity](https://github.com/openclaw/openclaw/issues/64293); [47.7M in a day from a tool loop](https://github.com/openclaw/openclaw/issues/21597); [about 900 repeats until the balance ran out](https://github.com/openclaw/openclaw/issues/159329) |
| Tool definitions, many MCP servers ([Anthropic](https://www.anthropic.com/engineering/advanced-tool-use)) | 58 tools, about 55k tokens before any work |
| Sub-agents ([Anthropic](https://www.anthropic.com/engineering/multi-agent-research-system)) | Multi-agent used about 15x the tokens of chat |

I found no measured share for retries. Heartbeats cost so much because each beat is a full model turn with the whole prefix, and a 30-minute beat outlives a 5-minute cache.

### Our harness, measured

Method: the real `prompts.build`, tool list and `Anthropic.body` for a small task (fix one date parser, 86-line file, one command check), driven through `tick` by the `Scripted` model. Counted with `o200k_base`. Claude's own count will differ and is probably higher; the API also adds [about 285 tokens a call for tool use on Sonnet 5.6](https://platform.claude.com/docs/en/about-claude/pricing), not included below.

| Piece (native loop) | Tokens |
|---|---|
| System text in a task | 355 |
| Tool list, writing task with commands (16 tools) | 1,202 (`propose_next` 162; the two skill tools 99, sent even with no skills) |
| Tool list, read-only task / chat | 958 / 457 |
| Task prompt, first run (no findings, no skills) | about 80-130 |
| Over `worker mcp`, for Claude Code or Codex (11 tools) | 927 |

| Case | native | Claude Code | Codex | command engine |
|---|---|---|---|---|
| Idle hour, nothing due | **0** | 0 | 0 | 0 |
| Timed wake, nothing changed | 2 calls, **3,502**; next one **4,488** | about 15k (estimate) | about 23k (estimate) | unknown |
| Ordinary task run | 6 calls, **16,122** input | about 45-55k (estimate) | about 70k (estimate) | unknown |

- **Native run:** 9,342 of the 16,122 (58%) is system plus tools resent six times; tools alone are 45%. The rest is history, mostly the 1.2k-token file read sent again on each later call. With Anthropic caching, about $0.015 on [Sonnet 5.6 prices](https://platform.claude.com/docs/en/about-claude/pricing), against $0.036 uncached (estimate).
- **Claude Code:** our recorded fixtures (`harness/tests/engines/fixtures/claude_*.jsonl`, Haiku 5.5, 2.1.358, restricted mode) show **7.0-9.1k input tokens per request**, mostly cache traffic. Our additions are about 1.2k of that. The per-wake and per-run figures assume 2 and 6 requests.
- **Codex:** fixtures show turn totals of 22.5k, 34.1k and 60.3k. If the second is cumulative, one request is about 11.5k (inference).
- **Idle is free in tokens, not in processes.** The Windows timer starts `worker tick` every minute and each one probes every engine (`claude --version`, `claude auth status`); `worker up` probes every 300 s.
- **A repeating task is our heartbeat.** Each occurrence is a new task and a full run. There is no condition script, webhook or event hash. At every 30 minutes (48 a day): native about 168k, Claude Code about 720k, Codex about 1.1M tokens a day, even if nothing ever changes.
- **Timed wakes skip the checks.** `_checks_first` runs checks before the engine only after a confirmation, a new contract, closed subtasks or a blocked merge. A `NEXT: 2 h` or retry wake calls the model straight away.

## 2. What removes the spending

| Technique | Effect | What it loses |
|---|---|---|
| **Decide in code that nothing changed** (hash of the watched thing, exit code, ETag) | 100% of that wake. Hermes: [`no_agent` jobs and a `wakeAgent:false` gate](https://hermesagent.com/docs/user-guide/features/cron). OpenClaw: [a condition script must return `fire: true`](https://github.com/openclaw/openclaw/blob/main/docs/automation/cron-jobs/schedules.md) | Misses whatever the script does not look at. Keep a slow full look (say daily) |
| Conditional requests | [A 304 to an authorised GitHub request does not count against the rate limit](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api) | Saves calls and parsing; tokens are saved only because we then start nothing |
| Webhooks, [MCP `subscriptions/listen`](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions) | No polling | Delivery is not assured: [GitHub does not redeliver failures](https://docs.github.com/en/webhooks/using-webhooks/handling-failed-webhook-deliveries); MCP subscriptions drop with the transport. Re-read state on reconnect and on a slow timer (inference) |
| Small trigger model before the agent | [A graph model decided in 11 ms, 4-7x faster than LLM triggers, with higher AUC](https://arxiv.org/abs/2605.30152) | Trained for user-activity streams, not our events. Any model gate has misses and false alarms |
| Cheap-model triage, then the worker | Haiku 5.5 is [$0.10/MTok in, $0.50 out](https://platform.claude.com/docs/en/about-claude/pricing): 1,000 events of 1k tokens cost about $0.10-0.15 (arithmetic) | A wrong "ignore" is silent. Judge it on missed events, and make "unsure" escalate |
| Prompt caching, stable prefix | [Claude 5.6 Opus/Sonnet reads cost 0.05x; 5 min writes 1.25x, 1 h 2x](https://platform.claude.com/docs/en/build-with-claude/prompt-caching); [OpenAI GPT-5.6+ keeps 30 min or 12 h](https://developers.openai.com/api/docs/guides/prompt-caching); [Gemini implicit is best effort, up to 24 h](https://aistudio.google.com/docs/caching) | Cuts money, not tokens. Any change to tools or system breaks it; so does switching model |
| Tool search / deferred tools | [Over 85% fewer definition tokens on large catalogs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool) | Extra search turns. The same page says it suits 10+ tools or over 10k tokens; ours are 1.2k, so trim by hand instead |
| Code execution with MCP | [150k to 2k in one illustrative workflow](https://www.anthropic.com/engineering/code-execution-with-mcp) | One example, not a benchmark; needs a sandbox |
| Result shaping, code calls tools | [43.6k to 27.3k on research tasks](https://www.anthropic.com/engineering/advanced-tool-use) | Over-trimming causes re-reads; see the companion file |
| Structured state instead of transcripts | We do this: each run is rebuilt from goal, checks, last failures, answers, findings | The worker re-reads files it read last run |
| Model routing and cascades | Depends on [a good quality signal](https://arxiv.org/pdf/2410.10347); [judge scores can mislead](https://arxiv.org/html/2605.07395v1) | Cold cache on switch. Our checks are a real signal: cheap first, escalate on failed proof |
| Batch API | [50% off, most finish within 1 h](https://platform.claude.com/docs/en/build-with-claude/batch-processing) | Unfit for agent loops (each turn waits). Fine for a nightly digest |
| Semantic response cache | Skips calls | [Loose thresholds served 11-34% wrong answers](https://arxiv.org/abs/2611.40702); [static thresholds give no guarantee](https://arxiv.org/html/2502.03771v5). Do not use for agent actions |
| Exact cache (same input hash, same tool, same files) | Safe for pure reads | Stale if anything outside the key changed |
| Small local model for triage | No per-token fee | Memory, install and its own error rate. Not measured here; do not build first |

Keeping a cache warm is not worth it for us: our prefix is about 1.5k tokens, so there is little to save and a timer that costs something.

## 3. Two layers in practice

**What others do.** OpenClaw and Hermes are one gateway process with a scheduler, chat channels and agent turns. Their cheap paths are condition scripts, script-only jobs, [isolated sessions](https://github.com/openclaw/openclaw/blob/main/docs/automation/cron-jobs.md) and skipping empty heartbeats (OpenClaw's [30-minute proactive check now starts off](https://github.com/openclaw/openclaw/blob/main/docs/gateway/heartbeat.md)). Durable engines such as Temporal keep state outside the model and [bound history: warn at 10,240 events, kill at 51,200](https://docs.temporal.io/workflow-execution/event). LangChain's [ambient agents](https://www.langchain.com/blog/introducing-ambient-agents) react to events and reach the person as notify, question or review; unanswered notices piling up was a problem, answered with an inbox.

**What goes wrong.**

- Context lost at handoff: a sub-agent given only the task text [makes its own unstated choices](https://cognition.com/blog/dont-build-multi-agents). In [multi-agent traces](https://arxiv.org/html/2503.13657), step repetition (15.7%) and not knowing when to stop (12.4%) were far more common than lost history (2.8%) or withheld information (0.85%).
- The watcher runs something it should not, or too much: the OpenClaw loops above. A rule written only in a prompt did not stop them; limits must be in code (our R10).
- The watcher misses something: inference, no measured rate found. Causes are a script that watches too little, a lost webhook, a machine asleep, a consumed trigger (Hermes [never auto-retries a script job](https://hermesagent.com/docs/user-guide/features/cron) for this reason).
- The router costs more than it saves: a model supervisor that is woken for every event is a heartbeat under another name.

**Handoff record** (watcher to worker; stored before the worker starts):

1. `event_id` and dedupe key; source; time seen and time it happened.
2. What changed: before and after values or a diff, with a handle to the full payload. Untrusted, so inside our data marks.
3. Why it woke: the rule or the triage answer, with its confidence and model.
4. The task: goal, done checks, access, limits. These come from the person only, never from the event (R3).
5. State: last proof failures, the person's answers and decisions, findings, actions already taken with their idempotency keys.
6. Budget left, deadline, and how to say "not worth doing".
7. Return: outcome, what to watch next (a condition, not only a time).

## 4. Running 24/7

| Need | Today | Add |
|---|---|---|
| Health | Heartbeat setting read by `doctor` | Age of last tick, oldest due wake, runs lost, tokens today; an alert that needs no model. An outside watchdog, since a dead process cannot report |
| Stuck runs | 90 s lease, renewed while the process lives; `run_timeout_s` 1,800; 60 turns | The lease proves the harness is alive, not the engine. Stop after N minutes with no engine event, or the same tool call repeated |
| Restarts, updates | Fence and lease; stopped work is given back; a lost run retries | Drain on update (claim nothing new, wait, restart). Mark sends before doing them; OpenClaw [does not retry a run that may have changed things](https://github.com/openclaw/openclaw/blob/main/docs/automation/cron-jobs/managing-jobs.md) |
| Backpressure | `max_parallel` 2; one writer per folder | Coalesce events with one key; cap queue length; rank person messages first |
| Budgets | Per task and its subtasks; hosted has 500k tokens a day; local has no daily cap; **a schedule's limits apply to each occurrence alone** | A local daily cap and a cap per schedule, checked at claim. Keep a reserve for the person's own messages |
| Provider down or limited | 4 tries with `retry-after` up to 60 s, then the run fails; retries at 5 min, 30 min, 2 h | See below |
| Database growth | No pruning or vacuum. Measured about 6 KB of event data and 7-8 KB of session file per small run | Prune events, blobs and session files of closed tasks after 30 days (proofs and wakes are kept by trigger); [DELETE does not shrink the file](https://www.sqlite.org/lang_vacuum.html), so set incremental auto-vacuum. OpenClaw keeps [run history 7 days, up to 2,000 rows a job](https://github.com/openclaw/openclaw/blob/main/docs/automation/cron-jobs/managing-jobs.md) |
| Memory | Not measured | Record the process size in health; soak test |

**Provider outage, reproduced with a fake clock and a failing model:** runs at 0, 5 min, 35 min and 2 h 35 min, then the task waits for the person ("Its last 3 runs changed nothing"), with 4 attempts used. One afternoon's outage parks every active task. Fix: class the error. Provider errors pause that provider (one probe on back-off), use no attempt and no no-progress count, and honour the reset time. Hermes [parks a job until the quota window opens](https://hermesagent.com/docs/user-guide/features/cron). An Anthropic [spend-cap 429 has no `retry-after` and will not clear by retrying](https://platform.claude.com/docs/en/api/rate-limits): tell the person. Fall back to another provider only if the task does not pin one.

## 5. A day in the life, in minutes

`core/clock.use()` already replaces the clock, and `Scripted` replaces the model, so this needs no network. New file `harness/bench/day.py`:

- A seeded script of 24 h: **matters** (a file or check flips, a reply arrives, a reminder falls due, a person message) and **does not** (touched file with same bytes, duplicate webhook, unrelated path, unchanged page, 304). Include two events inside a minute, one during a run, one while the harness is down, a dropped webhook, a 6 h provider outage and one `kill -9`.
- Step the clock a minute at a time and call `tick`; skip to the next due item when nothing is pending.
- Reference day: 10 ordinary tasks, 48 half-hourly checks of which 4 find a change, 20 chat messages.
- Designs: (A) today; (B) code gate; (C) gate plus cheap triage; (D) resident model supervisor, as the control.
- Report per design: model calls, input, cached and output tokens, cost from a price table, events that mattered and were missed, false wakes, median and worst delay, times the person was asked.
- Pass rule fixed first: no missed event, then fewest tokens. Token counts from a script compare designs only. Triage quality needs a separate labelled set of at least 200 events with a real model, budgeted and approved.

## Recommended design

```
events (timer, file, webhook, message) -> watcher: code only, dedupe, condition, budget
    unchanged -> log, 0 tokens
    clear rule -> handoff record -> worker (engine, fresh context)
    unclear -> cheap triage (no tools, no history) -> ignore with reason | worker
```

Ranked by tokens saved per unit of work, on the reference day (estimates from section 1; build size is my judgement):

| Rank | Build | Saves a day | Size |
|---|---|---|---|
| 1 | **Watch condition on a wake or schedule**: command, file hash or HTTP ETag; fire only on change; runs as the person's own, stored like a check (R3) | native 154k, Claude 660k, Codex 1M | small-medium |
| 2 | Run the task's checks before any timed or retry wake; if they pass, close it | a whole run each time it applies | small |
| 3 | Provider errors pause the provider and cost no attempt; local and per-schedule daily caps | unbounded waste, and stalled work | small |
| 4 | Trim the native prefix: no skill tools without skills, control tools only where usable, shorter `propose_next` | about 0.6-2.1k per run (99-357 a call) | small |
| 5 | Stall and repeat-call detector; retention | protects against the worst cases | medium |
| 6 | Cheap triage for events no rule can judge | only if such events exist | medium, needs a labelled set |

**Build first:** the benchmark (A as baseline), then 1, 2, 3.

**Do not build:** a resident LLM supervisor or model heartbeat; a second agent framework for the worker layer; semantic answer caches; tool search or code-execution MCP at our tool count; a local model or trained router; cache keep-warm; message-broker or workflow-engine dependencies.

**Acceptance tests** ("today" is measured or estimated above):

| # | Test, on the fake clock | Today | Must be |
|---|---|---|---|
| 1 | Idle hour, nothing due: model calls / tokens | 0 / 0 | stays 0 / 0 |
| 2 | Idle hour under the OS timer: engine probe rounds | 60 | 1 at most |
| 3 | 48 half-hourly checks, nothing changes: native tokens (Claude Code estimate) | about 168k (720k) | 0 |
| 4 | One `NEXT: 2 h` wake, condition unchanged: calls / tokens | 2 / 3,502 (then 4,488) | 0 / 0 |
| 5 | 20 events that matter among 200 that do not, incl. a dropped webhook and downtime | no watcher | 0 missed; 5% false wakes at most; webhook delay 2 min at most, dropped one by the next slow look |
| 6 | 6 h provider outage: tasks needing the person / attempts used | parked at 2 h 35 min / 4 | 0 / 1 at most; resumes within 15 min of recovery |
| 7 | Ordinary native run, same result: input tokens | 16,122 | 14,000 at most (12,000 stretch) |
| 8 | Fixed prefix per call, writing task | 1,557 | 1,200 at most |
| 9 | Daily cap of 100k against a runaway schedule | no local cap | stops within one run of the cap; person messages still answered |
| 10 | Engine emits nothing, or repeats one call | stops at 1,800 s or 60 turns | stopped within 600 s, or on the 5th identical call |
| 11 | `kill -9` mid-run | lease 90 s plus timer | resumes within 180 s; no send made twice |
| 12 | Reference day, total tokens: native / Claude Code | about 359k / 1.37M | 210k / 710k at most, 0 missed |

Caveats: the run in tests 7-8 is scripted, so a real model may take more calls; the Claude Code and Codex figures rest on small recorded fixtures, not on a run of this task; the chat share of test 12 assumes about 1.5k (native) and 7.5k (Claude Code) per message.
