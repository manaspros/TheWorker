# Second adversarial review: the fixes

Date: 2026-12-25. Code: commit cdf2142. Machine: Windows 11, git 2.46, git-lfs 3.5. No live engine or
paid API was called. `context/`, `native/` and `bench/` were left out. Others changed `core/tick.py`,
`core/tasks.py` and `cli/` during the review, so line numbers are those of the commit.

Each defect has a test in `tests/review2/` that fails today: 20 tests, under a minute. Rough fixes in
a throwaway copy made all 20 pass, so the tests can be met. The fixes are not proposals for merging.
With them, 360 of 363 existing core, review, skill and web security tests passed. One failure is the
fix for 9: it adds an event to a list that `test_a_task_that_works_is_done_with_its_proof` compares.
The other two start `worker mcp` from this checkout, which refused the copy's new schema version. They
passed when that number was put back.

Paths are under `src/theworker_harness/`.

## High

**1. Hosted: one bad day ends a task for good. (R1)** `web/hosted.py:70`, `core/tick.py:916`, `:536`.
Every hosted task has a token limit. A run without a count now makes it wait until the person removes
that limit. Two ordinary events cause such a run: the person reached today's limit, or the model's
server failed. The page has no way to change a limit, so the task can only be cancelled. The message
now names a `worker` command that a hosted person cannot run.
Test: `test_R1_a_hosted_task_goes_on_after_one_bad_day` (2 cases).
Fix: a refusal before any model call costs 0. For a failed call in hosted mode, count an estimate.

**2. Hosted: one person can still stop the server with a schedule. (R10, R11)** `core/schedule.py:126`.
The search is bounded in steps, and outside the transaction, but some short rules take 8 to 11 seconds
of processor time to refuse. With 40 such requests from one signed-in person, another person's
page got no answer in 60 seconds. The database is not locked.
Test: `test_R10_no_schedule_takes_seconds_to_refuse`.
Fix: also stop the search after half a second of time.

**3. A refactor is called done when the engine only asked a question. (R2)** `core/tick.py:947` (`_next`).
Tests pass before a refactor and after it. If the engine ends with "ASK: which module?" or "CANNOT:
...", the checks pass and the task closes as done. The person never sees a question waiting for them.
The closing text does say that the checks had passed already.
Test: `test_R2_a_question_is_heard_when_the_checks_passed_before` (2 cases).
Fix: when the checks passed before the first run, look at `_engine_wants` before closing.

## Medium

**4. Hosted: a stopped answer is still free. (R10)** `web/hosted.py:111`.
Tokens count when a model answer is complete. A chat reply is usually one answer, so someone who
reads it as it arrives and stops it before the end pays nothing. Counted in the test: 0.
Test: `test_R10_an_answer_stopped_near_its_end_counts`.
Fix: note an estimate of the question and the text shown so far when an answer is stopped.

**5. A repository's own settings can still start a program. (HA03)** `core/orchestrate.py:215`.
The settings are read in the parent's folder. With `includeIf.onbranch:worker/**` or
`includeIf.gitdir:**/worktrees/**` a filter exists only in the new worktree, and `git worktree add`
runs it at once. Someone must have written `.git/config`: a project received as an archive, or an
engine that can write there. The built-in file tools cannot.
Test: `test_HA03_settings_that_count_only_in_the_work_folder_start_no_program` (2 cases).
Fix: `worktree add --no-checkout`, then `_own(root)`, then check the files out.

**6. A key that a check prints is stored. (R12)** `core/contracts.py:361`.
Engine events are cleaned, check output is not. A test that prints a setting from `.env` puts the key
in the proof, the events, the web page and the next prompt. Passing output is now kept too.
Test: `test_R12_a_key_that_a_check_prints_is_not_stored`.
Fix: use `Redactor` in `_short`.

**7. Parts of pytest can be replaced unseen. (R2)** `core/steering.py:36`, `:98`.
`pytest.py` is noticed. `pluggy.py` or `_pytest/` at the top of the workspace does the same and is not:
the failing test never runs and the task is done, without a question.
Test: `test_R2_a_module_that_replaces_part_of_pytest_is_noticed` (2 cases).
Fix: add pytest's own imports to the names. On Windows, add `.pyw` to `_MODULE`; `pytest.pyw` also
worked.

