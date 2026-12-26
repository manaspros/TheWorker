# The desktop app, your own machine, and setting up a bot

Plan of 25 December 2026. A trial of part 1 is being built; nothing else is. The reasons and sources are in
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
- **One interface.** The app shows the same page that `worker up` serves. It adds only what a page cannot do:
  the tray, notices, starting with the computer, keeping it awake, choosing a folder, and finding programs.
- **First start:** find Claude Code and Codex, say for each whether it is there and signed in, offer the
  official install page or sign-in for what is missing, choose a folder, then one first task. The harness never
  reads or copies the sign-in of Claude Code or Codex. It starts the programs that the person installed.
- **"Always on" says the truth.** It holds while the computer is on, plugged in, awake, with the lid open and the
  person signed in. The harness, not the window, asks the system to stay awake while work is due. The page shows when it was away, and a missed time runs once afterwards (R1).
- **The tray** shows: working, needs you (with the number), paused, or off. A notice is sent only when something
  needs the person or has failed, and it does not contain private text on a locked screen.
- **An update never interrupts a run.** It waits until no run is active, or asks.

## Part 2: this computer and a hosted server

- The app has a list of places: **This computer**, and any server the person has added by its https address.
  Each place has its own session. A page from a server gets no power over the computer.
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

The app has its own tests, `npm test` in `desktop/`, so `scripts/verify.py` does not show these.

| ID | What must be shown | So far |
|---|---|---|
| HK01 | On a computer without Python or Node, one install gives a working page | Not shown yet |
| HK02 | Work goes on after the window closes or is killed, and "Stop everything" stops it with all child processes | Tested in the trial app |
| HK03 | Claude Code and Codex are found when the app is started by a click and not from a terminal | Tested, without a real first start from a click |
| HK04 | After a restart of the computer, a due schedule runs without opening the window | Not shown yet |
| HK05 | A page from a server, or a web page in the browser, cannot use the powers of the app or the local server | Partly tested: this computer only, no server yet |
| HK06 | An update waits for running work and loses nothing | Not shown yet |
| HK07 | A computer that was asleep says so, and a missed time runs once | Not shown yet |
| HK08 | Only the person's own tasks run on their paired computer, whatever the server says | Not shown yet |
| HK09 | A dropped connection at any step gives one result and never two sends | Not shown yet |
| HK10 | Unpairing on the computer ends its access at once | Not shown yet |
