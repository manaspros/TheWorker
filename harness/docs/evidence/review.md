# Adversarial review

Date: 2026-12-25. Code: commit 533ca44 plus the uncommitted work of others in `context/`,
`native/` and `skills/`. Machine: Windows 11. No live engine or paid API was called.

Every defect below was reproduced. Its test is in `tests/review/` and fails today. To check that
the tests can pass, each defect got a rough fix in a throwaway copy, and all 27 tests passed there
(most in one run, the last after a further change, with its file rerun). Those fixes were
experiments, not proposals for merging. The first batch (1 to 6, 10, 11, 14, 22) was also
run against the existing core and engine tests: 224 passed. The second batch was not.

Paths are under `src/theworker_harness/`. Line numbers are from the day of the review.

## High

**1. An engine that may only write files can make the harness run a command. (R3, HA03)**
`core/orchestrate.py:362` (`_git`).
Six plain text files (`HEAD`, `config`, `refs/heads/main`, ...) make a folder look like a bare git
repository. The engine then adds a subtask, and the harness runs git there. Git obeys the planted
`config` and starts the command in it, with the person's rights and without approval. It needs a
folder that is not already a git repository, and write access. A prompt injection is enough.
Test: `test_R3_plain_files_in_a_folder_do_not_make_the_harness_run_a_command`.
Fix: add `-c safe.bareRepository=explicit` in `_git`.

**2. Merging a subtask silently overwrites the person's ignored files. (HO03)**
`core/orchestrate.py:268` (`_land`).
If a subtask commits a file that is ignored in the parent, such as `.env`, git replaces the
person's copy. Ignored files are not in git, so nothing can bring it back.
Test: `test_HO03_a_merge_keeps_the_persons_ignored_files`.
Fix: add `--no-overwrite-ignore` to the merge, and correct the comment above it.

**3. A command check passes without the work, and the proof does not show it. (R2)**
`core/contracts.py:328`.
With `--protect tests/*` and `python -m pytest tests`, an engine can add `pytest.py`,
`conftest.py` or `pytest.ini`, or end the process from the code under test with `os._exit(0)`.
The proof then says "exited with 0", the same as for real work.
Tests: `test_R2_a_file_that_steers_the_check_does_not_pass_unseen` (3 cases),
`test_R2_a_passing_command_shows_what_it_printed`.
Fix: keep the end of the output on a pass too, and name new or changed unprotected files that steer
checks (`conftest.py`, `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini`, `package.json`,
`Makefile`, and a top-level module with the name after `-m`). This makes the trick visible. It
does not make it impossible.

**4. One schedule can stop a whole server. (R10, R11)**
`core/schedule.py:106` (`next_occurrence`), called from `core/tasks.py:166` in a write transaction.
`FREQ=MINUTELY;BYMONTH=2;BYMONTHDAY=30` looks for 30 February minute by minute. Sent by a signed-in
hosted person to `POST /api/tasks`, it kept every other writer out for as long as we watched
(6.7 seconds; the search alone was stopped after 8).
Test: `test_R10_a_schedule_that_never_comes_is_refused_quickly`.
Fix: refuse a rule with no match within a bounded search, and work it out before the transaction.

## Medium

**5. Work is merged on checks the person has already replaced. (R2, HO03)** `core/tick.py:715`.
The person makes the checks stricter during a run. The task correctly stays open, but the work is
already in the parent's folder.
Test: `test_HO03_work_is_not_merged_on_a_contract_the_person_replaced`.
Fix: compare the contract with the stored one next to `renew`, before `land`.

**6. A token limit never stops an engine that reports no usage. (R10, R12)** `core/tick.py:471`, `:524`.
Unknown money makes the task ask. Unknown tokens count as zero, so command engines run on.
Test: `test_R10_a_token_limit_stops_when_the_tokens_are_unknown`.
Fix: treat a finished run without usage as unknown and ask, as money does.

