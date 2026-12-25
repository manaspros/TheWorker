# A simulated day: what always-on work costs and misses

Purpose: a baseline before anything is changed, and the same day again after each change. The research
behind it is [harness-always-on.md](../../docs/research/harness-always-on.md).

`uv run python -m bench.day --name NAME` runs the day, stores `results/day-NAME.json` and prints all
stored days side by side. `--report` only prints. It takes a few minutes, uses no network and costs
nothing.

## What is real and what is not

**Real:** the loop of `worker up` (`tick.serve`), claims, leases, schedules, prompts, tool lists, the
built-in engine, its client for the Messages API with its retries, the file tools, the checks and the
database.

**Simulated:** the time, the model's server, and what happens outside. The loop skips forward whenever
nothing is left to do. The server plays a scripted worker that learns of an event only by reading files
with the real tools, so what no run looks at in time is really missed. An answer takes 6 seconds.

## The day

Monday, midnight to midnight, UTC, seed 1. The same mix is lived through twice.

| What | How much |
|---|---|
| Mailbox, every 30 minutes | 48 looks; its check says whether mail is open |
| Service status, every 30 minutes | 48 looks; its check always passes |
| Price page, every hour | 24 looks; its check always passes |
| Daily report | 1 |
| Tasks from the person | 10: six ordinary, one that gets it wrong twice, one with a question, one that needs the person's yes, and one that waits for a build. One of the six is cut off by the kill |
| Chat messages | 20 in two chats |
| Events that matter | 20: 10 mails, 5 price changes, 4 incidents, 1 finished build |
| Events that do not | 200: files saved again unchanged, a page on which only the time differs, newsletters, drafts |

Some events are placed on purpose: a mail while a run reads the mailbox, two within a minute, one while
the harness is down, and an incident that is over before the next look (`INC-2`). The person looks at
what waits for them at 9, 13, 17 and 21 o'clock.

- **Calm:** nothing goes wrong.
- **Rough:** an orderly restart at 04:00, the provider down from 11:00 to 14:00, a rate limit from
  16:00 to 16:20, and at 18:10 the process killed during a run and started again after ten minutes.

## How it is counted

- **Tokens, native:** the system text, tool list and messages of every request that was sent, at four
  bytes a token, as everywhere in the harness. The system text comes to 337 tokens and the tool list to
  1,163. The research counted 355 and 1,202 with a real tokenizer, for one tool more.
- **Tokens, Claude Code and Codex: estimates.** The same requests, each at 7,759 or 11,549 tokens, plus
  what the conversation grew by. These two numbers come from the few recorded runs in
  `tests/engines/fixtures`. Neither program was run for this.
- **Needless run:** the model was asked and there was nothing to do. A task's first run never counts as
  one.
- **Missed:** not acted on by midnight.

## Baseline: `today`

| Count | today, calm | today, rough |
| --- | ---: | ---: |
| Model calls | 365 | 211 |
| Requests that the provider refused | 0 | 117 |
| Input tokens, native | 597,772 | 348,619 |
| of these: system text and tool list | 513,486 | 294,286 |
| of these: in needless runs | 342,833 | 163,390 |
| Output tokens, native | 7,111 | 4,054 |
| Input tokens, Claude Code (estimate) | about 2,880,000 | about 1,670,000 |
| Input tokens, Codex (estimate) | about 4,260,000 | about 2,470,000 |
| Runs | 158 | 116 |
| Needless runs: nothing to do | 106 | 51 |
| Runs without any answer from the provider | 0 | 29 |
| Events that mattered | 20 | 20 |
| of these missed by midnight | 1 | 12 |
| Event to action, median of the others | 19.6 min | 20.4 min |
| Event to action, longest of the others | 50.6 min | 43.2 min |
| Tasks and answers from the person | 11 | 11 |
| Until a model works on it, longest | 0.0 min | 155.9 min |
| Chat messages | 20 | 20 |
| of these never answered | 0 | 6 |
| Until the reply starts, longest | 0.2 min | 1.1 min |
| Times something waited for the person | 2 | 2 |
| Tasks lost: open, with no next time | 0 | 0 |
| One-off tasks done, of 10 | 10 | 9 |
| Planned looks skipped | 0 | 62 |
| Standing jobs stuck at midnight | 0 | 3 |
| Engine probes | 308 | 307 |
| Database growth, KB | 972 | 648 |
| Session files, KB | 499 | 326 |
| Event rows | 2,177 | 1,480 |

Runs / needless / without an answer / input tokens, by kind of work:

