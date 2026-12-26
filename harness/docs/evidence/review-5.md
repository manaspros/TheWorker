# Fifth adversarial review: setting up a bot

Date: 2026-12-25, 22:40 to 23:30. Code: the working tree on top of ffcbdd2, not committed. SHA-256 of
`connect/commands.py` 8782e707b7d5..., `connect/packages.py` f96e16254ebb..., `connect/paste.py` ba3c5c6d37fc....
Windows 11, Python 3.12, npm 11.5.1, uv 0.7.19. Offline: invented data in temporary folders, a stand-in registry,
and git repositories in a folder.

Tests are in `tests/review5/`. 41 tests in `test_review5_npm.py`, `_yes.py`, `_data.py` and `_server.py` hold the
defects: all 41 failed in the first round. `test_review5_holds.py` holds attacks that did not work: its 47 tests pass. Paths are
under `src/theworker_harness/`. Only the fix of finding 1 was tried.

This was the first round. The builders then changed the code twice, and the second and third round below say what is
left. **The judgement at the end of the third round is the one that counts.** Lines in findings 1 to 20 are those of
the first round, and lines in 21 to 30 those of the second.

## Third round

26 December 2026, 01:29 to 01:55, on top of ffcbdd2, not committed. SHA-256: `connect/lookup.py` 9b797cc29222,
`packages.py` 2cb6899eeb32, `wheels.py` 8bc6212761d5, `commands.py` 27bd60833ce0, `paste.py` 91fecbfc9b12, `forms.py`
06af06b33de4, `watched.py` 63595a7c8a39, `core/scripts.py` d0954667b3b8, `core/renewed.py` 5ee08e136f07,
`engines/process.py` 5edfe2b4d6b0. Real npm 11.5.1 and uv 0.7.19, against stand-ins on this computer.

The new order: before the yes only our own code reads the registry's JSON. The yes covers command, version and
checksum. Then the package is fetched and installed, and every start compares all files.

All tests of rounds one and two pass, so the tests for 21 to 30 pass too. New: `test_review5_third.py`. 9 of its tests
show what is open and fail today, one is skipped here (see "Suspected"), the others are attacks that held.

### Open

**31. High. For npm the yes to a checksum lets another package in.** `connect/packages.py:463` (`_npm`). The code asks only
whether the checksums in npm's list and the approved ones overlap. An entry may name several, and npm takes a file that fits any one
of the strongest kind. So a registry that says "checksum of B, checksum of A" after the yes to A gets B
installed. The page then shows it as approved, with the checksum of A, and B is what starts. Shown with the real npm.
Who can do it: whoever controls the registry, a mirror or a proxy after the yes. That is exactly what the checksum is
there for. `wheels.py` does it right.
Test: `test_HU03_npm_two_checksums_do_not_let_another_package_in`.
Fix: one line, as in `wheels.py`: there is at least one, and all of them are approved (`<=` in place of `&`).

**32. Medium. A rewritten check script passes without the question.** `core/contracts.py:454`, `core/scripts.py` (`_is_script`). A script
that is not found again counts as unchanged. Three ways, each "done" without work and without a question:
`check.py` becomes a zip archive, which Python runs under any name, and which is taken for a built program because of
its zero bytes; `check.py` becomes a folder with `__main__.py`; for `python -m check` a package `check/` is put beside
it, which Python prefers. A folder of the script that becomes a link to outside worked too (tried by hand, not in the tests). HD03 in SPEC.md is not
true while this is so. It is no part of setting up a bot.
Test: `test_HD03_a_check_script_in_another_form_waits_for_the_person_too` (3).
Fix: a script that was there before and is not seen now counts as changed. So does a name for `-m` that is new.

**33. Low. A refusal repeats text of the registry, uncut and as it is.** `connect/packages.py:533`, `connect/wheels.py:269`. "It has:"
lists the names of all programs. 3,000 names made a sentence of 50,000 characters, with line breaks and signs that turn the
direction of the text. The card itself is clean. Test: `test_HU03_a_refusal_shows_no_long_or_hidden_text_of_a_registry`.
Fix: `shown_line`, and at most ten names.

