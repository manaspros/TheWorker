# Fourth adversarial review: code mode

There were three rounds. The newest comes first. Each older one is as it was written then, and its line numbers
are those of that code.

# Third round

Date: 2026-12-26, 00:24 to 01:16. Working tree on top of ffcbdd2: `codemode/run.py` 09cde9604437...,
`connect/broker.py` 6f9dd4158ad7..., `core/links.py` d03764dd5bca..., `core/tick.py` f61568f43ffe...,
`core/holder.py` 3e438341862a..., `core/halt.py` 0e5896b59495... (SHA-256). Same computer and stand-in service. Other
builders kept its processors about 90% busy.
`core/tick.py` was changed by one of them at 00:50 (now 2fd5b4a50698...). The tests of a stop were run again after it.

**Judgement: yes, ready as an opt-in on a person's own computer.** On a shared server no, and it refuses there.

Tests: `tests/codemode` passes (157). `tests/review4` has 67 cases: 65 pass, among them all 12 of the second
round. The 2 that fail are 24 and 25 below, both low.

## Findings 16 to 23

| | Rule | Now | Tried beside the shown case |
|---|---|---|---|
| 16 | A card counts only while its program is saved at it | Holds | See below |
| 17 | A stop ends programs everywhere; none starts while work is held | Holds, see 25 | A program inside a reply |
| 18 | No report after a service it read has changed | Holds | By reading: asked when stored and when told |
| 19 | Only a stop ends a program that goes well | Holds | 6 runs of `test_rules.py` with a busy database |
| 20 | Four at a time, on threads of their own | Holds | 1,080 programs, 4 at a time |
| 21 | Only the holder ends a program | Holds | Its holder sleeps, is given up, and wakes |
| 22, 23 | A name means one tool, and what is shown can be called | Holds | All short names against each other |

**16 in detail.** Two places guard it: `decide` refuses the yes (`connect/broker.py:1168`), and `step` leaves the
call alone (`:689`). Each was taken out in memory, and tests failed both times, so both are needed. Tried:

- the process is killed between the card and the saving, in the run (8 cases) and later, when the harness carries the
  program (3 cases). Then the tool is set to "allow", so that no yes is needed;
- the same with a card for a sign-in, and the sign-in is made;
- the program was closed by another process while its own one slept, in the run and after it, with "ask" and with
  "allow". The late call is not made and leaves no card;
- a worker with a task is killed there, and the next one takes the task over at once. The old card is withdrawn, and
  one yes makes one write.

One test proves less than its name: `test_HM05_a_sign_in_does_not_send_the_write_of_a_program_that_was_not_saved`
passes also without the guard in `step`. Its program stops at `whoami`, its first call, so there is no write to look
for. `test_a_sign_in_does_not_send_the_call_of_a_program_that_was_not_saved` looks at the calls, and fails without it.

## The two events that nobody could explain

**(b) The race test that failed: neither a race nor the load. It was the code of that hour.** The trace that was kept
is `IndexError` at `b[0]`: the test hooks into `_tell`, and `_tell` was not called. From about 23:34 to 23:54 `run.py`
had `if not program.paused:` in front of that call. The failing runs lie in that time, and then the line was taken out
again. (One more such error, at 22:57, fell into the first writing of that fix. I did not look into that one.)
With the line put back in memory the test fails 6 times out of 6, with the same error. The product did nothing wrong:
for a paused program `_tell` has nothing to say. The test leans on an inner function, and now says so when it fails.
On today's code it passed 76 times out of 76: 40 plain, 24 with random waits round each transaction and a database that
is locked half of the time for up to 0.5 s, 12 with up to 2 s.

**(a) The run of `test_rules.py` that "hung": most likely it did not hang.** The builder's log has the times. The run
began at 23:40:52 and was killed at 23:42:05, after 73 s. It showed 15 finished tests at 23:41:56 and 17 of 18 when it
ended, so it was still moving 9 s before. The next full run, which passed, took 83 s. Today the file takes 112 to
155 s. The process is gone, so this cannot be proved. The hunt for a real one found none, with a hard limit
and a dump of all stacks ready each time:

