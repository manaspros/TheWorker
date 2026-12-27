# The desktop app, your own machine, and setting up a bot

Plan of 25 December 2026, with what is built as of 27 December. Built: the app for this computer, servers as places
in its window, a setup file for Windows, and updates from a file. Not built: pairing, a service of the account
(the app starts the harness itself), macOS and Linux. No release is published. The reasons and sources are in
`docs/research/desktop-shell.md`, `local-and-hosted.md` and `bot-setup-and-code-mode.md` in the repository.

## What it is for

1. A person who never opens a terminal installs one app, and their own computer runs Claude Code, Codex and
   schedules around the clock.
2. If their team has a hosted server, the same app operates it. Work that needs the person's own Claude Code,
   Codex, files or commands can still run on their computer.
3. Anyone can give a bot its services (MCP), code mode and skills from the settings, without a config file.

## Part 1: the app

- **The app is a window, not the engine.** The harness runs as a background program of the person's account.
  Closing the window, or a crash of the window, stops no work. "Stop everything" is a separate, clear action.
  The program is owned by the system's own service for one user (Task Scheduler, launchd, systemd), and the app
  only sets it up, controls it and shows it.
- **It brings its own Python**, an ordinary one with the harness installed, in a folder for each version.
- **The local port proves itself.** Another program could take the port first, so the app checks a secret that
  only this user can read before it sends anything.
- **Its sign-in is in no log.** The app makes the token for the local page and hands it to the harness on its input. It is kept encrypted by the
  system (on Windows: for your account), because an engine can read your files. A program with full access under your account can still do
  what you can. If the app is
  killed in about the first ten seconds of its very first start, it cannot read the token again: then the next start ends the background program, starts a new one,
  and tries again what ran. Untried on Linux: without a key store there, the app ends and starts the background program at each of its own starts.
- **One interface. The app shows the same page that `worker up` serves. It adds only what a page cannot do:
  the tray, notices, starting with the computer, keeping it awake, choosing a folder, and finding programs.
- **First start:** find Claude Code and Codex, say for each whether it is there and signed in, offer the
  official install page or sign-in for what is missing, choose a folder, then one first task. The harness never
  reads or copies the sign-in of Claude Code or Codex. It starts the programs that the person installed.
- **"Always on" says the truth.** It holds while the computer is on, plugged in, awake, with the lid open and the
  person signed in. The harness, not the window, asks the system to stay awake while work is due. The page shows when it was away, and a missed time runs once afterwards (R1).
- **The tray** shows: working, needs you (with the number), paused, or off. A notice is sent only when something
  needs the person or has failed, and it does not contain private text on a locked screen.
- **An update never interrupts a run.** It waits until no run is active, or asks.

### Installing it (Windows)

- **One setup file, for one user, without an administrator.** It goes into `%LOCALAPPDATA%\Programs\TheWorker` and brings
  its own Python with the harness. Data goes into `%APPDATA%\TheWorker`, apart from the program and from a `worker` that you
  installed yourself. Its port is 8870.
- **The app is not code-signed, so Windows will warn.** SmartScreen will probably say "Windows protected your PC" and
  "Unknown publisher". That is right: Windows cannot tell who made the file. Only go on if you got it from the
  people who make it. We do nothing to get around the warning. A computer of a company may refuse it altogether.
- **Removing it** (Windows settings, Apps) takes the program, its Start menu entry and the entry for starting after
  sign-in. Your data stays, and the uninstaller says where. Delete that folder yourself if you want it gone.
- **It takes only an empty folder, or its own.** Each folder that the setup makes has the file `made-by-setup.txt` in it. It deletes and renames
  no folder without that, and refuses a place where something else already is. What you put *into* its folder `current` goes with the next update.
- If the app still works, setup and uninstaller ask before they end it. Without a window they refuse, unless
  they are started with `/ENDWORK=1`.
- **macOS and Linux: untried.** The packaging script has names for them, and there is no installer. Nobody has started it there.

### Updating it

- Settings, "This app", "Choose the file". There is no download from inside the app, because there is no
  published release to download from. The app does not look for updates and does not say that there is one.
- An update is two files in one folder: the setup file, and one with the same name and `.proof` at its end. The proof is a signature
  (Ed25519) over the app's name, the version, the kind of computer, the size and the SHA-256. The app has the public key in it.
  **No proof, a wrong one, the same or an older version, another program: refused,** and nothing of the file is started.
- If work runs, the app asks: wait until it is finished, or cut it off now. While it waits no new task starts. While the background
  program is just starting, nobody knows whether work runs, and that counts as running.
- The new version is unpacked beside the old one, and they change places at the end. If that fails, the old one stays.
- If the form of the data changes, the harness first makes a copy of the database beside it, `worker.db.version-<number>`.
  There is no button to go back to an older version.
- The app checks its own copy of the file, and again right before it starts it. A program that already runs under your account could still
  be quick enough to change it, and could change the installed app as well.