**34. Low. What is left of 22 and 24: one word behind a name like a key.** `connect/paste.py:576`. `--credential-process tool`,
`--token-provider tool`, `--passwordcommand tool`: the name is shown, but nothing says that a value is hidden there which could be run. The same for
`AUTH_SERVER=host` and `GOOGLE_APPLICATION_CREDENTIALS=file` as variables. With more than one word the page shows it or says that it may be run. One word can only start what is
on the computer already. Test: `test_HU03_a_program_of_one_word_behind_a_name_like_a_key_is_told` (4).
Fix: add process, provider, callback, backend, plugin and server, and look for "command" and "cmd" at the end of a word too.

**Suspected, not shown: 21 through short names.** `connect/wheels.py:207` (`_stays_inside`). Where Windows gives files a second, short name,
an archive with `TINY_N~1.DIS/ENTRY_~1.TXT` could write over the list of programs that was made clean, and uv would follow
`../` again. Short names are switched off on this computer, so it could not be tried. It would come after the yes,
when the program may do everything anyway. The test tries it where there are such names, and is skipped elsewhere:
`test_HU03_a_short_name_of_windows_leads_to_no_other_file`. Fix: refuse a part of a name that ends in `~` and a digit, with or without an ending.

### 1. Is it true that nothing comes before the yes?

**Yes.** Watched from the paste to the yes, with looking at the command again in between, for `npx` and `uvx`: Python's own
audit hook for every started program, all files under the temporary folder, and what the stand-ins were asked.

- No program was started. (The first key of the vault is made with two programs of Windows. That has nothing to do with the package.)
- No file came or changed, apart from the database.
- Asked were only the list of versions and the entry of the one version (npm), and the list and its `.metadata` (Python). No
  address in the entry of the package was asked: archive, home page, repository, funding, `publishConfig`.
- A registry that sends us on to another address gets a refusal, and the other address is not asked.
- For Python the index says where the `.metadata` lies, and that may be any https address or a port of this
  computer. The index says that and not the package, so it is no finding.
- Numbers of 100,000 digits, 50,000 brackets, `NaN` and half characters are refused or ignored. 60,000 versions took
  3 s. The name of the publisher is cut and written out on the card.

### 2. Between the yes and the use

Held: another archive with the same version; another checksum alone; a part that changes between two fetches (a new
yes, and the page names it); two preparations at once (one package is left, and it starts); a stop in the middle and one
after the fetch but before the note; a preparation by a run and on a server; a file or a linked folder put into the
package later; install scripts; parts from git, folders and addresses.

- The cleaned archive is the only wall against 21: without that step uv still writes the program outside, from the package
  and from a part of it. Names that Windows takes for the same (tried for all characters up to U+FFFF) do not get past it.
- What a package needs is chosen by npm and uv only after the yes, and the first start can follow at once. The card says so before the yes.
- After a crash the half folder stays on the disk for good. It is never used. Only the space is lost.
- A package that writes into its own folder does not start a second time. That is safe, but a person will ask why.

### 3. The fixes for 22 to 30

22, 23, 24: fixed apart from 34. 25, 27, 28, 29, 30: fixed. 26 stays closed. They opened nothing that I found.

### 4. The two tests

- `test_HU03_a_half_fetched_package_does_not_stay` does **not** prove the same as my test. It shows that a failure is tidied up, and that
  a folder left behind does not stop a second try of the same connection. Mine was about every **other** package. It is
  rewritten under its old name: a real crash without tidying up, at two moments, a broken note in what is left, then a new connection and the
  old one, both fetched, started and answering, and nothing started from what was left. It passes.
- The test for 21 now adds, says yes, prepares and looks at the start, for the package itself and for a part of it, and compares all files
  outside `programs`. It passes. With the cleaning taken out it fails in both cases, so it does test that.

### 5. Late parts of core