| Work | today, calm | today, rough |
| --- | ---: | ---: |
| mailbox | 49 / 40 / 0 / 182,880 | 28 / 20 / 4 / 86,845 |
| price page | 24 / 19 / 0 / 98,985 | 15 / 9 / 4 / 44,669 |
| service status | 48 / 45 / 0 / 154,637 | 26 / 21 / 4 / 70,226 |
| daily report | 1 / 0 / 0 / 8,547 | 1 / 0 / 0 / 8,547 |
| chat | 20 / 0 / 0 / 32,589 | 20 / 0 / 6 / 19,377 |
| fix 1 | 1 / 0 / 0 / 11,222 | 1 / 0 / 0 / 11,222 |
| fix 2 | 1 / 0 / 0 / 11,247 | 1 / 0 / 0 / 11,247 |
| release after the build | 4 / 2 / 0 / 19,175 | 5 / 1 / 3 / 9,597 |
| fix 3, special | 3 / 0 / 0 / 16,177 | 3 / 0 / 0 / 16,177 |
| fix 4, special | 2 / 0 / 0 / 10,804 | 5 / 0 / 3 / 10,870 |
| fix 5 | 1 / 0 / 0 / 11,407 | 4 / 0 / 3 / 11,946 |
| draft | 1 / 0 / 0 / 5,126 | 1 / 0 / 0 / 5,126 |
| fix 6 | 1 / 0 / 0 / 11,637 | 1 / 0 / 0 / 11,637 |
| fix 7 | 1 / 0 / 0 / 11,657 | 3 / 0 / 2 / 12,023 |
| fix 8 | 1 / 0 / 0 / 11,682 | 2 / 0 / 0 / 19,110 |

Missed:

- today, calm: INC-2
- today, rough: INC-2, m-4, INC-3, p-3, build, m-8, p-4, m-5, m-9, p-5, INC-4, m-10

The four numbers in the second table are runs / needless runs / runs without an answer / input tokens.
"fix 3" is the one that gets it wrong twice, "fix 4" the one with the question, and "fix 8" the one that
is cut off. The code is commit `9bf5cb0`.

## What it shows

1. **On the calm day 106 of 158 runs had nothing to do.** They used 342,833 of 597,772 input tokens.
2. **System text and tool list are about 85% of the input**, because each short run sends them again.
3. **An outage of three hours ends the standing jobs for the day.** Runs fail at 0, 5, 35 and 155
   minutes, and the fourth failure plans the next try for 9:00 the next morning. Until then the open
   occurrence blocks its schedule: 62 looks were skipped, and 11 events were missed that the calm day
   caught. The jobs wait for a time, not for the person, so **nothing asks for the person's attention**. The research saw such tasks wait for the
   person instead. Since then a run that the provider refused no longer counts as one without progress.
4. **An event that is over between two looks is missed** also on the calm day. More looks would find it,
   but each costs a run.
5. The restart and the kill lost no task. The killed run was paid for and done again.
6. Six chat messages were sent during the outage. They got an error and no answer later.

## Limits

- One seed, one mix, a scripted worker. A real model may need more calls and can misread a page. Use the
  numbers to compare designs, not to predict a bill.
- The result of the outage depends on its length: one of under 2 h 35 min would have ended before the
  fourth try.
- Not covered: checks that start commands, git worktrees, subtasks, the OS timer (`worker tick` every
  minute), hosted mode, and webhooks, which do not exist yet.
- `propose_next` with `in_minutes` reads the computer's clock and not the harness's (`toolbox._when`), so
  the script gives a time instead.
- Cached tokens and money are not reported.

---

# Proposal: the "build first" list

Nothing here is built. It is meant to be decided on once, because a new schema version cannot open an
older database.

## 1. A watch: code looks, and an engine starts only on a change

A watch belongs to a repeating task or to a task that waits. There are four kinds of look:

| Look | A change is | Who may set it |
|---|---|---|
| `files`: patterns in the workspace, and optionally an expression for the lines that count | other bytes in these files or lines, never a file time | person; an engine for its own wait |
| `http`: an address, and optionally a path into its JSON | not a 304, and another body or value | person |
| `command`: a program without a shell | another exit code or output | person, on their own computer only |
| `checks`: the task's own checks | they do not pass | person |

Behaviour:

1. The schedule's rule says when to look. Each look is claimed with a lease and fence like any work, but
   makes no run, no occurrence and no event. The pending wake is **moved**, not replaced, so that a look
   every minute adds no rows.
2. No change: nothing else happens. A change: the occurrence is made as today. The reason given to the
   engine names the files or the address that changed, as data and not as instructions.
3. The hash is taken **before** the work starts and becomes the known one only when that occurrence is
   done. So a change during the run, or a run that failed, is found by the next look.
4. The first look always starts the work. After 24 hours without a start it starts once anyway, in case
   the look misses something. The person can change this or switch it off.
5. A look that fails is neither "changed" nor "unchanged". It is tried again at the next time. After an
   hour of failures the person is told once, and the looking goes on.
6. A waiting task gets the same: `propose_next` may name files of the workspace. The harness looks at them
   every minute and starts the task on a change, or at the proposed time at the latest.