| What | Times | Stalls |
|---|---|---|
| `test_rules.py` whole, 2 side by side, 90 s for each test | 12 | 0 |
| the same with random waits and a busy database, 170 s | 6 | 0 |
| its test of four programs at a time, 4 side by side, 60 s | 40 | 0 |
| that test's steps again and again in one process, 3 side by side, 90 s | 180 turns, 1,080 programs | 0 |
| an event loop opened, used for two calls and closed, in 4 threads, 60 s | 2,298 | 0 |

At the end of a test process only the idle threads of the pool are left, and Python ends those.

## New findings

**24. Low. `find_tools` does not say which tool a marked name is.** `connect/tools.py:55` (`_for_programs`).
With `add_note` and `add-note` at one service, the model sees `notes__add_note` and `notes__add_note_` with 12 digits.
Nothing says that the second is `add-note`. If the service describes both alike, the model has to guess. The card
does show the service's own name. Test: `test_a_model_that_means_the_other_tool_is_told_apart_on_the_card`.
Fix: put the real name into the comment of each marked name.

**25. Low. On a stop, `worker up` can go on before its programs have ended.** `codemode/run.py:358` to `:361`.
`go_on` promises to return once they have ended. `until_stopped` cancels it within 0.5 s, and the clockwork cancels it
again up to 1 s later. The second one breaks off the wait in `finally`. Seen in 2 of 8 stops of `worker up` when
giving up took 3 s. Nothing more is sent, since the flag is set, and Python waits for these threads when the process
ends. So it is an untrue promise and no harm that I found.
Test: `test_programs_have_ended_when_whoever_was_told_to_stop_returns`. Fix: wait again until they have ended.

## The names

`notes__add_note` now calls the tool that is really called `add_note`, also while `add-note` exists. **This is safe,
and better than the refusal that I preferred in the second round.** With the refusal, a name could stop working because
another tool came. Now a name depends on its own tool and on nothing else, so it can never come to mean another one.
All connection names of up to 4 and tool names of up to 5 characters out of `a`, `_` and `-` were put against each
other, with some odd ones: no two gave the same name.

- A model that means the other one: it can only write `notes__add_note` for `add-note` if it guesses instead of
  copying the name it was shown. If `add_note` is off, there is no such tool. If it is on, a tool that asks
  first shows `add_note` on the card. If it is set to "allow", the call is made, as with a wrong direct tool. 24 makes
  the guess more likely than it has to be.
- A stored program: it is saved with its own table from names to tools, so tools that come or go do not change it.
  If its own tool is switched off, its next call is refused, also when `add-note` is on.

## The new life cycle, as far as programs go

- One stop signal: `links.programs_go_on` is the only way in, for `worker up`, `tick` and `chat`. It starts nothing
  while work is paused or stopped. A program inside a reply ends with the reply.
- `core/holder.py`: only tasks change hands through it. A program inside the dead worker's run is closed when the next
  run starts one, and its unsent call is withdrawn. A program that the dead worker carried after its run is not
  touched by it: that one ends after 60 s without a sign, as before.
- By reading: every doubt about a process means "not dead". An id that Windows gave to a new process is told apart by
  its start time.
- After a stop or a pause, the card of a program that died stays visible until work goes on. A yes is refused with
  "not saved yet".

Not covered: Linux and macOS, a real browser, real engines, a computer that really sleeps, and a stop while a
built-in engine runs a program. While I worked, another builder's half-saved file broke the imports for some minutes.
Those runs do not count and were repeated.

## Judgement

On a person's own computer, as an opt-in: **yes**. In three rounds no program got out of its interpreter, no call went
past the broker, and nothing that was open at the end sends a call twice or without its yes. 24 and 25 can wait.
What the person has to know is in CODE-MODE.md: the interpreter is the only wall in front of their files and sign-ins.

