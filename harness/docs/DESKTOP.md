# The desktop app, your own machine, and setting up a bot

Draft of 25 December 2026. Nothing here is built yet. Points marked **open** wait for the research in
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
- **One interface.** The app shows the same page that `worker up` serves. It adds only what a page cannot do:
  the tray, notices, starting with the computer, keeping it awake, choosing a folder, and finding programs.
- **First start:** find Claude Code and Codex, say for each whether it is there and signed in, offer the
  official install page or sign-in for what is missing, choose a folder, then one first task. The harness never
  reads or copies the sign-in of Claude Code or Codex. It starts the programs that the person installed.
- **"Always on" says the truth.** The app can keep a computer awake while work is due. It cannot run on a
  computer that sleeps or is off. The page shows when it was away, and a missed time runs once afterwards (R1).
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
  that comes after the claim ended is kept and shown, but does not count.
- What goes to the server: state, the texts of the chat, proof results. What stays: files, full logs, keys and
  sign-ins of the engines. **Open:** exact list.

## Part 3: setting up a bot

One page for a bot with four parts: Services, Skills, How it works, People. Each step works without a manual.

- **Services (MCP).** Search a list, paste an address, paste the JSON that many projects publish, or take over
  what Claude Code or Codex already has. Then: sign in, a real test, and the list of tools in plain words, each
  "allow", "ask first" or "off". A new tool starts as "off", as today.
- **A service that is a program on this computer** is shown as what it is: a program that can do all that the
  person can. The exact command is shown and approved, and a changed command or version needs a new yes. It
  exists only in local mode (R11).
- **Code mode** is one switch per bot. The model writes a small program that calls the bot's tools, so long tool
  lists and long results do not fill the conversation. Rules:
  - The program has no files, no network and no keys. It can only call the same tools through the broker.
  - "Ask first" holds inside a program too. One yes covers one call with its exact arguments (R4, R15), and a
    program that goes on after a yes does not repeat calls that were already made.
  - It is offered when it saves tokens. The page shows the measured use before and after, not a promise.
- **Skills.** Search, read what a skill does and what it contains, approve its exact bytes, switch it on for this
  bot. Scripts stay out until allowed, as today.
- **A bot can be copied** as a file without any sign-in or key in it. Whoever opens it approves everything again.

## Order of work

1. App for this computer: a trial first (does it start, find the CLIs, survive closing), then the real one.
2. Setting up a bot, in the page, so that it helps without the app too.
3. Code mode, with a benchmark before it is recommended to anyone.
4. Hosted places as a window. Then pairing a computer, with its own security review.

## Acceptance, to be moved to SPEC.md when each part starts

| ID | What must be shown |
|---|---|
| HK01 | On a computer without Python or Node, one install gives a working page |
| HK02 | Work goes on after the window closes or is killed, and "Stop everything" stops it with all child processes |
| HK03 | Claude Code and Codex are found when the app is started by a click and not from a terminal |
| HK04 | After a restart of the computer, a due schedule runs without opening the window |
| HK05 | A page from a server, or a web page in the browser, cannot use the powers of the app or the local server |
| HK06 | An update waits for running work and loses nothing |
| HK07 | A computer that was asleep says so, and a missed time runs once |
| HK08 | Only the person's own tasks run on their paired computer, whatever the server says |
| HK09 | A dropped connection at any step gives one result and never two sends |
| HK10 | Unpairing on the computer ends its access at once |
| HK11 | A person adds a service from pasted JSON, tests it, and a bot uses it, without a terminal |
| HK12 | A program service runs only as the exact command that was approved |
| HK13 | In code mode a program can reach nothing but the bot's allowed tools |
| HK14 | "Ask first" stops a program, and going on repeats no call |
| HK15 | Code mode uses fewer tokens on the benchmark for the same correct results, or it is not recommended |
| HK16 | A copied bot contains no secret and runs nothing until it is approved |
