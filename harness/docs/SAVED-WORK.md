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
is asked from the first run on. Of a one-off job nobody knows, so it is asked once it has come back once, and after a failed try it
waits longer. Both give up after 5 tries.
All the rule gains over asking at every run comes from one-off jobs that are done once: on schedules it does
exactly what that does, and on one-off jobs that do come back it spends 17% more.
The numbers come from a simulation ([results](../bench/RESULTS-SAVED.md)), not from real jobs.

**Checks that passed already before the work** cannot tell whether a script did the job. Then nothing is asked for or made, and
`worker saved` says why. A script that already has your yes is only not run that time: the agent goes on as usual, the script stays in
use, nothing is counted against it, and you are told the first time. A day with nothing to clean up is such a day.

**A schedule whose times are 90 days or more apart** gets the answer `no`: a script that is not used for 90 days is gone, so it would
never run.

- If the last 5 proven runs ran the same commands, code makes the piece. No model is used.
- Otherwise, when the rule says `make`, one run is told so and gets the tool `save_script`. Other runs do not have the tool, and their
  prompt is unchanged.

Code refuses a script of another kind or over 64 KiB a file, a key or password, an input's value written in, the full path of the
folder, and a shell.

## What the yes covers

The files of the script, and every file of the folder that decides what its commands do (`core/pins.py`): scripts that they name,
programs of the folder under the name that really runs, and the local imports of Python and JavaScript files, followed all the way.
All of it is found again before each run, so a new file that would now be imported counts as a change.

The card is made by reading the text, and what cannot be told that way is **not eligible**, with the reason in `worker saved`: a
dynamic import, `exec`, `subprocess` or a changed `sys.path`, also under another name; `npm run`, `make`, `uv run`, pytest and other
launchers; `python -m` of a module that is neither in the folder nor in the standard library; a batch file; a script in another
language; a path that leads out of the folder, also through a link or junction; a variable named `PYTHON*`, `NODE_OPTIONS` or
`NODE_PATH`; `multiprocessing` and `ProcessPoolExecutor`, which start other processes; and a command that is held for a yes elsewhere ([UNDO.md](UNDO.md)), such as `git push`, that runs on another computer
(`ssh`, `sftp`), or that changes a database with `psql` or `mysql`.

**Reading can never be complete, so it is also enforced while the script runs.** The files are hashed again right before each step. A
Python step is started through a small watch (`core/guard.py`) with an audit hook: a file of your folder is executed only if your yes
covers it and its bytes at that moment are the approved ones, no compiled file of the folder is used, and starting another program
ends the script. A script that is stopped has failed, and the agent goes on.

A Python step runs with `-X utf8`: what it reads and prints is UTF-8 unless it names another encoding.

A file of your folder that is not Python source and that an installed package runs, as a template engine runs a template, is a data
file and is let pass. If code of your folder runs such a file itself, it is checked like any other. A package of your folder that is
installed editable (`src/` and the like) is pinned with the script.

**This guards against change, not against a hostile script.** It is no sandbox: a script written to get around the watch can.

**Not covered:** installed packages, programs on PATH, and data files that a script reads. Other languages than Python are hashed
before each step and not watched while they run.

**The network.** A script that fetches or sends (`requests`, `urllib`, `smtplib`, `socket`, `fetch`, `curl` and the like) is allowed,
as fetching something each day is the most useful case. The card says so: *it uses the network and may send something; it will do so
each time without asking*. The words are shown for what the reading finds, so read the script itself.

## The yes

A new script runs only after your yes for exactly these bytes: `worker saved show ID`, then `worker saved yes ID`, or the card on the
Schedules page. Both show each file with its text and digest. If a file changed since the script was saved, you are shown the new one
and asked again. Nothing waits for it: until then, and after a no, the agent does the job as before.

Read the card. **The checks are all that judges a script.** A check that only asks whether a file exists is passed by a script that
only makes the file. The script runs with your own rights, and no sandbox limits it.

`worker saved ask off`, typed by you at a terminal, uses new scripts without asking and says so each time.

## Running it

- The script goes first, as the engine `saved`, with 0 tokens. The checks judge it like any run.
- It runs from the stored bytes, hashed again right before each step, in the task's folder, with only the variables it names. A file that
  the yes covers must be as it was.
- It is started at most once for each time the job is due, also after a crash.
- If a script passed and the task goes on all the same, as when you write while it runs, the agent is told that it passed, and its
  work is left in the folder.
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