On a shared server: **no**, and it still refuses there.

# Second round

Date: 2026-12-25, 23:18 to 23:30. Working tree on top of ffcbdd2: `codemode/run.py` 98c57f4f42f9...,
`connect/broker.py` 4420dac63c0a..., `core/links.py` 0a3e0697b66c..., `core/tick.py` 3ca2b60d9cd1... (SHA-256).
Same computer and stand-in service as before.

Tests: the first round's defects now pass (20 cases). `test_review4_holds.py` passes (20, three of them new).
`test_review4_round2.py` holds what is new or still open: 11 cases fail, for 9 findings, and 1 passes.
`tests/codemode` passes (135).

## The findings of the first round

| | Finding | Now |
|---|---|---|
| 1 | An old report as a tool result | Fixed. Programs never share a call. That opened 16 |
| 2 | A stopped harness goes on calling | Fixed for `worker up`. Not for `worker tick` and `worker chat`: see 17 |
| 3 | Data of a changed account or setting | Fixed while the program waits. A finished report is still told: see 18 |
| 4 | A write listed twice | Fixed |
| 5 | One process ends another's program | Fixed for the case that was shown. Two rare ways are left: see 21 |
| 6 | Signing in at a service that names no account | Fixed |
| 7 | The page does not show the program | Others work on it. `Connect.tsx` has it now; not tried in a browser |
| 8 | Hidden text in the program on the card | Fixed |
| 9 | A name comes to mean another tool | Fixed for tools that are switched off. See below, 22 and 23 |
| 10 | A slow program holds up others | Fixed, up to 8 at once. That opened 19 and 20 |
| 11 | Computing goes on after a kill | Fixed on Windows. The Linux and macOS code was not run |
| 12 to 15 | Missing call, half a character, open mark, slow cleaning | Fixed |

The documentation points are put right: the time limit now covers the whole program (held by a test), HM08 has
a table that says its sizes are estimates with a scripted model, and the only wall is called that.

**The names (9).** Two tools that would share a name now each get a mark, and the unclear name calls nothing.
That is safer than what the first test asked for. That test wanted the plain name to stay with `add-note`, so a
model that meant `add_note` would still have written to the wrong tool, without a sign. The test now proves the
property: with none, either or both of the two switched off, every name that was ever shown leads to the tool
that was described under it or to nothing, and the unclear name makes no call.

## New or left open

**16. Medium. After a crash, one write can be made twice. (HM05, R15)** `connect/broker.py:141` (`_ask`),
`codemode/run.py:390` (`_ready`).
The process dies when the card is there and the program is not yet saved. The program is closed, but its call goes
on waiting. The person sends the message again, and the new program makes a second card for the same write. Two
yeses write it twice. Before the fix of 1 the new program took over the first card. By then the old card no longer
says that it came from a program. `test_crash.py` accepts the card that is left and does not send the message again.
Test: `test_a_write_of_a_program_that_died_is_not_made_twice`.
Fix: when a program is closed that did not get to `waiting`, end its call if it was not sent.

**17. Medium. `worker stop` does not stop programs in `worker tick` and `worker chat`.** `core/tick.py:195`,
`core/links.py:74`.
`worker up` looks at the state while programs go on. `tick`, which the timer of the operating system uses, waits
for them and does not look. All 8 calls left were made after the stop. `worker chat` also begins programs, those of
other chats and tasks too, when all work was stopped before. CODE-MODE.md says "nothing more is sent".
Tests: `test_work_that_is_stopped_stops_the_programs`, `test_no_program_goes_on_while_all_work_is_stopped`.
Fix: `go_on` itself looks at the state in its loop, and `stopped` sets its stop flag and takes nothing.

