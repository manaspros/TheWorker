# Desktop shell for TheWorker: research for the build decision

Date: 25 December 2026. Nothing in the project code was changed. While this was being written, other
work was in progress in the repository (`harness/desktop/` already exists); it was not reviewed.

Marks: **[doc]** official documentation, **[source]** source code, **[measured]** somebody measured or
reproduced it (who is said), **[opinion]** my judgement or a third party's. "Not confirmed" means I
could not check it. Several official pages were read through a summarising fetch tool; only the words
inside quotation marks are quoted, so check them once more before relying on them legally.

## Recommendations

1. **Background process:** a per-user service owns the server (Windows Task Scheduler, launchd agent,
   systemd user unit). The Electron app installs, starts, stops and watches it, and shows its page. A
   tray icon is optional and never the owner.
2. **Python:** ship python-build-standalone with the wheel and its dependencies already installed.
   Copy it into a versioned folder in the user's data folder and run it from there. No PyInstaller,
   no Nuitka, no download on first launch.
3. **Awake:** the server, not the window, holds a "do not sleep" request while work is running or due
   soon. Promise: "runs while this computer is on, plugged in, awake and you are signed in; missed work
   runs once when it is back."
4. **Finding `claude` and `codex`:** a saved path, then known install folders, then the login shell's
   or registry's PATH. Verify with `--version` and show the result on a setup screen. No WSL in
   version 1 unless the server itself runs inside WSL.
5. **Security:** separate session partitions per server, sandbox and context isolation on, no preload
   for remote pages, navigation and permissions denied by default, a per-install secret for the local
   port, and proof from the server that it knows the secret before the app trusts the port.
6. **Build:** Electron 45, electron-builder 26 with electron-updater. Sign and notarise macOS
   (US$99 a year) before the first public release. Windows may start unsigned. No blocker to Electron.
7. **Policy:** running the user's own unmodified CLI with their own sign-in is allowed for Claude
   Code, with conditions. For Codex it is not clearly stated. Never touch, copy or share the sign-in.
   Get written confirmation from both before selling it.

## 1. Who owns the background process

### Recommendation [opinion]

A per-user service that runs `worker up --no-browser` as a long-lived process. No administrator rights.

- **Windows:** a Task Scheduler task with the logon trigger and the one-minute repetition the harness
  already writes, with `MultipleInstancesPolicy` `IgnoreNew`. Pointed at the long-lived server, the
  repetition becomes a watchdog: if the server is gone, it is started within a minute. Keep
  `ExecutionTimeLimit` `PT0S`. Do not use a Windows Service: it needs administrator rights to install
  and runs outside the user's session, where the CLI sign-in may not be reachable.
- **macOS:** a LaunchAgent in `~/Library/LaunchAgents` with `KeepAlive`.
- **Linux:** a systemd user unit with `Restart=on-failure`. Offer `loginctl enable-linger` as an
  opt-in for "keep working after I log out".
- A switch in the app, "Keep working when this window is closed", on by default and explained.
  Turning it off removes the service and runs the server as a child of the app.
- Use a single-instance lock in the app.

### What survives

| Event | Child of the app | Tray app (resident) | Per-user service |
|---|---|---|---|
| Close window | yes, if the app does not quit | yes | yes |
| Quit app | no | no | yes |
| App update | no | no | yes, if the runtime is outside the app folder (see 2) |
| App crash | usually no, or an orphan | no | yes |
| Server crash | only if the app restarts it | same | restarted by the OS |
| Log out | no | no | no (Linux with linger: yes) |
| Reboot | after login, if a login item | after login | after login (Linux with linger: at boot) |

A server crash ends the engines it started: `engines/process.py` puts them in a kill-on-close Job
Object on Windows **[source]**. The run is marked `lost` when its lease expires and retried
(`ARCHITECTURE.md`) **[doc]**.

### What others do