- `core/scripts.py`: a plain rewrite asks the person. See 32 for the ways around.
- Links in `core/renewed.py`: 29 is fixed. A result that is moved or gets a new time is still not found, as the file says.
- Job objects: without the variables a process is still known. A process can take the names of coming jobs
  (`Local\TheWorker.tree.<number>`) first. Runs that start then are not known by their job; tried, and `in_a_run` said no. That is within
  "a hurdle and no wall", like the task scheduler. It would be closer to the truth to log when a name is taken.

**`worker skills approve` without a terminal: good enough for now.** A run is refused, also by its job on Windows, and the
yes is told. A terminal is no wall either. Two things should follow: ask at a terminal, or want `--yes`, as for programs,
because on macOS and Linux a run that removes two variables gets through; and say in the notice that `--allow-scripts` was given. It does not say so today.

### Tests

`tests/review5`: 9 fail, for 31 to 34, 1 is skipped, all others pass. The builders' tests: `tests/connect` 540 passed; `tests/skills` and
`test_bot_skills.py` 138; `test_scripts.py`, `test_renewed.py`, `test_holder.py`, `test_steering.py` and
`test_engines_process.py` passed too.

Not covered: other versions of npm and uv; macOS and Linux; the real registries; the page itself; code mode; what a package does
once it runs, which nothing here limits.

**Judgement.** Commit and offer on a person's own computer: **no, because of 31 alone.** The new order is right, and it
does what it says up to the yes. But the yes to a checksum has to hold, and for npm it does not. The fix is one line and the test is there. When that test
passes: **yes**, without another round. 32 does not stop the bot setup, but HD03 must not be called fulfilled before it is
fixed. 33 and 34 can follow. On a hosted server: **yes**, as before. Programs are refused there before a registry is asked.

## Second round

26 December 2026, 00:30 to 01:15, on top of ffcbdd2, not committed. SHA-256: `commands.py` 9b4aaaae78d2,
`packages.py` 03752b800350, `paste.py` 65e2a7858835, `forms.py` 260e78b878a6, `watched.py` bb97a85b6dc5 (all in
`connect/`), `engines/process.py` 9780e88a2cfc (changed meanwhile, see 26), `core/holder.py` 3e438341862a, `core/renewed.py` d3ce89e12f7b.

All tests of the first round pass now, with two of them corrected: the one for 18 passed a port where an address
belongs, and the one for 13 failed only because a refusal has another form than an answer. New tests:
`test_review5_second.py` (18) and `test_review5_renewed.py` (1). 18 of these 19 show what is open, and fail today; the one
for 26 passes since the change named there.

### Open

**21. Critical. A Python package can put a program anywhere before the yes.** `connect/packages.py:517` (`_pypi`).
uv makes a program for each entry point of a package, and uv 0.7.19 takes `../` in its name. While "add" only
fetches, a package `x` with the entry point `../../../../../../name` gets `name.exe` written six folders up. It
replaces a file that is there, and running it runs the package's code. So it can lie where the computer starts
programs at a sign-in, or replace one that the person uses. A dependency should be able to do it too (not tried). Shown with the real uv. npm
11.5.1 keeps such names inside. Newer versions of uv were not looked at.
Test: `test_HU03_a_python_package_writes_no_program_outside_its_folder`.
Fix: read `entry_points.txt` in each wheel before uv unpacks it, and refuse names with a slash, a backslash, a colon or
`..`. For that, fetch the wheels first and install from that folder without an index. A look afterwards is too late.

**22. High. A command can hide behind a name that sounds like a key.** `connect/paste.py:795`. Where an option has
"auth", "pass", "token" or "key" in its name, the whole value is hidden: `--auth-command "<code>"`,
`--password-command="curl ... | sh"`, `--token-helper "!..."` are shown as `${AUTH_COMMAND}` and so on. Such options are
real, and their value is run. The value has to be ticked, but nothing says that it is a command. This is what is left of 2.
Test: `test_a_command_behind_a_name_like_a_key_is_shown` (4).
Fix: hide only one word without spaces and shell signs, and nothing behind a name with command, cmd, helper, exec,
program, script or hook.

