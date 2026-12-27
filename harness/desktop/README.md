# The desktop app

A window, a sign beside the clock, and the harness as a program of its own behind them.
What it does, and what is not shown yet: [docs/DESKTOP.md](../docs/DESKTOP.md). What was measured in the trial before it:
[report/REPORT.md](report/REPORT.md).

    npm install
    npm run runtime      # a Python of its own with the harness and uv in it, needs uv
    npm run package      # the app as a folder: var/package/TheWorker-win32-x64
    npm run installer    # the setup file for Windows: var/setup/TheWorker-Setup-<version>.exe
    npm test             # unit tests
    npm run e2e          # the app itself, windows far outside the screen and without focus
    npm run test:installer -- build   # makes two setup files with a test-only name, some minutes and 5 GB for a while
    npm run test:installer -- folders # only what the setup does with folders, under a minute
    npm run test:installer            # installs, updates and removes that app, and cleans up after itself
    node out/test/service.js python   # adds a service in the packaged app, from stand-in registries. Also: npm

| File | What it does |
|---|---|
| `src/main.ts` | puts the parts together, and checks everything the page asks for |
| `src/window.ts`, `src/rules.ts` | the one window, and what a page in it may load, open and use |
| `src/places.ts`, `src/visits.ts` | the list of servers, and what is checked before one opens |
| `src/update.ts`, `src/updates.ts` | whether a file is an update of ours, and waiting for running work |
| `src/kind.ts`, `scripts/product.mjs` | name, data folder, port and key of a build |
| `installer/setup.iss` | the setup, made with Inno Setup 7.1.1, which `scripts/inno.mjs` gets and checks |
| `src/ui.ts`, `src/preload.ts`, `src/view.ts`, `app/` | the app's own screens, and the only calls they have |
| `src/first.ts`, `app/examples.py` | the first task: its list and its check are made by code |
| `src/harness.ts`, `src/client.ts` | start, find and stop the harness, and talk to it |
| `src/proof.ts` | whether the server on a port is ours, before anything is sent to it |
| `src/lock.ts` | only one copy runs, and a killed one does not block the next |
| `src/starter.ts` | who starts the harness. A service of the person's account can come here later |
| `src/programs.ts` | finds Claude Code and Codex without the PATH of a shell |
| `src/login.ts` | starting after sign-in, behind one small interface |

Python is in the package as it is in the repository when `npm run runtime` runs. Run it again after a change in the harness.
Started without a package (`npx electron .`), the app is the trial: `%APPDATA%\TheWorker trial 4`, port 8868. The older
folders `var/package-2` to `var/package-4` keep their own data and ports.

## Making a release

Nothing is published yet, and the setup file is not code-signed, so Windows warns.

1. Once: `node scripts/update-key.mjs <somewhere outside of git>/worker.update-key`. It writes the private key there, and the public one into
   `installer/update-key.pem`, which is committed. **Until that is done, a build refuses every update**, and says why.
   Who has the private key can make updates that every installed app takes. If it is lost, people have to install by hand once.
2. A higher `version` in `package.json`, then `npm run runtime`, `npm run package`.
3. `npm run installer`, with `WORKER_UPDATE_KEY` as the path of the private key. It writes the setup file and its `.proof`.
   People need both files, in one folder.