- **Ollama:** the tray app starts `ollama serve` as a child, writes a pid file, restarts it in a loop
  and cleans up a stale one at start ([server.go](https://github.com/ollama/ollama/blob/main/app/server/server.go))
  **[source]**. The app is what starts at login.
- **LM Studio:** has a setting "to run the LLM server on login"; with it, quitting the app goes to the
  tray and the server stays. It also ships `llmster`, "a standalone daemon, no GUI required"
  ([headless](https://lmstudio.ai/docs/developer/core/headless)) **[doc]**.
- **Orca:** a background daemon owns the terminals. Agents survive Cmd-Q, app crash and auto-update,
  not a reboot ([session restore](https://orca.dev/docs/model/session-restore)) **[doc]**. Release
  notes show Windows update survival has broken before
  ([releases](https://newreleases.io/project/github/stablyai/orca/release/v1.4.124)) **[measured, their users]**.
- **OpenCode desktop:** server as a sidecar of the app. Users report orphaned servers after quit and
  servers dying silently ([#17068](https://github.com/anomalyco/opencode/issues/17068),
  [#24600](https://github.com/anomalyco/opencode/issues/24600),
  [#44475](https://github.com/anomalyco/opencode/issues/44475)) **[measured, users; fixes not checked]**.
- **Claude Desktop:** local scheduled tasks "only fires while the app is open and your computer is
  awake"; one catch-up run for the latest missed time
  ([docs](https://code.claude.com/docs/en/desktop-scheduled-tasks)) **[doc]**.
- **Codex app:** for project automations the app has to be running
  ([automations](https://developers.openai.com/codex/app/automations)) **[doc, seen as a search excerpt]**.
- **Docker Desktop:** a UI plus a privileged helper service on Windows, only in all-users installs
  ([permissions](https://docs.docker.com/desktop/setup/install/windows-permission-requirements/)) **[doc]**.
- **Tailscale:** a system service does the work; "run unattended" keeps it connected with nobody
  signed in ([docs](https://tailscale.com/docs/how-to/run-unattended)) **[doc]**.

### Notes

- Node documents that on Windows `detached: true` "makes it possible for the child process to
  continue running after the parent exits" ([child_process](https://nodejs.org/api/child_process.html)) **[doc]**.
  A detached child still has nobody to restart it, so it is not a substitute for the service.
- Linux: user processes end with the last session unless lingering is on
  ([Red Hat](https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/10/deploy-enabling_systemd_services),
  [ArchWiki](https://wiki.archlinux.org/title/Systemd/User)) **[doc]**.
- The existing autostart runs `worker tick` every minute on a timer **[source]**. Decide whether the
  service replaces it. Both claim work in one database transaction, so both running is safe but confusing.
- `setLoginItemSettings` is macOS and Windows only, and on macOS "your app should be code signed and
  notarized" for it to work reliably ([app](https://www.electronjs.org/docs/latest/api/app)) **[doc]**.
  Writing the service files from the harness avoids that and covers Linux.

## 2. Shipping Python

### Recommendation [opinion]

- At build time, per OS and CPU: take a
  [python-build-standalone](https://github.com/astral-sh/python-build-standalone) `install_only_stripped`
  build, install the locked dependencies and the wheel into it (uv is a good build tool for this),
  compile the bytecode, remove pip.
- Ship it in `extraResources`. On first start copy it to `<user data>/runtime/<version>/`. The service
  points there, never into the app bundle.
- Why not the app folder: the Windows installer of electron-builder ends every process whose path is
  inside the install folder ([NSIS template](https://github.com/electron-userland/electron-builder/blob/master/packages/app-builder-lib/templates/nsis/include/allowOnlyOneInstallerInstance.nsh))
  **[source]**; an AppImage is a temporary mount that goes away with the app; replacing a macOS bundle
  under a running process is asking for trouble **[opinion]**.

| Option | For | Against |
|---|---|---|
| python-build-standalone | a real `python`; no code changes | many files; each native file must be signed on macOS |
| uv-managed environment made on first run | small installer | needs network at first start; downloaded executables; slower support |
| PyInstaller / Nuitka | one or few files | the harness starts `sys.executable -m ...` for `worker mcp`, search and autostart (`engines/stream.py`, `context/search.py`, `autostart/__init__.py`) **[source]**, which a frozen binary breaks; antivirus flags |

uv itself uses python-build-standalone
([uv docs](https://docs.astral.sh/uv/concepts/python-versions/)) **[doc]**.

### Measured on this machine (Windows 11, Python 3.12.16, build 20261215) **[measured, me]**

| What | Value |
|---|---|
| Python download (`install_only_stripped`) | 22.4 MB (macOS arm64 22.8, Linux x64 31.0, from the release list) |
| Unpacked with the wheel and all dependencies, pip still in | 121 MB, about 6,200 files, 128 `.exe`/`.dll`/`.pyd` |
| The same, gzipped | 42 MB |
| Our wheel | 0.6 MB |
| `worker --help` | about 1.1 s warm, 1.5 to 2.5 s early runs |
| `worker up` until the port answers | 6.0 to 6.9 s; `import theworker_harness.web.app` alone 3.8 s |
| First ever `worker up` | about 15 s to the first page |
| Electron 45.8.2 release zips | Windows x64 158.6 MB, macOS arm64 121.2 MB, Linux x64 124.3 MB (zips, not our installer) |

The machine was busy with other work and antivirus was on, so treat start times as an upper figure.
Even so: the app needs a "starting" screen, and the import time is worth profiling.

### Antivirus and signing

- PyInstaller builds are often flagged by heuristics; rebuilding the bootloader and signing reduce it
  ([example](https://github.com/microsoft/apm/issues/487), [write-up](https://synvan.com/posts/python-to-exe/))
  **[measured by single users; not a controlled study]**.
- I found no measurement either way for python-build-standalone under antivirus. **Not confirmed.**
- macOS notarisation requires every binary to be signed with the hardened runtime, including `.so` and
  `.dylib` files under `Resources`; a missed one is a common failure
  ([thread 724916](https://developer.apple.com/forums/thread/724916),
  [thread 773323](https://developer.apple.com/forums/thread/773323)) **[measured, developers; Apple staff advice]**.
  Whether electron-builder signs all of ours without extra settings is **not confirmed**: test a
  notarised build early. The runtime copied out of the bundle keeps its file signatures **[opinion, test it]**.

### Updates without cutting work

1. The app downloads the new version. The running server is not touched.
2. The new runtime goes into its own version folder.
3. The server is told to drain: claim nothing new, finish or time out what runs, exit.
4. The service is pointed at the new folder and started. Keep the old folder for rollback.

Drain, a version and protocol check between app and server, and database migrations that are safe
with a rollback are new work **[opinion]**. Without drain, a restarted run is marked `lost` and
retried: safe, but it spends tokens twice.

## 3. Staying awake

### Recommendation [opinion]

Put the hold in the server, because the window may be closed and Electron's blocker ends with Electron.

- **Windows:** `PowerSetRequest(PowerRequestSystemRequired)` through `ctypes`. It lets the screen
  turn off and lock.
- **macOS:** start `caffeinate -i -s -w <server pid>`.
- **Linux:** `systemd-inhibit --what=sleep` around the hold; lid handling only if the user asks.
- Hold it only while a run is active or due within a few minutes, with a setting "keep awake all the
  time while plugged in". Show in the app when the hold is active, and warn on battery.
- Do not build on wake timers in version 1.

### Evidence

- Electron offers `prevent-app-suspension` and `prevent-display-sleep`
  ([powerSaveBlocker](https://www.electronjs.org/docs/latest/api/power-save-blocker)) **[doc]**.
- Orca's analysis: on Windows, Chromium turns `prevent-app-suspension` into
  `PowerRequestExecutionRequired`, which does not stop a Modern Standby laptop from sleeping
  ([PR 22368, closed unmerged](https://github.com/stablyai/orca/pull/22368)) **[source reading by a
  third party; not tested on a device]**. So Electron's blocker is not enough on Windows.
- Microsoft: "On Modern Standby systems on DC power, system and execution required power requests are
  terminated 5 minutes after the system sleep timeout has expired." And power requests "are terminated
  upon user-initiated system sleep entry (power button, lid close or selecting Sleep from the Start
  menu)", with an exception only for away mode on old S3 machines
  ([PowerSetRequest](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-powersetrequest)) **[doc]**.
- Wake timers: Microsoft's timer wake guidance covers S3 and hibernate and sends Modern Standby
  elsewhere ([wake events](https://learn.microsoft.com/en-us/windows/win32/power/system-wake-up-events)) **[doc]**.
  Reports say such wakes are short or do not happen
  ([OSR thread](https://community.osr.com/t/exit-modern-standby-s0ix-state-simulate-user-presence/58894)) **[measured, users]**.
- macOS: Apple's closed-lid mode needs power and an external keyboard, mouse and display
  ([support](https://support.apple.com/en-us/102501)) **[doc]**. Guides report `caffeinate` does not
  stop lid-close sleep ([example](https://getgoguma.com/blog/caffeinate-lid-closed/)) **[measured, third party]**.
  `sudo pmset -a disablesleep 1` works for some but is undocumented and has no thermal cutoff. Do not
  set it from the app.
- App Nap limits CPU and timers of apps it judges idle
  ([Apple](https://developer.apple.com/library/archive/documentation/Performance/Conceptual/power_efficiency_guidelines_osx/AppNap.html)) **[doc]**.
  A launchd agent is a different case; test timer accuracy, and try `ProcessType` if it drifts.
  **Not confirmed.**
- Claude Desktop says the same limit plainly: "Closing the laptop lid still puts it to sleep."
  ([docs](https://code.claude.com/docs/en/desktop-scheduled-tasks)) **[doc]**

### What can honestly be promised

"TheWorker works around the clock on a computer that stays on. On a laptop it keeps the computer awake
while there is work, if it is plugged in and the lid is open. It cannot run while the computer is
asleep, off, or you are signed out. Work that fell due runs once when the computer is back." For real
24/7 recommend a desktop, a mini PC left on, or a Linux server.

## 4. Finding `claude` and `codex`

### Recommendation [opinion]

Order: (1) path the user chose in the app; (2) known folders; (3) PATH taken from the user's
environment; (4) a "not found" screen with the official install link and a file picker. Run
`--version` and the sign-in status check, save the absolute path, and check again when it stops working.

- **macOS and Linux:** run the login shell once (`$SHELL -ilc`), print PATH between markers, with a
  timeout. Shell files can hang or print noise.
- **Windows:** read the user and machine PATH from the registry, because a process started before an
  install keeps the old PATH.
- Build the PATH in the server, or pass it to the service at install **and refresh it**. Today
  `autostart/macos.py` and `linux.py` copy PATH once at install **[source]**, so a later nvm version
  change is missed, and an app started from the Dock would copy a very short PATH.

Folders to try:

| Install | Where | Basis |
|---|---|---|
| Claude native, all OSes | `~/.local/bin/claude` (`claude.exe` on Windows) | [setup](https://code.claude.com/docs/en/setup) **[doc]** |
| Codex standalone, Windows | `%LOCALAPPDATA%\Programs\OpenAI\Codex\bin`, or `CODEX_INSTALL_DIR` | [install.ps1](https://github.com/openai/codex/blob/main/scripts/install/install.ps1) **[source]** |
| Codex standalone, macOS/Linux | `~/.local/bin`, or `CODEX_INSTALL_DIR` | [install.sh](https://github.com/openai/codex/blob/main/scripts/install/install.sh) **[source]** |
| Homebrew | `/opt/homebrew/bin`, `/usr/local/bin`, `/home/linuxbrew/.linuxbrew/bin` | usual prefixes **[opinion]** |
| npm global | `%APPDATA%\npm\*.cmd` on Windows | usual prefix **[opinion]** |
| nvm | `~/.nvm/versions/node/*/bin` | usual layout **[opinion]** |
| WinGet, apt, dnf | system PATH | not checked folder by folder |

- The harness already searches only absolute PATH entries and replaces a Windows `.cmd` shim by what
  it launches (`engines/process.py`) **[source]**. Keep that.
- Claude's desktop app has its own copy of Claude Code. Do not borrow it; require the user's own CLI
  install **[opinion]**. Its docs show the same PATH problem: check "that your shell profile properly
  sets up PATH", and "On Windows, Desktop doesn't read PowerShell profiles"
  ([desktop](https://code.claude.com/docs/en/desktop)) **[doc]**.
- Libraries for the Electron side: [fix-path](https://npmjs.com/package/fix-path),
  [shell-path](https://github.com/sindresorhus/shell-path) **[source]**.
- **WSL:** a CLI installed in WSL has its own files and sign-in
  ([setup](https://code.claude.com/docs/en/setup)) **[doc]**. Calling it from Windows through
  `wsl.exe` would cross paths, process kill and the Job Object. Leave it out at first **[opinion]**.
- A non-developer may have no `python`, `git` or `node`. Checks that call `python` use the user's
  PATH. Decide what the setup screen says **[opinion]**.

## 5. Electron security

### Recommendation [opinion]

Follow the [official checklist](https://www.electronjs.org/docs/latest/tutorial/security) **[doc]**, all
20 items. The ones that shape the design:

- One window or view per server, each with its own partition (`persist:local`,
  `persist:remote-<id>`). No cookies or storage shared.
- `sandbox: true`, `contextIsolation: true`, `nodeIntegration: false` everywhere. A small preload only
  for app-owned screens (setup, settings). **Remote pages get no preload at all.** The local server
  page also needs none to start with.
- `will-navigate` and `will-redirect` limited to that view's exact origin, compared after URL parsing,
  not with `startsWith`. `setWindowOpenHandler` denies; `https` links open in the system browser.
  Never pass page data to `openExternal` without checking the scheme.
- Set a permission handler that denies by default on every session: "Electron will automatically
  approve all permission requests" otherwise **[doc]**.
- Remote server: `https` only, no certificate exceptions, show the host name in app-owned chrome.
- Check the sender of every IPC message. Serve app screens from a custom protocol, not `file://`.
- [Fuses](https://www.electronjs.org/docs/latest/tutorial/fuses) **[doc]**: turn off `runAsNode`,
  `nodeOptions`, `nodeCliInspect`, `grantFileProtocolExtraPrivileges`; turn on `cookieEncryption`,
  `embeddedAsarIntegrityValidation`, `onlyLoadAppFromAsar`.
- **Deep links** (`theworker://`): navigation to a short allow-list only. A link must never add a
  server, approve, run, or carry a token without a screen where the person confirms.
- **safeStorage** for remote server tokens. Use the async API: the synchronous one is deprecated and
  "will be removed in Electron 46". On Windows it does not protect against other programs of the same
  user; on Linux without a secret store (`basic_text`) data is effectively unprotected: detect it and
  say so ([safeStorage](https://www.electronjs.org/docs/latest/api/safe-storage)) **[doc]**.

### The localhost port

Already there **[source]** (`web/security.py`, `web/deps.py`, `web/app.py`): binds 127.0.0.1; refuses
unknown `Host` (DNS rebinding); checks `Origin` and `Sec-Fetch-Site`; requires `X-Worker: 1` on changes;
a random start token in the URL fragment exchanged for a `SameSite=Strict` cookie.

Still needed **[opinion]**:

- The app must get the token from a server it did not start: a file in the worker home readable only
  by this user (mode 0600; on Windows the profile folder's ACL).
- **Port squatting:** another local user can take port 8765 first and receive whatever the app sends.
  Have the server prove it knows the secret (HMAC over a fresh challenge) before the app sends it, or
  use a random port written to the same private file. A pipe or Unix socket would be stronger but the
  browser path would be lost.
- Cookies are not separated by port ([RFC 6265, 8.5](https://www.rfc-editor.org/rfc/rfc6265#section-8.5)) **[doc]**.
  The app's own partition avoids this for the desktop window; in an ordinary browser another local
  server can see the cookie.
- Chrome now asks permission before a public web page may reach loopback
  ([Local Network Access](https://developer.chrome.com/blog/local-network-access)) **[doc]**. Treat it as
  extra; keep the server's own checks.
- Programs running as the same user, including the agents, can read the token file. No port scheme
  stops that; `GUIDE.md` already says an engine that runs commands has your rights.

## 6. Packaging, updates, signing, versions

### Versions on 25 December 2026

| Thing | Version | Source |
|---|---|---|
| Electron stable | 45.8.2 (18 Dec), Node 24.24.0, Chromium 156 | [releases.json](https://releases.electronjs.org/releases.json), npm **[doc]** |
| Electron 46 | beta, Node 26 | [releases](https://releases.electronjs.org/) **[doc]** |
| electron-builder | 26.18.0 (27 in alpha) | npm **[source]** |
| electron-updater | 6.8.11 (7 in alpha) | npm **[source]** |
| Electron Forge | 8.1.2 (17 Dec) | npm **[source]** |

A new Electron major comes about every eight weeks, so plan upgrades.

### Recommendation [opinion]

electron-builder with electron-updater. It covers NSIS, DMG, AppImage, deb, rpm and Pacman, all of
which it can update ([auto-update](https://www.electron.build/docs/features/auto-update/)) **[doc]**.
Forge is the Electron project's own tool
([overview](https://www.electronjs.org/docs/latest/tutorial/forge-overview)) **[doc]** and a fair choice,
but its built-in updater has no Linux support and its free update service needs a public GitHub repo
and signed macOS builds ([updates](https://www.electronjs.org/docs/latest/tutorial/updates)) **[doc]**.
`harness/desktop/package.json` currently lists `@electron/packager`, which makes no installers or
updates **[source]**.

### Updates without paid signing

- **Windows (NSIS):** works with 6.8.11: with no `publisherName` in the update config, the signature
  check is skipped ([published code](https://unpkg.com/electron-updater@6.8.11/out/NsisUpdater.js)) **[source]**.
  Trust then rests on HTTPS and your release account. **Version 27 changes this:** the current code
  fails an update with no publisher name unless verification is switched off
  (`win.verifyUpdateCodeSignature: false`)
  ([NsisUpdater.ts](https://github.com/electron-userland/electron-builder/blob/master/packages/electron-updater/src/NsisUpdater.ts)) **[source]**.
  27 also offers a signed update manifest with your own key; consider it.
- **Linux:** AppImage updates work; there is no package signature check **[doc]**. deb and rpm updates
  ask for administrator rights **[opinion]**.
- **macOS:** no. The "macOS application must be" signed "in order for auto updating to work"
  ([docs](https://www.electron.build/docs/features/auto-update/)) **[doc]**.

### Signing: cost and need

- **macOS: needed.** Apple Developer Program, US$99 a year
  ([what's included](https://developer.apple.com/programs/whats-included/)) **[doc]**. Without it a
  person must try to open the app, then use System Settings, Privacy & Security, "Open Anyway"
  ([support](https://support.apple.com/en-us/102445)) **[doc]**. That is too much for a non-developer.
- **Windows: optional at first.** Unsigned shows "Windows protected your PC". Signing does not remove
  the warning at once; reputation builds over time, and "EV certificates no longer bypass SmartScreen".
  Smart App Control can block unsigned files outright
  ([SmartScreen](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)) **[doc]**.
  Azure Artifact Signing starts at US$9.99 a month, needs a paid Azure subscription, and individual
  developers "must be located in the United States or Canada"; organisations are accepted from more
  countries ([quickstart](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart)) **[doc]**.
  Elsewhere, buy an ordinary OV certificate (price not checked) or use the Microsoft Store.
- **Linux:** none needed.

### Is there a reason against Electron?

No blocker **[opinion]**. The costs are size (about 120 to 160 MB of Electron plus about 42 MB packed
Python) and regular Chromium security upgrades.

## 7. Policy: third-party app plus the user's own CLI sign-in

Not legal advice.

### Anthropic

From [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance) (read 25 Dec 2026; no
date on the page) **[doc]**:

> "Unless we've mutually agreed otherwise, preinstalling or running Claude Code in your products or
> services (e.g. in hosted sandboxes or other agent infrastructure) requires agreeing to our
> Commercial Terms of Service and complying with the conditions below:"

> "**The Claude Code binary must not be modified.** Claude Code must be installed and run as published
> by Anthropic, and customers may not remove, disable, or restrict any authentication method built into
> it"

> "**Customers may not pay for, resell, or intermediate Claude usage on their end users' behalf.** Each
> end user must authenticate with their own Anthropic API key, Claude subscription plan credentials, or
> 3P inference provider credential"

> "**OAuth authentication** is intended exclusively for purchasers of Claude Free, Pro, Max, Ultra,
> Team, and Enterprise subscription plans and is designed to support ordinary use of Claude Code and
> other native Anthropic applications."

> "Anthropic does not permit third-party developers to offer Claude.ai login into their own
> applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of
> their users. Moreover, developers may not collect, store, or intermediate Claude.ai credentials or
> session tokens"

> "Nor does it prevent an end user from signing in to the unmodified Claude Code binary with their own
> Claude subscription, including where a platform hosts Claude Code"

> "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude
> Code and the Agent SDK."

Names: you may say in plain text that the product runs Claude Code; not use the names or logos in your
product name or logo or suggest endorsement (same page). The
[Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview) adds: "Anthropic does not allow
third party developers to offer claude.ai login or rate limits for their products" **[doc]**.

[Help article](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan),
updates of 15 June and 7 October 2026 **[doc]**:

> "For now, nothing has changed: Claude Agent SDK, claude -p, and third-party app usage still draw from
> your subscription limits."

> "when you're signed in with your Claude plan, the Claude Agent SDK and claude -p still draw from your
> subscription limits."

[Consumer terms](https://www.anthropic.com/legal/consumer-terms), effective 8 October 2025 **[doc]**,
forbid: "Except when you are accessing our Services via an Anthropic API Key or where we otherwise
explicitly permit it, to access the Services through automated or non-human means, whether through a
bot, script, or otherwise." Also: "You may not share your Account login information, Anthropic API key,
or Account credentials with anyone else."

**Reading [opinion]:** starting the user's unmodified CLI, signed in by the user through Anthropic's own
flow, is allowed. The vendor of the app has to accept the Commercial Terms.

**Unclear:** whether "running Claude Code in your products" covers a local app that starts a CLI the
user installed (the examples are hosted); where "ordinary, individual usage" ends for an app built to
run round the clock; a June 2026 billing change for this kind of use was announced and then paused, so
it may return.

### OpenAI

[Codex app-server](https://learn.chatgpt.com/docs/app-server), section "Auth endpoints" (read
25 Dec 2026; no date) **[doc]**:

> "If you've built a local or open-source application using Codex app-server authentication, you can
> continue using it, though we recommend migrating to Sign in with ChatGPT [...] App-server
> authentication has never been permitted for commercial or hosted services. We launched Sign in with
> ChatGPT to support these use cases"

[Sign in with ChatGPT for local apps](https://developers.openai.com/siwc/token-sharing-open-source) **[doc]**:

> "These docs explain ChatGPT plan usage for open-source and locally hosted apps. If you're interested
> in offering it in a paid or remotely hosted app, complete the interest form."

[Non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode) and
[authentication](https://learn.chatgpt.com/docs/auth) **[doc]**:

> "Use API key authentication for programmatic Codex CLI workflows, such as CI/CD jobs."

> "API keys are still the recommended default for automation."

[Terms of use](https://openai.com/policies/terms-of-use/), effective 1 January 2026 **[doc]**: users
"may not share your account credentials or make your account available to anyone else", may not
"circumvent any rate limits or restrictions or bypass any protective measures", and may not
"Automatically or programmatically extract data or Output".

**Reading [opinion]:** our harness runs `codex exec` with the user's own `codex login`
(`engines/codex.py`) **[source]**, not app-server authentication. A free, local, open-source app is in
the safest place. **A paid product is the open question:** the app-server sentence names commercial
services, and I found no page that says it does or does not cover starting `codex exec`. Ask OpenAI,
or join the Sign in with ChatGPT partner list, before charging. Offer API key sign-in as the fallback.

### Consequence for later plans

Both sets of terms forbid sharing one account. A team bot with a **shared subscription** sign-in is not
allowed; a shared bot needs an API key or per-person sign-in **[opinion from the quoted terms]**.

### Product rules that follow [opinion]

Never read, copy or move the CLI's credential files. Sign-in happens in the vendor's own flow. No
"use your Claude/ChatGPT plan here" login button of our own, and no vendor names or logos in the brand.
Let the user choose an API key. Keep day caps on by default, and say that automated use counts against
the plan and that the vendor's terms apply.

## Not confirmed

- Antivirus behaviour of python-build-standalone; notarisation of our bundle with electron-builder.
- How Windows Modern Standby, macOS lid and App Nap behave with our hold: needs tests on real laptops.
  Linux and macOS start times and sizes were not measured.
- Whether `loginctl enable-linger` needs administrator rights on every distribution.
- Whether the CLI sign-in (macOS Keychain, Linux keyring) is readable from a launchd or systemd
  service in every state, for example with linger after a reboot and no login. **Test this first:**
  the whole service design depends on it.
- Whether either vendor considers round-the-clock scheduled runs on a subscription "ordinary" use.
- Price of an ordinary Windows OV certificate.