**18. Medium. A finished report still quotes a service that was changed.** `codemode/run.py:563` (`_tell`),
`connect/rows.py:401` (`changed`).
The report is kept under the program's last call. When another service that it quotes is changed before a run is
told, only results of that service's own calls are deleted. A pause of all work can make that time long. The same
is so if the change comes while the program makes its last computations (by reading).
Test: `test_a_report_is_not_told_after_the_service_it_quotes_was_changed`.
Fix: the report has the program's id already. Ask `program_changed` when it is stored and when it is told.

**19. Medium. One failure beside them ends all running programs.** `codemode/run.py:370` to `:375` (`go_on`).
If `after` (waking tasks) or `_ready` raises, for example because the database is busy for 15 s, the `finally`
sets the stop flag. Programs that were going well end as "the harness stopped", with writes done half way.
Test: `test_a_failure_beside_the_programs_does_not_end_them`.
Fix: only a cancellation sets the flag; log other errors and look again.

**20. Low. Eight programs can take every thread.** `codemode/run.py:361`. They run in the pool that all of
`to_thread` shares: 8 threads on 4 cores. The clockwork waits for that pool too, so it can stand still for up to
8 minutes. Measured with a pool of 8: 10 s, as long as the programs ran. With more than 4 logical cores some
threads are left. Test: `test_programs_leave_room_for_the_other_work_of_the_harness`. Fix: a pool of their own.
Eight at once may also use 8 times the memory: 128 MB each for programs, 768 MB each as the system's bound.

**21. Low. Giving up on a program does not ask who has it.** `codemode/run.py:406` (`_safely`), `:534`
(`_abandon`). Both need a database that is busy at one certain moment. A process that could not take a program ends
it in the hands of the one that did. And if `_tell` fails after a pause, where it has nothing to say, the card that
waits is cancelled and the program ends.
Tests: `test_who_does_not_have_the_program_cannot_end_it`,
`test_a_busy_database_after_a_pause_does_not_cancel_the_card`.
Fix: compare the claim in `_abandon`; do not call `_tell` for a program that paused.

**22. Low. A name passes to the next tool when the first one is gone.** `codemode/signatures.py:33`. The service
has `add-note` alone, and it is `x__add_note`. Later it has `add_note` in its place and an admin switches that on.
A name from an older chat now calls it. Direct tools differ by the hyphen, so they do not have this. All checks are
made. Test: `test_a_name_is_not_passed_on_to_the_next_tool`.
Fix: mark every name that had to be changed, not only those that clash today.

**23. Low. A name that is shown can be unknown to the program.** `connect/tools.py:58` counts only connections
that have a tool on, `codemode/run.py:103` counts all. With a clash between two connections, one of them all off,
the tool cannot be called. It fails safe. A service can cause it by the name of a tool, such as `notes__whoami` at
`my` against `whoami` at `my--notes`. Test: `test_every_name_that_is_shown_can_be_called`.
Fix: the same connections in both places.

## Held up in this round

- `worker up` stopped in the middle of a write: it returns within 4 s, the write is recorded as unknown, the model
  is told so, and the next start does not repeat it.
- `worker stop` ends the programs of `worker up`.
- Time adds up over pauses. Nine programs with two writes each, 8 at once: each write is made once.
- By reading: the stop flag is asked again right before a call is marked as sent. The watchdog only looks at the
  pipe and does not read from it. A worker does not inherit the pipe end of another one.

Not covered: what was left out in the first round, and here the page (7), the words on cards, Linux and macOS for
11, and a stop while a built-in engine runs a program.

## Judgement

On a person's own computer: nearly. No escape, no call without its own yes, and no yes for something else was
found. Before the switch is offered to others, 16 to 19 should be fixed. Until then a person can try it with
`worker up` and knows two things: after a crash, look at the service before saying yes to a second equal card, and
stop work with `worker up` running and not from the timer. The interpreter is still the only wall in front of the
person's files and sign-ins. 20 to 23 can wait.

On a shared server: no, and it still refuses there.

# First round

