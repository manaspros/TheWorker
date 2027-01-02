# Guide

Commands are shown for PowerShell and work the same in other shells unless noted. They were run on
Windows 11 with command engines. A command marked "not run here" has not been tried as written.
Claude Code, Codex and the built-in engine's real models were not called while checking this guide.

- [Install](#install)
- [Give a task](#give-a-task)
- [Choose what proves it](#choose-what-proves-it)
- [Continue by itself](#continue-by-itself)
- [Engines and models](#engines-and-models)
- [Skills](#skills)
- [Chat and web page](#chat-and-web-page)
- [Hosting for others](#hosting-for-others)
- [Limits and budgets](#limits-and-budgets)
- [What is stored and where](#what-is-stored-and-where)
- [Troubleshooting](#troubleshooting)

## Install

From the repository folder, with [uv](https://docs.astral.sh/uv/):

```powershell
uv tool install ./harness
```

Or build a wheel and install that file:

```powershell
uv build --wheel ./harness --out-dir dist
uv tool install dist/theworker_harness-0.1.0-py3-none-any.whl
```

If `worker` is not found, run `uv tool update-shell` (not run here) and open a new terminal.

Then set up:

```powershell
worker init      # writes config.toml and adds four starter skills
worker demo      # a scripted story: no key, no network
worker doctor    # checks this setup
worker engines   # which engines can run, and why not
```

`worker doctor` ends with exit code 1 until at least one engine can run.

## Give a task

A task is a goal, a folder, the checks that decide when it is done, and limits. Run it from the folder
it should work in, or name the folder with `--dir`.

```powershell
worker do "make the tests pass" --check "python -m pytest -q" --protect "tests/*" --write
```

Without `--write` the engine is asked to work read only. Command engines are not held to that; see
[Engines and models](#engines-and-models).

`worker do` runs the first attempt and tells you how it ended:

| Exit code | Meaning |
|---|---|
| 0 | proven done, or the command worked |
| 1 | error |
| 2 | wrong usage |
| 3 | waiting on you |
| 4 | not done yet; it continues by itself, or starts later |

Follow it up with these. An id can be shortened to any unique start, such as `3f9a`.

```powershell
worker tasks                 # all tasks; --open for unfinished ones
worker show 3f9a             # goal, checks, last runs, what happens next
worker log 3f9a --follow     # what happened
worker next                  # coming wake-ups
worker why 3f9a              # which engine, and the counts behind the choice
worker wake 3f9a             # continue now
worker cancel 3f9a           # stop for good
worker accept 3f9a           # take changed protected files as the right ones
```

When a task asks you something it shows the command to reply with:

```powershell
worker answer 3f9a "use the second format"
worker wake 3f9a             # or leave it to the next tick
```

## Choose what proves it

You fix the checks when you create the task. The engine cannot change them.

| Option | Passes when |
|---|---|
| `--check "COMMAND"` | the command exits with 0. No shell, so no `&&`, pipes or `>`. Repeat the option for more commands, or put the steps in a script. |
| `--file-check PATH[:TEXT]` | the file exists, and contains TEXT if you give it |
| `--http-check URL[=STATUS]` | the address answers with STATUS (200 if you leave it out) |
| `--receipt PATH --receipt-key KEY` | the file carries a receipt signed with that Ed25519 key; `--receipt-field name=value` adds required fields (a passing receipt was not run here) |
| none of these | you say so: `worker confirm 3f9a --yes`, or `--no --note "what is missing"` |

```powershell
worker do "write the report" --file-check report.md:Summary --write
worker do "start the server" --http-check http://127.0.0.1:8000/health --write
```

A check that errors or times out counts as failed.

`--protect GLOB` records the files that must not change, such as your tests or the check script. If one
changes, nothing is run and the task waits for you. Restore the file, then `worker wake`. If you meant
to change it, cancel the task and create it again.

Some files can change what a command check does without being named in it, such as `conftest.py`,
`pyproject.toml` or `package.json`. If one of the known kinds is new or changed since the task began,
a passing command waits for your yes. The same holds for what the check itself runs, such as `check.py` in
`python check.py answer.txt` or a program that is built in the folder. If it was there before the first run
and is changed, gone, replaced, or something new would now run instead of it, you are asked. If the task is
to change it, you are asked once. `answer.txt`, which the script reads, may change freely.

The list cannot be complete, because any code a command starts can read any file. You are not asked about
tests that `pytest` finds by itself, or about scripts behind `make` and `npm test`. Read the check's output,
and protect what matters.

## Let the harness draft the checks

```powershell
worker do "add a --json option to report.py" --draft --write
```

One run of the task's engine and model reads the folder and proposes a card:

- checks that fail now and must pass when the work is done,
- checks that pass now and must still pass,
- files that must not change,
- questions that only you can answer.

You see every command and file it names. **Nothing of it runs before your yes** at a terminal. After the yes the checks are tried
first: if one that should fail passes already, or one that should pass fails, no engine starts. Else the task runs with these checks,
frozen. Its questions to you become one yes or no at the end.

**Drafted checks can be wrong, or too weak.** A green task shows that these checks pass, not that your request was met. A check may
test the wrong thing, miss half of the request, or be easy to satisfy without doing the work. The engine that works sees the checks and
builds to them. Read the card, and say no if it would not convince you. Then give your own with `--check`.

A command is a program with its words, started without a shell, and it has one of these shapes. Anything else refuses the whole card.

| Command | Options that are allowed |
|---|---|
| `pytest` | `-q -v -vv -x -s -ra -rA -rs -rf -k -m --maxfail --tb -W error/ignore -p no:cacheprovider -c FILE --rootdir --ignore --deselect --url --base-url --quiet --verbose --exitfirst --no-header --no-summary --strict-markers --strict-config --disable-warnings --lf --ff` |
| `unittest` (as `python -m`) | `-q -v -f -b -c -k -p -s -t --start-directory --pattern --quiet --verbose --failfast --buffer --locals` |
| `mypy` | `-p -m --strict --config-file FILE --python-version --exclude --ignore-missing-imports --no-incremental --check-untyped-defs --disallow-untyped-defs --pretty --show-error-codes --no-error-summary` |
| `ruff check`, and `ruff format` with `--check` or `--diff` | `-q --quiet --no-cache --select --extend-select --ignore --config FILE`, and `--no-fix` for `check` |
| `compileall` (as `python -m`) | `-q -qq -f -l -x -j` |
| `coverage run`, `coverage report` | `run`: `--branch --source --omit --include`, then `-m pytest`, `-m unittest` or a script. `report`: `-m --show-missing --skip-covered --fail-under` |
| `python` or `python3` | `-B -E -I -O -OO -s -u -b -q -W error/ignore/default -X utf8/dev`, then `-m` with one of the six above, or a `.py` script |
| `node` | none: a `.js`, `.mjs` or `.cjs` script comes first |
| `uv run` | `--frozen --locked --offline --no-sync -q --quiet`, then `pytest`, `mypy`, `ruff`, `coverage` or `python` |
| `npm`, `pnpm`, `yarn` | `test` or `run NAME`, with `-s --silent` and no more words; `package.json` must have the script |
| `cargo test`, `cargo check` | `-q --quiet --release --workspace --all-targets --all-features --offline --locked --frozen --no-fail-fast --lib -p --package --features --test --bin`, and after `--`: `--nocapture --exact --quiet` |
| `go test`, `go vet` | `-v -race -short -cover -failfast -run -count -timeout` |

There is no `make`, `git`, `npx`, `npm exec`, `python -c` or any other program, and no program of the folder run by itself. Content is
checked with file checks. You can still give any of these yourself, as `--check "make test"` without `--draft`.

A script that `python`, `node` or `coverage run` is given is a file in the folder, and not below `node_modules`, `venv`,
`site-packages`, `vendor`, `target`, `dist`, `build`, a folder whose name starts with a dot, or a folder that has a `pyvenv.cfg`. A
word that begins with `@` is refused. A path outside the folder is refused: as a word of its own, after `=`, or joined to an option
(`-oC:\x`, `--out=../x`); a short option may have no path joined to it at all. The one exception: after `--url` or `--base-url` a
value that starts with a single `/` is taken as a part of an address.

For `npm`, `pnpm` and `yarn` the card shows, under the command, the script of `package.json` and its `pre` and `post` scripts, each
line whole (your package manager may skip `pre` and `post`). The card is refused if such a line is longer than 100 characters, has
hidden characters or two spaces in a row, names a package manager or `run-s`, would wait for you anyway (`git push`), or if the
script is named `deploy`, `publish`, `release` or `push`.

**A script or a test of the folder can still do anything that you can.** So can a config of the folder, what a `package.json` line
calls, and a build script of cargo or go. The list limits what the model can put on a command line; it is no sandbox, so read what
the commands run. Tools also write what they always write (caches, `.coverage`, build outputs), and `uv run`, `cargo` and `go` may
fetch packages.

The card is short enough to be read before the question: every check, protected pattern and question has a number of its own, with
each word in quotes, at most 8 checks, 4 patterns and 3 questions, no long word or text, and at most 30 rows of 80 columns. In a
question, runs of spaces are made one space. A command, a file name or a text to look for with two spaces in a row is refused
(spaces at the ends of a text are dropped). A card with characters that show as nothing or as another kind of space is refused. If
the model finds no check at all, nothing is made and you are told so.

The drafting run costs what a short run costs. It is in `worker usage` as "drafting checks" and counts for the caps of the day. It is
asked to read only. Claude Code, Codex and the built-in engine are held to that; a command engine of yours is not, and if the folder
changed while it drafted, the card is not used. Without a terminal the card is printed and no task is made (exit code 3), so the run
is paid for all the same. `--draft` does not go with `--check` and the other checks of your own, nor with `--run`, `--at` or `--every`.

## Continue by itself

A failed check stores a next time: after 5 minutes, then 30 minutes, then 2 hours, then 09:00 the next
morning, then daily. An engine can ask for a different time.

Something must be running to act on it:

```powershell
worker up --no-browser     # runs due work and serves the web page; without the flag it opens a browser
worker tick                # runs what is due once
worker autostart status    # is the operating system running ticks?
worker autostart off
```

`worker autostart on` (not run here) asks the operating system to run `worker tick` at login and every
minute. `worker doctor` shows when the last tick was.

A computer that is asleep, switched off or logged out runs nothing. Work that fell due meanwhile runs
once when it is next on.

All work together:

```powershell
worker status              # does work go on, what runs, what comes next
worker pause               # finish what runs, start nothing new, also after a restart
worker stop                # end what runs with its programs, also in other windows; nothing starts, not even by the timer
worker resume              # go on after either; after a stop `worker up` does it too
worker awake on            # keep this computer from falling asleep while there is work; off by default
```

`worker awake on` works while `worker up` runs, when something runs or is due within 15 minutes. The
screen may go off, and closing the lid still sends the computer to sleep. A schedule that looks at least
every 15 minutes keeps it awake all the time.

Start later or repeat:

```powershell
worker do "check the build" --check "python check.py" --at "tomorrow 9am"
worker do "weekly report" --file-check report.md --every "weekday 9am" --write
```

`--at` also takes forms such as `in 2h`. `--every` takes forms such as `weekday 9am`, `day 18:00`,
`monday,friday 9am`, `30m` and `2h`. Times are in your computer's time zone, and `worker` prints what
it understood. `--detach` creates a task and returns at once. `--watch` stays through later attempts
until the task is done or needs you.

To see wake-ups in a calendar app:

```powershell
worker calendar                        # a private link, served while `worker up` runs
worker calendar --export wakes.ics     # a copy to import
worker calendar --rotate               # replace the link
```

Anyone with the link can read your task titles and whether schedules worked, but not their output. Online calendar services cannot reach your computer,
so import the exported file there.

## Schedules

Work that comes back has its own command. Each time is a task of its own, with its own proof. Ask first
whether it needs a model at all.

### A job: the same command each time, no model

```
$ worker schedule add "Weekly numbers" --every "monday 8am" --run "python report.py" --env REPORT_TOKEN
$ worker schedule add "Backup check" --every "day 23:00" --run "python verify.py" --if-it-fails agent
```

- The command runs without a shell, in the folder, and everything it starts ends with it. Give `--run` more
  than once for several steps; the first one that fails stops the rest. `--timeout 10m` limits each (5m if
  you give none, at most 1h).
- Exit code 0 is the proof. `--check`, `--file-check` and the other checks can add to it.
- It gets none of your keys. `--env NAME` passes one variable, read where the job runs (the shell of
  `worker up`, or what autostart starts). Its value is never stored, and is taken out of the output.
- `--tell failure` (the default) notifies you once for each reason, until the job has worked again.
  `always` tells each time, `change` when the result or the output differs from the last one.
- `--if-it-fails agent` starts one ordinary task for each failure reason, with the output as data. It reads only,
  unless you give `--write`. It cannot change the job.
- The script files that the command names, in the folder, are remembered. If one changes, the job waits:
  look at it, then `worker accept ID`, or put it back and `worker wake ID`. Files that these scripts load
  are not remembered; add them with `--protect`.
- A job that is cut off (the computer stops, say) runs once more, so write it to bear that.
- Jobs work only on your own computer.

To change a job, give `edit` what should be different. What is not given stays.

```
$ worker schedule edit 3f9a --run "python report.py --weekly" --env REPORT_TOKEN --tell always
```

It first shows what would run: the commands, the variable names, and the text of the script files, marking the
ones that changed since you last accepted them. It changes only after you say yes (`--yes` where there is no
terminal). The history stays. `--run` and `--env` replace the whole list; `--no-env` takes all variables away.
A run that waits because a script changed is dropped, and a job that is running now cannot be changed. An
agent cannot change the command of a job; it can propose a new job, which waits for your yes.

`worker schedule suggest` looks at agent schedules whose last five proven runs ran the same commands and
wrote no file themselves, and prints the `schedule add` line that does the same without a model. It calls no
model. Where an engine does not record what it ran, it says that it cannot tell. The line appears once under
`worker schedule` too. With `--replaces ID` the old schedule is paused, not removed.

### An agent schedule

```
$ worker schedule add "Sort the inbox folder" --every "weekday 9am" --file-check summary.txt --write
Scheduled every weekday at 09:00 (Asia/Calcutta).
Next: Mon 28 Dec 2026 09:00 Asia/Calcutta (UTC+05:30), in 3 days.
      Tue 29 Dec 2026 09:00 Asia/Calcutta (UTC+05:30), in 4 days.
```

`add` takes what `do` takes: checks, protected files, engine, model, access, bot, limits. `worker do --every`
is a short form of it. If nothing on your computer runs due work (`worker up` or `worker autostart on`),
`add` and the list say so before anything else.

| Command | What it does |
|---|---|
| `worker schedule` | the list: kind (job, watch or agent), next time, last result, tokens in 7 days, and what is wrong |
| `worker schedule show ID` | the rule, the next five times, the last results and what each used |
| `worker schedule history ID` | every time it was due: started, skipped and why, proven or not |
| `worker schedule edit ID --every "monday 8am"` | a new time from the next run on; the history stays |
| `worker schedule pause ID --until "monday 9am"` | nothing starts until then; without `--until`, until `resume` |
| `worker schedule run ID` | once, now; the plan stays |
| `worker schedule remove ID` | it never starts again |
| `worker schedule preview "last friday 5pm"` | what the words mean, with the next five exact times |

To spend no tokens when nothing changed, add `--if-changed` with files or an address,
`--if-output-changed` with a command, or `--unless-checks-pass`. As a safety check, a watched schedule also
starts once a day without a change; `--only-on-change` switches that off.
`--day-tokens` and `--day-usd` limit all runs of one day together.

An agent can propose a schedule, a job, or a change to its own, with its `schedule` tool. For a job you see
the exact command and the text of its scripts. Nothing runs until you say yes: `worker schedule show ID` shows the goal, the next three times, the engine, the access and the
checks, and `worker approve ID` or `worker deny ID` answers. A proposal expires after 7 days.

**Each run has to do its own work.** The file that the last run wrote is still in the folder, and it does not
count for this run. A run counts when it has written the file again, also with the same content. Nothing is
deleted. If it did not write it, you read `Not checked: summary.txt is still the one from an earlier run. This
run did not write it.` and why:

- With a check on a file, the run is not done. The agent hears the reason and tries again. In a schedule that looks
  for changes, a change can need nothing to be written. There the agent hears it once; if it then ends well and
  still writes nothing, the run closes as not checked, you get a notice, and the schedule goes on looking.
- With a check by a command, TheWorker can only see which files the command and its scripts name. So it asks you
  whether the result counts, and the schedule goes on.
- A command that names no such file, such as your tests, is about a state. If it passed before the run too, the
  history says `Done, but not checked`.

Your own files, which no run wrote, need not be written again.

A single task is shown as `Done, but not checked` too if all its checks passed before it ran. If one of them failed
before and passes now, the task is proven.

**Nobody has to answer.** A schedule without checks asks you whether each result is done. If you do not say,
the next run replaces the waiting one: it closes as "not judged", counts neither as proven nor as failed, and
its result stays readable with `worker log ID`. The list shows what the newest one said and how many older ones
were not judged. A run that asks a real question, or waits for an approval or a sign-in, holds the schedule
until you answer, and the list says that it stands still.

`worker schedule`, `show` and `history` take `--json`.

When a schedule fails three times in a row for the same reason, the list says so. It goes on. A run that
stopped after its last attempt ends as failed at the next time, so that it does not hold back the later ones.


`--engine auto`, the default, picks among the engines that can run, and changes its pick only when
your own proofs show another engine does better on the same kind of task (at least 10 tasks each).
`--engine NAME` always uses that one. `--model NAME` passes a model name to the engine.

Settings are in `config.toml` in the data folder. `worker init` writes it with examples commented out.
These examples load without errors; only the command engine was run.

```toml
# Claude Code and Codex are on by default when installed and signed in.
[engines.claude]
model = "haiku"
effort = "low"
pass_env = ["ANTHROPIC_API_KEY"]   # your variables the engine may see; none by default

[engines.codex]
enabled = false
```

Any program can be an engine:

```toml
[engines.mytool]
argv = ["python", "C:/path/to/agent.py"]
# prompt = "file"            # then put {prompt_file} in argv; the default is stdin
# output = "jsonl"           # with text_key = "..." ; the default is plain text
# env = ["MYTOOL_API_KEY"]   # variables it needs
```

The program gets the task as text on standard input. What it prints is its answer, and a non-zero exit
means the run failed. It also gets `WORKER_RUN_ID`, and for a task `WORKER_TASK_ID` and `WORKER_GOAL`.
The last line it prints can say what it wants:

```
NEXT: 2 h waiting for the build
ASK: Which colour do you want?
CANNOT: the reason
```

A command engine runs with your own rights. TheWorker cannot limit what it reads or changes, even
when you leave out `--write`, in `worker do` or in chat.

There are presets for `gemini`, `opencode` and `aider` (`preset = "aider"` under `[engines.aider]`).
None has been run with the harness.

The built-in engine needs a model, billed to your own key. The key stays in an environment variable;
the file holds only its name.

```toml
[engines.native]
model = "claude"             # the name of a model below

[models.claude]
api = "anthropic"
model = "claude-opus-5-6"
key_env = "ANTHROPIC_API_KEY"
window = 1000000             # the most tokens the model can read at once

[models.sarvam]
api = "openai"               # any server that speaks Chat Completions
model = "sarvam-105b"
base_url = "https://api.sarvam.ai/v2"
key_env = "SARVAM_API_KEY"
max_tokens = 4000
window = 128000
extra = { reasoning_effort = "none" }
price = { input = 0.11, cached = 0.003, output = 0.28 }  # US dollars per million tokens

[models.local]
api = "openai"
model = "my-model"
base_url = "http://127.0.0.1:8080/v1"   # a server on your own machine, no key
```

Everything the built-in engine reads stays in its conversation until that is nearly full. Then the
harness makes room: old, large search and read results go, and the lines of them that were used stay. What
was said, decided and changed stays word for word, and the model can ask for a full text again. "Nearly full"
is three quarters of `window` but at most 200,000 tokens, or 100,000 for a model without a `window`, so set it.

Two optional settings:

```toml
[context]
limit_tokens = 60000         # make room at this size, whatever the window is
scout = "sarvam"             # a model from [models] that reads files for the `find` tool
```

A lower limit makes each call of a long conversation smaller, but the model may need something that is gone.
In the latest round of [the benchmark](../bench/README.md) keeping everything gave the most right answers, so
set a limit only when long conversations cost too much.

Claude Code and Codex handle their own conversations. They get `find` from the harness, and without a `scout` it
ranks lines by their words. The built-in engine searches by itself, unless `[engines.native]` has
`search = "find"`.

### What each model did, and trying a cheaper one first

```powershell
worker do "fix the date bug" --check "python -m pytest -q" --write --class code   # the kind of work
worker models                                                # also in Settings, under Models
worker models first claude/haiku --class code --max-usd 1    # shows what it covers, then asks
worker models stop 3f9a21                                    # back to the usual model
worker models add claude/haiku --price 1 0.1 5               # may be suggested; dollars per million tokens
```

Models are counted by kind of work and folder, from the first try at each task, because the second one gets what
was too hard for the first. Under 20 first tries nothing is concluded.

With `first`, or with your yes to a suggestion, the cheaper model tries first and the usual one goes on when the
checks fail. One task in five still starts with the usual model, so that both can be compared. It takes part only
in tasks that name no engine or model and that commands or files alone decide, never in work of a bot or with
full access. With a limit in money it is every second task at the start, until 5 of these costs are known.

It ends by itself when it has lost what you allowed, or when a model, an address or a version is another than you
said yes to. At most one run goes over the limit. What was lost is an estimate: nobody knows what the usual model
would have cost for the same task, so its average at the tasks that it began in this trial is used. Until 5 of
these are known, all that failed tries cost counts as lost. Whether it saves is said only from the tasks after
that start.

- Your yes covers how the engine gets to the model: its address, a cloud such as Bedrock or Vertex, another
  `command`, a proxy, and the variables in `pass_env`. Of a value that may be a key only a short hash is kept. If
  the value changes, you are asked again, except for the keys that AWS renews by itself. The yes does not see what
  Claude Code's or Codex's own settings files say.
- A suggestion compares prices. It does not know whether the model can do the work.
- In your own folder nothing is reset after a failed try: the usual model goes on with what is there.
- Codex does not say what a run costs, so its models are never suggested, and a trial of one needs
  `--max-tokens` or `--max-tries`.
- The rule was tested with simulated tasks, not with real models.

## Skills

A skill is a folder with a `SKILL.md`. It is used only after you approve its exact bytes, and a
changed byte needs a new approval. A signature on a skill says who made it, not that it is safe.

```powershell
worker skills list
worker skills show review-a-diff        # text and scan results
worker skills approve c63d4bad          # the digest from the list; --yes without a terminal
worker skills add ./my-skill
```

To put a skill where Claude Code or Codex reads it:

```powershell
worker skills place review-a-diff --for claude          # this project: .claude/skills
worker skills place review-a-diff --for codex --user    # your user folder: .agents/skills
worker skills unplace review-a-diff --for codex --user
# without --for, the one of claude and codex that can run here is used
```

The list shows how many tasks passed and failed with each skill on this computer. A skill becomes
`supported` after passing on three separate tasks with no recent failure. It is suspended when three of
its last five tasks fail, or two fail and none passed. A use is counted through the harness's own
tools, or when an engine reports that a run loaded an unchanged placed copy, so a command engine
leaves no record. A count shows what happened, not that the skill caused it.

[Skills](SKILLS.md) covers places, publishing, updates and measuring whether a skill helps.

```powershell
worker skills suspend my-skill --reason "wrong output"
worker skills rollback my-skill
worker skills revoke c027b25c --reason "bad"      # cannot be undone
worker skills log my-skill
```

Skill scripts stay off unless you approve with `--allow-scripts` (not run here). They run with your
own rights.

Sharing through a folder:

```powershell
worker skills publish review-a-diff ../index --as me     # prints your key mark
worker skills search review --from ../index --trust KEYMARK
worker skills install review-a-diff --from ../index
```

Get the key mark from the publisher by another route before you trust it. An installed skill is a
candidate and still needs your approval. A git repository or https address as the index was not run
here.

`worker skills run NAME` runs the command of an approved skill that has one, and `worker skills restore` and `expire` bring a suspended one back or set its last day. Scripts that jobs leave behind are skills too: see [saved work](SAVED-WORK.md).

## Chat and web page

```powershell
worker                      # chat in this folder (same as `worker chat`)
worker chat --write         # let the engine change files
worker up                   # web page and due work; opens a browser (run here with --no-browser)
worker up --no-browser --port 9000
worker web --port 9000      # web page only; does not run due work
```

In the terminal chat, `/task` turns the talk into a task, `/tasks` lists unfinished ones, `/engine`
changes the engine and `/quit` leaves.

`worker up` prints a link. The link carries a key that changes at every start, so use the one in your
terminal. The page lists tasks and chats, shows each task's proof and next time, asks for approvals,
and has pages for the calendar, engines and skills. "Make it a task" offers the checks above, a repeat,
and what the agent may do. "Do anything" waits for your approval, which you give on the page or with
`worker approve 3f9a` (`worker deny 3f9a` refuses; not run here).

The page is served to this computer only.

## Hosting for others

Hosted mode has logins and separate data for each person. It never runs commands or the Claude Code or
Codex programs on the server, so the only engine is the built-in one, with a model key that you, the
operator, pay for. Set that up in `config.toml` as above.

```powershell
worker web --hosted --invite                                   # prints a one-time signup code
worker web --hosted --admin Sam                                # Sam manages the accounts from now on
worker web --hosted --port 8798 --public-url https://worker.example.org
```

`--public-url` is the https address that people reach the server at. Signing in to a connection that needs
a browser sign-in (see Bots and connections) does not work without it, and the server says so when it
starts, with the names of the connections. Its host name is allowed by itself; `--allow-host` adds others.

The server listens on `127.0.0.1` unless you set `--host`. Put it behind an HTTPS reverse proxy: the
sign-in cookie is sent over HTTPS only. If the proxy is on another machine, add `--proxy ADDRESS`
(not run here). Starting the server and printing a code were tried here; signing up through a proxy was
not.

Hosted tasks are read only and use file, receipt or your-own-word checks, not commands or web
addresses. Each person has at most 20 open tasks and 500,000 tokens a day. A signup code lasts 14 days.

Claude's and OpenAI's terms limit what a hosted service may do with their models and logins. Read the
[summary and links](../../docs/research/harness-engines.md#terms-subscription-logins-versus-api-keys)
before you serve anyone. It is not legal advice.

## Bots and connections

A bot has a name, instructions, members and connections to other services over MCP. Each connection
uses one kind of account: the bot's (`shared`, the default) or each person's own (`per-person`). A
call waits rather than use any other. The rules are in [CONNECTIONS.md](CONNECTIONS.md).

The commands below were run against the stand-in service in this repository, not a real one. Start
it in a second terminal with `uv run python tests/connect/standin.py --port 8931`.

```powershell
worker bots add helper --instructions "Be brief."
worker connections add helper http://127.0.0.1:8931/mcp --name notes --yes
worker signin helper/notes                # opens the browser and waits
worker connections                        # which account each connection uses
worker connections show notes             # the tools, and which run without asking
worker connections tools notes allow add_note    # or ask, or off
worker connections mode notes per-person --yes   # says what is deleted and restarted
worker signins                            # who is signed in; `signins remove ID` signs out
worker calls                              # what was called, and what waits for you
```

`--yes` accepts the sign-in address that was found, or the change of account, without asking.
Instead of an address you can give a preset name: `linear`, `notion`, `github`, `slack`, `gmail`,
`google-drive` or `google-calendar`. None of them was tried with a real account. A plain key and an
app's client secret are asked for at a hidden prompt; no command takes one as an argument.

Give a bot work with `worker do "..." --bot helper`, or talk to it with `worker chat --bot helper`.
When a call needs you, the terminal shows the bot, the service, the account and what will run, and
goes on by itself once you have signed in or said yes. Without a terminal, `do` exits with code 3
and prints the command to run: `worker signin ID`, or `worker calls approve ID`. The engine has to
support the harness's tools; a command engine cannot use connections. `do --bot` and `chat --bot`
were tested with a stand-in engine, not with Claude Code, Codex or a model.

### Set up a bot

```powershell
worker connections find notes                 # the official registry; the first time it is copied here, 10 minutes
worker connections others                     # what Claude Code, Codex, Cursor and others have here
worker connections bring helper claude-code files --keep NOTES_KEY
worker connections bring helper copied.txt    # or a text you copied: JSON, a command, an address
worker connections command helper/files       # what exactly would run, and its digest
worker connections approve helper/files       # it does not run before this; only at a terminal
worker connections value helper/files NOTES_KEY    # typed at a hidden prompt; --plain if it is no secret
worker connections check helper/files         # does it answer, and with which tools
worker connections try helper/files list_notes '{"limit": 3}'
worker connections tests helper/files         # the tests so far
```

Some services are a program on your computer. It can do everything you can do, so add it only if you trust who
made it. A package is fetched only after your yes: `command` shows its version and the checksum from the
registry, and `approve` then fetches it and what it needs. All its files are checked at each start, and a
changed command needs a new yes. An npm package needs Node.js on your computer and a Python package needs uv:
`command` says so before your yes, and `worker connections` shows the service as "Not ready" until it can be
started. After you have installed it, `check` is enough. If nothing fixes what a
command runs, such as with `uv run` or a program that the harness does not know, `approve` needs
`--any-version` too. `command` lists the files that are checked at each start; what your own scripts load is
not checked. Every yes to a program or a skill is told to all admins of the bot. A server has no programs. `--keep` copies a value
from the other program's settings; without it, no value is copied.

```powershell
worker bots skill helper add ./my-skill       # or a zip, or a https://github.com/... folder
worker bots skill helper use my-skill         # shows it, or what differs from the one that is on
worker bots skills helper
worker bots save helper                       # writes helper.bot.json, without keys or sign-ins
worker bots open helper.bot.json              # makes a bot that is off, with all to approve again
```

These were run with an npm package, `@modelcontextprotocol/server-sequential-thinking`, and with stand-ins.
That a package is fetched only after the yes has been tried with stand-ins of the registries only.

With 10 or more connection tools that are on, Claude Code gets its `ToolSearch` tool, so that it reads a
tool's definition when it needs it and not at every request. The harness's own tools are always loaded. A
tool that is off is not listed at all, and "ask first" asks as before. Not tried with a real Claude Code run.

## Ask about an agent at work

An agent is not disturbed by this and does not hear of it.

```powershell
worker ask                                  # which tasks there are
worker ask 3f9a                             # how it stands; starts no model
worker ask 3f9a "why did you choose port 4117?"
worker ask --sessions                       # your own Claude Code and Codex sessions here
worker ask-rules                            # whose words may go where, and what it may cost
```

The page of a task has the same under "Proof and limits". A cheap model reads what the agent was told, said and
did. What it answers is a claim; the quotes under it were looked up by TheWorker. [ASK.md](ASK.md) says who may
ask about whom, what it costs, and what it does not see. Not yet run with a real model.

## Find what was said, and forget it

```powershell
worker recall "billing port"                # what you and the agents said, with the day
worker names add invoices billing           # two names for one thing, in this folder: a search finds both
worker remember "the billing port is 4117"  # a note about this folder. --replaces NOTE: an older one holds no more
worker memory                               # which memory finds it, and how many texts it has
worker forget task 3f9a                     # also chat, project, connection, person, note
```

The search looks for words and not for meaning, and no model is asked. The page has it under "Search". `forget`
lists what goes and what stays, then asks. [MEMORY.md](MEMORY.md) says who finds what, and what cannot be deleted.

## Limits and budgets

A task stops and asks you when it reaches a limit: 12 attempts, or 3 runs in a row with no progress.
A run is stopped after 30 minutes.

```powershell
worker do "research this" --file-check notes.md --max-usd 1 --write
worker limits 3f9a --max-attempts 20     # also --max-tokens, --max-usd
worker limits 3f9a --max-usd none        # remove a money or token limit
```

A run is also stopped when its engine and all that it started use too much memory together: 8 GB, or half of
this computer's memory if that is less. TheWorker looks every two seconds. The files, the log and the use
are kept, and a fresh run follows at once. If that one is stopped for the same reason, the task asks you.
The same limit holds for commands that check a task and for jobs, which then fail. To change it, write
this in `config.toml` and start `worker up` again:

```toml
[limits]
memory_gb = 12
```

This is no wall: a program that takes a lot of memory within two seconds can pass the limit before it is
stopped. On macOS and Linux a program that starts its own session is not counted. The built-in engine runs
inside TheWorker, so of it only the commands that it starts are counted, each by itself. `worker doctor`
shows the limit and what TheWorker and its running engines use now.

A cap for a day covers all work on this computer together, and pauses it until the next day.

```powershell
worker caps --day-tokens 2000000 --day-usd 5   # part of it is kept for what you start yourself
worker caps                                    # the last seven days, the caps and paused engines
worker caps --off                              # remove them
worker retry claude                            # try a paused engine now
```

`worker doctor` and `worker autostart on` show the same seven days, the cap and any paused engine, with what
the provider said and when it is tried again.

The page does not show a provider's or a program's own words about a failure, because they can hold
addresses and keys. It says what kind of refusal it was and what happens next. The words are in the event
log on the computer that ran the work (`worker log ID`), and `worker doctor` shows them for a paused engine.

A money limit works only when the engine reports cost. Codex and command engines do not, so
`worker do --max-usd` refuses them. A command engine reports no tokens either, so a token limit
cannot be kept with it. A task that stops for one of these reasons names the command that removes the
limit. `worker show` and `worker why` say `unknown` for what an engine did not report.

An engine that may run commands has your own rights. It could run `worker approve` for its own request.
Approvals guard against mistakes by a well-behaved engine, not against a hostile one with a shell.

## Where the tokens went

`worker usage` shows what every task, chat, search and question used, by purpose, schedule, task,
engine, model or folder, and a range for what your schedules will use in the next 7 days, against
your caps. The page is under Schedules. See [USAGE.md](USAGE.md).

A run's closing text is also compared with its log: `worker show` names what it says was done and the
log contradicts or does not show. See [REPORTS.md](REPORTS.md).

## Undo, and commands that wait

```powershell
worker undo              # put back what the last run changed in this folder; it shows the list first
worker redo              # take that back
```

Before and after each run that may write, TheWorker takes a picture of the folder. Commands that
cannot be undone, such as `git push`, wait for your yes in runs with full access. [UNDO.md](UNDO.md)
says what is covered and what is not.

## What is stored and where

The data folder is `%LOCALAPPDATA%\worker` on Windows. On other systems it is the usual per-user data
folder (not run here). Set `WORKER_HOME`, or pass `--home`, to use another. Keep it off synced or
network drives.

| In the data folder | What it holds |
|---|---|
| `config.toml` | your settings; names of key variables, never keys |
| `worker.db` | tasks, runs, proofs, messages, wake-ups, approvals, skill counts, web sessions |
| `worker.db.version-5` | the copy made before an update changed the data; delete it when all works |
| `registry.db` | a copy of the official registry of services; can be deleted |
| `pictures/` | pictures of folders, by which `worker undo` goes; the exact bytes of your files, not redacted |
| `programs/` | installed packages and a folder for each program that a bot uses |
| `skills/` | each skill's bytes, by digest |
| `publisher.key` | your signing key, after you publish a skill; keep it private |
| `serving/` | while a server runs: a key with which a program of yours can tell that the server at an address such as `127.0.0.1:8765` is this one |
| `tick.log` | output of scheduled ticks |
| `sessions/`, `worktrees/`, `workspaces/` | conversations of the built-in engine, copies for subtasks, hosted users' folders |

Runs of Claude Code refuse messages from your other Claude Code sessions, which are not told so. A setting
of your organization that accepts them stands above this. A run with full access can still write to your
other sessions. Runs of Codex start without your Codex apps, plugins, hooks and agents. An old version that
cannot list its features keeps them on, and the run says so. Whether `codex queue` reaches a run is not known.

What an engine reads or is told goes to whoever runs its model. Claude Code and Codex use your own
login with them.

## Troubleshooting

| You see | Do this |
|---|---|
| `No engine can run here` | `worker engines` says why for each. Install and sign in to Claude Code or Codex, or add an engine to `config.toml`. |
| `Nothing on this computer is running ticks` | Keep `worker up` open, or run `worker autostart on`. |
| A check fails with `not installed or not on PATH` | The check runs without a shell. Use a program on PATH or a full path. |
| `python -m pytest` says `No module named pytest` | The `python` on your PATH is not your project's. Activate its environment first, or give the full path in `--check`. |
| `Protected files were changed` | If the change is intended, `worker accept ID`: it lists the files and asks for a yes. Otherwise restore them and `worker wake ID`. |
| `cost of ... is unknown, so the money limit cannot be kept` | `worker limits ID --max-usd none` |
| The web page says to open the link from your terminal | Use the newest link printed by `worker up`. |
| `Port ... is in use` | Start with `--port` and another number. |
| `All work is paused` or `All work is stopped` | `worker resume` |
| A task still waits after `worker answer` | `worker wake ID`, or have `worker up` running. |
