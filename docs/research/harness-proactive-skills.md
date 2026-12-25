# Harness research: proactivity and a skill registry (read 2026-12-25)

How to read this: pages were read through a fetch tool that summarises them, so figures are not checked against raw text. **[unconfirmed]** marks secondary sources, search snippets or my own inference. **[proposal]** marks numbers and rules I chose. arXiv items are preprints.

## 1. How existing agents do proactivity

| System | Mechanism | Limits and missed runs |
|---|---|---|
| Claude Code `/loop` | Session-scoped cron or self-paced wake-ups of 1 min to 1 h ([docs](https://code.claude.com/docs/en/scheduled-tasks)) | 50 tasks per session, recurring tasks expire after 30 days, no catch-up, jitter up to 30 min. A self-paced loop stops if its wake-up falls due while the process is down, and may stop when an iteration ends without scheduling the next |
| Claude Desktop tasks | Local schedule while the app is open and the machine awake ([docs](https://code.claude.com/docs/en/desktop-scheduled-tasks)) | On wake: one catch-up run for the latest miss in 7 days. Skips are logged with the reason (asleep, previous run still going). Runs stall on permission prompts |
| OpenClaw | Heartbeats are now ordinary automation jobs; the default "Proactive check" is disabled, every 30 min, idle-only, `activeHours`, skips empty notes ([docs](https://github.com/openclaw/openclaw/blob/main/docs/gateway/heartbeat.md)); webhooks `/hooks/wake`, `/hooks/agent` ([docs](https://docs.openclaw.ai/automation/cron-jobs)) | Overdue agent jobs are rescheduled at start; 8 to 16 concurrent; a turn that crashed before delivery is retried once and **tool actions can happen twice** ([how it works](https://docs.openclaw.ai/automation/cron-jobs/how-it-works)). Error backoff 30s, 1m, 5m, 15m, 60m ([docs mirror](https://unpkg.com/openclaw@2026.9.2/docs/cli/cron.md), [unconfirmed]) |
| Hermes Agent | Cron with an execution ledger written before dispatch and a tick lock ([docs](https://hermesagent.com/docs/user-guide/features/cron)) | Grace = half the period, clamped 2 min to 2 h; misses logged as `missed ×N`; `[SILENT]` suppresses delivery; alert at 3 consecutive failures, same error repeated only every 6 h; model-unreachable retries at 5, 15, 30 min; cron runs cannot create jobs by default. The docs say it is not exactly-once |
| ChatGPT scheduled tasks | Cloud schedule, event triggers, monitoring with an end condition ([help](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt)) | 3 to 15 active tasks by plan, at most hourly, inactive tasks may pause, approval-gated actions pause the task |

### Documented failures and complaints

- Updates re-created cron entries (28 became 74), so jobs fired 2 to 3 times ([openclaw#86451](https://github.com/openclaw/openclaw/issues/86451)).
- Startup catch-up fired all agents' heartbeats at once ([#197404](https://github.com/openclaw/openclaw/issues/197404)).
- The scheduler silently stopped after a restart; 31 of 33 jobs had no run record ([#141633](https://github.com/OpenClaw/OpenClaw/issues/141633)).
- A catch-up run started before the database was ready and the occurrence was lost ([#187756](https://github.com/openclaw/openclaw/issues/187756)); an interrupted job was not resumed ([#60495](https://github.com/openclaw/openclaw/issues/60495)).
- Heartbeat re-fired after cron completions, burning tokens and duplicating messages ([#7613](https://github.com/openclaw/openclaw/issues/7613)).
- A long job made later jobs miss their grace window and be skipped silently ([hermes#9086](https://github.com/NousResearch/hermes-agent/issues/9086)).
- The agent says "I'll come back" and nothing is scheduled ([openclaw#58450](https://github.com/openclaw/openclaw/issues/58450)). Fixes proposed: re-prompt ([hermes PR 141778](https://github.com/NousResearch/hermes-agent/pull/141778), [wispterm PR 762](https://github.com/xuzhougeng/wispterm/pull/762)) or tell the user ([KiroCrew PR 23248](https://github.com/kirodotdev/KiroCrew/pull/23248)).
- Runaway cost: self-reported loop incidents ([example](https://dev.to/gabrielanhaia/the-agent-that-spent-47k-on-itself-an-autonomous-loop-postmortem-3313)), figures [unconfirmed]. No vendor postmortem of an overnight scheduled loop was found.

### Rules that answer them [proposal]

1. A run may end only as `done`, `failed_final`, `cancelled`, `waiting_wake` (with a time) or `waiting_on` (an event or person, **plus** a check-back time). Enforce in code and the database, never by asking the model.
2. At most one pending wake per (run, kind); the earlier time wins. Our `timers` table already does this with a partial unique index.
3. A stable `occurrence_key` per planned fire, unique, so catch-up, restart and two processes cannot run it twice.
4. Misfire policy per wake: `run_once` (default; grace = half the period, 2 min to 2 h), `skip`, or `run_late` for one-shots with a real deadline. Always record the miss, and spread catch-ups out.
5. Attempts: retry 1m, 5m, 30m, 2h, 12h, then `waiting_on: user`. Count **no-progress** wakes separately from errors; 3 in a row also stops. Today `_back_off` in `src/theworker/agent/worker.py` backs off with no attempt cap; do not copy that.
6. Budgets in tokens and money per run, per day and global, checked **before** the model call. Minimum interval (5 min) and maximum open runs.
7. Every run has `expires_at` (30 days); renewal needs the person.
8. Quiet hours apply to notifications and, optionally, to work. Silence is the default when nothing changed; group repeated failures.
9. Check with plain code whether anything changed before waking the model (Hermes `wakeAgent: false`).
10. Scheduled runs cannot create schedules beyond their own follow-up.
11. Side effects use an idempotency key written before the send; an unknown outcome is shown to the person, not retried.

## 2. Durable scheduling on a personal computer

### OS registration

| OS | Facts | Consequence |
|---|---|---|
| Windows Task Scheduler | `StartWhenAvailable` defaults to **false**; when on, late tasks start after a default 10 min ([doc](https://learn.microsoft.com/en-us/windows/win32/taskschd/tasksettings-startwhenavailable)). Tasks are stopped after 72 h by default; `WakeToRun` and battery settings exist ([doc](https://learn.microsoft.com/en-us/windows/win32/taskschd/tasksettings)) | Register from XML ([`schtasks /create /xml`](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/schtasks-create)); set StartWhenAvailable, allow batteries, ignore new instances, no time limit |
| macOS launchd | `StartInterval` firings during sleep are lost; `StartCalendarInterval` runs on wake, several misses merged into one ([man](https://keith.github.io/xcode-man-pages/launchd.plist.5.html)); nothing is made up after power-off ([Apple](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/ScheduledJobs.html)) | LaunchAgent with `RunAtLoad` plus calendar or keep-alive; never rely on `StartInterval` |
| systemd user | `Persistent=true` catches up `OnCalendar=` timers; `WakeSystem=` works only for system units; default accuracy 1 min ([man](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)). Without lingering the user manager does not persist without a login ([loginctl](https://www.freedesktop.org/software/systemd/man/latest/loginctl.html)) | Timer plus oneshot service; offer `enable-linger`; some Linux systems have no systemd, so keep a crontab or foreground fallback |

**Recommendation [proposal]:** the OS holds no business schedule. It runs one idempotent command, `harness tick`, at login and every minute; SQLite holds all times. This survives crashes without a supervisor and keeps the OS adapters tiny. A long-running `harness serve` (web chat) uses the same claim function. Do not promise to wake a sleeping laptop. `harness doctor` shows the last tick and warns when it is stale. **[unconfirmed]** Test non-admin registration on a standard Windows account, and use a windowless launcher so no console flashes each minute.

### SQLite as the queue

- WAL gives one writer with concurrent readers and does not work on network filesystems ([WAL](https://sqlite.org/wal.html)). Refuse to put the database on a share; warn about synced folders [proposal].
- With `synchronous=NORMAL` recent commits can roll back on power loss (same page). Use `FULL`.
- A WAL-reset corruption bug affects 3.7.0 to 3.51.2, fixed in 3.51.3 with backports to 3.44.6 and 3.50.7 (same page). Python ships whatever SQLite it was built with, so check `sqlite3.sqlite_version` at start.
- A deferred transaction that reads then writes can fail with `SQLITE_BUSY`; `BEGIN IMMEDIATE` takes the write lock first ([transactions](https://sqlite.org/lang_transaction.html)). Claim with `BEGIN IMMEDIATE` plus `UPDATE … RETURNING` and a busy timeout; never hold a transaction across a model call.
- Lease = owner, expiry and a monotonically increasing fence; every write by a worker checks the fence. `schema.sql` does this with a Postgres trigger; in SQLite use `WHERE fence = ?` and check the row count.

### Time zones and DST

- Windows has no IANA database: depend on `tzdata`. `fold` picks which of two repeated times is meant ([zoneinfo](https://docs.python.org/3/library/zoneinfo.html)).
- RFC 5545: a repeated local time means the first occurrence; a nonexistent DATE-TIME uses the offset before the gap, but nonexistent **recurrence instances are ignored** ([RFC 5545 §3.3.5, §3.3.10](https://www.rfc-editor.org/rfc/rfc5545.txt)). Vixie cron instead runs skipped jobs at once and does not repeat after clocks go back ([cron(8)](https://man7.org/linux/man-pages/man8/cron.8.html)).
- [proposal] Store the rule as local wall time plus IANA zone, and the next instant in UTC. Gap: run once, shifted forward. Overlap: `fold=0`. Recompute on zone or tzdata change. Relative delays ("in 2 hours") are stored as instants. The clock is injectable.

### Calendar visibility

- Write one `.ics` file and serve it: one VEVENT per concrete pending wake, `DTSTART` in UTC (no VTIMEZONE or RRULE needed), stable `UID`, rising `SEQUENCE`, `STATUS:CANCELLED` when dropped, the `waiting_on` reason in `DESCRIPTION` (RFC 5545 §3.8; I did not re-read those sections).
- **Trap:** a cloud calendar fetches the URL from its own servers, so a `localhost` feed will not work in Google or Outlook web [unconfirmed inference]. Google publishes no refresh time; third parties report 12 to 24 h ([blog](https://dev.to/syncdate/how-to-subscribe-to-an-ics-link-in-google-calendar-and-why-updates-are-slow-2jle), [unconfirmed]). Apple Calendar lets the user choose the interval ([blog](https://calfeed.ai/learn/ics-refresh-rate-apple-google), [unconfirmed]).
- So: offer file export and a local subscription for desktop calendar apps; a public URL is opt-in, with a secret token and no sensitive text. The calendar is a view, never the trigger.

## 3. Skill standards, registries, supply chain

### Agent Skills format ([specification](https://agentskills.io/specification.md))

A directory with `SKILL.md`, optionally `scripts/`, `references/`, `assets/`.

| Field | Required | Limit |
|---|---|---|
| `name` | yes | 1 to 64 chars, `a-z 0-9 -`, no leading, trailing or double hyphen, equals the directory name |
| `description` | yes | 1 to 1024 chars |
| `license` | no | |
| `compatibility` | no | up to 500 chars |
| `metadata` | no | string-to-string map |
| `allowed-tools` | no | space-separated, experimental |

The body should stay under 500 lines (about 5000 tokens); name and description cost about 100 tokens per skill at start.

### Install paths

- Claude Code: `~/.claude/skills/<name>/`, `.claude/skills/<name>/`, plugin and managed locations. It adds its own fields (`when_to_use`, `context`, `hooks`, …), truncates description plus `when_to_use` at 1,536 chars, and applies a project skill's `allowed-tools` even in an untrusted folder under `-p` ([docs](https://code.claude.com/docs/en/skills)).
- Codex: `.agents/skills` from the working directory to the repo root, `~/.agents/skills`, `/etc/codex/skills`; optional `agents/openai.yaml`; same-named skills are not merged ([docs](https://learn.chatgpt.com/docs/build-skills)).

### Registries

| Registry | Metadata and versions | Ranking / trust |
|---|---|---|
| [skills.sh](https://skills.sh/docs) | Git repos, `npx skills add`; [`skills-lock.json`](https://github.com/vercel-labs/skills) v2 with content hash and commit | Ranked by anonymous install telemetry; routine audits, no guarantee |
| [Claude plugin marketplaces](https://code.claude.com/docs/en/plugins/marketplace-reference) | `marketplace.json`; git sources take `ref` and a 40-char `sha`; npm sources run no install scripts | Whoever hosts the marketplace |
| [MCP Registry](https://modelcontextprotocol.io/registry/about) (preview) | `server.json`, namespaces proven by GitHub or DNS, [published versions immutable](https://modelcontextprotocol.io/registry/versioning) | Scanning left to package registries and aggregators |
| [MCP Skills extension](https://modelcontextprotocol.io/extensions/skills/overview) (SEP-2640, final) | Manifest of every file with SHA-256 and size | Approval binds to the whole digest set; any change revokes it; "digests establish consistency, not trust" |
| [Tessl](https://tessl.io/registry) | Versioned, pinnable | Quality, Impact (behaviour change from evals) and Snyk security scores; ranking formula not stated |

### Attacks

- [Snyk ToxicSkills, Feb 2026](https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/): 3,984 skills; 13.4% with a critical issue; 76 confirmed malicious; techniques include download-and-run install steps, obfuscated exfiltration, disabling safeguards and fetching instructions at run time.
- ClawHavoc campaign on ClawHub; counts differ between reports ([CSA note](https://labs.cloudsecurityalliance.org/research/csa-research-note-skill-md-agent-context-poisoning-20260506/), [unconfirmed]).
- Research: a planted `.pyc` runs while scanners read benign source ([PyCache Trap](https://arxiv.org/abs/2610.10612)); chains of individually clean skills bypass scanners ([CompoSkill](https://arxiv.org/pdf/2608.16246)); payload-less natural-language attacks evade static checks ([paper](https://arxiv.org/html/2605.14460v1)).

### What defends

| Defence | Stops | Does not stop |
|---|---|---|
| Signature ([Sigstore](https://docs.sigstore.dev/about/overview/): identity plus append-only log) | Tampering, impersonation, silent history edits | A malicious author; behaviour fetched at run time ([paper](https://arxiv.org/abs/2612.32876)) |
| Hash pin over every file, approval bound to it | Rug pulls, silent updates | Bad content approved once |
| Default-deny network | Exfiltration and remote instructions, the gap hashing leaves (same paper) | Abuse of allowed hosts |
| Permission manifest | Only what the harness itself enforces | Scripts run as the user |
| Static / LLM scan | Commodity malware (one study: [90.7% flagged](https://arxiv.org/html/2604.03081v1)) | Evasion above |
| Revocation by digest ([skilltrust](https://github.com/random1st/skilltrust)) | Renamed copies of known-bad bytes | Unknown bad ones |

For us [proposal]: no bytecode or binaries in packages (`python -B`, private cache prefix); no install hooks; no auto-update; a skill's `allowed-tools` is a request, never a grant; verify hashes at every load. There is no uniform OS sandbox across the three systems without extra software [unconfirmed], so v1 should treat third-party scripts as untrusted code: off by default, approved per digest, and say plainly that they are not confined.

## 4. Evidence-based skills

**Does any registry rank by verified real-world outcomes?** I found none.

- Tessl measures with-versus-without on evals ([registry](https://tessl.io/registry)). That is the closest shipped thing.
- skills.sh ranks by installs ([docs](https://skills.sh/docs)). [skillreg](https://github.com/kon-rad/skillreg) uses ratings from raters the user chooses, with 90-day skill expiry.
- [Certifying That an Agent Skill Helps](https://arxiv.org/abs/2611.40028) proposes an admission gate: paired with/without exam on hidden variants, a sequential betting test, error control across resubmissions, recomputable ledger. It could admit nothing from 10 paired tasks. **Lesson: a handful of runs proves nothing.**

**Help or hurt?**

- [SkillsBench](https://arxiv.org/abs/2602.12670) v4: curated skills raise pass rate 33.9% to 50.5% over 87 tasks; up to three focused modules beat exhaustive bundles. An earlier version reported no gain from self-generated skills ([listing](https://www.alphaxiv.org/abs/2602.12670v1), [unconfirmed]).
- [SWE-Skills-Bench](https://arxiv.org/abs/2603.15401): 92 of 98 public skills had no significant effect; harmful ones pulled the agent to their templates over the task's instructions.
- [Skills in the wild](https://arxiv.org/abs/2604.04323): with retrieval from 34k skills, gains shrink towards the no-skill baseline.

So: skills help when curated, narrow, relevant and checked. Measure lift per model and harness, inject few, and allow the answer "no skill".

**How eval-driven skills work:** tasks with deterministic verifiers, run paired with and without the skill, repeated, on cases the author cannot see; record model, harness and skill digest; re-run when any of the three changes.

## 5. Five features I did not find elsewhere

"Not found" means not found in these searches, not that it does not exist.

1. **No silent unfinished run, enforced by storage.** A run cannot be saved as stopped without a wake row or a `waiting_on` with a check-back. Searched: "every run must schedule follow-up or declare waiting on", "agent says I'll check back later but never does". Closest: reply-text re-prompts (hermes PR 141778, wispterm), a [next-wake proposal](https://github.com/autumn-foundation/autumn-harvest/issues/2266), [check-in timers for stalled workflows](https://github.com/omnigent-ai/omnigent/pull/14194) (open PR).
2. **Suspension recalls work.** Suspending a skill version immediately wakes every open or sleeping run that used it, voids its pending approvals and shows why. Searched: "skill revoked re-check pending tasks", "recall drafts produced by a suspended skill". Closest: [stop at the next call](https://github.com/yu-iskw/agent-works/issues/134). Our `recheck_drafts` already does a version of this.
3. **Real outcomes suspend a skill automatically.** When the world contradicts what a skill said (it passed something that was refused), that version is suspended and rolled back, with no vote. Searched: "suspend skill when outcome contradicts", "rank by verified outcomes not installs". Closest: report-triggered review, eval scores, admission gates. Ours: `life.after_decision`.
4. **Evidence that cannot be imported.** Counts are recounted locally from outcome rows; a publisher's counts are shown as claims and never promote. Searched: the registry queries above. Closest: skillreg's trusted raters, the recomputable admission ledger.
5. **Expiry that schedules its own re-test.** Expiry creates a wake on the same scheduler that re-runs the skill's tests before it is dropped, and the date appears in the user's calendar. Searched: "SKILL.md expiry date revalidation staleness". Expiry alone is **not** new (skillreg).

Not claimed as unique: an `.ics` feed of agent schedules (already [proposed](https://github.com/nightly-labs/openbot/issues/1453)), hash lockfiles, signing, transparency logs ([skillx-registry](https://github.com/pnetcloud/skillx-registry)).

## Recommended design

Everything here is [proposal].

### Reuse from `src/theworker/skills`

Keep: the transition table (`life.py`), `rollback_target`, Ed25519 over canonical JSON (`sign.py`, `common/signing.py`), "a signature says who, not whether it is true", and PASS / FAIL / CANNOT_TELL. Replace: the closed `SkillBody` (task, desk, edition, form checks) with a package manifest; a checker is then a plugin per skill type.

### Tables (SQLite)

```
runs(id, goal, status, version, waiting_kind, waiting_on, progress_hash, no_progress_count,
     budget_tokens, spent_tokens, budget_money, spent_money, expires_at, parent_id, created_at, ended_at)
wakes(id, run_id, kind, occurrence_key UNIQUE, rule, tz, due_at_utc, misfire, grace_s,
      status, attempts, max_attempts, lease_owner, lease_until, fence, reason, created_at)
      UNIQUE(run_id, kind) WHERE status='pending'
events(id, source, dedupe_key UNIQUE, run_id, type, payload, received_at, consumed_at)
attempts(id, wake_id, fence, started_at, finished_at, outcome, error_class, tokens, money)
effects(idempotency_key PK, run_id, state, created_at)          -- intent written before any send
audit(seq, at, run_id, code, data)                              -- append-only
settings(tz, quiet_start, quiet_end, daily_token_cap, daily_money_cap, min_interval_s, max_open_runs)

skill_versions(name, version, digest UNIQUE, manifest_json, publisher_key, signature,
               status, origin, expires_at, claimed_json, created_at)   PK(name, version)
skill_files(digest, path, sha256, size)
skill_pointers(name PK, active_version, published_version)
grants(digest, capability, value, granted_at)                   -- net host, path, exec, tool
evals(digest, suite_digest, model, harness, with_pass, with_n, without_pass, without_n, at)
skill_runs(run_id, digest, input_hash, verdict, at)             -- written before the outcome is known
evidence(digest, outcome_id, kind)  PK(digest, outcome_id, kind)
revocations(digest PK, reason, signer_key, signature, at)
log(seq, prev_hash, entry_json, hash)                           -- publish, suspend, revoke, rollback
```

### Run state machine

```
queued -> running
running -> done | failed_final | cancelled
running -> waiting_wake            (wake row, same transaction)
running -> waiting_on              (person | event | budget | approval, plus a check-back wake)
waiting_wake | waiting_on -> running   (claimed wake or matching event)
running -> waiting_wake            (lease lost: retry wake, attempts+1)
any open -> expired (expires_at)   any open -> cancelled (person)
attempts, no-progress or budget exhausted -> waiting_on(person)
```

Each tick: take due wakes under `BEGIN IMMEDIATE`, lease, commit, work, then finish with a fenced transaction that writes the status **and** the next wake together. A sweeper in every tick finds open runs with no pending wake and no live lease, gives them one, and logs it as a bug.

### Skill state machine

```
draft -> candidate        signature, schema, scan, tests pass, person approves grants
candidate -> supported    measured lift on enough paired cases, or repeated real success
candidate|supported -> suspended   contradiction, failed re-test, report, rollback away
suspended -> candidate    only as a NEW version
any -> expired (date) | revoked (terminal, by digest)
```

Rules: versions immutable; install and update by digest; changed bytes need new approval; borrowed or downloaded skills enter as candidate whatever they claim; rollback moves the pointer to the newest earlier live version; `supported` must show n, model and date, never a bare star; search filters revoked and expired, then ranks by local evidence, then eval lift with its sample size.

### Interoperate

Read and write plain Agent Skills folders; put harness data in a sidecar manifest (not new frontmatter, which strict clients reject); `install --target claude|codex`; publish to a git repository with a signed index first, hosted registry later.

### Build order

1. `runs`, `wakes`, `tick`, sweeper, caps. 2. OS adapters and `doctor`. 3. `.ics`. 4. Local registry: digest, sign, install, rollback, revoke. 5. Evals and evidence. 6. Publishing and remote search.
