# Evidence for SPEC.md section 4

Made by `scripts/verify.py` on 2026-12-26T03:12:48+00:00 at 2c08f02, on win32.

103 PASS, 1 FAIL, 4 NOT RUN.
A live record is the saved result of an earlier run, not a run made now.
The offline tests ran at 2026-12-26T02:14:47+05:30.

| ID | Result | How shown | Evidence |
|---|---|---|---|
| HL01 | PASS | offline test | 6 passed: random operations never break the rules[0] (+5 more) |
| HL02 | PASS | real process | worker processes killed mid-run: 28 passed: a worker killed at any stage[claimed-True] (+27 more) |
| HL03 | PASS | offline test | 2 passed: a missed wake fires once (+1 more) |
| HL04 | PASS | offline test | 20 passed: waiting for someone else is not going in circles[NEXT: 2 h waiting for (+19 more) |
| HL05 | PASS | offline test | 3 passed: a wait does not forget the runs that changed nothing (+2 more) |
| HL06 | PASS | offline test | 6 passed: an occurrence that waits for the person is not piled upon (+5 more) |
| HL07 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since; 5 offline tests pass |
| HL08 | PASS | offline test | 4 passed: the feed is valid and has one event per pending wake (+3 more) |
| HD01 | PASS | offline test | 9 passed: over mcp the run token opens the tools until the run ends (+8 more) |
| HD02 | PASS | offline test | 2 passed: errors and timeouts are failures (+1 more) |
| HD03 | PASS | offline test | 292 passed: a check script in another form waits for the person too[an archive] (+291 more) |
| HD04 | PASS | offline test | 1 passed: the same contract gives every engine the same verdict |
| HD05 | PASS | offline test | 2 passed: without a contract only the person ends it (+1 more) |
| HD06 | PASS | offline test | 5 passed: a refactor is not done while the run left something open[proposal] (+4 more) |
| HD07 | PASS | offline test | 30 passed: the page hears when a result does not prove its own run (+29 more) |
| HA01 | PASS | offline test | 3 passed: an approval is exact and used once (+2 more) |
| HA02 | PASS | offline test | 7 passed: controls have no way to approve or raise anything (+6 more) |
| HA03 | PASS | offline test | 3 passed: settings that count only in the work folder start no program[onbranch: (+2 more) |
| HX01 | PASS | offline test | 2 passed: find keeps the search out from the start (+1 more) |
| HX02 | PASS | offline test | 5 passed: a quote that is not in the file is refused (+4 more) |
| HX03 | PASS | offline test | 5 passed: a finding goes stale when its file changes (+4 more) |
| HX04 | PASS | offline test | 2 passed: tools cannot approve and a cut keeps a loaded skill (+1 more) |
| HX05 | PASS | offline test | 7 passed: a run that died in the middle can go on (+6 more) |
| HX06 | PASS | offline test | 2 passed: recall returns the original text to its owner only (+1 more) |
| HX07 | PASS | offline test | 1 passed: a known answer needs no search |
| HX08 | PASS | offline test | 2 passed: the table has the raw counts of every arm (+1 more) |
| HE01 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_resume) |
| HE02 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: codex_resume; date from the Claude captures, Codex writes none) |
| HE03 | PASS | real process | a real child process: 2 passed: a plain command works as an engine (+1 more) |
| HE04 | PASS | real process | stand-in CLI processes: 13 passed: timeout kills the grandchild (+12 more) |
| HE05 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_tools, codex_tools); 3 offline tests pass |
| HE06 | PASS | real process | stand-in CLI processes: 19 passed: every run ends with exactly one finish[replay-claude] (+18 more) |
| HE07 | PASS | real process | stand-in CLI processes: 6 passed: only the search models key is added for the tool server (+5 more) |
| HS01 | PASS | offline test | 3 passed: one changed byte blocks loading until approved again (+2 more) |
| HS02 | PASS | offline test | 1 passed: a skill from elsewhere starts as candidate whatever it claims |
| HS03 | PASS | offline test | 6 passed: one unlucky failure does not suspend (+5 more) |
| HS04 | PASS | offline test | 1 passed: rollback skips versions that may not run |
| HS05 | PASS | offline test | 58 passed: zip slip names in a manifest are refused before download[../../evil.md (+57 more) |
| HS06 | PASS | offline test | 9 passed: place and remove cleanly[claude-.claude] (+8 more) |
| HS07 | PASS | offline test | 4 passed: publisher counts are claims and never promote (+3 more) |
| HS08 | PASS | offline test | 10 passed: publish search and install through a folder (+9 more) |
| HR01 | PASS | offline test | 5 passed: an unearned pass never counts for a skill (+4 more) |
| HR02 | PASS | offline test | 6 passed: a named engine always wins (+5 more) |
| HR03 | PASS | offline test | 2 passed: why shows the counts that moved the choice (+1 more) |
| HO01 | PASS | offline test | 2 passed: needs run in order and the rest together (+1 more) |
| HO02 | PASS | real process | real git worktrees: 1 passed: two writers get their own worktrees and both are merged |
| HO03 | PASS | real process | real git merges: 24 passed: a setting that names a program is refused[filter.x.clean] (+23 more) |
| HW01 | PASS | offline test | 16 passed: chat make a task approve and see the next wake (+15 more) |
| HW02 | PASS | offline test | 16 passed: only ones own tasks (+15 more) |
| HW03 | PASS | offline test | 21 passed: hosted gets no engine that runs on this computer (+20 more) |
| HW04 | PASS | offline test | 12 passed: requests from another site or host are refused[headers0] (+11 more) |
| HW05 | PASS | real process | a real browser: 3 passed: phone width with readable contrast[light] (+2 more) |
| HT01 | PASS | offline test | 21 passed: a look that finds no change starts nothing and adds no rows (+20 more) |
| HT02 | PASS | offline test | 5 passed: a change during the run is found by the next look (+4 more) |
| HT03 | PASS | offline test | 2 passed: a failing look is neither changed nor unchanged (+1 more) |
| HT04 | PASS | offline test | 11 passed: checks that now pass finish a waiting task without an engine[retry] (+10 more) |
| HT05 | PASS | offline test | 52 passed: a provider that refuses gives its word and our time[fake-down] (+51 more) |
| HT06 | PASS | offline test | 29 passed: the person is told at once and a named engine waits[refusal0] (+28 more) |
| HT07 | PASS | offline test | 7 passed: timed work stops at its share and goes on after midnight (+6 more) |
| HT08 | FAIL | offline test | known, not met: at most one run in twenty is needless; 1 passed |
| HP01 | PASS | offline test | 14 passed: words are previewed with the next five times (+13 more) |
| HP02 | PASS | offline test | 9 passed: pause resume run edit and remove (+8 more) |
| HP03 | PASS | offline test | 5 passed: a run that reports no tokens is unknown not zero (+4 more) |
| HP04 | PASS | offline test | 13 passed: a proposal shows what the yes covers (+12 more) |
| HP05 | PASS | offline test | 1 passed: add and the list say first that nothing runs due work |
| HP06 | PASS | offline test | 1 passed: three failures for one reason are told once and it goes on |
| HP07 | PASS | offline test | 5 passed: a replaced run is not judged rather than cancelled (+4 more) |
| HP08 | PASS | offline test | 7 passed: a job from the form runs without an engine (+6 more) |
| HP09 | PASS | offline test | 5 passed: the page gets the names of variables and never a value (+4 more) |
| HP10 | PASS | offline test | 3 passed: a changed script does not run until the person accepts it (+2 more) |
| HP11 | PASS | offline test | 2 passed: a failing job tells once for each reason (+1 more) |
| HP12 | PASS | offline test | 8 passed: runs that did the same get the exact job (+7 more) |
| HP13 | PASS | offline test | 1 passed: every kind of schedule is in the feed with its last result |
| HB01 | PASS | offline test | 1 passed: shared one sign in serves two members and names each |
| HB02 | PASS | offline test | 2 passed: per person each uses only their own (+1 more) |
| HB03 | PASS | offline test | 5 passed: a person signs in once and the waiting call runs once (+4 more) |
| HB04 | PASS | offline test | 8 passed: a sign in that was declined or came elsewhere stores nothing (+7 more) |
| HB05 | PASS | offline test | 21 passed: private and odd addresses are refused hosted[http://notes.example/mcp] (+20 more) |
| HB06 | PASS | offline test | 8 passed: no secret reaches the page its storage its history or the access log (+7 more) |
| HB07 | PASS | offline test | 2 passed: results stay with the person and the chat (+1 more) |
| HB08 | PASS | offline test | 8 passed: the old tokens of the same account are ended (+7 more) |
| HB09 | PASS | offline test | 2 passed: the switch asks too if the bot had another account (+1 more) |
| HB10 | PASS | offline test | 1 passed: a schedule without its sign in waits once |
| HB11 | PASS | offline test | 1 passed: an expired token is refreshed once for many calls |
| HB12 | PASS | offline test | 7 passed: the servers admin disables an account on the people page (+6 more) |
| HB13 | PASS | offline test | 19 passed: another account waits for a yes with both names (+18 more) |
| HB14 | PASS | offline test | 11 passed: a sent call is never sent again unless it was refused (+10 more) |
| HB15 | PASS | offline test | 18 passed: a call asks for a sign in and an approval then finishes by itself[desk (+17 more) |
| HU01 | PASS | offline test | 108 passed: an address with very many parts is answered at once (+107 more) |
| HU02 | PASS | offline test | 9 passed: no value is stored or shown in the open (+8 more) |
| HU03 | PASS | offline test | 334 passed; 1 skipped: nothing runs before the yes (+333 more) |
| HU04 | PASS | offline test | 18 passed: only the named variables (+17 more) |
| HU05 | PASS | offline test | 5 passed: no program on a server (+4 more) |
| HU06 | PASS | offline test | 18 passed: a program that breaks at the start says so (+17 more) |
| HU07 | PASS | offline test | 15 passed: a skill from a zip to a changed one (+14 more) |
| HU08 | PASS | offline test | 23 passed: a bot saved and opened (+22 more) |
| HU09 | PASS | offline test | 19 passed: the schema of version 5 does not change (+18 more) |
| HM01 | PASS | offline test | 37 passed: on only two tools are listed and off tools cannot be called (+36 more) |
| HM02 | PASS | offline test | 34 passed: more calls than a program may make (+33 more) |
| HM03 | PASS | offline test | 5 passed: each call of a program is checked and recorded like a direct one (+4 more) |
| HM04 | PASS | offline test | 6 passed: a missing right pauses the program like a sign in (+5 more) |
| HM05 | PASS | offline test | 38 passed: an unknown outcome is not raised inside the program (+37 more) |
| HM06 | PASS | offline test | 13 passed: what ends a waiting program[no] (+12 more) |
| HM07 | PASS | offline test | 3 passed: a result with instructions stays data (+2 more) |
| HM08 | NOT RUN | - | no test names this ID |
| HM09 | PASS | offline test | 12 passed: where code mode cannot run there is the reason and no switch (+11 more) |
| HI01 | PASS | real process | built wheel, installed: 8 passed: the demo runs with no key and no network (+7 more) |
| HC01 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since |
