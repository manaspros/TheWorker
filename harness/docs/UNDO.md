# Undo, and commands that wait for you

## Undo

Before a run that may write, and after it, TheWorker takes a picture of the folder. Tasks, chats and
jobs, with every engine.

```powershell
worker undo                  # the last run that changed something in this folder
worker undo 3f9a             # a task, a run or a chat
worker undo --diff           # what changes in each file
worker redo                  # take the undo back
```

It first shows which files come back, are removed or change, and asks. The page has the same in a
task ("Proof and limits", "Files") and in a chat.

- Only files that the run changed are touched.
- A file that you, or another run, changed since is listed and left alone. `--also-changed` takes it too.
- Each file is first moved aside and read, and only thrown away when the store holds exactly what it
  held. A save while undo works is left, or put back, and named. Size and time are asked of each file,
  so a save through a program that still has it open, or through a hard link, is seen.
- What the folder holds now is pictured first, so an undo can be undone.
- All or nothing, as far as the file system allows. An undo that was cut off is finished or taken back
  at the next start, and says which. While a program locks a file it waits, says so, and tries again.
- When an undo fails and cannot take all of it back, you are told which files are not as before, and
  what each held is put beside it as `NAME.before-undo`.
- Only you. A process of a run is refused, and nothing is undone while a run works in the folder.
- A task that was done stays done. Its page says that files were put back.
- Commits that an agent made stay. The files go back, and you are told the command that shows the commits.

**Not covered**

- Files that git ignores, such as build output. In a folder without git, a short list of names is
  left out the same way (caches, `node_modules`).
- Files that may hold keys, also when git does not ignore them: `.env` and `.env.*` (not
  `.env.example`), `*.env`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa` and the like,
  `credentials.json`, `.netrc`, `.npmrc`, `.pypirc`, and folders such as `.ssh` and `.aws`. The same
  list that keeps them from the search of the agents.
- What could not be read when a picture was taken, such as a file that a program had locked.
- What is behind a link or a junction, and repositories inside the folder, also one whose `.git` the
  run removed.
- A folder over the limits. The run goes on, and you are told in the task and by `worker undo`.
- Changes during a run are counted as the run's, also yours, and those of another chat or task that
  writes in the same folder at the same time. The list that you see before says which files.
- A change that keeps both the size and the time of a file, which a program that puts the old time
  back can make. Git decides the same way.

Undo never removes or replaces a file that no picture holds, and the list that you see says what it
leaves. What you changed during the run is the exception above: it counts as the run's and goes back
with it, so read the list.

**Where the pictures are.** A private git repository for each folder, under the data folder. Your
`.git`, its index, refs and settings are never written, and your hooks and filters never run. The
pictures hold the exact bytes of your files, without redaction. They are local: a hosted server has
no undo.

They are kept for 14 days and up to 2 GB, oldest first. `worker forget` removes those of a task, a
chat or a folder completely. `worker status` shows their size.

```toml
[undo]
enabled = true          # false: take none
days = 14
max_gb = 2              # all pictures
max_files = 100000      # a larger folder gets none
max_folder_gb = 2
```

## Commands that cannot be undone

`git push`, opening or merging a pull request, publishing a package, deploying, sending mail, a web
request that sends data, and dropping a database are held. The agent is told to stop, you are asked
with the exact command, and your yes lets exactly that command run once. A no is not asked again
until you write to the task. A task is not done while a command that you allowed has not run; if a
run does not run it, the task waits for you and says so. A chat has nobody to wait for, so the agent
tells you the command.

This is on for runs with full access.

```toml
[hold]
enabled = true          # false: hold nothing
every_run = false       # true: also runs without full access
patterns = ["terraform", "my-release-script *"]   # more commands to hold
```

| Engine | Held |
|---|---|
| Claude Code | yes, by a hook of TheWorker that is asked before each command |
| built-in engine | yes, at its `run_command` tool |
| Codex | no. In `workspace_write` its sandbox has no network, so a push or a publish fails there. With full access nothing holds it |
| your own command as engine | no |

A database on this computer (`-h localhost`, a SQLite file) and a request to this computer are not
held. Through `ssh` they are: there, "this computer" is another one. A request to `/api/approvals` or
`/api/undo` on this computer is held, as it could answer for you, and on the page's own port (8765) it
is refused outright, as are `worker approve`, `deny`, `undo`, `redo`, `forget`, `up` and `web`.

**What this is: a list of known forms, not a wall.** It recognises these commands, also after `&&`
and `;`, inside `bash -c` and PowerShell, behind `env X=1` and with a full path. It does not know
what a script or a task runner does (`npm run deploy`, `make deploy`), a variable that holds a
program's name, or a program that is not on the list.

**What this does not close.** As for bots (BOT-SETUP.md): this is a hurdle and not a wall. An engine
with a full shell is the same user as you. A process of a run is refused when it tries to answer an
approval or a call of a connection, or to undo, also through a server that it started itself. Your own
page asks for a token that `worker up` prints in your terminal and hands to your browser in the link
that it opens. Such an engine can still remove the variable by which it is known, let another
program such as the task scheduler start a process, make a terminal for itself, use the page's
address with a token it found, or change the harness's own files and settings. Do not give an agent
full access if that matters.

## What it costs

Measured alone on one Windows 11 computer. A run waits for one picture before it and one after it.
A picture is used again when nothing changed, so most pictures start `git` only once or twice.

A folder of 100 files (`before` + `after`, per run):

| | plain folder | git repository |
|---|---|---|
| a run that changes nothing | 0.11 s | 0.11 s |
| a run that changes a file | about 0.35 s | about 0.4 s |

20,000 files of 45 MB (`uv run python bench/undo_cost.py FOLDER`):

| | plain folder | git repository |
|---|---|---|
| first picture of a folder | 6.1 s | 6.1 s |
| a later picture, nothing changed | 0.4 s | 0.4 s |
| a later picture, 20 files changed | 1.1 s | 1.1 s |
| list of what an undo would change | 0.3 s | 0.3 s |
| undo of 20 files | 0.9 s | 1.0 s |
| disk, for all pictures of that folder | 26 MB | 26 MB |

Asking each file, and not only the listing of its folder, takes about 0.15 s of this for 20,000 files
and nothing that can be measured for 100.

The same measurement while other test suites ran on the computer was three to five times slower.
The times were taken after every file had been read once: on files that were just made, the virus
scanner looks at each one as it is first opened, and the first picture took more than three minutes.
