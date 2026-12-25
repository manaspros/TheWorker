# Evidence for SPEC.md section 4

Made by `scripts/verify.py` on 2026-12-25T10:37:56+00:00 at 9ed245d, on win32.

85 PASS, 1 FAIL, 3 NOT RUN.
A live record is the saved result of an earlier run, not a run made now.
The offline tests ran at 2026-12-25T15:59:47+05:30.

| ID | Result | How shown | Evidence |
|---|---|---|---|
| HL01 | PASS | offline test | 6 passed: every wait in a long life has one wake (+5 more) |
| HL02 | PASS | real process | worker processes killed mid-run: 11 passed: random operations never break the rules[0] (+10 more) |
| HL03 | PASS | offline test | 2 passed: a missed wake fires once (+1 more) |
| HL04 | PASS | offline test | 20 passed: waiting for someone else is not going in circles[NEXT: 2 h waiting for (+19 more) |
| HL05 | PASS | offline test | 3 passed: a wait does not forget the runs that changed nothing (+2 more) |
| HL06 | PASS | offline test | 6 passed: a typed repeat keeps local time across a clock change (+5 more) |
| HL07 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since; 5 offline tests pass |
| HL08 | PASS | offline test | 4 passed: the feed is valid and has one event per pending wake (+3 more) |
| HD01 | PASS | offline test | 9 passed: a passing trial and then a breaking edit is not done (+8 more) |
| HD02 | PASS | offline test | 2 passed: errors and timeouts are failures (+1 more) |
| HD03 | PASS | offline test | 67 passed: ordinary work raises no question[argv0-files0] (+66 more) |
| HD04 | PASS | offline test | 1 passed: the same contract gives every engine the same verdict |
| HD05 | PASS | offline test | 2 passed: without a contract only the person ends it (+1 more) |
| HD06 | PASS | offline test | 5 passed: a refactor is not done while the run left something open[proposal] (+4 more) |
| HA01 | PASS | offline test | 3 passed: an approval is exact and used once (+2 more) |
| HA02 | PASS | offline test | 7 passed: a trial does not tell what the person said (+6 more) |
| HA03 | PASS | offline test | 3 passed: settings that count only in the work folder start no program[onbranch: (+2 more) |
| HX01 | PASS | offline test | 2 passed: only the finding comes back (+1 more) |
| HX02 | PASS | offline test | 5 passed: a wrong quote goes back to the scout (+4 more) |
| HX03 | PASS | offline test | 5 passed: the loop says when a finding goes stale (+4 more) |
| HX04 | PASS | offline test | 2 passed: all that was said and decided stays word for word (+1 more) |
| HX05 | PASS | offline test | 7 passed: a run that died in the middle can go on (+6 more) |
| HX06 | PASS | offline test | 2 passed: recall returns the original text to its owner only (+1 more) |
| HX07 | PASS | offline test | 1 passed: a known answer needs no search |
| HX08 | PASS | offline test | 2 passed: the arms share every request up to the limit and all cross it (+1 more) |
| HE01 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_resume) |
| HE02 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: codex_resume; date from the Claude captures, Codex writes none) |
| HE03 | PASS | real process | a real child process: 2 passed: a plain command works as an engine (+1 more) |
| HE04 | PASS | real process | stand-in CLI processes: 13 passed: timeout kills the grandchild (+12 more) |
| HE05 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_tools, codex_tools); 2 offline tests pass |
| HE06 | PASS | real process | stand-in CLI processes: 19 passed: every run ends with exactly one finish[replay-claude] (+18 more) |
| HE07 | PASS | real process | stand-in CLI processes: 6 passed: clean env drops keys and the surrounding agents variables (+5 more) |
| HS01 | PASS | offline test | 3 passed: digest covers paths and exact bytes (+2 more) |
| HS02 | PASS | offline test | 1 passed: a skill from elsewhere starts as candidate whatever it claims |
| HS03 | PASS | offline test | 6 passed: failed proofs suspend a skill and wake who used it (+5 more) |
| HS04 | PASS | offline test | 1 passed: rollback skips versions that may not run |
| HS05 | PASS | offline test | 58 passed: placing leaves scripts out until allowed (+57 more) |
| HS06 | PASS | offline test | 9 passed: place and remove cleanly[claude-.claude] (+8 more) |
| HS07 | PASS | offline test | 4 passed: publisher counts are claims and never promote (+3 more) |
| HS08 | PASS | offline test | 10 passed: publish search and install through a folder (+9 more) |
| HR01 | PASS | offline test | 5 passed: only proofs count (+4 more) |
| HR02 | PASS | offline test | 6 passed: a named engine always wins (+5 more) |
| HR03 | PASS | offline test | 2 passed: why shows the counts that moved the choice (+1 more) |
| HO01 | PASS | offline test | 2 passed: needs run in order and the rest together (+1 more) |
| HO02 | PASS | real process | real git worktrees: 1 passed: two writers get their own worktrees and both are merged |
| HO03 | PASS | real process | real git merges: 24 passed: a submodule the engine checked out is no obstacle (+23 more) |
| HW01 | PASS | offline test | 12 passed: a person chats and sees the answer arrive (+11 more) |
| HW02 | PASS | offline test | 11 passed: a hosted server runs no commands and shows only ones own (+10 more) |
| HW03 | PASS | offline test | 17 passed: hosted refuses local engines[claude] (+16 more) |
| HW04 | PASS | offline test | 12 passed: requests from another site or host are refused[headers0] (+11 more) |
| HW05 | PASS | real process | a real browser: 3 passed: phone width with readable contrast[light] (+2 more) |
| HT01 | PASS | offline test | 13 passed: a look that finds no change starts nothing and adds no rows (+12 more) |
| HT02 | PASS | offline test | 4 passed: a change during the run is found by the next look (+3 more) |
| HT03 | PASS | offline test | 1 passed: a failing look is neither changed nor unchanged |
| HT04 | PASS | offline test | 11 passed: checks that now pass finish a waiting task without an engine[retry] (+10 more) |
| HT05 | PASS | offline test | 42 passed: a kept message shows why and can be taken back and is answered by itse (+41 more) |
| HT06 | PASS | offline test | 29 passed: the person is told at once and a named engine waits[refusal0] (+28 more) |
| HT07 | PASS | offline test | 7 passed: timed work stops at its share and goes on after midnight (+6 more) |
| HT08 | FAIL | offline test | known, not met: at most one run in twenty is needless; 1 passed |
| HP01 | PASS | offline test | 14 passed: words are previewed with the next five times (+13 more) |
| HP02 | PASS | offline test | 5 passed: pause resume run edit and remove (+4 more) |
| HP03 | PASS | offline test | 5 passed: a run that reports no tokens is unknown not zero (+4 more) |
| HP04 | PASS | offline test | 12 passed: a proposal shows what the yes covers (+11 more) |
| HP05 | PASS | offline test | 1 passed: add and the list say first that nothing runs due work |
| HP06 | PASS | offline test | 1 passed: three failures for one reason are told once and it goes on |
| HP07 | PASS | offline test | 5 passed: a replaced run is not judged rather than cancelled (+4 more) |
| HP08 | PASS | offline test | 5 passed: a job from the form runs without an engine (+4 more) |
| HP09 | PASS | offline test | 3 passed: a job gets only the named variables and stores no value (+2 more) |
| HP10 | PASS | offline test | 1 passed: a changed script does not run until the person accepts it |
| HP11 | PASS | offline test | 2 passed: a failing job tells once for each reason (+1 more) |
| HP12 | PASS | offline test | 7 passed: runs that did the same get the exact job (+6 more) |
| HP13 | PASS | offline test | 1 passed: every kind of schedule is in the feed with its last result |
| HB01 | PASS | offline test | 1 passed: shared one sign in serves two members and names each |
| HB02 | PASS | offline test | 2 passed: a run can use the connections it was given and no other (+1 more) |
| HB03 | PASS | offline test | 5 passed: a person signs in once and the waiting call runs once (+4 more) |
| HB04 | PASS | offline test | 8 passed: anothers page and callback are refused (+7 more) |
| HB05 | PASS | offline test | 21 passed: private and odd addresses are refused hosted[http://notes.example/mcp] (+20 more) |
| HB06 | PASS | offline test | 8 passed: a key is typed hidden and never shown or passed as an argument (+7 more) |
| HB07 | PASS | offline test | 2 passed: results stay with the person and the chat (+1 more) |
| HB08 | PASS | offline test | 8 passed: the old tokens of the same account are ended (+7 more) |
| HB09 | PASS | offline test | 2 passed: the switch asks too if the bot had another account (+1 more) |
| HB10 | PASS | offline test | 1 passed: a schedule without its sign in waits once |
| HB11 | PASS | offline test | 1 passed: an expired token is refreshed once for many calls |
| HB12 | PASS | offline test | 7 passed: removing a member ends their sign in and their next call (+6 more) |
| HB13 | PASS | offline test | 19 passed: a tool that was gone when it was called comes back off (+18 more) |
| HB14 | PASS | offline test | 11 passed: a sent call is never sent again unless it was refused (+10 more) |
| HB15 | PASS | offline test | 17 passed: add a bot connect sign in and switch to per person (+16 more) |
| HI01 | PASS | real process | built wheel, installed: 8 passed: the wheel ships the starter skills and the built page (+7 more) |
| HC01 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since |
