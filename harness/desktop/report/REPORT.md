# Desktop app trial: what works, what was measured, what is missing

25 December 2026, Windows 11, Core Ultra 9 185H, 32 GB. This is the second trial. The computer was busy the whole time (CPU 57 to 100 %), so all times are slow ones. Only fake agents and demo tasks ran. No real Claude Code or Codex run was started.

## Try it

In PowerShell, from the repository:

    & "harness\desktop\var\package-2\TheWorker trial-win32-x64\TheWorker trial.exe"

- It has its own data (`%APPDATA%\TheWorker trial 2`) and its own port (8866). The first trial can stay open beside it, and its folder and data were not touched. It does not take over the tasks of the first one.
- **Start uses the owner's real Claude or Codex plan**, once per task. Opening the window and looking around costs nothing.
- To stop it all: the sign beside the clock, "Stop everything", then "Quit". It stays stopped until "Start" is pressed.
- The folder must stay where it is, because schedules hold its path.
- The harness inside was built from the working tree on 25 December at 23:27. Files of the harness changed after that and are not in it. To take them in: `npm run runtime`, then `npm run package`.

## What changed since the first trial

| Before | Now |
|---|---|
| The app trusted a server because it had started it | It asks `127.0.0.1` for the proof first, and sends nothing else before the answer is right (`src/proof.ts`) |
| Reasons were read from sentences | `stop.why`, one fixed word |
| Pause was a restart, stop ended the process tree | `/api/work/pause`, `/go-on` and `/stop`. The tree is ended only if the server does not end within 30 s |
| Restart after an install or a sign-in | `/api/engines/look` |
| The app kept the computer awake | `/api/awake`. `power.ts` is gone, and starting after sign-in is in `login.ts` |
| The first evening always started the agent | `remember` and `follows`. An unchanged list starts nothing, tested with a real scheduled time |
| A crash at the wrong moment could start the first task twice | Each first task has a `key`. If the server does not answer, it is sent again with the same key |
| Another folder counted only after a restart | `/api/folder` |
| "Stop everything" was forgotten | It stays, see the [new page](pictures/12-stays-stopped.png) |

Two more things changed on the way. If work should end with the window, the app pauses it, and the next start ends exactly that pause. The settings now can pause and stop a server that runs in a terminal too.

### The failed start after a killed app

**Cause: the lock of the killed copy was still held, and the new copy quit without a word.** Only one copy may run, and Electron marks that with an open file. What I can show:

- The new copy behaves differently in each case. I made all of them on purpose:

| Who holds the lock | The new copy |
|---|---|
| A living copy | quits after 0.3 s |
| A frozen copy | quits after 20 s |
| Something holds the file, but no window is there | quits after about 5.3 s (once 10 s) |

- The two failed starts whose files were still there match only the last case. Their last files were written 5.2 s after the start. Windows had recorded no crash.
- In 13 of 13 normal kills the lock was free as soon as the main process was gone. In 4 of them I also watched the helper processes: some still ran, and did not hold it. So the holder was the killed main process itself, which Windows still listed for tens of seconds at full CPU. **This last step is a conclusion.** I could not make Windows keep a killed process that long again.

**Fix** (`src/lock.ts`): the copy with the lock writes down its process ID. A new copy that does not get the lock waits up to a minute if that process is dead, and quits as before if it lives. A test kills the app, holds the lock for 8 s and starts it again. The old build quits in that case, the new one opens its page.

## What works

All states of FIRST-START.md are there, in one window. The page can be used by keyboard alone.

| State | Picture |
|---|---|
| Everything ready, task in the field | [1-first](pictures/1-first.png) |
| Nothing installed, and after choosing one | [2-none](pictures/2-none.png), [2-none-get](pictures/2-none-get.png) |
| Not signed in | [3-sign-in](pictures/3-sign-in.png) |
| Working | [4-run](pictures/4-run.png) |
| Result with proof, first offer | [5-result](pictures/5-result.png) |
| Second offer | [6-second-offer](pictures/6-second-offer.png) |
| The check failed | [5-not-checked](pictures/5-not-checked.png) |
| Own words: only the person can say it is right | [5-own-words](pictures/5-own-words.png) |
| The background program did not start | [7-fail](pictures/7-fail.png) |
| Sign-in ended, plan used up | [8-fail-signin](pictures/8-fail-signin.png), [9-fail-limit](pictures/9-fail-limit.png) |
| Next start | [10-again](pictures/10-again.png) |
| After "Stop everything" | [12-stays-stopped](pictures/12-stays-stopped.png) |
| Settings, and "Stop everything" asking | [11-settings](pictures/11-settings.png), [10-stop-asks](pictures/10-stop-asks.png) |

How the five decisions were built:

1. **Every day.** The task is a watch: the app's command makes the list, and the agent starts only if the list changed. "Three easy dinners" has no list, so it asks "every week" and does start the agent each time.
2. **Whose sign-in.** One quiet line names Claude Code from Anthropic and Codex from OpenAI. The sign-in button starts their own program. The app has no sign-in form and reads no sign-in file.
3. **Lists.** Made by `app/examples.py` when the person starts the example. The agent works in a folder that holds only that list. The page can open it. Names in it are marked as data for the agent.
4. **Proof.** "Done, and checked." needs both the server's passed check and the app's own proof file. The sums come from code, never from the agent. Otherwise the page says "Not checked" and why.
5. **Order.** Nothing had to be left out completely. The gaps are listed below.