- This proof is ours. It does not take away the warning of Windows, and it does not protect the first install.

## Part 2: this computer and a hosted server

- The app has a list of places: **This computer**, and any server the person has added by its https address.
  Each place has its own session. A page from a server gets no power over the computer.

### Built: a server as a place

- "Add a server" takes an https address (plain http only for this computer itself). The app asks it for `/api/about`
  before it is added and each time it opens, and says in plain words if it is no TheWorker server, or one whose
  version does not fit. This is a check against mistakes: a false server can say that it is one.
- The bar above every page says where you are. It belongs to the app, and no page can change it.
- You sign in on the server's own page. The app sees and stores no password. What stays is the server's cookie, in a storage
  of that place only. "Remove" signs out and deletes it. Nothing on the server is deleted.
- **What the page of a server cannot do:** call the app, choose a folder, start or stop anything here, send notices, use camera,
  microphone, location or clipboard reading, open windows in the app, or reach a port of this computer. Links open in the normal browser, one for each
  press. It can offer a plain file (json, md, txt, csv, ics) to save, and you are asked where.
- **What it can do, as in any browser:** show anything inside its own page, and ask for files in its own form. Such a form can also ask for a **whole folder**, and then
  it gets every file in the folder that you choose. The app cannot prevent that. Choose nothing there that the server should not have.
- Its page is seen only after the server was checked again. No service worker of it runs, so nothing of a bad server stays after it was repaired.
- **A certificate error is refused,** and there is no button to go on.
- Limits: at most 12 servers. Signing in to a service for a bot from a server's page ends in the normal browser, where you may have
  to sign in to the server first. The app gives no notice about work on a server.

### Not built, and not planned for now: pairing

The messages, claims, refusals and attacks are in [PAIRING.md](PAIRING.md).

- **A paired computer** connects outwards to the server and asks for work. No port is opened on it.
- **Limits are kept on the computer, not on the server**, because a server can be taken over:
  - Only tasks of the same person run there, never a colleague's (new rule R20).
  - The person chooses folders and engines. Everything else is refused.
  - A command, a new done check or a new folder needs a yes given on that computer.
  - The person can unpair on the computer, and it works without the server.
- One piece of work is claimed by one computer for a limited time, and its result is accepted once. A result
  that comes after the claim ended is kept and shown, but does not count. Accepted work is never offered to
  another computer unless the person releases it.
- **The server asks, the computer decides.** It sends a whole task, never a command. The place of a task is
  chosen when it is made. It can be copied to the other place, not moved while it runs.
- **Sign-ins.** Pairing works with API keys from the start. Whether a hosted server may queue work for a person's
  own Claude or ChatGPT plan is not clear from the terms, so that needs a written answer first. One plan shared
  by a team is not allowed by either company. This is our reading and not legal advice.
- What goes to the server: state, a short answer, results of checks, token use. What stays: files, paths, tool
  output, transcripts, keys and sign-ins of the engines.

## Part 3: setting up a bot

This has its own pages: [BOT-SETUP.md](BOT-SETUP.md) for services, skills and a bot as a file, and
[CODE-MODE.md](CODE-MODE.md). It is part of the normal page, so it helps without the app too.

## Order of work

1. App for this computer: a trial first (does it start, find the CLIs, survive closing), then the real one.
2. Setting up a bot, in the page, so that it helps without the app too.
3. Code mode, with a benchmark before it is recommended to anyone.
4. Hosted places as a window. Then pairing a computer, with its own security review.

## Acceptance

The app has its own tests in `desktop/` (`npm test`, `npm run e2e`, `npm run test:installer`), so `scripts/verify.py` does not show these.

| ID | What must be shown | So far |
|---|---|---|
| HK01 | On a computer without Python or Node, one install gives a working page | Tested on a computer that has them, with a PATH without Python, Node, uv and git, and new empty folders for data and user. **Not on a clean computer** |
| HK02 | Work goes on after the window closes or is killed, and "Stop everything" stops it with all child processes | Tested in the trial app |
| HK03 | Claude Code and Codex are found when the app is started by a click and not from a terminal | Tested, without a real first start from a click |
| HK04 | After a restart of the computer, a due schedule runs without opening the window | Not shown yet |
| HK05 | A page from a server, or a web page in the browser, cannot use the powers of the app or the local server | Tested with a hosted server of ours on another port, and with a hostile page that tries each power. Not with a server on the internet |
| HK06 | An update waits for running work and loses nothing | Tested with two setup files made here: a running task ends first, a new one waits, the data and a copy of the old form are there. Not tested: the button that cuts work off |
| HK07 | A computer that was asleep says so, and a missed time runs once | Not shown yet |
| HK08 | Only the person's own tasks run on their paired computer, whatever the server says | Not shown yet |
| HK09 | A dropped connection at any step gives one result and never two sends | Not shown yet |
| HK10 | Unpairing on the computer ends its access at once | Not shown yet |
