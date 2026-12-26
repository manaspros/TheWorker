# Trial of the desktop app

A window, a sign beside the clock, and the harness as a program of its own behind them.
What was measured and what is missing: [report/REPORT.md](report/REPORT.md).

    npm install
    npm run runtime      # a Python of its own with the harness and uv in it, needs uv
    npm run package      # the folder to try: var/package-4/TheWorker trial-win32-x64
    npm test             # unit tests
    npm run e2e          # the app itself, windows far outside the screen and without focus
    node out/test/service.js python   # adds a service in the packaged app, from stand-in registries. Also: npm

| File | What it does |
|---|---|
| `src/main.ts` | puts the parts together, and checks everything the page asks for |
| `src/window.ts`, `src/rules.ts` | the one window, and what a page in it may load, open and use |
| `src/ui.ts`, `src/preload.ts`, `src/view.ts`, `app/` | the app's own screens, and the only calls they have |
| `src/first.ts`, `app/examples.py` | the first task: its list and its check are made by code |
| `src/harness.ts`, `src/client.ts` | start, find and stop the harness, and talk to it |
| `src/proof.ts` | whether the server on a port is ours, before anything is sent to it |
| `src/lock.ts` | only one copy runs, and a killed one does not block the next |
| `src/starter.ts` | who starts the harness. The real app puts a service of the person's account here |
| `src/programs.ts` | finds Claude Code and Codex without the PATH of a shell |
| `src/login.ts` | starting after sign-in, behind one small interface |

**The current folder is `var/package-4`.** The others are older trials. Each has its own data and port, so they can stay open side by side, and none touches another harness.

| Folder | Data | Port |
|---|---|---|
| `var/package-4` (current) | `%APPDATA%\TheWorker trial 4` | 8868 |
| `var/package-3` | `%APPDATA%\TheWorker trial 3` | 8867 |
| `var/package-2` | `%APPDATA%\TheWorker trial 2` | 8866 |