## Measured

Packaged app, started with the short PATH that Explorer gives, windows far outside the screen, same script as before (`node out/test/measure.js start|kill|clis`). The load of the computer was similar but not the same.

| What | Before | Now |
|---|---|---|
| Click to the first visible screen, first start | 0.75 to 1.5 s, one series up to 8.6 s | 0.8 to 2.3 s |
| Claude Code and Codex known (fakes) | 0.7 to 1.3 s, up to 6.5 s | 0.8 to 2.4 s |
| Click to a ready background program | 7.5 to 14.5 s | **2.5 to 4.8 s** |
| Click to a started first task, Enter pressed at once | 15.7 to 23.8 s | **3.0 to 4.2 s** |
| Next start, background program off: click to the page | 7.0 to 11.0 s | **2.7 to 6.0 s** |
| Next start, background program on: click to the page | 0.7 to 3.3 s | 0.6 to 1.6 s, once 5.3 s |
| Memory of the app with its window | 230 MB private, 490 to 640 MB working set | 233 to 243 MB private, 520 to 640 MB working set |
| Memory of the background program | 55 MB private, 70 MB working set | 60 MB private, 80 MB working set |
| Package with Python | 486 MB | 534 MB |
| Of that, Python and the harness | 128 MB | 176 MB |

"Now" is three first starts and five to six next starts. The first task no longer needs a second start of the background program: the tests count exactly one, also after an install and a sign-in. The package grew by 48 MB, all of it `pydantic-monty`, a new dependency of the harness. Its `monty.exe` alone is 36 MB.

Inside the harness, best of three: loading `web/app.py` 1.4 s (before 3.4 s), making the app 0.5 s, all else 0.2 s. The port check that took 2.0 s is gone.

Presses and typed fields up to the started task are the same as before:

| Case | Presses | Fields |
|---|---|---|
| All ready | 1 | 0 |
| Installed, not signed in | 2 | 0 |
| Nothing installed | 4 | 0 |

The maker's own pages for installing and signing in come on top.

### What happens to running work

| Event | Result |
|---|---|
| Window closed | The demo task finished, one run |
| App ended normally | The demo task finished, and the next app connected to the same background program |
| App killed | The background program lived on, the demo task finished, one run |
| Background program killed, app open | Its running command ended too. The app had a new one after 4.1 s (before 6.9 s). The task started again by itself and was done 115 s after the kill (before 118 s), two runs. The demo itself takes 20 s |
| "Stop everything", then a new start of the app | Nothing runs. After "Start" the task that was cut off is done |

### Finding Claude Code and Codex

Both were found with the short PATH, with and without the PATH from the registry, and with version and sign-in, in under 1 s. The detached harness without a terminal also got "signed in" from both, by their own status commands. That does not prove that a real run works there.

### Tests

28 unit tests and 18 end-to-end tests pass on the final code. The end-to-end tests drive the real app with fake agents, three at a time. One of them waits for a real scheduled minute and takes about a minute.

    npm test ; npm run e2e

## What the harness could still add

1. **Clear old results before each run.** A repeat without a list ("Three easy dinners") finds the answer of last week in its folder. If the agent then writes nothing, the old answer passes the check. The same holds for "run now" on any repeat. A command that runs before the work would solve it.
2. **End without a stop.** `/api/work/stop` is remembered, so the app still ends the process when work should end with the window. Nothing runs at that moment.
3. **On the page**: a line on what happened since the last visit, the cursor in the field, a link to the app's settings. The sign-in window of a connection needs the page's session, so it fails in the normal browser that the app sends it to.
4. A failed check waits 5 minutes for the second try. If the person changes a file during the run, that also counts as failed and costs a second run.
5. **`monty.exe`** could be loaded when code mode is first used, to keep the package small.

## Known gaps

- While it works, the page says only "Claude is working on it", not the single steps.
- At a limit the server goes on by itself, so the page says when, and offers "Don't start it again" instead of a question.
- Work goes on after closing the window until the second question is answered with no.
- After a kill in the worst case (the old copy is held for long), the new window appears only after some seconds, and nothing is shown until then.
- The harness writes its proof file on Windows only with Python 3.12.4 or newer. The package has 3.12.11.

## Not checked

The change of the lock on a really slow end of a process (the test holds the file instead). Keeping the computer awake for real: only the switch was tested, with no work due. macOS, Linux, a real restart of the computer, signing, an installer, updates. The sign beside the clock itself (its menu was tested, not the icon), the maker's real sign-in window, a real login item: their code ran only against fakes, because nothing may be registered here. No real model has done the three examples, and no real person has tried the first start.

## What stays, what goes

**Keep**: the window with its rules, `programs.ts`, the first start, the examples with checks by code, Python as its own folder.

**Throw away**: `starter.ts` (a service of the account takes over).

**Move to the server later**: the examples and their proofs, so that the web page and the bots have them too.

**From Packager to electron-builder**: the runtime as `extraResources`, an NSIS target for one user, the fuses in `afterPack`, a signature, an update feed. One folder per version, and the schedules must not hold the path of the old one.