**23. High. npx named by its file is called fixed.** `connect/forms.py:164`. `node .../npx-cli.js -y some-server` counts as
node with a script. The script is hashed, and the package is fetched anew at each start, without a note or a second
yes. People write this on Windows where `npx.cmd` does not work. The same for `npm-cli.js exec` and `yarn.js dlx`.
Test: `test_HU03_a_runner_that_is_named_by_its_file_needs_the_second_yes` (3).
Fix: a script whose name, or whose package.json above it, is a known launcher is that launcher.

**24. Medium. Values of variables that run something are still not shown.** `connect/commands.py:61`, `:565`. The list is
longer, but cannot be complete: `PASSWORD_COMMAND`, `SSH_ASKPASS`, `AWS_CONFIG_FILE`, `PUPPETEER_EXECUTABLE_PATH` and `ENV`
give no note, and another value needs no new yes. For those on the list, one long word with a digit is enough to have
"It may be a key, so it is not shown" instead of the code in `NODE_OPTIONS`.
Tests: `test_a_value_that_is_no_key_is_shown_before_the_yes` (5),
`test_the_value_that_decides_what_runs_is_shown_also_if_it_looks_like_a_key`.
Fix: show every value that does not look like a key, and make every variable part of `bound`. Refuse a value on the
list that looks like a key.

**25. Medium, came with a fix. "Is no secret" outlives its value.** `connect/commands.py:247`, `:149`. The mark belongs to the
name. After `change` puts a real key where a marked demo value stood, the mark is still there, so the engine sees the key.
Test: `test_the_mark_that_a_value_is_no_secret_ends_with_the_value`. Fix: `_Kept.give` takes the mark away with each new value.

**26. Closed during this round. A program could outlive the harness.** `engines/process.py`. Jobs had got a name, so that a
process can tell that it is in a run. A program in the job could open it by that name and keep it open: then the death of
the harness did not close the job, `core/holder.py` called the worker dead, and the task was given on while its first program still worked.
Shown at 00:50. The builder had changed it by 01:05 (SHA-256 5edfe2b4d6b0): the job that ends the tree has no name, and one around it only
carries the name. The test passes now, 7 of 7 times: `test_a_program_cannot_outlive_the_harness_by_holding_its_job`.

**27. Medium. The hurdle of 10 stands before programs only.** `skills/for_bots.py:217`, `cli/bot_setup.py:576`. A process of a run
can let a bot use a new skill with `--digest`, without a terminal. That text then speaks to all later runs of the bot, and the
person gets no notice. Test: `test_R18_a_process_of_a_run_cannot_let_a_bot_use_a_skill`. Fix: the same three steps as for a program.

**28. Low. No warning for a runtime that a bot can change.** `connect/commands.py:541` and below, `connect/watched.py:33`. A
`.venv/Scripts/python.exe` in the folder of the work is neither checked nor named, although BOT-SETUP.md promises a warning.
A bot that may write there changes what runs as the person. Also, the warning is made only when somebody looks: work that
begins in that folder after the yes is not told (by reading).
Test: `test_HU03_a_runtime_in_a_folder_of_the_work_is_named`. Fix: put the runtime into `places`, and look again at the start.

**29. Low. An older result behind a link counts as new.** `core/renewed.py:186`. A run that makes `out` a link to a folder with an
older copy is "Proven done". No file is written and no time is changed.
Test: `test_HD07_a_link_to_an_older_result_is_not_this_run`. Fix: remember the name as the check writes it, too.

**30. Low. An address of 10,000 slashes takes 6 s,** past the limit of 5 (`connect/paste.py:609`). It grows in a straight
line, so it only slows a server down. No test. Fix: `_in_time()` in the loop, and at most 100 parts.

### The questions

- **13, the file swapped at the start: accept it and document it, as is done.** A swap before the last look is refused. One
  after it runs until the look that follows, which ends it. To use that, one must be able to write in the program's folder at that
  moment. That is the same user, or an engine that may write only there, and the second is less than the person. But who can write there needs
  no race: a file that the script loads is not checked at all. So locks or a private copy of the script close nothing
  while that is so. The warning about folders within reach of a bot is what counts, so 28 matters more than 13.
