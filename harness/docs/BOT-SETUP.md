# Setting up a bot

Decided on 25 December 2026, not built yet. The screens are in `docs/research/visual-direction/setup/` and the
sources in `docs/research/bot-setup-and-code-mode.md`, both in the repository. Accounts, calls and sign-ins stay
as they are in [CONNECTIONS.md](CONNECTIONS.md). Code mode has its own page, [CODE-MODE.md](CODE-MODE.md).

## 1. One box to add a service

- A person types a name or pastes what they were given. Code, and no model, reads it: an https address, the JSON
  that projects publish (`mcpServers`, `servers`), a `claude mcp add` or `codex mcp add` line, or a plain command.
- Reading starts nothing and contacts nobody. The answer is a list of candidates, each a **remote** service or a
  **program**, with what was not understood.
- A value that may be a secret (header, variable, token in an address) is never sent back to the page. The answer
  has only its name. With the person's yes it goes from the pasted text straight into the vault.
- A name is searched in the official MCP registry, from a stored copy, so what a person types does not leave the
  computer. A result says what the registry proved, for example who owns the name. It never says "safe".

## 2. Bring in what is already there

- Only on the person's own computer: the settings of Claude Code, Codex, Cursor, VS Code and Claude Desktop are
  read when the person asks. They are never changed, and nothing in them is started.
- Sign-ins are not copied. A plain key is copied only when the person ticks it, into the vault.

## 3. A program as a service

- Only in local mode (R11), only added by an admin of the bot, and never by an engine.
- **The exact command is what is approved**: the program's full path, arguments, folder, names of variables, and
  the version. A changed part means a new yes, and the old one no longer runs.
- A package is fixed to an exact version and installed once into a folder of the harness, without install
  scripts. "Latest" is shown as the version that it is today. If that cannot be done for a kind of package, the
  page says so, and the command runs only after a yes that names this.
- It gets a clean environment with only the named variables, and its own folder. It is ended with its children
  when the run ends, and always when the harness stops.
- The page says it plainly: such a program can do everything that the person can, including reading this
  harness's data. The rules for tools bind the bot, not the program.

## 4. A test that is kept

- After adding, and on request: connected, signed in, number of tools. The person can try one reading tool with
  arguments they fill in. The result, its time and a plain reason for a failure are kept and shown.
- A test is a call like any other: same record, same account, and nothing that changes something without a yes.

## 5. Skills for each bot

- A list for each bot says which approved skills it has. The digest rules stay. A bot without a list has none
  of its own, and the skills for the whole installation keep working as today.
- Adding from the page: a folder, a zip or a GitHub address that is fixed to a commit. Nothing in it runs. The
  page shows the text, the files, what the scan found, and the difference to the approved version.
- A changed skill does not replace the approved one until a person decides.

## 6. A bot as a file

- The file holds name, instructions, engine choice, services with their tool settings, skills by digest with
  their source, and the code mode switch. It holds no key, sign-in, member, address with a secret, or record.
- Opening one creates a bot that is off, with every service, program, skill and tool to be approved again.

## 7. Data from older versions

The harness now has users whose data must survive an update. From version 5 on, a new version changes the data by
numbered steps in one transaction, after a copy of the database was made. Data that is newer than the program is
refused. A failed step leaves the old data as it was.

## Acceptance

| ID | What must be shown |
|---|---|
| HU01 | Each form of paste gives the right candidates, and a broken one a useful sentence |
| HU02 | Reading and bringing in start nothing, contact nobody, change no file, and give no secret value to the page |
| HU03 | A program runs only as approved: any changed part stops it until a new yes |
| HU04 | A program gets only the named variables, and it and its children end with the run |
| HU05 | No program service in hosted mode, by any way in |
| HU06 | A failed test names the reason and the next step, and a repaired one passes |
| HU07 | A skill is on for one bot and not for another, and a changed skill waits |
| HU08 | A bot file has no secret, and opening it runs nothing |
| HU09 | Data of version 5 opens in the new version with everything kept, and a failed step changes nothing |
