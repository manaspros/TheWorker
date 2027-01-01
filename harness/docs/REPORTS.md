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
- **contradicted**: the log says otherwise, such as "tests pass" after a last test command that failed;
- **not shown**: the log holds nothing about it, or not enough to say.

Where an engine cuts an output, hides an exit code or reports no steps at all, the answer is
**not shown** with that reason, never contradicted. Plans, questions, conditions, negations, quotes
of others and advice are not claims. **Only English is read.**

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

With 16 of 16, the numbers are too small to say that a wrong "contradicted" cannot happen.
`uv run python -m tests.claims.score dev` scores the other part.
