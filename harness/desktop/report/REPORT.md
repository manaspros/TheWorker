# Desktop app trial: what works, what was measured, what is missing

25 December 2026, Windows 11, Core Ultra 9 185H, 32 GB. The computer was busy with other work the whole time (CPU 60 to 100 %), so all times are slow ones. Only fake agents and demo tasks ran. No real Claude Code or Codex run was started.

## Try it

In PowerShell, from the repository:

    & "harness\desktop\var\package\TheWorker trial-win32-x64\TheWorker trial.exe"

- It has its own data (`%APPDATA%\TheWorker trial`) and its own port (8865). A running `worker up` is not touched.
- **Start uses the owner's real Claude or Codex plan**, once per task. Opening the window and looking around costs nothing.
- To stop it all: the sign beside the clock, "Stop everything", then "Quit".
- The folder must stay where it is, because schedules hold its path.
- The harness inside was built on 25 December at 16:27. After changes there: `npm run runtime`, then `npm run package`.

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
| Settings, and "Stop everything" asking | [11-settings](pictures/11-settings.png), [10-stop-asks](pictures/10-stop-asks.png) |

How the five decisions were built:

1. **Every day.** The task is a watch: the app's command makes the list, and the agent starts only if the list changed. One exception is left, see server item 3. "Three easy dinners" has no list, so it asks "every week" and does start the agent each time.
2. **Whose sign-in.** One quiet line names Claude Code from Anthropic and Codex from OpenAI. The sign-in button starts their own program. The app has no sign-in form and reads no sign-in file.
3. **Lists.** Made by `app/examples.py` when the person starts the example. The agent works in a folder that holds only that list. The page can open it. Names in it are marked as data for the agent.
4. **Proof.** "Done, and checked." needs both the server's passed check and the app's own proof file. The sums come from code, never from the agent. Otherwise the page says "Not checked" and why.
5. **Order.** Nothing had to be left out completely. The gaps are listed below.

## Measured

Packaged app, started with the short PATH that Explorer gives, windows far outside the screen (`node out/test/measure.js start|kill|clis`).

| What | Result |
|---|---|
| Click to the first visible screen, first start | 0.75 to 1.5 s in 11 starts in a row; 1.2 to 8.6 s in 6 starts of another series |
| Click to being able to type | the same moment |
| Claude Code and Codex known (fakes) | 0.7 to 1.3 s; up to 6.5 s in the slow series |
| Click to a ready background program | 7.5 to 14.5 s |
| Click to a started first task, Enter pressed at once | 15.7 to 23.8 s |
| Next start, background program off: click to the page | 7.0 to 11.0 s |
| Next start, background program on: click to the page | 0.7 to 3.3 s |
| Memory of the app with its window | 5 processes, 230 MB private, 490 to 640 MB working set |
| Memory of the background program | 1 process, 55 MB private, 70 MB working set |
| Package with Python | 486 MB |
| Package without Python | 358 MB, so Python and the harness are 128 MB |

I could not explain the slow series. Some of its starts came right after building the package. It is worth measuring again on a quiet computer.

The first task needs about twice the time of the background program because that is restarted once (server item 7) before the task goes out.

Presses and typed fields up to the started task, counted in the end-to-end tests:

| Case | Presses | Fields |
|---|---|---|
| All ready | 1 | 0 |
| Installed, not signed in | 2 | 0 |
| Nothing installed | 4 | 0 |

The maker's own pages for installing and signing in come on top.

### Where the seconds go

Inside the harness, best of three runs, 6 s in all:

| Step | Time |
|---|---|
| Loading `web/app.py` | 3.4 s |
| of that, one password hash made at load time, `web/auth.py:77` | 1.7 s of CPU, 2.1 s on the clock |
| "Is the port in use", `cli/serve.py:112` | 2.0 s |
| Everything else | 0.6 s |

**About 4 of 6 seconds are two lines.** Windows answers a connection to a closed local port only after 2 s. A bind with `SO_EXCLUSIVEADDRUSE` answers at once. The dummy hash can be made at the first login. Neither fix was tried, because the harness was not mine to change.

### What happens to running work