**7. Hosted: a stopped reply costs the person nothing on the daily limit. (R10, R11)** `core/chat.py:190`.
Someone who stops each reply before it ends can use the operator's paid model without limit. In the
test 401,000 tokens were used and 0 were counted.
Test: `test_R10_a_stopped_answer_still_counts_against_the_daily_limit`.
Fix: record usage after each model answer, not only in `Finished`.

**8. Hosted: a repeating task passes the open task limit. (R10)** `core/life.py:353`.
An occurrence that waits for its person does not count as busy, so a new one is made every minute.
Test: `test_R10_a_repeating_task_keeps_to_the_open_task_limit` (27 open, limit 20).
Fix: skip an occurrence while the last one is open for any reason, or apply the limit there.

**9. Hosted: a stranger can keep everybody signed out. (R11)** `web/app.py:373`, `:399`.
Behind the proxy that https needs, all requests have one address. Twenty wrong sign-ins block
sign-in and sign-up for all, for 15 minutes, again and again.
Test: `test_R11_a_stranger_cannot_keep_everybody_signed_out`.
Fix: read the client address from a proxy the operator names, or drop the shared address count
when the address is the proxy's.

**10. A key that an engine prints is stored. (R12)** `engines/stream.py:142`.
Only the final error is cleaned. Text and tool output go into the database and the web page as is.
Test: `test_R12_a_key_an_engine_prints_is_not_stored`.
Fix: clean every event's text with the same function.

**11. Runs that failed count as passes. (R8)** `core/reward.py:37`.
If a check is already true, an engine that crashes at once earns a pass each time. A repeating task
collects them, and `auto` then prefers that engine.
Test: `test_R8_a_run_that_broke_is_not_counted_as_a_pass`.
Fix: record no pass for a run whose status is not `ok`.

**12. "Proven done" by a run that did nothing. (R2)** `core/tick.py:703`.
The same cause as 11, as the person sees it: the engine was not signed in, and the task says done.
Test: `test_R2_a_check_that_was_true_before_the_work_is_pointed_out`. It looks for the word
"already" in the task's events; change that line if you choose other words.
Fix: try the checks when the task is made, and say so if they pass already.

**13. Subtasks that run together can each spend the whole limit. (R10)** `core/tick.py:539`.
Two subtasks under a limit of 1 dollar were each allowed 1 dollar.
Test: `test_R10_runs_at_the_same_time_share_one_money_limit`.
Fix: subtract what running runs were allowed before giving the next one its share.

**14. A search can freeze the harness. (R10)** `context/search.py:68`.
Patterns with `*`, `+` or `{` run in their own process. `a?` repeated is as slow and runs inside
the harness, where no time limit reaches it.
Test: `test_R10_a_slow_pattern_without_a_star_can_be_stopped`.
Fix: add `?` to that list, or always use the separate process.

**15. An occurrence that was moved earlier runs twice. (R1)** `core/tasks.py:304`, `core/life.py:353`.
Tuesday's work, moved to Monday evening, is done on Monday and again on Tuesday.
Test: `test_R1_a_moved_occurrence_runs_once`.
Fix: remember the occurrence that was moved, and look for the next one after it.

**16. Hosted: one person's failing tasks suspend a skill for everyone. (R9, R11)** `skills/registry.py:598`.
Test: `test_R11_one_persons_failures_do_not_take_a_skill_from_others`.
Fix: in hosted mode, count people and not tasks, or tell the operator and do not suspend.

**17. The CLI says a command engine cannot change files. (R3)** `cli/tasks.py:293`.
A command engine has the person's rights. Without `--write` the CLI still says "The engine can read
but not change files", and the engine then wrote one.
Test: `test_R3_nobody_is_told_that_an_unlimited_command_cannot_write`.
Fix: say it only for engines that enforce it, and say the opposite for the others.

**18. Paid searches through MCP are in no total. (R10, R12)** `context/scout.py:72`.
When Claude Code or Codex call `find`, the cost is only in the `finding` event. It is not in the
run's cost and does not count towards a limit.
Test: `test_R12_a_search_through_mcp_is_part_of_what_the_run_cost`.
Fix: add the cost of a run's `finding` events when the run ends, but not for the built-in loop,
which counts them already.