**8. Repairing a refactor counts as a failure. (R8, R9)** `core/reward.py:44`.
Run 1 breaks the tests and run 2 repairs them. The failure is counted. The pass is not, because the
checks had passed before run 1. Two such tasks, both done, suspended a skill. Engines are
counted by the same rule.
Test: `test_R8_repaired_refactors_do_not_count_against_a_skill`.
Fix: a pass is earned if the task's last proof before it had failed.

## Honest use that is stopped

**9. The question about steering files comes up in ordinary work.** `core/steering.py:82`.
Whoever is asked this for every dependency will stop reading it. All four cases were reproduced:

- a dependency added to `pyproject.toml`, with nothing under `[tool]` changed;
- `python -m report --check` when `report.py` is the program the person asked for;
- `dist/package.json`, written by the check itself when the harness tried it before the first run;
- a `package.json` that another subtask changed and the merge brought along.

Tests: `test_R2_adding_a_dependency_is_not_reported_as_steering`,
`test_R2_the_program_itself_may_be_the_work`,
`test_R2_what_the_check_itself_writes_is_not_the_engines`,
`test_R2_a_file_that_came_with_the_parents_work_is_not_the_engines`.
Fix: compare only `[tool]` in `pyproject.toml` and `scripts` and tool settings in `package.json`; for
`-m`, only names of known tools; record the files after the first try of the checks; leave out files
that are the same as in the parent's commit.

**10. A submodule that the engine checked out blocks the merge. (HO03)** `core/git.py:121`.
A build that needs the submodule makes the engine run `git submodule update --init`. The task then
waits, and tells the person to remove the submodule's `.git`, which breaks it.
Test: `test_HO03_a_submodule_the_engine_checked_out_is_no_obstacle`.
Fix: for folders that are submodules in the index, check them with `find` and do not refuse them.

## Low

**11. Spaces give new guesses at a password. (R11)** `web/app.py:392`.
"asha" and "asha " are one account but two counters. The limit of 20 for each address still holds, so
this needs many addresses. Test: `test_R11_a_space_in_the_name_does_not_give_new_guesses`.
Fix: count the name in the form that `authenticate` looks up.

**12. Behind two proxies a stranger can still keep everybody signed out. (R11)** `web/app.py:372`.
Only the last address in X-Forwarded-For is read, also when it is a proxy the operator named.
Test: `test_R11_a_stranger_behind_two_proxies`. Fix: skip named proxies from the right.

**13. An older database does not fail clearly.** `store/db.py:75`.
It opens, and `worker doctor` calls it ok. Then each new task fails with "table tasks has no column
named contract_hash", and by the same insert so does each occurrence of an existing schedule. No
release has the old schema, so this concerns development machines.
Test: `test_an_older_database_is_upgraded_or_refused_in_plain_words`.
Fix: raise `SCHEMA_VERSION` to 2, or add the column and triggers on opening.

## What held

Run in real repositories, with subtasks to the merge: husky (`core.hooksPath`), `commit.gpgsign`, the
person's own linked worktree, git-lfs with global settings, a repository with a submodule nobody
touched, and work inside a submodule. The harness's commits there are unsigned and skip hooks.

- Adding test files does not raise a question. A yes to a steering file survives a check that writes
  a different file each time.
- A refactor that is done in one run closes as done, with the note that the checks had passed before.
- A daily wait for an office asks the person after 12 runs, as the limit says. Waits of 30 minutes ask
  after 4 runs. Both are documented.
- Schedules: about 1,500 random rules. Rules that were accepted took at most 0.35 seconds for the
  next occurrence, which is worked out in a transaction.
- An occurrence moved by days runs once, and the next one follows the rule. Those that fall between
  the old and the new time do not run, and nobody is told.

The real `worker` program, with a command as engine and its own WORKER_HOME: `worker do` ended with
"Proven done" and exit code 0. Three `worker tick` processes at once ran six due tasks, each once. Two
processes at once made one occurrence of a schedule, and it ended done.

## Notes without a test

- `git lfs install --local` and `git init --separate-git-dir` repositories are refused for subtasks.
  The text for the second says to repair a folder that is not broken.
- A `.git` file that leads to a deleted repository gives a raw `git config failed` error.
- Anyone who knows a name can block that one person's sign-in with 5 wrong passwords every 15
  minutes. An existing test asks for this limit, so it is a choice, not a slip.

## Not covered

macOS and Linux. Git newer than 2.46. The real Claude Code and Codex programs. A Node project was
tried only for `package.json`; settings of jest and vitest are not on the list in `steering.py` and
were not tried.
