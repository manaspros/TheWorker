# Evidence for SPEC.md section 4

Made by `scripts/verify.py` on 2026-12-27T13:14:35+00:00 at 58d0e89, on win32.

127 PASS, 1 FAIL, 3 NOT RUN.
A live record is the saved result of an earlier run, not a run made now.

| ID | Result | How shown | Evidence |
|---|---|---|---|
| HL01 | PASS | offline test | 6 passed: random operations never break the rules[0] (+5 more) |
| HL02 | PASS | real process | worker processes killed mid-run: 28 passed: random operations never break the rules[0] (+27 more) |
| HL03 | PASS | offline test | 2 passed: a missed wake fires once (+1 more) |
| HL04 | PASS | offline test | 20 passed: raising the parents limit wakes the subtasks it stopped (+19 more) |
| HL05 | PASS | offline test | 3 passed: a wait does not forget the runs that changed nothing (+2 more) |
| HL06 | PASS | offline test | 6 passed: a typed repeat keeps local time across a clock change (+5 more) |
| HL07 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since; 5 offline tests pass |
| HL08 | PASS | offline test | 4 passed: the feed is valid and has one event per pending wake (+3 more) |
| HD01 | PASS | offline test | 9 passed: a claim with a failing check is not done (+8 more) |
| HD02 | PASS | offline test | 2 passed: errors and timeouts are failures (+1 more) |
| HD03 | PASS | offline test | 292 passed: an edited test makes the proof invalid (+291 more) |
| HD04 | PASS | offline test | 1 passed: the same contract gives every engine the same verdict |
| HD05 | PASS | offline test | 2 passed: without a contract only the person ends it (+1 more) |
| HD06 | PASS | offline test | 5 passed: done needs a passing proof of this task (+4 more) |
| HD07 | PASS | offline test | 30 passed: a task whose checks passed before it is not called proven (+29 more) |
| HA01 | PASS | offline test | 3 passed: an approval is exact and used once (+2 more) |
| HA02 | PASS | offline test | 7 passed: controls have no way to approve or raise anything (+6 more) |
| HA03 | PASS | offline test | 3 passed: settings that count only in the work folder start no program[onbranch: (+2 more) |
| HX01 | PASS | offline test | 2 passed: only the finding comes back (+1 more) |
| HX02 | PASS | offline test | 5 passed: a quote that is not in the file is refused (+4 more) |
| HX03 | PASS | offline test | 5 passed: a finding goes stale when its file changes (+4 more) |
| HX04 | PASS | offline test | 2 passed: tools cannot approve and a cut keeps a loaded skill (+1 more) |
| HX05 | PASS | offline test | 7 passed: below the limit every request is byte for byte that of keep[openai] (+6 more) |
| HX06 | PASS | offline test | 2 passed: recall returns the original text to its owner only (+1 more) |
| HX07 | PASS | offline test | 1 passed: a known answer needs no search |
| HX08 | PASS | offline test | 2 passed: the table has the raw counts of every arm (+1 more) |
| HF07 | PASS | offline test | 6 passed: the generator is the one that was fixed (+5 more) |
| HF08 | PASS | offline test | 3 passed: a larger record finds as much in the same room (+2 more) |
| HF09 | PASS | offline test | 2 passed: a newer note comes first and both have their day (+1 more) |
| HF10 | PASS | offline test | 4 passed: a finding in the record is shown as a reading (+3 more) |
| HF11 | PASS | offline test | 14 passed; 1 skipped: the tree goes the work stays and a fresh run follows (+13 more) |
| HF12 | PASS | offline test | 127 passed: a pair goes with its folder its person and its chat[project] (+126 more) |
| HF13 | PASS | offline test | 6 passed: what one finds is the same with and without another (+5 more) |
| HE01 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_resume) |
| HE02 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: codex_resume; date from the Claude captures, Codex writes none) |
| HE03 | PASS | real process | a real child process: 2 passed: a plain command works as an engine (+1 more) |
| HE04 | PASS | real process | stand-in CLI processes: 13 passed: timeout leaves no child[claude] (+12 more) |
| HE05 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_tools, codex_tools); 3 offline tests pass |
| HE06 | PASS | real process | stand-in CLI processes: 19 passed: every run ends with exactly one finish[replay-claude] (+18 more) |
| HE07 | PASS | real process | stand-in CLI processes: 6 passed: only the search models key is added for the tool server (+5 more) |
| HS01 | PASS | offline test | 3 passed: digest covers paths and exact bytes (+2 more) |
| HS02 | PASS | offline test | 1 passed: a skill from elsewhere starts as candidate whatever it claims |
| HS03 | PASS | offline test | 6 passed: one unlucky failure does not suspend (+5 more) |
| HS04 | PASS | offline test | 1 passed: rollback skips versions that may not run |
| HS05 | PASS | offline test | 58 passed: names that leave the folder or break windows are refused[../evil.md] (+57 more) |
| HS06 | PASS | offline test | 9 passed: place and remove cleanly[claude-.claude] (+8 more) |
| HS07 | PASS | offline test | 4 passed: supported needs three separate tasks and shows counts (+3 more) |
| HS08 | PASS | offline test | 10 passed: publish search and install through a folder (+9 more) |
| HR01 | PASS | offline test | 7 passed: an unearned pass never counts for a skill (+6 more) |
| HR02 | PASS | offline test | 9 passed: counts are by engine and model (+8 more) |
| HR03 | PASS | offline test | 2 passed: why shows the counts that moved the choice (+1 more) |
| HO01 | PASS | offline test | 2 passed: needs run in order and the rest together (+1 more) |
| HO02 | PASS | real process | real git worktrees: 1 passed: two writers get their own worktrees and both are merged |
| HO03 | PASS | real process | real git merges: 24 passed: a merge keeps the persons ignored files (+23 more) |
| HF14 | PASS | offline test | 2 passed: the asked agent does the same as without questions (+1 more) |
| HF15 | PASS | offline test | 13 passed: a reader has no tools and what it calls is refused (+12 more) |
| HF16 | PASS | offline test | 12 passed: only quotes that code finds are shown as found (+11 more) |
| HF17 | PASS | offline test | 8 passed: a planted fact is found in the record of every engine[claude] (+7 more) |
| HF18 | PASS | offline test | 1 passed: a stored finding answers and no model starts |
| HF19 | PASS | offline test | 18 passed: recall says that another name may help (+17 more) |
| HF20 | PASS | offline test | 40 passed: a stored pair is used both ways and said in the hit (+39 more) |
| HF21 | PASS | offline test | 7 passed: a pair of somebody or somewhere else changes no byte (+6 more) |
| HF22 | PASS | offline test | 7 passed: false pairs join two services that are both talked about (+6 more) |
| HW01 | PASS | offline test | 16 passed: protected files are accepted only as they were shown (+15 more) |
| HW02 | PASS | offline test | 16 passed: signup needs an invite and each invite works once (+15 more) |
| HW03 | PASS | offline test | 21 passed: what concerns the computer is only there locally (+20 more) |
| HW04 | PASS | offline test | 12 passed: requests from another site or host are refused[headers0] (+11 more) |
| HW05 | PASS | real process | a real browser: 3 passed: phone width with readable contrast[light] (+2 more) |
| HT01 | PASS | offline test | 21 passed: a look that finds no change starts nothing and adds no rows (+20 more) |
| HT02 | PASS | offline test | 5 passed: a change during the run is found by the next look (+4 more) |
| HT03 | PASS | offline test | 2 passed: a failing look is neither changed nor unchanged (+1 more) |
| HT04 | PASS | offline test | 11 passed: checks that now pass finish a waiting task without an engine[retry] (+10 more) |
| HT05 | PASS | offline test | 52 passed: a provider that refuses gives its word and our time[fake-down] (+51 more) |
| HT06 | PASS | offline test | 29 passed: claude says why it was refused[Credit balance is too low-more0-money] (+28 more) |
| HT07 | PASS | offline test | 7 passed: timed work stops at its share and goes on after midnight (+6 more) |
| HT08 | FAIL | offline test | known, not met: at most one run in twenty is needless; 22 passed |
| HP01 | PASS | offline test | 14 passed: a schedule is added from the form and looked after (+13 more) |
| HP02 | PASS | offline test | 9 passed: a job edit shows what will run and needs a yes (+8 more) |
| HP03 | PASS | offline test | 5 passed: tokens that were not reported are not shown as none (+4 more) |
| HP04 | PASS | offline test | 13 passed: an agents proposal is approved on the page[light] (+12 more) |
| HP05 | PASS | offline test | 1 passed: add and the list say first that nothing runs due work |
| HP06 | PASS | offline test | 1 passed: three failures for one reason are told once and it goes on |
| HP07 | PASS | offline test | 5 passed: the newest result comes first with the number not judged (+4 more) |
| HP08 | PASS | offline test | 7 passed: a job is changed only after the person saw what would run (+6 more) |
| HP09 | PASS | offline test | 5 passed: a job gets only the named variables and stores no value (+4 more) |
| HP10 | PASS | offline test | 3 passed: a changed script does not run until the person accepts it (+2 more) |
| HP11 | PASS | offline test | 2 passed: a failing job tells once for each reason (+1 more) |
| HP12 | PASS | offline test | 8 passed: runs that did the same get the exact job (+7 more) |
| HP13 | PASS | offline test | 1 passed: every kind of schedule is in the feed with its last result |
| HP14 | PASS | offline test | 8 passed: a job that leaves what the agent left is said to match (+7 more) |
| HB01 | PASS | offline test | 1 passed: shared one sign in serves two members and names each |
| HB02 | PASS | offline test | 2 passed: a run can use the connections it was given and no other (+1 more) |
| HB03 | PASS | offline test | 5 passed: ten calls may wait and not more (+4 more) |
| HB04 | PASS | offline test | 8 passed: a sign in belongs to the epoch it was started in (+7 more) |
| HB05 | PASS | offline test | 21 passed: private and odd addresses are refused hosted[http://notes.example/mcp] (+20 more) |
| HB06 | PASS | offline test | 8 passed: no child gets the key of the vault (+7 more) |
| HB07 | PASS | offline test | 2 passed: results stay with the person and the chat (+1 more) |
| HB08 | PASS | offline test | 8 passed: a switch between two replies ends the session (+7 more) |
| HB09 | PASS | offline test | 2 passed: to shared changes nothing until the admin has signed in (+1 more) |
| HB10 | PASS | offline test | 1 passed: a schedule without its sign in waits once |
| HB11 | PASS | offline test | 1 passed: an expired token is refreshed once for many calls |
| HB12 | PASS | offline test | 7 passed: the servers admin disables an account on the people page (+6 more) |
| HB13 | PASS | offline test | 19 passed: a tool that was gone when it was called comes back off (+18 more) |
| HB14 | PASS | offline test | 11 passed: a sent call is never sent again unless it was refused (+10 more) |
| HB15 | PASS | offline test | 18 passed: add a bot connect sign in and switch to per person (+17 more) |
| HU01 | PASS | offline test | 108 passed: an address with very many parts is answered at once (+107 more) |
| HU02 | PASS | offline test | 9 passed: no value is stored or shown in the open (+8 more) |
| HU03 | PASS | offline test | 347 passed; 1 skipped: nothing runs before the yes (+346 more) |
| HU04 | PASS | offline test | 18 passed: only the named variables (+17 more) |
| HU05 | PASS | offline test | 5 passed: no program on a server (+4 more) |
| HU06 | PASS | offline test | 18 passed: a program that breaks at the start says so (+17 more) |
| HU07 | PASS | offline test | 15 passed: on for one bot and not for another (+14 more) |
| HU08 | PASS | offline test | 23 passed: a bot saved and opened (+22 more) |
| HU09 | PASS | offline test | 20 passed: the schema of version 5 does not change (+19 more) |
| HM01 | PASS | offline test | 37 passed: on only two tools are listed and off tools cannot be called (+36 more) |
| HM02 | PASS | offline test | 34 passed: more calls than a program may make (+33 more) |
| HM03 | PASS | offline test | 5 passed: each call of a program is checked and recorded like a direct one (+4 more) |
| HM04 | PASS | offline test | 6 passed: a missing right pauses the program like a sign in (+5 more) |
| HM05 | PASS | offline test | 38 passed: an unknown outcome is not raised inside the program (+37 more) |
| HM06 | PASS | offline test | 13 passed: what ends a waiting program[no] (+12 more) |
| HM07 | PASS | offline test | 3 passed: a result with instructions stays data (+2 more) |
| HM08 | PASS | offline test | 1 passed: the table is the stored one and shows where code mode is worse |
| HM09 | PASS | offline test | 12 passed: the switch and the self test refuse (+11 more) |
| HF01 | PASS | offline test | 18 passed: it takes no part in other work[access] (+17 more) |
| HF02 | PASS | offline test | 13 passed: a bad model is stopped[0] (+12 more) |
| HF03 | PASS | offline test | 45 passed: a suggestion begins with a yes on the page (+44 more) |
| HF04 | PASS | offline test | 15 passed: until the usual cost is known every failed try is a loss (+14 more) |
| HF05 | PASS | offline test | 6 passed: a fall from 90 to 45 is noticed within 4 weeks (+5 more) |
| HF06 | PASS | offline test | 6 passed: the page has the same counts as the command (+5 more) |
| HI01 | PASS | real process | built wheel, installed: 8 passed: the wheel ships the starter skills and the built page (+7 more) |
| HC01 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since |
