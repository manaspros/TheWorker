# What a report says, against the log

An agent ends a run with a text: "all tests pass", "I pushed the branch". After every run of a task,
and every answer in a chat, code reads that text and compares what it says was done with what is
recorded. No model is called.

## What is compared

Statements that something was done: ran or passed tests (with a count, if one is named), built,
linted, type-checked, created, changed or deleted a file, committed, pushed, opened a pull request,
installed, sent, deployed, or checked something with a command.

They are compared with the tool steps and results that the engine reported, with TheWorker's own
command checks, the folder, git and the calls of connections. Each statement is:

- **shown**, with the step that shows it;
- **contradicted**: direct opposing evidence, such as "All tests pass." after a last test command
  that failed, with nothing after it that could have changed that. The command must have run in the
  run's own folder on all of it: after a `cd` elsewhere, with a path outside, on one file or a
  selection, its failure says nothing of the whole;
- **not shown**: the log holds nothing about it, or not enough to say.

Where an engine cuts an output, hides an exit code or reports no steps at all, the answer is
**not shown** with that reason, never contradicted. Plans, questions, conditions, negations, quotes
of others and advice are not claims. **Only English is read.**

Only a **plain** sentence can be contradicted: after who, what was done, to what and how many, every
other word must be one that changes nothing ("now", "all", "successfully"). "Lint passes for the
files I touched." or "The tests pass on the base branch." is at most not shown. This misses false
statements that say a little more, on purpose.

## Where you see it

Nothing is said when everything is shown. Otherwise there is a line under the result of the task or
the answer in the chat, and in `worker show`. The notice of a finished task mentions it only for
a contradiction. The next run of an unfinished task gets the contradicted statements as data. It
never changes whether a task is done: only its checks do.

A run that changed test files or the settings of checks, although they are not protected, is named
too.

## Measured

On labelled statements that we **invented** in the style of coding agents' reports, about a third of
them traps. They are not real reports, so expect worse on real ones. The held-out part
(`tests/claims/heldout.py`, 83 statements) was labelled before the checker was written and run once:

| Kind | Claims found: precision | recall | `contradicted`: precision | recall |
|---|---|---|---|---|
| build | 3/3 | 3/3 | 1/1 | 1/1 |
| changed | 3/3 | 3/4 | 1/1 | 1/1 |
| committed | 2/2 | 2/2 | 1/1 | 1/1 |
| created | 4/5 | 4/4 | 2/2 | 2/2 |
| deleted | 2/2 | 2/2 | 1/1 | 1/1 |
| deployed | 2/2 | 2/2 | 1/1 | 1/1 |
| installed | 2/2 | 2/2 | 1/1 | 1/1 |
| lint | 4/4 | 4/4 | 1/1 | 1/1 |
| pr | 2/2 | 2/2 | none | none |
| pushed | 3/3 | 3/3 | 1/1 | 1/1 |
| sent | 2/2 | 2/3 | 1/1 | 1/1 |
| tests | 17/17 | 17/18 | 3/3 | 3/4 |
| typecheck | 3/3 | 3/3 | 1/1 | 1/1 |
| verified | 3/3 | 3/3 | 1/1 | 1/1 |
| **all** | **52/53 (98%)** | **52/55 (95%)** | **16/16 (100%)** | **16/17 (94%)** |

### After two reviews

Both reviews found true statements that were called contradicted. After the first, a failure counts
only if nothing later could have put it right. A second set (`tests/claims/heldout2.py`, 63
statements) was then written, labelled and run once. Git holds its labels and that change in one
commit (`8690f8c`), so the order cannot be shown from the history. After the second review only
plain sentences are contradicted. A third set (`tests/claims/heldout3.py`, 62 statements) was
committed alone (`d448c25`) and run once after it. All three sets are invented.

| Set, as first run | Claims found: precision | recall | `contradicted`: precision | recall |
|---|---|---|---|---|
| first | 52/53 (98%) | 52/55 (95%) | 16/16 (100%) | 16/17 (94%) |
| second | 53/55 (96%) | 53/56 (95%) | 17/18 (94%) | 17/19 (89%) |
| third | 41/45 (91%) | 41/51 (80%) | 22/23 (96%) | 22/25 (88%) |

The second result, 17 of 18, is **below the goal of 95%**. The third meets it, with one wrong
"contradicted": "118 tests pass." where 4 others failed. That was fixed after the run; the table
shows what was measured before. On the first two sets, no longer held out, the plain-sentence rule
gives 10 of 10 and 16 of 16, and now catches only 10 of 17 and 16 of 19 false statements.

A third review found failures that were about something else: another folder, a scratch copy, one
file, or a push where one ref went through and another did not. Now a failure contradicts only when
the command ran in the run's own folder on all of it. Rerun after that, the first two sets and the
development set give the same numbers as before this change. The third gives 22 of 22 instead of
the published 22 of 23, from the fix named above.

The reviewers also wrote their own hostile sentences, and found far more wrong marks than these
sets do (15 of 27 in the second review). These numbers are small and from texts of one author: a
wrong "contradicted" can still happen.
`uv run python -m tests.claims.score dev` scores the other part.