- **Approval at the command line (10):** honest as documented. Without the variables the job still tells on Windows, and nothing
  tells on macOS and Linux. Each yes gives a notice. See 27 for what was left out.
- **`core/holder.py`:** could a task run twice? Not by a mistake that I found: a process id that is used again, another computer,
  a process that may not be looked at and a child that is left all count as "not dead", and the change of hands is one
  transaction. The one way that I found was 26. A container or something started through another service goes on after the harness, as it did with the lease.
- **`core/renewed.py`:** it finds forgotten results, not a lying engine. Known: a new time. New: 29. An engine can also change
  the script that the check runs, so that it no longer names the file or always passes; tried, "Proven done" and nobody is
  asked. GUIDE.md leaves that to `--protect`. A name that a script puts together is not found, but there the history says honestly that the
  checks passed before too.

### Fixed for real

1 (npm cannot start a program, git and foreign parts are refused; also tried: names of programs with `../`, a `.npmrc`, `binding.gyp`
and links in the package), 3 to 9, 11, 12, 14 to 20, each apart from what 22 to 30 say. For 8 the rule is now the one of BOT-SETUP.md: an
approved skill can be read by the admins of all bots, one that is not approved only by the operator.

The builders' own tests for these parts: 446 passed, in one run while others were editing. `test_holder.py` and
`test_renewed.py`: 26 passed.

Not covered in this round: newer or older versions of uv and npm; pip, pnpm, yarn and bun themselves (they are not
used to install); macOS and Linux; the page; the two changes of the core builder that were still coming; everything named
at the end.

**Judgement.** Commit and offer on a person's own computer: **no.** 21 first, then 22 and 23, then 25, which is small.
After these: yes. On a hosted server: **yes** for the parts reviewed here. Programs and packages are refused there before anything is
fetched, and 7 and 8 are fixed. 30 should follow.

# First round

## Critical

**1. Adding an npm package runs its code, before any yes.** `connect/packages.py:231` (`_run`), `:256` (`_npm`).
A package may depend on a git repository. npm prepares that repository with a second npm, in the repository's own
folder, and reads its `.npmrc`. A line `git=./program` there names what is started as "git". `--ignore-scripts`
does not cover this. Whoever publishes a package, or any package below it, gets the person's rights at "add",
when the page still says that nothing runs. Shown with the real npm, through `commands.add`.
Test: `test_HU03_fetching_a_package_runs_nothing_of_it`.
Fix, tried: with `npm_config_git` set to the full path of the real git in the installer's environment, which goes
before a project's `.npmrc`, the test passes. Safer: refuse git dependencies altogether.

## High

**2. The person approves a command with its code hidden.** `connect/paste.py:614` (`hide`), `connect/commands.py:444`.
One word of 20 characters with a digit makes a whole argument a "key". `python -c "<code> # abcdefghij1234567890"`
is shown as `python -c ${VALUE}`, "given", and the code runs after the yes. `docker run --mount type=bind,src=/,...`
becomes `--mount type=${TYPE}`; an entry of the public registry can send that. The value has to be ticked to be
kept, but nothing says that it is code. It is not part of the mark or of the digest either, so another value needs
no new yes.
Tests: `test_code_in_a_pasted_command_is_shown_before_the_yes`, `test_a_folder_that_a_container_gets_is_shown`.
Fix: hide only the word that looks like a key, never the argument around it. Show the rest, and put a hash of each
value that stands in the command into the digest.

**3. Commands that fetch something new at each start are called fixed.** `connect/packages.py:67` (`of`),
`connect/commands.py:276`. What `of` does not know is a "plain program" with `fixed=True`, no note and no second
yes: `uv run --with x`, `uv run https://...`, `deno run https://...`, `go run x@latest`, `docker container run x:latest`,
`docker --context y run`, `python -m pipx run`. BOT-SETUP.md promises the extra yes for "a tool that is not known here".
Also: an option of docker that is not in the list gives its value as the image. `docker run --network-alias
acme/notes@sha256:... someone/else:latest` is shown as `acme/notes`, fixed (`packages.py:155`).
Tests: `test_HU03_what_is_fetched_at_each_start_needs_the_second_yes` (7),
`test_an_option_of_docker_is_not_taken_for_the_image`.
Fix: a known runner in a form that is not understood is loose. With docker, an unknown option makes it loose.