For this day: the mailbox would use `checks`, the status page `files`, and the price page `files` with an
expression for its price lines. Without one, the 40 saves that change only the time would wake it. At most
the 342,833 tokens of needless runs can be saved this way.

## 2. Checks before a timed or a retry wake

When a `retry`, `proposed` or `check_back` wake is due and the task has run before, its checks run first,
in the same claim.

- They pass and had failed before: the task is done, without an engine.
- They pass and had already passed before the first run, as for a refactor: this says nothing, so the
  engine starts.
- They fail: the engine starts at once, with the fresh results in its prompt.
- Only a person can decide, or the checks could not run: as today.

No schema is needed.

## 3. A pause while a provider is down

- Engines say why they stopped, not only in words: `down`, `limited`, `money` (no credit, or a spending
  cap) or `key`, and until when if the provider said so.
- Such a run pauses that engine for all tasks. If it got no answer at all, it uses no attempt and no
  no-progress count. One that got some answers counts as an attempt, so that it stays bounded.
- `down` and `limited`: **one** task tries again after 1, 2, 5 and 10 minutes and then every 15, or at the
  time the provider named. The others wait for the engine and start when that try succeeds.
- `money` and `key`: the person is told at once. It is tried again once an hour, or when they say so.
- A task with engine `auto` may use another engine meanwhile. One with a named engine waits.
- A chat message is always tried, and a success ends the pause. After 30 minutes of pause the person is
  told once.

On this day the standing jobs would go on within 15 minutes of 14:00.

## 4. Caps for a day

- **For everything on this computer:** `day_tokens` and `day_microusd`, with a part kept for the person
  (20% by default). Schedules, retries and proposed times stop at 80%. Chat, and a task that the person
  has just made, woken or answered, may use the rest.
- **For a schedule:** the same two limits over all its occurrences of a day. Today a schedule's limits
  apply to each occurrence alone.
- Checked when work is claimed. What is reached stops new runs, not those already working, so the
  overshoot is at most one run for each run at work.
- A day is the schedule's day in its own time zone, and the computer's for the cap over everything. Work
  that is held waits until the next midnight, and the person is told once.
- Looks and checks cost no tokens and go on.

## The schema

```sql
CREATE TABLE watches (
  task_id TEXT PRIMARY KEY REFERENCES tasks(id),
  look TEXT NOT NULL,                       -- types.Look
  set_by TEXT NOT NULL CHECK (set_by IN ('person','engine')),
  every_s INTEGER CHECK (every_s >= 60),    -- for a wait; a schedule looks at its rule's times
  until TEXT,                               -- for a wait: start then in any case
  full_every_s INTEGER DEFAULT 86400 CHECK (full_every_s >= 3600), -- NULL: only on a change
  seen TEXT,                                -- hash from which the last finished work started
  taken TEXT,                               -- hash from which the open work started
  started_at TEXT,
  looked_at TEXT,
  looks INTEGER NOT NULL DEFAULT 0,
  failing_since TEXT,
  problem TEXT
) STRICT;

CREATE TABLE engine_pauses (
  engine TEXT PRIMARY KEY,
  why TEXT NOT NULL CHECK (why IN ('down','limited','money','key')),
  detail TEXT NOT NULL,
  since TEXT NOT NULL,
  probe_at TEXT NOT NULL,                   -- moved forward in the claim, so only one task tries
  tries INTEGER NOT NULL DEFAULT 0,
  told_at TEXT
) STRICT;

CREATE INDEX runs_started ON runs(started_at);  -- for the sums of a day
-- tasks.waiting_kind: add 'engine'
```

The caps need no table. Those of a schedule are two new fields in `tasks.limits`, and those of the
computer are rows in `settings`.

In `types.py`: `Look` (`FilesLook | HttpLook | CommandLook | ChecksLook`), `Limits.day_tokens` and
`Limits.day_microusd`, `Finished.stopped: Literal["down","limited","money","key"] | None` and
`Finished.retry_at: datetime | None`, and `"engine"` in `WaitingKind`.

## To decide

1. **Runs whose tokens are unknown, under a day's cap.** They are not zero. Either all timed work stops
   for that day, or such a run is charged with the largest measured run of its engine and shown as an
   assumption. I suggest the second: one cancelled run should not stop a day.
2. **The default cap.** I suggest none, and a line in `worker doctor` with what the last seven days used.
3. **May an engine set a `files` watch for its own wait?** I suggest yes: it can only start its own task,
   only for files it can read already, and never later than without it.

## How to accept it

Run this day again under a new name.

- **Calm:** no missed event, not even `INC-2`, once the status page is looked at every minute. At most 5%
  needless runs.
- **Rough:** only `INC-3` may be missed. It is over before the provider is back, so no model could read
  the page in time. No standing job is stuck at midnight, and every task is tried within 15 minutes of
  the provider's return.
- The day has no runaway schedule, so the caps need a test of their own.
