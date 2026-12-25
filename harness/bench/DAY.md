# A simulated day: what always-on work costs and misses

Purpose: a baseline (`today`), and the same day again with the always-on design (`watched`). The rules of
that design are in [ALWAYS-ON.md](../docs/ALWAYS-ON.md), the research behind it in
[harness-always-on.md](../../docs/research/harness-always-on.md).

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
| Mailbox, every 30 minutes | 48 looks; its check says whether mail is open. `watched`: code runs that check |
| Service status, every 30 minutes | 48 looks; its check always passes. `watched`: code looks at the file **every minute** |
| Price page, every hour | 24 looks; its check always passes. `watched`: code compares the lines with prices |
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
  1,131 for `today` and 1,484 for `watched`. The research counted 355 and 1,202 with a real tokenizer, for
  one tool more.
- **Tokens, Claude Code and Codex: estimates.** The same requests, each at 7,759 or 11,549 tokens, plus
  what the conversation grew by. These two numbers come from the few recorded runs in
  `tests/engines/fixtures`. Neither program was run for this.
- **Needless run:** the model was asked and there was nothing to do. A task's first run never counts as
  one.
- **Missed:** not acted on by midnight.

## The counts

| Count | today, calm | today, rough | watched, calm | watched, rough |
| --- | ---: | ---: | ---: | ---: |
| Model calls | 365 | 211 | 168 | 166 |
| Requests that the provider refused | 0 | 117 | 0 | 78 |
| Input tokens, native | 597,772 | 348,619 | 333,350 | 334,836 |
| of these: system text and tool list | 513,486 | 294,286 | 275,248 | 277,506 |
| of these: in needless runs | 342,833 | 163,390 | 27,359 | 31,196 |
| Output tokens, native | 7,111 | 4,054 | 4,617 | 4,459 |
| Input tokens, Claude Code (estimate) | about 2,880,000 | about 1,670,000 | about 1,340,000 | about 1,320,000 |
| Input tokens, Codex (estimate) | about 4,260,000 | about 2,470,000 | about 1,970,000 | about 1,950,000 |
| Runs | 158 | 116 | 60 | 77 |
| Needless runs: nothing to do | 106 | 51 | 7 | 8 |
| Runs without any answer from the provider | 0 | 29 | 0 | 20 |
| Events that mattered | 20 | 20 | 20 | 20 |
| of these missed by midnight | 1 | 12 | 0 | 1 |
| Event to action, median of the others | 19.6 min | 20.4 min | 13.6 min | 18.3 min |
| Event to action, longest of the others | 50.6 min | 43.2 min | 43.2 min | 105.7 min |
| Tasks and answers from the person | 11 | 11 | 11 | 11 |
| Until a model works on it, longest | 0.0 min | 155.9 min | 0.0 min | 152.5 min |
| Chat messages | 20 | 20 | 20 | 20 |
| of these never answered | 0 | 6 | 0 | 0 |
| of these answered later, by itself | 0 | 0 | 0 | 6 |
| Until the reply starts, longest | 0.2 min | 1.1 min | 0.2 min | 168.5 min |
| Times something waited for the person | 2 | 2 | 2 | 2 |
| Tasks lost: open, with no next time | 0 | 0 | 0 | 0 |
| One-off tasks done, of 10 | 10 | 9 | 10 | 10 |
| Planned looks skipped | 0 | 62 | 0 | 2 |
| Standing jobs stuck at midnight | 0 | 3 | 0 | 0 |
| Engine probes | 308 | 307 | 308 | 312 |
| Database growth, KB | 972 | 648 | 368 | 420 |
| Session files, KB | 499 | 326 | 208 | 232 |
| Event rows | 2,177 | 1,480 | 828 | 948 |

Runs / needless / without an answer / input tokens, by kind of work:

| Work | today, calm | today, rough | watched, calm | watched, rough |
| --- | ---: | ---: | ---: | ---: |
| mailbox | 49 / 40 / 0 / 182,880 | 28 / 20 / 4 / 86,845 | 10 / 1 / 0 / 75,631 | 12 / 1 / 2 / 75,911 |
| price page | 24 / 19 / 0 / 98,985 | 15 / 9 / 4 / 44,669 | 6 / 1 / 0 / 39,753 | 6 / 1 / 0 / 39,753 |
| service status | 48 / 45 / 0 / 154,637 | 26 / 21 / 4 / 70,226 | 9 / 5 / 0 / 42,515 | 11 / 6 / 2 / 40,515 |
| daily report | 1 / 0 / 0 / 8,547 | 1 / 0 / 0 / 8,547 | 1 / 0 / 0 / 10,312 | 1 / 0 / 0 / 10,312 |
| chat | 20 / 0 / 0 / 32,589 | 20 / 0 / 6 / 19,377 | 20 / 0 / 0 / 33,421 | 25 / 0 / 9 / 27,158 |
| fix 1 | 1 / 0 / 0 / 11,222 | 1 / 0 / 0 / 11,222 | 1 / 0 / 0 / 13,340 | 1 / 0 / 0 / 13,340 |
| fix 2 | 1 / 0 / 0 / 11,247 | 1 / 0 / 0 / 11,247 | 1 / 0 / 0 / 13,365 | 1 / 0 / 0 / 13,365 |
| release after the build | 4 / 2 / 0 / 19,175 | 5 / 1 / 3 / 9,597 | 2 / 0 / 0 / 11,697 | 2 / 0 / 0 / 11,697 |
| fix 3, special | 3 / 0 / 0 / 16,177 | 3 / 0 / 0 / 16,177 | 3 / 0 / 0 / 19,354 | 3 / 0 / 0 / 19,354 |
| fix 4, special | 2 / 0 / 0 / 10,804 | 5 / 0 / 3 / 10,870 | 2 / 0 / 0 / 12,922 | 3 / 0 / 1 / 12,922 |
| fix 5 | 1 / 0 / 0 / 11,407 | 4 / 0 / 3 / 11,946 | 1 / 0 / 0 / 13,525 | 7 / 0 / 6 / 13,932 |
| draft | 1 / 0 / 0 / 5,126 | 1 / 0 / 0 / 5,126 | 1 / 0 / 0 / 6,185 | 1 / 0 / 0 / 6,185 |
| fix 6 | 1 / 0 / 0 / 11,637 | 1 / 0 / 0 / 11,637 | 1 / 0 / 0 / 13,755 | 1 / 0 / 0 / 13,755 |
| fix 7 | 1 / 0 / 0 / 11,657 | 3 / 0 / 2 / 12,023 | 1 / 0 / 0 / 13,775 | 1 / 0 / 0 / 13,775 |
| fix 8 | 1 / 0 / 0 / 11,682 | 2 / 0 / 0 / 19,110 | 1 / 0 / 0 / 13,800 | 2 / 0 / 0 / 22,862 |

