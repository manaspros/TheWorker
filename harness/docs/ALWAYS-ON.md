# Always on, for few tokens

The part that is always on is code: it looks, waits, counts and wakes, and spends no tokens. A worker (any
engine) starts only when there is work. `bench/DAY.md` measures it on a simulated day.

- **R16 No engine without a reason.** A timed wake with a watch starts an engine only if something changed,
  the person asked, or the daily safety start is due.
- **R17 An outage is a pause.** A provider that does not answer uses up no attempts, stops no schedule, and
  is reported to the person once.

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
   makes no run and no occurrence. The pending wake is **moved**, not replaced, so that a look
   every minute adds no rows.
2. No change: nothing else happens. A change: the occurrence is made as today. The reason given to the
   engine names the files or the address that changed, as data and not as instructions.
3. The hash is taken **before** the work starts and becomes the known one only when that occurrence is
   done. So a change during the run, or a run that failed, is found by the next look.
   A change can need nothing to be written. If a watched run fails only because a file that its check names is still
   the one from an earlier run, it is told so once. If it then ends well and still writes nothing, the run closes as
   not checked, what it looked at counts as seen, the looking goes on, and you get a notice (one a day at most). A
   run that broke, was cut off, got no answer, asked you something or asked to go on later is not such a run.
4. The first look starts the work, with two exceptions. A look at the task's `checks` says by itself whether there
   is work: if they pass at the first look, nothing starts. And a task that will become a schedule can note what the
   look sees just before each of its runs. If it is done, and the schedule follows it with the same look in the
   same folder, the first look compares with that: an unchanged list starts no engine. After 24 hours without a start it starts once anyway, in case
   the look misses something. The person can change this or switch it off.
5. A look that fails is neither "changed" nor "unchanged". It is tried again at the next time. After an
   hour of failures the person is told once, and the looking goes on.
6. A waiting task gets the same: `propose_next` may name files of the workspace. The harness looks at them
   every minute and starts the task on a change, or at the proposed time at the latest.
   Runs that neither finish nor change anything can follow each other for the same event, for example one that asks
   to go on every 30 minutes. After six such starts each next one waits twice as long, from one hour to at most a
   day, and you are told once. A real change starts it at once: while a run waits that long, the schedule goes on
   looking.
7. While an occurrence is open nobody looks. The history gets one event for each run that held looks back, and
   one for each stretch of looks that started nothing, never one for each look.
8. In hosted mode a look follows the hosted address rules. Commands and expressions for lines are refused
   there: a slow expression would stop the server for everyone.

## 2. Checks before a timed or a retry wake

When a `retry`, `proposed` or `check_back` wake is due and the task has run before, its checks run first,
in the same claim. So a run that was lost with its process is not repeated if its work was finished.

- They pass and had failed before: the task is done, without an engine.
- They pass and had already passed before the first run, as for a refactor: this says nothing, so the
  engine starts.
- They fail: the engine starts at once, with the fresh results in its prompt.
- Only a person can decide, or the checks could not run: as today.

No schema is needed.

## 3. A pause while a provider is down

- Engines say why they stopped, not only in words: `down`, `limited`, `money` (no credit, or a spending
  cap) or `key`, and until when if the provider said so.
- Such a run pauses that engine for all tasks. If the work names a model, the pause is for that engine and
  model, because one engine may reach several providers. If it got no answer at all, it uses no attempt and no
  no-progress count. One that got some answers counts as an attempt, so that it stays bounded.
- `down` and `limited`: **one** task tries again after 1, 2, 5 and 10 minutes and then every 15, or at the
  time the provider named, if that is at most a day ahead. The others wait for the engine and start when that try succeeds.
- `money` and `key`: the person is told at once. It is tried again once an hour, or when they say so.
- A task with engine `auto` may use another engine meanwhile. One with a named engine waits.
- A success ends the pause, also one of a chat. After 30 minutes of pause the person is told once.

**A chat message is kept.** It is always tried, because the person may have put something right. If the
provider refuses it before giving any answer:

- The message is kept, and the person is told at once what is wrong and that the answer will come. For `money`
  and `key` they are told what they have to do. In hosted mode that is a task for the person who runs the
  server, and no name of a model or provider is shown.
- When the pause ends, what waits in a chat is answered once: one answer to all its messages, in their order.
  A waiting chat also takes its turn to try, so a pause ends without tasks too. This needs `worker up` or the
  installed timer to be running, as all work without the person does.
- The person can withdraw a message until it is answered, also while the answer is being written. It leaves the
  chat, and the engine starts a new session, because the old one may hold it.
- After 24 hours a message is not answered by itself any more, and the chat says so.
- The answer may do what the person allowed with their last message, and no more.
- A reply that had begun is not begun again: tools may have worked already. A background answer that is cut off
  twice is given up, and the chat says so.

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

## 5. Pause, stop and going on

- **Pause:** what runs is finished, and nothing new starts: no run, look, service call or late answer to a chat.
- **Stop:** runs end with the programs they started and are tried again later without a lost attempt. It is one
  signal in the database. Whatever runs looks at it at least once a second: `worker up`, `web`, `tick`,
  `do` and `chat`, with a chat's reply and the programs of code mode. `worker up` ends too. The others say why they
  start nothing, and so does the installed timer.
- Both are kept in the database, so a restart does not end them, and every process on this data folder obeys.
  Starting `worker up` ends a stop, because the person did it, and leaves a pause. A program that starts it by
  itself says `--unless-stopped`.
- A message that the person writes in a chat themselves is answered also while work is paused or stopped. A new stop
  ends that answer too. What a chat would start by itself waits: calls that were allowed, and due programs.

**After a crash.** A task belongs to its worker for 90 s after the last sign of life, so that no two work on it. On
Windows the next worker takes it at once if the old one is dead beyond doubt: its process ID with that start time is gone
from this computer, and nothing that it started still runs. In every other case, and on macOS and Linux, the 90 s
are waited for.

## 6. Staying awake

- Off by default. When it is on, the server that runs due work asks the operating system not to fall asleep by itself
  while a run goes on or something is due within 15 minutes: a power request on Windows, `caffeinate` on
  macOS, `systemd-inhibit` on Linux. It ends with the process, and no setting of the computer is changed.
- The screen may go off. A closed lid, choosing Sleep and an empty battery still win.
- A schedule that looks every 15 minutes or more often keeps the computer awake all the time.

## Decided

- Unknown token use under a day's cap is charged with the largest measured run of that engine, and shown as
  an assumption.
- There is no default cap. `worker autostart on` and `worker doctor` show what the last seven days used and
  how to set one.
- An engine may set a `files` watch for its own wait: it can only start its own task, only for files it can
  read already, and never later than without it.