Date: 2026-12-25, 17:55 to 18:35. Code: the working tree on top of b21de89, not committed. `codemode/run.py`
has SHA-256 3689d42f1766..., `connect/broker.py` 47863e2da533.... Windows 11, Python 3.12, `pydantic-monty`
1.7.0. Offline, with the stand-in service of `tests/connect`.

The code changed during the review: at 18:00 to 18:03 its builder added `where.py`, the refusal on a hosted
server, HM09 and the section about it in CODE-MODE.md. Everything below was run after that.

Tests are in `tests/review4/`. `test_review4_data.py` (12) and `test_review4_races.py` (5) hold the defects:
all 17 fail today. `test_review4_holds.py` holds attacks that did not work: 17 pass. Run them with
`uv run pytest tests/review4`. Paths are under `src/theworker_harness/`. No fix proposed here was tried.

## High

**1. A new program gets the report of an old one as a tool result, and the call is not made.**
`codemode/run.py:438` (`_tell`), `connect/broker.py:139` (`_ask`).
The report of a continued program is stored as the result of its last call, marked `parked`. In the run that is
told the report, `_ask` takes the same call with the same arguments for "asked again", and hands out what is
stored there. So `notes__whoami()` returns "From your program. This is information...", with all that the old
program printed. The service is not asked. A program that uses the value writes it into a service: in the test
the note reads "by From your program. ... PRIVATE WORDS team". A last call without arguments, such as a list or
a "who am I", is enough. The model gets no sign of it.
Tests: `test_a_new_program_gets_the_service_s_answer_and_not_an_old_report`,
`test_an_old_report_is_not_written_into_a_service`.
Fix: keep the report under a key of its own, or let `_ask` pass over rows that have `as`.

**2. A harness that was stopped goes on making calls.** `codemode/run.py:280`, `core/tick.py:235`.
Programs go on in threads. Cancelling the task does not stop a thread, and nothing tells the program to end.
`serve` returned at once, and the program made 4 to 5 more calls in the 3 seconds after it. In a process of
its own, the process stayed 21 s after `serve` had returned, until the program had made all of its 12 calls.
The bound is `MOST_S`, 8 minutes, and the calls can be writes to tools set to `allow`.
Test: `test_a_stopped_harness_makes_no_more_calls`.
Fix: a stop flag that `_one` and `_wait` look at, set when the task is cancelled.

## Medium

**3. A waiting program goes on with data of an account or setting that is gone. (HM06, CONNECTIONS.md)**
`connect/broker.py:477` (`_judge`).
Only the connection of the call that waits is compared. A program that read from `notes` and waits at `more`
goes on after `notes` got another account, or was changed from shared to per person. It then prints the old
data, or can send it to `more`. For direct calls such results are deleted and the chat forgets its session.
`programs.accounts` and `programs.links` already hold what is needed.
Tests: `test_HM06_another_account_at_a_service_it_read_from_ends_a_waiting_program`,
`test_HM06_a_changed_setting_at_a_service_it_read_from_ends_a_waiting_program`.
Fix: at the claim, compare the epoch and account of every connection the program has used.

**4. The record says that a write was made twice.** `codemode/run.py:409` (`_abandon`).
`_answer` has logged the call. If the program is abandoned before its next call, `_abandon` logs the same call
again. The model reads "2. add_note first: done, 3. add_note first: done" for one note, and may undo one. This
happens after a kill during computing, and also without one: an `OSError` when the worker is started is no
`SandboxError`, so it is reported as "the harness stopped". By reading: in `run_code` that error is not caught
either and leaves as no `ToolError`.
Tests: `test_a_write_is_listed_once_when_the_harness_dies_after_it`,
`test_a_write_is_listed_once_when_the_worker_cannot_start_again`.
Fix: log a call once by its id; turn `OSError` in `Sandbox.__enter__` into `SandboxError`.

