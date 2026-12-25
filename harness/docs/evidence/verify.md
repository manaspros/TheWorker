# Evidence for SPEC.md section 4

Made by `scripts/verify.py` on 2026-12-25T04:53:48+00:00 at 0630ea1 with uncommitted changes in src or tests, on win32.

49 PASS, 1 FAIL, 3 NOT RUN.
A live record is the saved result of an earlier run, not a run made now.

| ID | Result | How shown | Evidence |
|---|---|---|---|
| HL01 | PASS | offline test | 6 passed: every wait in a long life has one wake (+5 more) |
| HL02 | PASS | real process | worker processes killed mid-run: 11 passed: a worker killed at any stage[claimed] (+10 more) |
| HL03 | PASS | offline test | 2 passed: a missed wake fires once (+1 more) |
| HL04 | PASS | offline test | 6 passed: attempts stop and ask (+5 more) |
| HL05 | PASS | offline test | 2 passed: a proposal is clamped (+1 more) |
| HL06 | PASS | offline test | 4 passed: local time survives a clock change (+3 more) |
| HL07 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; 5 offline tests pass |
| HL08 | PASS | offline test | 4 passed: the feed is valid and has one event per pending wake (+3 more) |
| HD01 | PASS | offline test | 9 passed: a passing trial and then a breaking edit is not done (+8 more) |
| HD02 | PASS | offline test | 2 passed: errors and timeouts are failures (+1 more) |
| HD03 | PASS | offline test | 7 passed: a trial sees changed protected files and runs nothing (+6 more) |
| HD04 | PASS | offline test | 1 passed: the same contract gives every engine the same verdict |
| HD05 | PASS | offline test | 2 passed: without a contract only the person ends it (+1 more) |
| HD06 | PASS | offline test | 1 passed: done needs a passing proof of this task |
| HA01 | PASS | offline test | 3 passed: an approval is exact and used once (+2 more) |
| HA02 | PASS | offline test | 7 passed: no engine tool can approve or loosen (+6 more) |
| HA03 | PASS | offline test | 1 passed: full access waits for the person |
| HX01 | PASS | offline test | 4 passed: after a cut the model sees which steps it took (+3 more) |
| HX02 | PASS | offline test | 5 passed: a refused report cuts nothing (+4 more) |
| HX03 | PASS | offline test | 3 passed: the loop says when a finding goes stale (+2 more) |
| HX04 | PASS | offline test | 4 passed: tools cannot approve and a cut keeps a loaded skill (+3 more) |
| HX05 | PASS | offline test | 3 passed: anthropic accepts the conversation after each cut (+2 more) |
| HX06 | PASS | offline test | 1 passed: recall returns the original text to its owner only |
| HX07 | PASS | offline test | 1 passed: a known answer needs no search |
| HX08 | PASS | offline test | 2 passed: every arm reports raw counts (+1 more) |
| HE01 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_resume) |
| HE02 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: codex_resume; date from the Claude captures, Codex writes none) |
| HE03 | PASS | real process | a real child process: 2 passed: a plain command works as an engine (+1 more) |
| HE04 | PASS | real process | stand-in CLI processes: 13 passed: timeout leaves no child[claude] (+12 more) |
| HE05 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_tools, codex_tools); 2 offline tests pass |
| HE06 | PASS | real process | stand-in CLI processes: 19 passed: every run ends with exactly one finish[replay-claude] (+18 more) |
| HE07 | PASS | real process | stand-in CLI processes: 6 passed: only the search models key is added for the tool server (+5 more) |
| HS01 | PASS | offline test | 3 passed: one changed byte blocks loading until approved again (+2 more) |
| HS02 | PASS | offline test | 1 passed: a skill from elsewhere starts as candidate whatever it claims |
| HS03 | PASS | offline test | 6 passed: failed proofs suspend a skill and wake who used it (+5 more) |
| HS04 | PASS | offline test | 1 passed: rollback skips versions that may not run |
| HS05 | PASS | offline test | 58 passed: scripts are off by default (+57 more) |
| HS06 | PASS | offline test | 9 passed: place and remove cleanly[claude-.claude] (+8 more) |
| HS07 | PASS | offline test | 4 passed: supported needs three separate tasks and shows counts (+3 more) |
| HS08 | PASS | offline test | 10 passed: publish search and install through a folder (+9 more) |
| HR01 | PASS | offline test | 2 passed: only proofs count (+1 more) |
| HR02 | PASS | offline test | 5 passed: a named engine always wins (+4 more) |
| HR03 | PASS | offline test | 2 passed: why shows the counts that moved the choice (+1 more) |
| HO01 | PASS | offline test | 2 passed: needs run in order and the rest together (+1 more) |
| HO02 | PASS | real process | real git worktrees: 1 passed: two writers get their own worktrees and both are merged |
| HO03 | FAIL | real process | 2 of 5 failed: a merge keeps the persons ignored files (+1 more) |
| HW01 | PASS | offline test | 9 passed: a person chats and sees the answer arrive (+8 more) |
| HW02 | PASS | offline test | 8 passed: hosted sign up and sign in work in a browser (+7 more) |
| HW03 | PASS | offline test | 17 passed: hosted gets no engine that runs on this computer (+16 more) |
| HW04 | PASS | offline test | 12 passed: requests from another site or host are refused[headers0] (+11 more) |
| HW05 | PASS | real process | a real browser: 3 passed: phone width with readable contrast[light] (+2 more) |
| HI01 | PASS | real process | built wheel, installed: 8 passed: the wheel ships the starter skills and the built page (+7 more) |
| HC01 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed |

Other problems:

- failed, no spec ID: tests/review/test_review_proof.py::test_R2_a_file_that_steers_the_check_does_not_pass_unseen[shadow]
- failed, no spec ID: tests/review/test_review_proof.py::test_R2_a_file_that_steers_the_check_does_not_pass_unseen[hook]
- failed, no spec ID: tests/review/test_review_proof.py::test_R2_a_file_that_steers_the_check_does_not_pass_unseen[settings]
- failed, no spec ID: tests/review/test_review_proof.py::test_R2_a_passing_command_shows_what_it_printed
- failed, no spec ID: tests/review/test_review_proof.py::test_R8_a_run_that_broke_is_not_counted_as_a_pass
- failed, no spec ID: tests/review/test_review_proof.py::test_R2_a_check_that_was_true_before_the_work_is_pointed_out
- failed, no spec ID: tests/review/test_review_proof.py::test_R2_the_database_refuses_a_proof_of_replaced_checks
- failed, no spec ID: tests/review/test_review_hosted.py::test_R10_a_stopped_answer_still_counts_against_the_daily_limit
- failed, no spec ID: tests/review/test_review_hosted.py::test_R11_a_stranger_cannot_keep_everybody_signed_out
- failed, no spec ID: tests/review/test_review_hosted.py::test_R10_a_repeating_task_keeps_to_the_open_task_limit
- failed, no spec ID: tests/review/test_review_hosted.py::test_R11_one_persons_failures_do_not_take_a_skill_from_others
- failed, no spec ID: tests/review/test_review_hosted.py::test_R11_a_hosted_error_does_not_show_the_servers_folders
- failed, no spec ID: tests/review/test_review_git.py::test_R3_plain_files_in_a_folder_do_not_make_the_harness_run_a_command
- failed, no spec ID: tests/review/test_review_git.py::test_R2_a_merged_part_still_passes_where_it_was_merged
- failed, no spec ID: tests/review/test_review_engines.py::test_R12_a_key_an_engine_prints_is_not_stored
- failed, no spec ID: tests/review/test_review_engines.py::test_R3_nobody_is_told_that_an_unlimited_command_cannot_write
- failed, no spec ID: tests/review/test_review_limits.py::test_R10_a_token_limit_stops_when_the_tokens_are_unknown
- failed, no spec ID: tests/review/test_review_limits.py::test_R10_runs_at_the_same_time_share_one_money_limit
- failed, no spec ID: tests/review/test_review_limits.py::test_R12_a_search_through_mcp_is_part_of_what_the_run_cost
- failed, no spec ID: tests/review/test_review_limits.py::test_R1_a_moved_occurrence_runs_once
- failed, no spec ID: tests/review/test_review_limits.py::test_R1_a_dead_worker_is_noticed_after_the_clock_is_set_back
- failed, no spec ID: tests/review/test_review_limits.py::test_one_writer_works_in_a_folder_and_what_is_in_it
- failed, no spec ID: tests/review/test_review_limits.py::test_R10_a_schedule_that_never_comes_is_refused_quickly
- failed, no spec ID: tests/review/test_review_limits.py::test_R10_a_slow_pattern_without_a_star_can_be_stopped
- failed, no spec ID: tests/review/test_review_limits.py::test_R3_a_task_cannot_be_given_the_harnesss_own_folder