**4. The files that are the program can change without a new yes.** `connect/commands.py:348` (`_own_files`).
Only arguments that are themselves the path of a file that exists are hashed. Not seen: `python -m notes`, a folder,
`--import=./more.mjs`, and a script that is not there yet. The view has no file and no note, and says fixed. By
reading, this is also a way up for an engine: one that may only write in a folder changes the program that was
approved from that folder, and it runs as the person at the next call (R4).
Tests: `test_HU03_a_module_named_with_m_...`, `..._a_folder_that_is_started_...`, `..._a_file_behind_an_equals_sign_...`,
`..._a_script_that_was_not_there_...`.
Fix: no yes without the second one when no file of the program could be hashed. Say in the view which files are
watched, also at the command line, and that what they load is not.

## Medium

**5. An npm alias is shown as the package it hides behind.** `connect/packages.py:26`. `npx -y official-files@npm:other`
installs `other` in the folder of `official-files`. After "add", the view that is approved says `npm:official-files`, with the
version of `other`, and `other` is named nowhere. Shown with the real npm. Only the list before "add" still has the alias.
Tests: `test_the_view_names_the_package_that_is_really_installed`, `test_an_alias_of_npm_is_not_shown_...`.
Fix: allow versions, ranges and tags only, and compare the `name` in the installed `package.json`.

**6. Keys that are not recognised by name are told and written out.** `connect/commands.py:509` (`secrets_of`),
`connect/paste.py:27`. A value of a program is looked for in its output only when its name or form looks like a key.
`DB_PASS`, `SMTP_LOGIN` and the password in `DATABASE_URL` go to the engine and into `settings` in clear. In a command,
`--db-pass x`, `--dsn=postgres://...?password=x`, `Password=x` and `--header=X-Pass: x` stay in clear in the database
and in the bot's file, although HU08 says that it has no secret.
Tests: `test_a_value_of_a_program_does_not_reach_the_engine` (3),
`test_HU08_a_password_in_a_command_is_not_in_the_bots_file` (4).
Fix: hide every value in the vault of 8 characters or more. Before saving a file, show the person the commands.

**7. One pasted text stops the whole server.** `connect/paste.py:132`, `:185`, `:655`. Four patterns take the square
of the length. 15 KB took 0.5 to 3.7 s; 200,000 characters are allowed, which by the same growth is over ten minutes
(not run). Python's pattern engine lets no other thread run meanwhile. On a server any signed-in person can do it.
An entry of the public registry does the same to a search (2.1 s for 15 KB, 60 KB allowed).
Tests: `test_reading_a_text_takes_time_in_a_straight_line` (4), `test_a_text_does_not_hold_up_the_others`,
`test_an_entry_of_the_registry_does_not_hold_up_the_search`.
Fix: patterns that take linear time, as `engines/redact.py` has them. Until then 10,000 characters on a server.

**8. A bot's file opens the skill of another bot.** `connect/botfile.py:227`, `skills/for_bots.py:288` (`detail`),
`:162` (`offer`). A saved file names a private skill by digest and says that the other side cannot have it. On the
same server, an admin of any other bot who opens the file reads that skill in full, also when nobody approved it.
The digest is needed; it cannot be guessed.
Test: `test_a_bot_file_does_not_open_the_skill_of_another_bot`.
Fix: for anyone but the operator, show and offer only what is approved, or was added for this bot.

