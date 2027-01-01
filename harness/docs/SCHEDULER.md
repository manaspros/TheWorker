# The scheduler

Work that comes back is the main job of a harness that runs all the time, so it has its own command for people
and its own tool for agents. Both use the same tasks, wakes and proofs as everything else: there is no second
kind of schedule. `docs/ALWAYS-ON.md` says how a schedule spends no tokens when nothing changed.

## The problem it solves

Much of what teams use coding agents for is the same few commands, run again and again at set times. That work
needs no model and no harness, but it pays for both each time. So the scheduler asks first whether an engine is
needed at all. There are three kinds of schedule, from the cheapest up:

| Kind | What starts | Tokens |
|---|---|---|
| **job** (`--run`) | a command, the same each time | none, ever, unless the person chose `--if-it-fails agent` |
| **watch** (`--if-changed` and others) | an engine, only when code found a change | none until something changes |
| **agent** | an engine, each time | each time |

`worker schedule` shows the kind of each one, and what the agent ones used in 7 days.

## Jobs: work that needs no model

```
worker schedule add "Weekly numbers" --every "monday 8am" --run "python report.py" --env REPORT_TOKEN
worker schedule add "Nightly backup check" --every "day 23:00" --run "python verify.py" --if-it-fails agent
worker schedule suggest        # agent schedules that keep doing the same thing, and the job that would replace each
```

- The command runs without a shell, in the schedule's folder, with a time limit, and everything that it starts
  ends with it. It is the same code that runs the checks.
- It gets none of the person's keys. `--env NAME` passes one variable by name. Its value is read when the job
  starts, and is never stored or printed.
- Exit code 0 and any extra checks that pass are its proof. The output is kept, cut to size and cleaned of keys.
- `--tell always|change|failure` (default `failure`): when the person gets a notice.
- `--if-it-fails tell` (default) says so once for each reason. `agent` gives the failure to an engine as an
  ordinary task, with the output as data and never as instructions, under the limits of the schedule. The engine
  may not change the command of the job.
- The job remembers the hash of the script files that its command names. If one is different at the next time, and
  the person did not accept it, the job waits and asks. Otherwise an engine that may write in the folder could
  decide what runs every night.
- Jobs are refused in hosted mode, like every command.
- Only the person changes a job (`worker schedule edit`, or the page). A change is a new thing to approve:
  the person is shown the commands, the variable names and the script files as they are now, and the yes
  covers exactly that. The script hashes are taken again and the history stays. Engines cannot change the
  command of a job.
- **R19 No model without a need.** A job never calls a model, not even to say how it went.

### From an agent schedule to a job

The harness keeps the tool steps of each run. `suggest` is code and calls no model. It looks at the last proven
runs of each agent schedule, five at least. If all of them ran the same commands in the same order, and changed
files only through these commands, it shows the commands, what the runs used, and the `worker schedule` line that
would replace them. If only one part differs, such as a date, it says which, and suggests nothing by itself.
The person decides, and pauses the old schedule. The same line appears once under the list of schedules, without
being asked for.

A job made with `--replaces` is compared with what the agent left, for its first three runs, by code with no
model. What the agent left is the files that its checks name and its last proven runs wrote, as they are when
the job is made. A run is the same when it exits with 0, its checks pass, and it writes each of these files with
the same content, not counting dates, times and durations. The history of the job says it for each run, and one
notice says whether the runs match, differ (and in which files) or cannot be compared. It never stops or changes
the job. Files that no check names are not known and not compared, the exit codes of the agent's own commands are
not stored (a proven run stands for 0), and data that changed since then shows as other content.

An agent may propose a job too (R18). The person sees the exact command, the script files, and their text.

### On the calendar

Every kind of schedule is on the calendar: the page, `worker calendar`, and the feed that a calendar program can
subscribe to. A job shows there whether it worked the last time, but not its
output, because a calendar program may keep its copy on another server.

A job that an agent does can also come to leave a script of its own, which runs first with no model once you have said yes. See [saved work](SAVED-WORK.md).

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
- Missed times are made up once, not once each. An occurrence that is still being worked on, or that asked the
  person something it needs, makes the next one skip, and the history says so.
- An occurrence that has finished its work and only waits for the person's judgement does not hold up the
  schedule. The next one replaces it: the old one closes as "not judged", its result stays to be read, and it
  counts neither as proven nor as failed. So a schedule without checks keeps going when nobody answers.
- Three occurrences in a row that failed for the same reason: the person is told once, with the reason and the
  command to see it. The schedule goes on.
- Pausing keeps R1: a paused schedule waits for the person, with a reminder after 30 days. With `--until` it starts again
  by itself at that time.
- An edit keeps the history and applies from the next occurrence.
- An agent may propose a watch on files or on the checks, but never one that runs a command. A job that it
  proposes is different, because the person reads the exact command and its script before the first run.
- With a watch, a schedule also starts once a day without a change, in case the look misses something.
  `--only-on-change` switches that off, and the answer to `add` says which of the two holds.
