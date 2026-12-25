# The scheduler

Work that comes back is the main job of a harness that runs all the time, so it has its own command for people
and its own tool for agents. Both use the same tasks, wakes and proofs as everything else: there is no second
kind of schedule. `docs/ALWAYS-ON.md` says how a schedule spends no tokens when nothing changed.

## For people: `worker schedule`

```
worker schedule add "Sort the inbox folder" --every "weekday 9am" --check "python check.py" --write
worker schedule add "Tell me when the price page changes" --every "30m" --if-changed prices.html
worker schedule                 # the list: next time, last result, tokens in 7 days, and what is wrong
worker schedule show ID         # rule, next five times, last results, what each run used
worker schedule history ID      # every time it was due: looked, started, skipped and why, proven or not
worker schedule edit ID --every "monday 8am"
worker schedule pause ID [--until "monday 9am"]
worker schedule resume ID
worker schedule run ID          # once, now; the plan stays as it is
worker schedule remove ID
worker schedule preview "last friday 5pm"   # what the words mean, with the next five exact times
```

- Every answer repeats the exact next times and the time zone. Words with two meanings are refused.
- Every form of `do` that makes sense works here too: checks, protected files, engine, model, access, bot, limits.
- `--if-changed` takes files or an address, `--if-output-changed` a command, `--unless-checks-pass` the checks.
- `--day-tokens` and `--day-usd` limit all runs of a day together.
- If nothing on this computer runs due work (`worker up` or `worker autostart on`), the list and `add` say so
  first, because then no schedule runs.
- `worker do --every` stays as a short form and makes the same thing.

## For agents: the tool `schedule`

| Action | What it does |
|---|---|
| `propose` | goal, when, optional watch and checks. Makes a schedule that waits for the person's yes |
| `list` | the schedules of this person that this run may know about: its own proposals, and its own schedule |
| `change` | proposes a new time or watch for the schedule the run belongs to. The old one holds until the yes |

- **R18 An agent proposes, a person starts it.** The person sees the goal, the exact next three times, the
  engine, the access, the checks, and the tokens a run of this kind used so far, if known. The yes covers
  exactly that. Without a yes nothing runs, and after 7 days the proposal expires.
- A proposal never has more access, higher limits, or another bot or person than the run that made it.
- At most 3 open proposals for each task or chat.
- `propose_next` stays for "continue this same task later". Its text and that of `schedule` say which is which.

## Behaviour

- Each time is one occurrence with its own proof. A schedule itself is never "done".
- Missed times are made up once, not once each. An occurrence that is still open makes the next one skip, and
  the history says so.
- Three occurrences in a row that failed for the same reason: the person is told once, with the reason and the
  command to see it. The schedule goes on.
- Pausing keeps R1: a paused schedule waits for the person, with a reminder after 30 days or at `--until`.
- An edit keeps the history and applies from the next occurrence.