| Event | Result |
|---|---|
| Window closed | The demo task finished, one run |
| App ended normally | The demo task finished, and the next app connected to the same background program |
| App killed | The background program lived on, the demo task finished, one run |
| Background program killed, app open | Its running command ended too. The app had a new one after 6.9 s. The task started again by itself and was done 118 s after the kill, two runs. The demo itself takes 20 s |

### Finding Claude Code and Codex

Both were found with the short PATH, with and without the PATH from the registry, and with version and sign-in, in under 1 s. The detached harness without a terminal also got "signed in" from both, by their own status commands. That does not prove that a real run works there.

### Tests

27 unit tests and 13 end-to-end tests pass on the final code. The end-to-end tests drive the real app with fake agents, and one of them fails when a window's script does not run. In the round before, with four at a time on a full computer, three failed on time limits (20 s to notice a sign-in or an install, 12 s for a demo). They passed when run alone, and now have more time. Expect that on a slow test computer.

    npm test ; npm run e2e

## What the harness has to add

In order of value.

1. **Faster start**: the two lines above.
2. **Proof that a server is ours**, before the app sends anything. `_serve` in `cli/serve.py` writes a file that only this user can read, with process ID, port and a random key, and removes it at the end. A route in `web/app.py` answers a random question with an HMAC made with that key. Until then the app connects only to a harness that it started. Another one needs its link in the advanced setting.
3. **A watch that already knows its first list.** The first look of a new watch always starts the engine (`_after_schedule` in `core/watches.py`), so the first evening costs a run even if nothing changed.
4. **The reason of a stop as a word, not a sentence** (`limit`, `sign_in`, `away`), and whether the time comes from the maker. `stageOf` in `src/first.ts` reads it from the words for now, marked STAND-IN.
5. **A key against double starts** in `POST /api/tasks`. If the app dies between sending and saving, the first task can start twice.
6. **A pause and a clean stop** as routes. Pause is now a restart as `worker web`. Stop ends the process tree.
7. **Look for the engines again on request.** `_PROBE_S` in `core/tick.py` is 300 s, so the app restarts the harness once after an install or a sign-in. That is why the first task takes longer than the harness itself.
8. **Default folder** changeable while it runs (`default_workspace` in `web/deps.py`).
9. **Staying awake in the server**: hold it while a run goes on or is due within 15 minutes. `PowerSetRequest` on Windows, `caffeinate -i -w PID` on macOS, `systemd-inhibit` on Linux.
10. **On the page**: a line on what happened since the last visit, the cursor in the field, a link to the app's settings. The sign-in window of a connection (`webui/src/Connect.tsx:172`) needs the page's session, so it fails in the normal browser that the app sends it to.
11. A failed check waits 5 minutes for the second try. If the person changes a file during the run, that also counts as failed and costs a second run.

## Known gaps

- `again` is the harness's normal page, without the line about the last visit.
- While it works, the page says only "Claude is working on it", not the single steps.
- At a limit the server goes on by itself, so the page says when, and offers "Don't start it again" instead of a question.
- Work goes on after closing the window until the second question is answered with no.
- After a killed app, a new start failed in 3 of 3 runs of one measurement and worked in all 13 later ones. The failed copies quit by themselves, and killed processes stayed listed for tens of seconds at full CPU, so the old copy's lock is the likely cause. I did not see it directly. The app now writes `already-open` to `app.log` when it happens.
- A stopped harness starts again if a start after sign-in is registered later. The real app has to remember "Stop everything".

## Not checked

macOS, Linux, a real restart of the computer, signing, an installer, updates. The sign beside the clock itself (its menu was tested, not the icon), the maker's real sign-in window, a real login item and real staying awake: their code ran only against fakes, because nothing may be registered here. No real model has done the three examples, and no real person has tried the first start.

## What stays, what goes

**Keep**: the window with its rules, `programs.ts`, the first start, the examples with checks by code, Python as its own folder.

**Throw away**: `starter.ts` (a service of the account takes over), `power.ts` for staying awake (the server does it), pause by restart, the reading of reasons from words.

**Move to the server later**: the examples and their proofs, so that the web page and the bots have them too.

**From Packager to electron-builder**: the runtime as `extraResources`, an NSIS target for one user, the fuses in `afterPack`, a signature, an update feed. One folder per version, and the schedules must not hold the path of the old one.
