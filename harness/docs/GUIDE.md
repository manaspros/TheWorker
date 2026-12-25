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
a passing command waits for your yes. The list cannot be complete, because any code a command starts
can read any file. Read the check's output, and protect what matters.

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

Anyone with the link can read your task titles. Online calendar services cannot reach your computer,
so import the exported file there.

## Engines and models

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

A command engine runs with your own rights. The harness cannot limit what it reads or changes, even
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

[models.sarvam]
api = "openai"               # any server that speaks Chat Completions
model = "sarvam-105b"
base_url = "https://api.sarvam.ai/v2"
key_env = "SARVAM_API_KEY"
max_tokens = 4000
extra = { reasoning_effort = "none" }
price = { input = 0.11, cached = 0.003, output = 0.28 }  # US dollars per million tokens

[models.local]
api = "openai"
model = "my-model"
base_url = "http://127.0.0.1:8080/v1"   # a server on your own machine, no key
```

An optional `[context]` table names a `scout` model that reads files for the built-in search. How
searching and the conversation are handled is measured in [the benchmark](../bench/README.md).

## Skills

A skill is a folder with a `SKILL.md`. It is used only after you approve its exact bytes, and a
changed byte needs a new approval. A signature on a skill says who made it, not that it is safe.

```powershell
worker skills list
worker skills show review-a-diff        # text and scan results
worker skills approve c63d4bad          # the digest from the list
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
its last five tasks fail, or two fail and none passed. Only uses through the harness's own tools are
counted, so a command engine leaves no record. A count shows what happened, not that the skill caused
it.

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
worker web --hosted --port 8798 --allow-host worker.example.org
```

The server listens on `127.0.0.1` unless you set `--host`. Put it behind an HTTPS reverse proxy: the
sign-in cookie is sent over HTTPS only. If the proxy is on another machine, add `--proxy ADDRESS`
(not run here). Starting the server and printing a code were tried here; signing up through a proxy was
not.

Hosted tasks are read only and use file, receipt or your-own-word checks, not commands or web
addresses. Each person has at most 20 open tasks and 500,000 tokens a day. A signup code lasts 14 days.

Claude's and OpenAI's terms limit what a hosted service may do with their models and logins. Read the
[summary and links](../../docs/research/harness-engines.md#terms-subscription-logins-versus-api-keys)
before you serve anyone. It is not legal advice.

## Limits and budgets

A task stops and asks you when it reaches a limit: 12 attempts, or 3 runs in a row with no progress.
A run is stopped after 30 minutes.

```powershell
worker do "research this" --file-check notes.md --max-usd 1 --write
worker limits 3f9a --max-attempts 20     # also --max-tokens, --max-usd
worker limits 3f9a --max-usd none        # remove a money or token limit
```

A money limit works only when the engine reports cost. Codex and command engines do not, so
`worker do --max-usd` refuses them. A command engine reports no tokens either, so a token limit
cannot be kept with it. A task that stops for one of these reasons names the command that removes the
limit. `worker show` and `worker why` say `unknown` for what an engine did not report.

An engine that may run commands has your own rights. It could run `worker approve` for its own request.
Approvals guard against mistakes by a well-behaved engine, not against a hostile one with a shell.

## What is stored and where

The data folder is `%LOCALAPPDATA%\worker` on Windows. On other systems it is the usual per-user data
folder (not run here). Set `WORKER_HOME`, or pass `--home`, to use another. Keep it off synced or
network drives.

| In the data folder | What it holds |
|---|---|
| `config.toml` | your settings; names of key variables, never keys |
| `worker.db` | tasks, runs, proofs, messages, wake-ups, approvals, skill counts, web sessions |
| `skills/` | each skill's bytes, by digest |
| `publisher.key` | your signing key, after you publish a skill; keep it private |
| `tick.log` | output of scheduled ticks |
| `sessions/`, `worktrees/`, `workspaces/` | conversations of the built-in engine, copies for subtasks, hosted users' folders |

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
| A task still waits after `worker answer` | `worker wake ID`, or have `worker up` running. |