**19. A subtask can be done while the parent lacks the result. (R2)** `core/orchestrate.py:228`.
A check that passes on an ignored file, such as `build/app.txt`, passes in the subtask's copy. The
file is not committed, so the parent never gets it. `worktree_kept` mentions it only afterwards.
Test: `test_R2_a_merged_part_still_passes_where_it_was_merged`.
Fix: before `land`, say which files the checks need and git ignores, and wait for the person.

**20. A task may use a folder that holds the harness's own data. (R3)** `core/tasks.py:101`.
With write access there, an engine can edit `config.toml`, which names the commands the harness
starts. The person has to choose that folder, for example their home folder.
Test: `test_R3_a_task_cannot_be_given_the_harnesss_own_folder`.
Fix: refuse a folder that is or contains the data folder. Folders inside it must stay allowed,
because hosted workspaces and subtask copies are there.

## Low

**21. The database accepts a proof of replaced checks. (R2)** `store/schema.sql:247`.
The comment promises "for the contract it has now", but the trigger does not compare it. No path in
core was found that uses this.
Test: `test_R2_the_database_refuses_a_proof_of_replaced_checks`.
Fix: compare the hash in `life.close`, and correct the comment.

**22. After the clock is set back, a dead worker's task waits for the old time. (R1)** `core/tick.py:191`.
Test: `test_R1_a_dead_worker_is_noticed_after_the_clock_is_set_back`.
Fix: also recover a lease that ends further ahead than a lease can last.

**23. Two tasks can write in a folder and its subfolder at once.** `core/tick.py:308`.
Test: `test_one_writer_works_in_a_folder_and_what_is_in_it`.
Fix: compare folders by containment, not by equal text.

**24. Hosted errors show the server's folders and its model names. (R11)** `native/config.py:135`.
Test: `test_R11_a_hosted_error_does_not_show_the_servers_folders`.
Fix: leave the path out of the message, and the names too in hosted mode.

## What cannot be defended

An engine that may run commands runs as the same user of the computer as the person. We tried it: a
command engine with read-only access ran `worker approve` for another task, and it was approved.
Such an engine can also read and change `worker.db` and `config.toml` directly. Checks that run code
the engine wrote have the same rights. No code in the harness can prevent this. It takes another OS
user, a container or a virtual machine. The web page and the CLI should say so where the person
allows commands, in one plain sentence. Hosted mode avoids it by not offering such engines.

On Windows, a program can also ask the system service WMI to start a process for it. That process
is outside our process group and lived on after the run was over. Ordinary child processes,
detached ones and those that ask to leave the group were all ended.

## What held

Attacked by running it:

- A run token after its run ended: refused. The token itself is not in the database.
- File tools of the built-in loop: `..`, absolute, drive-relative and network paths, a junction,
  alternate data streams, and `.git` and `.env` with other case or trailing dots and spaces.
  All refused. `NUL` fails with an error.
- Changing or replacing a stored proof: refused by the database.
- Child processes on Windows, except through WMI as above.

Read closely, and no way through was found. These were not attacked with new tests:

- Approvals: tied to the exact request, used once. The tools an engine gets cannot approve, raise
  limits or change a contract.
- Findings: tied to owner and folder, and the quoted lines are compared with the file again.
- Context cuts: writes and the person's messages stay.
- HTTP checks: private addresses, redirects and a name that changes its address.
- Protected files against links, junctions and case. Compiled Python files in the workspace.
- Skill packages: paths, links, reserved names, digest. Index: signature, serial, revocation.
- Hosted: CSRF, host header, cookies, invite codes, access to other people's tasks and streams.
- Markdown in the web page, calendar export, prompts on command lines.

## Notes without a test

- `events` and `rewards` cannot be changed, but the database lets rows be deleted.
- The run token and the search model's key are written to a temporary MCP config file for Claude
  Code. After a crash that file may stay.

## Not covered

macOS and Linux, including what happens to engines there when the harness is killed. Short (8.3)
file names, which could not be checked on this disk. `context/messages.py` and parts of the
CLI and `autostart/` were not read in full. The real Claude Code and Codex programs.