**5. One process ends a program that another one carries.** `codemode/run.py:420` (`_tell`).
Process A pauses the program again and still cleans up, which can take seconds. The person says yes, and
process B (`worker chat` beside `worker web`) goes on. A's `_tell` sees `going`, takes it for its own and closes
the program. The third write is not made, and the model is told "The program is paused" for good. No call was
made twice. The window is short, and the test forces the order.
Test: `test_a_process_that_paused_a_program_does_not_end_it_in_the_hands_of_the_next`.
Fix: a token for each claim, compared in `_tell`, `_abandon` and `_beat`. Or skip `_tell` after a pause.

**6. Signing in, as the card asks, ends the program at a service that names no account.**
`connect/broker.py:478`, `:299` (`_account`).
Without a name the id of the sign-in stands for the account, and each sign-in has a new id. So the program ends
with "The account changed while the program waited", every time. It fails safe, but the card promised to go on.
Test: `test_a_sign_in_card_goes_on_at_a_service_that_names_no_account`.
Fix: do not compare nameless accounts across a sign-in that this card asked for.

**7. The person on the web page does not see that a program asks.** `webui/src/Connect.tsx:122`.
CODE-MODE.md says the card shows the program and what it has done. The API sends it, and the CLI shows it. The
page has no use of `program` anywhere. The exact arguments of the call are shown. By reading, not in a browser.

**8. The program on the card can hide and reorder text.** `codemode/store.py:117`.
Arguments pass through `shown_text`, the code does not. `U+202E`, `U+2066` and `U+200B` arrive as they are, so
what a person reads may not be what the program says. The CLI cleans its lines. This matters on the page as soon
as 7 is fixed. Test: `test_the_card_shows_no_hidden_or_reordered_text_in_the_program`.

**9. A name can come to mean another tool.** `codemode/run.py:66` (`table`), `codemode/signatures.py:31`.
`add-note` and `add_note` become `x__add_note` and `x__add_note_2`, by their place in the list. When an admin
switches the first one off, `x__add_note` calls the second. Here a program meant a draft and wrote a note. The
table is made when a program starts, and the model learned the names earlier in the run or chat. All checks are
made for the tool that is really called. It needs a service with such a pair of names.
Test: `test_a_name_means_the_same_tool_when_another_one_is_switched_off`.
Fix: give both names a mark made from the tool's own name, as `engine_name` does.

## Low

**10. One slow program holds up all others.** `codemode/run.py:280`, `core/tick.py:192`. `go_on` starts nothing
new until its whole batch has ended. A program with no call left waited 10 to 13 s for a slow one; the bound is
about 8 minutes for each batch. Test: `test_a_slow_program_does_not_hold_up_those_of_others`.

**11. After a kill of the harness, a program that computes goes on for up to 30 s** at full load (27 s
measured). `codemode/worker.py`. The worker sees the closed pipe only when it writes or reads. A program that
waits for a call ends within 0.2 s. Test: `test_nothing_goes_on_computing_after_the_harness_was_killed`.
Fix: a thread in the worker that ends it when its stdin or its parent is gone.

**12. A call that ran out of time is not in the list of calls.** `codemode/run.py:189`. "The last call may be
made", and below it "Calls it made: none". The model cannot tell which write is in doubt.
Test: `test_a_call_that_took_too_long_is_in_the_list_of_calls`.

**13. Half a character in a result ends the program.** `codemode/run.py:517` (`_value`). JSON with `\ud83d`
alone cannot be handed to the interpreter. The program cannot catch it, and writes made before stay made.
Anyone who can put text into the service can do this.
Test: `test_a_result_with_half_a_character_does_not_end_the_program`.

**14. The end mark of a long result is cut off.** `codemode/run.py:359`. When the saved state is lost, the result
with its marks is cut to 16,000 characters, so the service's words are not closed off from ours.
Test: `test_a_result_told_with_a_lost_state_closes_its_marks`.

**15. The whole answer is cleaned before it is cut.** `connect/broker.py:952` (`_clean`), in the event loop. For
8 MB that is 0.4 to 2.1 s for each call, up to 100 calls for each program; the direct path takes 0.02 s. The time
grows in a straight line. Test: `test_a_huge_answer_is_cut_before_it_is_cleaned`.