Missed:

- today, calm: INC-2
- today, rough: INC-2, m-4, INC-3, p-3, build, m-8, p-4, m-5, m-9, p-5, INC-4, m-10
- watched, calm: nothing
- watched, rough: INC-3

The four numbers in the second table are runs / needless runs / runs without an answer / input tokens.
"fix 3" is the one that gets it wrong twice, "fix 4" the one with the question, and "fix 8" the one that
is cut off. `today` is commit `9bf5cb0`.
`watched` ran in the working tree above `6ae08ef`, which held work of others too, so no commit gives exactly
this code.

## What `today` showed

1. On the calm day 106 of 158 runs had nothing to do. They used 342,833 of 597,772 input tokens.
2. System text and tool list are about 85% of the input, because each short run sends them again.
3. An outage of three hours ended the standing jobs for the day, and nothing asked for the person's
   attention. 62 looks were skipped, and 11 events were missed that the calm day caught.
4. An event that is over between two looks (`INC-2`) is missed also on the calm day.
5. The restart and the kill lost no task. The killed run was paid for and done again.

## What changed with `watched`

- **Calm:** 365 to 168 model calls, 597,772 to 333,350 input tokens, 106 to 7 needless runs. Missed events: 1
  to 0. `INC-2` is found because the status page is looked at every minute, which costs no tokens. The build is
  acted on after 37 seconds and not 50 minutes, because its task names the file it waits for.
- **Rough:** missed events 12 to 1. The one left, `INC-3`, was over before the provider was back. Standing jobs
  stuck at midnight: 3 to 0. One-off tasks done: 9 to 10 of 10. After the outage and after the rate limit,
  every open task was tried within 4 minutes.
- **Chat messages without an answer, rough: 6 to 0.** The six that were sent during the outage waited, and got
  two answers, one in each chat, within 4 minutes of the provider's return.

### What did not get better, or got worse

- **Longest time from an event to the action, rough: 43.2 to 105.7 minutes.** That is `m-4`, which waited for
  the end of the outage. `today` missed it and did not count it.
- **Longest time until a reply, rough: 1.1 to 168.5 minutes.** That is the first message of the outage, which
  `today` never answered. For the late answers the time is until they were complete.
- **A task from the person still waits for the provider:** 152.5 minutes at the longest (155.9 before).
- "fix 5" made 6 tries without an answer (3 before), because one task or chat at a time tries again every 15
  minutes at the latest. All work together: 29 to 20 runs without an answer, 117 to 78 refused requests.
- **Each request is 353 tokens longer.** The tool list grew from 1,131 to 1,484 tokens: 234 for the new tool
  `schedule`, about 90 for `files` in `propose_next`, the rest for other texts. An earlier run of `watched`,
  before these two were there, used 297,556 input tokens on the calm day and 285,951 on the rough one, now
  333,350 and 334,836. The rough day now also answers six more messages.
- "Planned looks skipped" does not mean the same in both. `today` counts each skipped look. `watched` counts
  the runs during which looks were held back, once for each.

## Not accepted yet: needless runs

The limit is 5% on the calm day. It is **7 of 60 runs, 11.7%** (14.5% before `propose_next` could name files):

| Needless runs | Why |
|---|---|
| 4, service status | The incident ended. The page did change, and code cannot know that this change needs nothing |
| 3, one for each standing job | The first look always starts the work, so that nothing from before is missed |

Both follow from rules 2 and 4 of the watch in ALWAYS-ON.md. The limit and the rules stay as they are, so the
test for it is a known failure.

## Limits

- One seed, one mix, a scripted worker. A real model may need more calls and can misread a page. Use the
  numbers to compare designs, not to predict a bill.
- The result of the outage for `today` depends on its length: one of under 2 h 35 min would have ended before
  the fourth try.
- The provider's `retry-after` is translated into the time of the simulated day, because the engine adds it to
  the computer's clock.
- The caps for a day are not in these numbers: the day has no runaway schedule. `tests/core/test_caps.py`
  covers them.
- Not covered: checks that start commands, git worktrees, subtasks, the OS timer (`worker tick` every
  minute), hosted mode, and webhooks, which do not exist yet.
- `propose_next` with `in_minutes` reads the computer's clock and not the harness's (`toolbox._when`), so
  the script gives a time instead.
- Cached tokens and money are not reported.
