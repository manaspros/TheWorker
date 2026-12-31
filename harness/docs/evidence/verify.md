# Evidence for SPEC.md section 4

Made by `scripts/verify.py` on 2026-12-31T13:10:26+00:00 at 10ff587, on win32.

132 PASS, 1 FAIL, 3 NOT RUN.
A live record is the saved result of an earlier run, not a run made now.

| ID | Result | How shown | Evidence |
|---|---|---|---|
| HL01 | PASS | offline test | 6 passed: random operations never break the rules[0] (+5 more) |
| HL02 | PASS | real process | worker processes killed mid-run: 28 passed: a worker killed at any stage[claimed-True] (+27 more) |
| HL03 | PASS | offline test | 2 passed: a missed wake fires once (+1 more) |
| HL04 | PASS | offline test | 20 passed: raising the parents limit wakes the subtasks it stopped (+19 more) |
| HL05 | PASS | offline test | 3 passed: a wait does not forget the runs that changed nothing (+2 more) |
| HL06 | PASS | offline test | 6 passed: an occurrence that waits for the person is not piled upon (+5 more) |
| HL07 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since; 5 offline tests pass |
| HL08 | PASS | offline test | 4 passed: the feed is valid and has one event per pending wake (+3 more) |
| HD01 | PASS | offline test | 9 passed: a passing trial and then a breaking edit is not done (+8 more) |
| HD02 | PASS | offline test | 2 passed: errors and timeouts are failures (+1 more) |
| HD03 | PASS | offline test | 292 passed: a trial sees changed protected files and runs nothing (+291 more) |
| HD04 | PASS | offline test | 1 passed: the same contract gives every engine the same verdict |
| HD05 | PASS | offline test | 2 passed: without a contract only the person ends it (+1 more) |
| HD06 | PASS | offline test | 5 passed: a refactor is not done while the run left something open[proposal] (+4 more) |
| HD07 | PASS | offline test | 30 passed: the page hears when a result does not prove its own run (+29 more) |
| HA01 | PASS | offline test | 3 passed: an approval is exact and used once (+2 more) |
| HA02 | PASS | offline test | 7 passed: a trial does not tell what the person said (+6 more) |
| HA03 | PASS | offline test | 3 passed: settings that count only in the work folder start no program[onbranch: (+2 more) |
| HX01 | PASS | offline test | 2 passed: only the finding comes back (+1 more) |
| HX02 | PASS | offline test | 5 passed: a wrong quote goes back to the scout (+4 more) |
| HX03 | PASS | offline test | 5 passed: a kept line says that its file has changed (+4 more) |
| HX04 | PASS | offline test | 2 passed: all that was said and decided stays word for word (+1 more) |
| HX05 | PASS | offline test | 7 passed: below the limit every request is byte for byte that of keep[openai] (+6 more) |
| HX06 | PASS | offline test | 2 passed: what went can be recalled word for word (+1 more) |
| HX07 | PASS | offline test | 1 passed: a known answer needs no search |
| HX08 | PASS | offline test | 2 passed: the arms share every request up to the limit and all cross it (+1 more) |
| HF07 | PASS | offline test | 6 passed: a note is found by the person and by an agent in its folder (+5 more) |
| HF08 | PASS | offline test | 3 passed: a prompt is the same with and without a record (+2 more) |
| HF09 | PASS | offline test | 2 passed: a newer note comes first and both have their day (+1 more) |
| HF10 | PASS | offline test | 4 passed: a false answer with a true quote is not shown as checked (+3 more) |
| HF11 | PASS | offline test | 14 passed; 1 skipped: a child of a child over the limit ends the tree (+13 more) |
| HF12 | PASS | offline test | 128 passed: a text that is just being stored is not taken for a leftover (+127 more) |
| HF13 | PASS | offline test | 6 passed: what one finds is the same with and without another (+5 more) |
| HE01 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_resume) |
| HE02 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: codex_resume; date from the Claude captures, Codex writes none) |
| HE03 | PASS | real process | a real child process: 2 passed: a plain command works as an engine (+1 more) |
| HE04 | PASS | real process | stand-in CLI processes: 13 passed: timeout kills the grandchild (+12 more) |
| HE05 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_tools, codex_tools); 3 offline tests pass |
| HE06 | PASS | real process | stand-in CLI processes: 19 passed: every run ends with exactly one finish[replay-claude] (+18 more) |
| HE07 | PASS | real process | stand-in CLI processes: 6 passed: clean env drops keys and the surrounding agents variables (+5 more) |
| HS01 | PASS | offline test | 3 passed: digest covers paths and exact bytes (+2 more) |
| HS02 | PASS | offline test | 1 passed: a skill from elsewhere starts as candidate whatever it claims |
| HS03 | PASS | offline test | 6 passed: one unlucky failure does not suspend (+5 more) |
| HS04 | PASS | offline test | 1 passed: rollback skips versions that may not run |
| HS05 | PASS | offline test | 58 passed: placing leaves scripts out until allowed (+57 more) |
| HS06 | PASS | offline test | 9 passed: place and remove cleanly[claude-.claude] (+8 more) |
| HS07 | PASS | offline test | 4 passed: supported needs three separate tasks and shows counts (+3 more) |
| HS08 | PASS | offline test | 10 passed: publish search and install through a folder (+9 more) |
| HR01 | PASS | offline test | 7 passed: only the first try counts for a model (+6 more) |
| HR02 | PASS | offline test | 9 passed: counts are by engine and model (+8 more) |
| HR03 | PASS | offline test | 2 passed: why shows the counts that moved the choice (+1 more) |
| HO01 | PASS | offline test | 2 passed: needs run in order and the rest together (+1 more) |
| HO02 | PASS | real process | real git worktrees: 1 passed: two writers get their own worktrees and both are merged |
| HO03 | PASS | real process | real git merges: 24 passed: a merge keeps the persons ignored files (+23 more) |
| HF14 | PASS | offline test | 2 passed: the request of a copy begins like the last one of the agent (+1 more) |
| HF15 | PASS | offline test | 13 passed: every tool that a copy calls is refused (+12 more) |
| HF16 | PASS | offline test | 12 passed: a quote holds only at the step it names[1-I chose port 4117, because 4 (+11 more) |
| HF17 | PASS | offline test | 8 passed: a copy answers what only the conversation holds (+7 more) |
| HF18 | PASS | offline test | 1 passed: a stored finding answers and no model starts |
| HF19 | PASS | offline test | 18 passed: a hit by another name says so (+17 more) |
| HF20 | PASS | offline test | 40 passed: names that mean the same on the page (+39 more) |
| HF21 | PASS | offline test | 7 passed: a pair of somebody or somewhere else changes no byte (+6 more) |
| HF22 | PASS | offline test | 7 passed: false pairs join two services that are both talked about (+6 more) |
| HF23 | PASS | offline test | 38 passed: another version gets all texts anew after a yes (+37 more) |
| HF24 | PASS | offline test | 42 passed: a lie shows nothing that the asker may not read (+41 more) |
| HF25 | PASS | offline test | 25 passed: the only text that answers is found however old it is (+24 more) |
| HF26 | PASS | offline test | 4 passed: a replaced note stands behind everything and says so (+3 more) |
| HF27 | PASS | offline test | 1 passed: the words alone answer as before |
| HW01 | PASS | offline test | 16 passed: protected files are accepted only as they were shown (+15 more) |
| HW02 | PASS | offline test | 16 passed: a key says nothing about other people (+15 more) |
| HW03 | PASS | offline test | 21 passed: what concerns the computer is only there locally (+20 more) |
| HW04 | PASS | offline test | 12 passed: requests from another site or host are refused[headers0] (+11 more) |
| HW05 | PASS | real process | a real browser: 3 passed: phone width with readable contrast[light] (+2 more) |
| HT01 | PASS | offline test | 21 passed: a finished task goes on as a watch that knows the list (+20 more) |
| HT02 | PASS | offline test | 5 passed: a change during the run is found by the next look (+4 more) |
| HT03 | PASS | offline test | 2 passed: a failing look is neither changed nor unchanged (+1 more) |
| HT04 | PASS | offline test | 11 passed: checks that now pass finish a waiting task without an engine[retry] (+10 more) |
| HT05 | PASS | offline test | 52 passed: an engine that is down is not blamed for it (+51 more) |
| HT06 | PASS | offline test | 29 passed: claude says why it was refused[Credit balance is too low-more0-money] (+28 more) |
| HT07 | PASS | offline test | 7 passed: timed work stops at its share and goes on after midnight (+6 more) |
| HT08 | FAIL | offline test | known, not met: at most one run in twenty is needless; 22 passed |
| HP01 | PASS | offline test | 14 passed: run once leaves the plan and remove ends it (+13 more) |
| HP02 | PASS | offline test | 9 passed: a paused schedule keeps one wake and starts nothing (+8 more) |
| HP03 | PASS | offline test | 5 passed: the history explains every time (+4 more) |
| HP04 | PASS | offline test | 13 passed: only a run of a schedule is offered change (+12 more) |
| HP05 | PASS | offline test | 1 passed: add and the list say first that nothing runs due work |
| HP06 | PASS | offline test | 1 passed: three failures for one reason are told once and it goes on |
| HP07 | PASS | offline test | 5 passed: an unanswered run is replaced and counts neither way (+4 more) |
| HP08 | PASS | offline test | 7 passed: a job from the form runs without an engine (+6 more) |
| HP09 | PASS | offline test | 5 passed: the page gets the names of variables and never a value (+4 more) |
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
| HB06 | PASS | offline test | 8 passed: no token or secret reaches the page the database or the log (+7 more) |
| HB07 | PASS | offline test | 2 passed: results stay with the person and the chat (+1 more) |
| HB08 | PASS | offline test | 8 passed: a switch between two replies ends the session (+7 more) |
| HB09 | PASS | offline test | 2 passed: the switch asks too if the bot had another account (+1 more) |
| HB10 | PASS | offline test | 1 passed: a schedule without its sign in waits once |
| HB11 | PASS | offline test | 1 passed: an expired token is refreshed once for many calls |
| HB12 | PASS | offline test | 7 passed: removing a member ends their sign in and their next call (+6 more) |
| HB13 | PASS | offline test | 19 passed: a yes is judged by the account it was given for (+18 more) |
| HB14 | PASS | offline test | 11 passed: killed around the send[before the mark-1-ok] (+10 more) |
| HB15 | PASS | offline test | 18 passed: a program and its arguments arrive on the card as they will run (+17 more) |
| HU01 | PASS | offline test | 108 passed: an address with very many parts is answered at once (+107 more) |
| HU02 | PASS | offline test | 9 passed: what other programs have (+8 more) |
| HU03 | PASS | offline test | 347 passed; 1 skipped: a name of a program is no path[up-itself] (+346 more) |
| HU04 | PASS | offline test | 18 passed: a shown value has no key in it[DATABASE URL-postgres://ann:sk-live-9zQ (+17 more) |
| HU05 | PASS | offline test | 5 passed: a server leaves the programs out (+4 more) |
| HU06 | PASS | offline test | 18 passed: a program from paste to a tried tool (+17 more) |
| HU07 | PASS | offline test | 15 passed: a skill from a zip to a changed one (+14 more) |
| HU08 | PASS | offline test | 23 passed: the file has no secret (+22 more) |
| HU09 | PASS | offline test | 20 passed: the schema of version 5 does not change (+19 more) |
| HM01 | PASS | offline test | 37 passed: an import of the computer fails[os.path] (+36 more) |
| HM02 | PASS | offline test | 34 passed: a runaway program ends at a limit[while True: pass-TimeoutError] (+33 more) |
| HM03 | PASS | offline test | 5 passed: each call of a program is checked and recorded like a direct one (+4 more) |
| HM04 | PASS | offline test | 6 passed: the switch and the card of a call from a program (+5 more) |
| HM05 | PASS | offline test | 38 passed: a saved state that was changed does not run (+37 more) |
| HM06 | PASS | offline test | 13 passed: nothing a program read is told after that service changed (+12 more) |
| HM07 | PASS | offline test | 3 passed: a result with instructions stays data (+2 more) |
| HM08 | PASS | offline test | 1 passed: the table is the stored one and shows where code mode is worse |
| HM09 | PASS | offline test | 12 passed: the switch and the self test refuse (+11 more) |
| HF01 | PASS | offline test | 18 passed: it takes no part in other work[access] (+17 more) |
| HF02 | PASS | offline test | 13 passed: the same model under another name is not suggested[opus] (+12 more) |
| HF03 | PASS | offline test | 45 passed: a suggestion changes nothing (+44 more) |
| HF04 | PASS | offline test | 15 passed: it stops by itself and says so (+14 more) |
| HF05 | PASS | offline test | 6 passed: a fall from 90 to 45 is noticed within 4 weeks (+5 more) |
| HF06 | PASS | offline test | 6 passed: counted and left out are all ended tasks (+5 more) |
| HI01 | PASS | real process | built wheel, installed: 8 passed: the demo runs with no key and no network (+7 more) |
| HC01 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since |
