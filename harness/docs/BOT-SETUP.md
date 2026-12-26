# Setting up a bot

Decided on 25 December 2026, and built: the server side, the command line and the page. The screens
are in `docs/research/visual-direction/setup/` and the sources in `docs/research/bot-setup-and-code-mode.md`, both
in the repository. Accounts, calls and sign-ins stay as they are in [CONNECTIONS.md](CONNECTIONS.md). Code
mode has its own page, [CODE-MODE.md](CODE-MODE.md).

## 1. One box to add a service

- A person types a name or pastes what they were given. Code, and no model, reads it: an https address, the JSON
  that projects publish (`mcpServers`, `servers`), a `claude mcp add` or `codex mcp add` line, or a plain command.
- Reading starts nothing and contacts nobody. The answer is a list of candidates, each a **remote** service or a
  **program**, with what was not understood.
- A value that may be a secret (header, variable, token in an address) is never sent back to the page. The answer
  has only its name. With the person's yes it goes from the pasted text straight into the vault.
- A name is searched in the official MCP registry, from a stored copy, so what a person types does not leave the
  computer. A result says what the registry proved, for example who owns the name. It never says "safe".
- The copy comes from the official address only and is a file of its own, `registry.db`. The first one
  took about 8 minutes and 78 MB on 25 December 2026, for 104,293 entries. It is searched while it fills, and one
  that was cut off goes on where it stopped. After a day it counts as old.
- To add something, the page sends the same source again with the mark of what was shown. If what is there now
  differs, nothing is added. So the page never holds a value that may be a secret, and the harness keeps no draft.
- A pasted text may have 100,000 characters, and 10,000 on a server, where others wait meanwhile. Reading takes time
  in a straight line with the length, and ends after five seconds.
- One key for each service: a bearer token, one named header, or one place in the address. An address with two
  keys, and the older SSE way, are refused with the reason.

## 2. Bring in what is already there

- Only on the person's own computer: the settings of Claude Code, Codex, Cursor, VS Code and Claude Desktop are
  read when the person asks. They are never changed, and nothing in them is started.
- Sign-ins are not copied. A plain key is copied only when the person ticks it, into the vault.
- Only the settings of the person are read. A project's own `.mcp.json` is not looked for; its text can be pasted.

## 3. A program as a service

- Only in local mode (R11), only added by an admin of the bot, and never by an engine.
- **The exact command is what is approved**: the program's full path, arguments, folder, names of variables, and
  the version. A changed part means a new yes, and the old one no longer runs.
- A package is fixed to an exact version. "Latest" is shown as the version that it is today. It is fetched after the
  yes, into a folder of the harness, without install scripts. If a kind of package cannot be fixed, the page says so,
  and the command runs only after a yes that names this.
- It gets a clean environment with only the named variables, and its own folder. It is ended with its children
  when the run ends, and always when the harness stops.
- The page says it plainly: such a program can do everything that the person can, including reading this
  harness's data. The rules for tools bind the bot, not the program.

What was decided while building it, and changed after a review tried to get around it:

**Before the yes nothing of a package is fetched**

- Only the registry is asked, by the harness itself and not by npm or uv: small JSON over HTTPS, with limits for size
  and time. The page shows the name, the exact version, the registry's checksum and, if npm's registry names one, who
  published it. It says that the package and what it needs are fetched after the yes, and can then do everything the
  person can do.
- A package is refused here already if the registry shows that a part of it comes from git, an address or a folder, if
  it brings a list of parts of its own (`npm-shrinkwrap.json`), has no checksum, or, for Python, is not ready-built.
- A Python index has to answer in JSON (PEP 691). One that has only HTML pages is refused with the reason.

- npm names a workflow such as GitHub Actions in place of a person for every package that comes from one. The page
  then says "an automatic workflow". Where a package says that its code is, is shown as the package's own claim.
- The card warns if the makers advise against a version (npm) or have archived a project (PyPI). A project that PyPI
  holds back is refused.
- A Python package has to fit a Python that is surely here: one of uv's own, or the one that runs the harness. "Latest"
  is the newest version that does, and the card says if there is a newer one. No Python is started to find this out.