## Documentation

- "8 minutes in all, per program" is not so: each stretch between two pauses gets 8 new minutes. With 10 pauses
  that is 88. The 30 s of computing do add up, over calls and over pauses.
- HM08: `bench/codemode.py` is there, but no table with numbers. So whether code mode saves anything is not shown.
- Numbers in JSON results are read as floats: 12345678901234567.89 becomes 1.2345678901234568e+16. The card
  shows the changed number that is sent, so R4 holds, but the model is not told.
- `datetime.now()` in a program gives the time in UTC. A comment in `worker.py` says nothing is answered.
- The code and the log of a program stay in `programs` for good, without keys that the redactor knows.

## Tests that prove less than their names say

- `test_HM05_two_processes_cannot_both_go_on`: three threads race. The two processes start when the program is
  over. `test_four_processes_that_start_together_go_on_once` does what the name says, and passes.
- `test_HM01_the_saved_state_and_record_hold_no_key`: the saved state is not looked at.
  `test_the_opened_state_holds_no_key` opens it, and passes.
- `test_HM05_killed_while_a_program_goes_on`: no place between the record of a call and the next call, so it
  misses 4.
- `test_HM06_another_account_ends_a_waiting_program`: only for the connection that the program waits at (see 3).
- `test_HM04_a_missing_right_pauses_the_program_like_a_sign_in`: only with a service that names accounts (see 6).
- `test_HM02_the_worker_leaves_no_process_behind`: after a normal end, not after a kill of the harness (see 11).
- The tests about handles and processes are skipped outside Windows, so there is no proof for Linux or macOS.

## Held up

With tests:
- Four real processes at once go on once. Two programs asked for at once in one run: one is refused.
- States swapped between two people are not loaded. A forged state, sealed with the public key as an engine's side
  could, does not run if it stands at another call. One whose names lead to another bot's connection does not
  reach it, also when `links` in the database was changed too.
- Two equal writes need two yeses, and an old yes cannot be given again.
- After the yes and before the call: switch off, member removed, tool off, signed out, bot off, too late.
- A connection that was removed.
- Card and service get the same arguments: big integers, floats, `True` and `1.0`, equal keys, hidden characters.
- After the end, no result, arguments or state are left in `programs`, `calls`, `settings` or `secrets`.

With scripts that are not kept:
- 40 ways out of the interpreter: attributes, format strings, files, variables, network, processes, `sys`, tool
  functions as callbacks. None gave anything but the clock.
- Computing time over many calls and over saved states. Lists nested 500, 2,000 and 5,000 deep, a number of 4,000
  digits, equal keys.
- 16 texts of 7.5 MB made to slow down the redactor: all take linear time.

Hosted (HM09): the 23 tests of `test_hosted.py`, `test_surfaces.py` and `test_signatures.py` pass. By reading,
`for_run`, `run_code`, `_judge`, `go_on`, the switch and the route each refuse. "Hosted" is read from the
database, so a second process sees it too.

## If the interpreter is broken out of

By reading. The interpreter runs as the person who runs the harness. The job object limits memory and the number
of processes, not files or the network. An escape could read the database and `connect.key`, or the memory of the
harness, and so every sign-in, and could reach the network. CODE-MODE.md now says this, and says that it is why
hosted servers are left out. "It is one wall, not the only one" is too kind: against files and network there is
no second wall. A worker that was taken over could also keep the harness busy: `Sandbox.send` has no time limit,
and calls with unknown names are neither counted nor timed (`codemode/run.py`, `_one`).

## Not covered

A real model, engine or service; Linux and macOS; the page in a browser; the source of Monty and fuzzing it; a
clock that jumps; a computer that sleeps; a day limit reached while a program waits; power loss; many programs at
once and their memory together; the unfinished work on services and programs in the same diff, also as a tool of a
program; mutation of the protections as in review 3.