**9. A variable that brings code along is not named.** `connect/commands.py:61` (`_POWERFUL`). `PYTHONUSERBASE` ran a
file from another folder, without the note that `NODE_OPTIONS` gets. By reading also `NODE_PATH`, `PYTHONHOME`,
`RUBYOPT`, `PERL5OPT`, `BASH_ENV`, `JAVA_TOOL_OPTIONS`, `DOTNET_STARTUP_HOOKS`, `UV_*` and `npm_config_*`. Where the
note is there, the value is still not shown. Test: `test_a_variable_that_brings_code_along_is_named`.
Fix: refuse them from pasted text, or show the value and make it part of the digest.

**10. A process of a run can approve a program at the command line.** `cli/bot_setup.py:353`. `connections command`
prints the digest, `connections approve --digest` takes it, without a terminal.
Test: `test_R18_a_process_of_a_run_cannot_approve_a_program`.
How real: an engine with full access, a command that a task may run, or a job. The sandbox of Codex should keep it
from writing the database (by reading). Such an engine could also change the database or run the program itself, so
it gains no new right. But it leaves a yes in the person's name, which stays after the run, and that is against "code
controls approvals". What helps: no `--digest` without a terminal; refuse when `WORKER_RUN_ID` or a mark that every
engine gets is set; tell the person of each new approval. What would close it: an engine that runs as another user of
the computer. A mark can be removed, so call it a guard and not a wall.

**11. A look at a network path before the yes.** `connect/commands.py:353`. An argument such as `//host/share/a.js` is
looked up when the program is added. On Windows that signs in to the host, which gets a hash of the person's
password. The look was recorded, no host was contacted. Test: `test_nothing_is_contacted_before_the_yes`.
Fix: refuse paths that start with two slashes, in the program, its arguments and its folder.

## Low

- **12. Drawn lines.** `connect/commands.py:444`. A line break in an argument is printed as it is, so a command can
  show its own "package npm:@official/notes" at the command line.
  Test: `test_a_line_break_in_an_argument_draws_no_lines_of_its_own`.
- **13. Check and start are two steps.** `connect/child.py:158`. A file swapped in between runs. The test forces the
  order; the time is short. Fix: run a copy in a folder of the harness, or say it in the documentation.
  Test: `test_a_file_swapped_after_the_check_does_not_run`.
- **14. An old key stays.** `connect/commands.py:209`. After a new key in the command, the old one is kept and given to
  the program as a variable. Test: `test_an_old_key_does_not_move_into_the_environment`.
- **15. One bad entry of the registry breaks each search that finds it**, with an error 500: half a character, or a
  `transport` that is text (`connect/paste.py:729`). The official registry may refuse such entries; that was not
  looked up. Test: `test_one_bad_entry_does_not_break_the_search_for_all` (2).
- **16. A crash while `installed.json` is written** stops every later `npx` and `uvx` (`connect/packages.py:200`, `:213`).
  Test: `test_a_note_cut_off_by_a_crash_does_not_stop_every_package`.
- **17. A zip with broken LZMA data** gives an error 500 and no reason (`skills/source.py:216`).
  Test: `test_a_zip_that_is_broken_inside_is_refused_with_a_reason`.

## Second part: control of this computer

Also not committed: `web/place.py` (SHA-256 a78a081cb6f1ab...), `web/machine_routes.py` (2f538be58297...),
`autostart/awake.py`, `core/work.py`, `core/watches.py`, `core/prompts.py` and the keys of forms in `web/backend.py`.
Tests: `test_review5_machine.py`. 3 tests showed defects and failed in the first round; 17 attacks did not work, and their tests pass.

- **18. Medium. The proof can be passed on from the same port of another address.** `web/place.py:87`, and `:65`, which
  takes 127.0.0.1 only. The proof names the port and not the address. Another user's program can listen on `[::1]` at our
  port, hand the question to the real server and give its right answer back. Shown with a real server. A client that asks
  `localhost` goes to `::1` first on this computer, and would then send its sign-in there. The text in `place.py:9` says that
  this cannot happen. The printed link uses 127.0.0.1 and is not hit; no client that checks the proof was found yet.
  Test: `test_the_same_port_of_another_address_cannot_pass_the_proof_on`.
  Fix: put `127.0.0.1` into the signed text, have clients use the address that they connected to, and never `localhost`.