- If npm (which comes with Node.js), uv or the Python for it is not on this computer, the card says so before the yes,
  with where to get it, and that nothing runs until then. The harness looks for them as the start does and starts none.
  The yes can be given all the same. What is installed later is found without a restart of the harness.

**After the yes**

- A program is "On" only if it could be started now. Otherwise it is "Not ready", with the reason and the next step, in
  the same words on the page, at the command line and for the bot: something is not installed, the package is not
  fetched yet, a value is missing, or a file is gone. Whether a file was changed is only seen at the start.
- The yes covers the whole command, the version and the checksum. The harness then fetches the package. If its checksum
  is another one, or names a second file beside the approved one, it is not installed. If anything goes wrong, nothing stays that could start.
- This is refused for a process of a run and on a server, like the yes itself. If the page was closed before, the
  first start fetches it.
- Of everything that was installed the harness keeps the names, versions and checksums, and one hash over all files.
  **Every start compares all files** (about 1.5 s for 4,000 small files on the computer it was built on). One that was changed, added or taken away stops it. To look at the command
  again fetches the package again. If that brings other parts than before, it needs a new yes, and the page names them.
- The yes is no reason to let a package write elsewhere. npm first makes only the list of all parts, the harness looks
  at the list, and then exactly those are fetched. npm runs without install scripts and cannot start any program.
- A Python package reaches uv only as an archive that the harness has written anew: no file outside its folder, no
  links, and no name of a program with a slash, a backslash, a colon or `..`. uv makes a program for each such name,
  and version 0.7.19 follows a path in it. Names that Windows could take for the short name of another file are refused.
- Python files are compiled once after the installation, by the Python outside the package, which imports nothing of it.
  Compiled files that a package brings are left out, because they need not be what their source says. The hash of all
  files is made after that, and Python compares each compiled file with its source when it loads it.
- When a connection is removed, its package and its folder go too. If the program or a person left files in the folder,
  it stays, and the answer says where.
- `yarn`, `pnpm` and `bun` lines are installed by npm in the same way. The settings files of those three are not read.
- The installers get settings of ours. From the person's own npm settings only the registries, their sign-ins,
  proxies and certificates are used, because without them a company's package would be asked for in the public
  registry. For uv that is the person's own `uv.toml`, whole, if there is one. No file in or above the folder of the
  installation is read as settings.
- A file or folder on another computer (`\\server\share`) is not run and not even looked at: on Windows a look
  signs in there.

**What is shown is what starts**

- `${NAME}` in a command stands only for a value, such as a key. It cannot stand for the program, code, an
  option, a file, a folder or a mount; such a command is refused. The rest of the word around a value is shown.
- If something that looks like a known kind of key stands in code, the command cannot be added. Other long words in
  code are shown as they are.
- Behind an option that sounds like a key, such as `--password-command`, a command is shown as it is.
- Each value of a variable is shown before the yes, or the page says that it is hidden. Only for a plain key under the
  name of one, such as `API_KEY`, its name in the list is enough. Shown are paths, addresses, options, commands and
  whatever stands under a name such as `..._COMMAND`, `..._FILE` or `NODE_OPTIONS`, without the keys in it.
- Another value needs a new yes, unless it is such a plain key and does not stand in the command. One exception: a
  plain key that was still missing at the yes can be given later by an admin, and the yes stays.
- A value in the command can be seen in the computer's list of processes while the program runs. A variable is
  the better place for a key, if the program can take one.

**"Fixed" has to be proven**

- A command is called fixed only in the forms that are known: a package at one version, an image with its digest
  and nothing brought into it, or node, python and a few other runtimes with a file, a module or code that is named.
  Everything else needs the second yes: programs that start others (`uv run`, `deno`, `go run`, `bash -c`), unknown
  options, and a program that the harness does not know. So does a package manager that is started by its file, such as
  `node npx-cli.js` or `python -m pipx`. A form that is missing in the list costs one click more.
- Checked at each start: the files that the command names, also behind `=`, a module started with `-m`, the
  `__main__.py` of a folder, and for a package every file of it. A file that would be
  run in place of the approved one stops it too. The view and the command line name these files.
