# Saved work

Code that did a job once does it again without a model, and the harness decides by numbers when that is worth it.

## The same job

- An occurrence of the same schedule, or
- a one-off task with the same goal text (only case and white space are ignored), the same folder and checks, and no bot.

For one-off work whose values change, name them: `worker do "Report for {month}" --input month=March`. The same text before the
values is the same job, and a script reads the value from `WORKER_INPUT_MONTH`. Nothing is matched because it looks alike.

No saved work, each with its reason in `worker saved`: only your word can check it; a bot or a connection; another person of a hosted
server; subtasks; read-only or full access; its runs never needed a command or a write.

## Making it

`core/worth.py` says `make`, `not yet` or `no`. A script costs about one run to write. A schedule is known to bring its job back, so it
is asked at its first run if it brings it often enough within 30 days. Of a one-off job nobody knows, so it is asked once it has come
back once. After failed tries it waits longer, then gives up after 5. The numbers come from a simulation
([results](../bench/RESULTS-SAVED.md)), not from real jobs.

- If the last 5 proven runs ran the same commands, code makes the piece. No model is used.
- Otherwise, when the rule says `make`, one run is told so and gets the tool `save_script`. Other runs do not have the tool, and their
  prompt is unchanged.

Code refuses a script of another kind or over 64 KiB a file, a key or password, an input's value written in, the full path of the
folder, and a shell.

## What the yes covers

The files of the script, and every file of the folder that decides what its commands do (`core/pins.py`): scripts that they name,
programs of the folder under the name that really runs, and the local imports of Python and JavaScript files, followed all the way.
All of it is found again before each run, so a new file that would now be imported counts as a change.

It is read from the text, and what cannot be told that way is **not eligible**, with the reason in `worker saved`: a dynamic import,
`exec`, `subprocess` or a changed `sys.path`; `npm run`, `make`, `uv run`, pytest and other launchers; `python -m` of a module that
is neither in the folder nor in the standard library; a batch file; a script in another language; a path that leads out of the
folder, also through a link or junction; and a command that is held for a yes elsewhere ([UNDO.md](UNDO.md)), such as `git push`, or that runs on another computer.

**Not covered:** installed packages, programs on PATH, data files that a script reads, and what a script does that hides from such a
reading. This guards against change and shows you what you say yes to; it is no sandbox. A script that sends with a library of
Python is not recognised as one that acts outside.

## The yes

A new script runs only after your yes for exactly these bytes: `worker saved show ID`, then `worker saved yes ID`, or the card on the
Schedules page. Both show each file with its text and digest. If a file changed since the script was saved, you are shown the new one
and asked again. Nothing waits for it: until then, and after a no, the agent does the job as before.

Read the card. **The checks are all that judges a script.** A check that only asks whether a file exists is passed by a script that
only makes the file. The script runs with your own rights, and no sandbox limits it.

`worker saved ask off`, typed by you at a terminal, uses new scripts without asking and says so each time.

## Running it

- The script goes first, as the engine `saved`, with 0 tokens. The checks judge it like any run.
- It runs from the stored bytes, hashed again right before, in the task's folder, with only the variables it names. A file that
  the yes covers must be as it was.
- It is started at most once for each time the job is due, also after a crash.
- If it exits with an error, is stopped, or the checks fail, it has failed, and the usual engine goes on in the same task. It is told
  that the script may already have sent, written or changed something outside, what it printed, and which files of the folder it
  changed. In a work folder of TheWorker's own the changes are put aside; in your folder they stay.
- Two failures in a row, or 3 of the last 10, suspend it. Not used for 90 days, it expires.
- Its runs use no attempt and count for no engine or model.

## Commands

| command | what it does |
|---|---|
| `worker saved` | each job: its state, why, and an estimate of the tokens saved |
| `worker saved show\|yes\|no\|run ID` | read it, decide, run it now |
| `worker saved off [ID]`, `on [ID]` | for one job, or all |
| `worker skills run NAME [--input k=v]` | run the command of an approved skill |
| `worker schedule add ... --skill NAME` | a schedule that runs it, with no model |

`enabled = false` under `[saved]` in `config.toml` switches it off too. The tokens saved are the runs of the script times the median of
the agent's own proven runs: an estimate, not a measurement.

A saved piece is a skill in the [Agent Skills](https://agentskills.io) format, with its commands as JSON under `metadata.worker-run`.
It is never the version in use, so no prompt mentions it.