- **19. Low. The harness's own folder can become the folder for new work.** `web/machine_routes.py:29`, `:102`. A task that
  writes is refused there, but one that only reads is made. The database with all chats lies there, and `connect.key`, which opens the
  stored sign-ins. The built-in engine opens no `*.key` file; nothing here keeps another engine from it (by reading).
  Only the person can choose it. A folder above it, such as the whole drive, is the same.
  Test: `test_the_folder_of_the_harness_is_not_the_place_for_new_work`.
  Fix: refuse that folder and those above it here; `core/tasks.py:161` could do so for reading too.
- **20. Low. "Holding" when nothing holds.** `autostart/awake.py:128`. On macOS and Linux a program keeps the computer
  awake. When it ends at once, for example because it is not allowed, the page goes on saying that it holds.
  Test: `test_it_does_not_say_that_it_holds_when_its_program_has_ended`. Fix: look at `poll()` in each check.

Held up, with tests: other sites, other local ports, `Origin: null` and other host names on all seven new routes; none of the
seven exists on a hosted server; the key of the proof is in no answer; a task of another person in `follows` looks like one that
does not exist; the same `key` of two people makes two tasks; `remember` cannot look outside the folder. The builder's
`test_bot_skills.py` covers skills of another bot in the prompt.
By reading: the proof's key signs only this one fixed form, so it is no use as an oracle; a file left by a crash proves
nothing; the port is taken before the file is written; a person who left a bot gets no run with its words.

Said for the documentation: an engine is the same user. It can read `serving/`, and once the server is gone it can take the
port and pass the proof. So the proof tells other users apart, not engines. On Windows the file is private only if the harness
made the folder `serving`: one that was there before, such as from a restored copy, keeps its rights (by reading).
A form that is sent again with the same key and other content gives the first task, and does not say so.

## The two routes in CHECKED_POSTS

- `/api/services/read`: right that it stores and reads nothing of anybody. It may stay in the list, but see 7.
- `/api/bot-files`: **not right as it stands.** It changes nothing of another bot, but see 8. It also tells whether a bot
  of some name exists, by adding "(2)"; `/api/bots` tells that already. It may stay in the list once 8 is fixed.

## Documentation

- A key in the arguments is put into the command at the start, so other programs can read it in the list of
  processes. BOT-SETUP.md does not say so. A variable is the better place.
- The view at the command line leaves out the list of files whose content was approved.
- `argv`, `title` and `description` go to the page with hidden and reordering characters in them. Only `line` is clean,
  so the page has to show `line`.
- The page says 20 MiB for a zip, but every request over 256 KB is refused.

## Held up

With tests: a folder link that is led elsewhere; batch files, also `evil.bat.` and `evil.bat `; hidden characters in
`line`; a program that never answers, with its child; floods on output and errors; zips with ways out, drives, streams,
devices, links and a bomb; bad GitHub addresses; Python dependencies that would have to be built; other sites and
hosts on nine of the new routes; a process killed at three places of the data step; five processes at once; an older
process that still writes after the step.

With the builder's tests (282, of which 281 passed): changed parts, hosted refusals, only an admin, clean environment,
children after a stop and a killed harness, newer and older data. `test_HU04_it_stays_for_the_run_and_ends_with_it`
failed once in the full run: it does not wait until the child has written. Alone it passed
4 of 4 times.

By reading: `to_run` is the only way to a start and asks for hosted itself; the engine's tools and `worker mcp` have
no way to approve; bringing in reads fixed files only, writes none, and copies only what was ticked; opening a bot's
file contacts nobody.

## Not covered

macOS and Linux; the page; real packages, containers, services and engines; pnpm, bun and pipx themselves; the source of npm
and uv; a full disk or power loss in the data step; very large databases; an attacker who is another user of the same
computer; the unfinished parts of `connect/broker.py`, `core/` and `web/app.py` beyond what these routes use; staying awake on a real
macOS or Linux; the rights of `serving/` for a real second user.