- **Not checked:** what those files load, such as other files beside a script of the person. A runtime such as node, python
  or docker is known by its path only. If the program or its runtime lies where a bot works, the view warns. If a bot
  begins to work there after the yes, the program stops until somebody has looked at it again.
- A script that is not there is named. A yes for it starts nothing, also when the file comes later.
- The files are looked at again right before the start and once more when the program has answered. A file that is
  swapped in the moment between can still run until the second look ends it.

**Who says yes**

- Only a person at a terminal or on the page. The command line has no way to approve without a terminal, and a process
  of a run is refused. It is known by the variable `WORKER_RUN_ID`, which Claude Code, Codex and every
  command engine get. On Windows it is also known by its job object, which a process cannot leave, even if it removes the variable or
  the programs between have ended. Each yes is told to all admins of the bot as a notice, and the last 20 are kept for a
  page that was closed then.
- **What this does not close:** this is a hurdle and not a wall. An engine with a full shell is the same user as the
  person. It can remove the variable, let another program such as the task scheduler start a process, make a terminal
  for itself, use the page's address, or change the harness's own files. The notice makes a yes that nobody gave visible; it does not prevent it. Do not give a bot full access if that matters.

- The same holds for a skill: a process of a run cannot let one in, and each yes is told. `worker bots skill ... use`
  needs a terminal. `worker skills approve`, for the whole installation, asks at a terminal, or wants `--yes`.
  The notice says when the scripts of a skill may run.

**Values and what stays open**

- Every value is private, whatever its name is, and is hidden in what the program says. Seen are only words such as
  `eu`, `true` or `8080`, values of up to three characters, and those that a person marks as no secret. That mark ends when the value changes. A program that
  changes a value before it prints it, for example into base64, is not noticed.
- A bot's file leaves a program out if something in its command could be a key.
- No shell is used. On Windows the program starts suspended inside a job object, so nothing it starts can leave;
  elsewhere it has a process group. It stays open between the calls of one run and is closed with it. A test starts
  its own.
- On a hosted server the refusal is in the function that starts a program, and again in each that adds, changes,
  approves or opens one, not only in the routes.
- There is no wall around a program. If the harness is killed on macOS or Linux, only the closed input tells the
  program to end. A container is not a child of the harness.

## 4. A test that is kept

- After adding, and on request: connected, signed in, number of tools. The person can try one reading tool with
  arguments they fill in. The result, its time and a plain reason for a failure are kept and shown.
- A test is a call like any other: same record, same account, and nothing that changes something without a yes.
- A tool can be tried when the service says that it only reads. The others are refused here; a bot can ask for them.
- The result is shown only to the person who tried. A changed connection marks its older tests as from before.

## 5. Skills for each bot

- A list for each bot says which approved skills it has. The digest rules stay. A bot without a list has none
  of its own, and the skills for the whole installation keep working as today.
- Adding from the page: a folder, a zip or a GitHub address that is fixed to a commit. Nothing in it runs. The
  page shows the text, the files, what the scan found, and the difference to the approved version.
- A changed skill does not replace the approved one until a person decides.
- On a hosted server only the operator can add or approve one, because a skill's bytes are approved for all. Until
  then only the operator can read it there: a bot's file names skills by digest, and to know one is no right to read.

## 6. A bot as a file

- The file holds name, instructions, engine choice, services with their tool settings, skills by digest with
  their source, and the code mode switch. It holds no key, sign-in, member, address with a secret, or record.
- Opening one creates a bot that is off, with every service, program, skill and tool to be approved again.
- Tools arrive off, with the setting that the file wants beside them. An engine that is not here becomes `auto`.

## 7. Data from older versions

The harness now has users whose data must survive an update. From version 5 on, a new version changes the data by
numbered steps in one transaction, after a copy of the database was made. Data that is newer than the program is
refused. A failed step leaves the old data as it was.

`schema.sql` is version 5 and stays as it is; each later version is one file in `store/steps/`. The copy stands
beside the database as `worker.db.version-5` and is not deleted by the harness. It holds the sealed secrets of
that day, so delete it when the new version works.

## Acceptance

`SPEC.md` section 4 lists them as HU01 to HU09, and `scripts/verify.py` shows the evidence for each.
