# Where the tokens went, and whether the week fits

```
worker usage                          # the last 7 days, by purpose, and the next 7
worker usage --days 30 --by schedule  # task, schedule, purpose, engine, model or folder
worker usage --json
```

The page is reached from Schedules. No model is called for any of it.

## What was used

Every run of a task, every chat answer, every search by a second model and every question between
agents, from what is stored. Each is counted once, so every grouping adds up to the same total.
Tokens are input plus output. Money is summed only where it is known. What an engine did not report
is counted as **not reported**, never as 0. Days are your own: `--json` and the command use this
computer's time zone, the page uses your browser's.

| Purpose | Meaning |
|---|---|
| first try | Runs until one did work |
| repeat after failed checks | A later run, after a proof that did not pass |
| continued | Any other later run |
| needless run | There was nothing to do: the checks already passed and nothing was changed, or a watched run had nothing to write |
| chat, searching, questions between agents | As named |
| job (no model) | 0 tokens, shown with its count |
| forgotten work | What `worker forget` keeps so that your limits stay true |

A search of a run is taken out of that run's tokens, not added to them.

## The next 7 days

For each schedule that is on: the times its rule names, and the middle and the spread of what its
last finished runs used (at most 20). The result is a range, with the number of runs it rests on.
With fewer than 5 it says **not enough yet**. A watch starts an engine only on a change, so the
number of starts comes from the last 28 days. The range is meant to hold the real week about 9 times
in 10; in a test with made-up runs it held it at least 80 times in 100. Real work that changes
its size will fall outside.

It is compared with your own caps and the day limit of each schedule. What will not fit is said
first, with the schedule that uses most and one thing you can do. A limit of a provider is named
only when its engine reported one, with the time it resets. No amount of a provider is guessed.
