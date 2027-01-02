# Evidence for SPEC.md section 4

Made by `scripts/verify.py` on 2027-01-02T04:54:32+00:00 at 5228ec5, on win32.

200 PASS, 1 FAIL, 3 NOT RUN.
A live record is the saved result of an earlier run, not a run made now.

| ID | Result | How shown | Evidence |
|---|---|---|---|
| HL01 | PASS | offline test | 6 passed: every wait in a long life has one wake (+5 more) |
| HL02 | PASS | real process | worker processes killed mid-run: 30 passed: a living worker is never dead and a killed one is soon (+29 more) |
| HL03 | PASS | offline test | 2 passed: a missed wake fires once (+1 more) |
| HL04 | PASS | offline test | 20 passed: waiting for someone else is not going in circles[NEXT: 2 h waiting for (+19 more) |
| HL05 | PASS | offline test | 3 passed: a wait does not forget the runs that changed nothing (+2 more) |
| HL06 | PASS | offline test | 6 passed: an occurrence that waits for the person is not piled upon (+5 more) |
| HL07 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since; 5 offline tests pass |
| HL08 | PASS | offline test | 4 passed: the feed is valid and has one event per pending wake (+3 more) |
| HD01 | PASS | offline test | 9 passed: a claim with a failing check is not done (+8 more) |
| HD02 | PASS | offline test | 2 passed: errors and timeouts are failures (+1 more) |
| HD03 | PASS | offline test | 292 passed: ordinary work raises no question[argv0-files0] (+291 more) |
| HD04 | PASS | offline test | 1 passed: the same contract gives every engine the same verdict |
| HD05 | PASS | offline test | 2 passed: without a contract only the person ends it (+1 more) |
| HD06 | PASS | offline test | 5 passed: a refactor is not done while the run left something open[proposal] (+4 more) |
| HD07 | PASS | offline test | 30 passed: a run that does nothing is not done by the last answer[False] (+29 more) |
| HA01 | PASS | offline test | 3 passed: an approval is exact and used once (+2 more) |
| HA02 | PASS | offline test | 7 passed: controls have no way to approve or raise anything (+6 more) |
| HA03 | PASS | offline test | 3 passed: settings that count only in the work folder start no program[onbranch: (+2 more) |
| HX01 | PASS | offline test | 2 passed: find keeps the search out from the start (+1 more) |
| HX02 | PASS | offline test | 5 passed: a quote beside a key is checked like any other (+4 more) |
| HX03 | PASS | offline test | 5 passed: a finding holds where the variable is not set (+4 more) |
| HX04 | PASS | offline test | 2 passed: all that was said and decided stays word for word (+1 more) |
| HX05 | PASS | offline test | 7 passed: a run that died in the middle can go on (+6 more) |
| HX06 | PASS | offline test | 2 passed: recall returns the original text to its owner only (+1 more) |
| HX07 | PASS | offline test | 1 passed: a known answer needs no search |
| HX08 | PASS | offline test | 2 passed: the arms share every request up to the limit and all cross it (+1 more) |
| HF07 | PASS | offline test | 6 passed: a note is found by the person and by an agent in its folder (+5 more) |
| HF08 | PASS | offline test | 3 passed: a prompt is the same with and without a record (+2 more) |
| HF09 | PASS | offline test | 2 passed: a newer note comes first and both have their day (+1 more) |
| HF10 | PASS | offline test | 4 passed: a finding in the record is shown as a reading (+3 more) |
| HF11 | PASS | offline test | 14 passed; 1 skipped: a child of a child over the limit ends the tree (+13 more) |
| HF12 | PASS | offline test | 128 passed: a text that is just being stored is not taken for a leftover (+127 more) |
| HF13 | PASS | offline test | 6 passed: the search finds only what is ones own (+5 more) |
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
| HS05 | PASS | offline test | 58 passed: names that leave the folder or break windows are refused[../evil.md] (+57 more) |
| HS06 | PASS | offline test | 9 passed: place and remove cleanly[claude-.claude] (+8 more) |
| HS07 | PASS | offline test | 4 passed: supported needs three separate tasks and shows counts (+3 more) |
| HS08 | PASS | offline test | 10 passed: publish search and install through a folder (+9 more) |
| HS09 | PASS | offline test | 10 passed: places search install and take back (+9 more) |
| HS10 | PASS | offline test | 9 passed: publish says what others see and refuses a path (+8 more) |
| HS11 | PASS | offline test | 5 passed: paused skills can be taken back and github ones looked up (+4 more) |
| HS12 | PASS | offline test | 6 passed: show has every file of the text (+5 more) |
| HS13 | PASS | offline test | 3 passed: looking by itself is off until the person switches it on (+2 more) |
| HS14 | PASS | offline test | 22 passed: measuring needs a terminal (+21 more) |
| HS15 | PASS | offline test | 2 passed: the word follows the written rule (+1 more) |
| HS16 | PASS | offline test | 4 passed: up to twenty every skill is listed (+3 more) |
| HS17 | PASS | offline test | 1 passed: a load of an unchanged placed copy counts |
| HS18 | PASS | offline test | 9 passed: a process of a run changes nothing from the command line (+8 more) |
| HR01 | PASS | offline test | 7 passed: only the first try counts for a model (+6 more) |
| HR02 | PASS | offline test | 9 passed: counts are by engine and model (+8 more) |
| HR03 | PASS | offline test | 2 passed: why shows the counts that moved the choice (+1 more) |
| HO01 | PASS | offline test | 2 passed: needs run in order and the rest together (+1 more) |
| HO02 | PASS | real process | real git worktrees: 1 passed: two writers get their own worktrees and both are merged |
| HO03 | PASS | real process | real git merges: 24 passed: a submodule the engine checked out is no obstacle (+23 more) |
| HF14 | PASS | offline test | 2 passed: the asked agent does the same as without questions (+1 more) |
| HF15 | PASS | offline test | 13 passed: a reader has no tools and what it calls is refused (+12 more) |
| HF16 | PASS | offline test | 12 passed: only quotes that code finds are shown as found (+11 more) |
| HF17 | PASS | offline test | 8 passed: a planted fact is found in the record of every engine[claude] (+7 more) |
| HF18 | PASS | offline test | 1 passed: a stored finding answers and no model starts |
| HF19 | PASS | offline test | 18 passed: a hit by another name says so (+17 more) |
| HF20 | PASS | offline test | 40 passed: a pair is stored shown used and taken back (+39 more) |
| HF21 | PASS | offline test | 7 passed: a person sees and changes only their own pairs (+6 more) |
| HF22 | PASS | offline test | 7 passed: the stored pairs have their share and grow with it (+6 more) |
| HF23 | PASS | offline test | 38 passed: of two changes at once one comes after the other (+37 more) |
| HF24 | PASS | offline test | 42 passed: the page is told which memory did not answer (+41 more) |
| HF25 | PASS | offline test | 25 passed: what is on is what the test run allows (+24 more) |
| HF26 | PASS | offline test | 4 passed: a note replaces another one (+3 more) |
| HF27 | PASS | offline test | 1 passed: the words alone answer as before |
| HW01 | PASS | offline test | 16 passed: the name of a page is on the left edge of its content[1360] (+15 more) |
| HW02 | PASS | offline test | 16 passed: hosted sign up and sign in work in a browser (+15 more) |
| HW03 | PASS | offline test | 21 passed: what concerns the computer is only there locally (+20 more) |
| HW04 | PASS | offline test | 12 passed: requests from another site or host are refused[headers0] (+11 more) |
| HW05 | PASS | real process | a real browser: 3 passed: phone width with readable contrast[light] (+2 more) |
| HT01 | PASS | offline test | 21 passed: an unchanged list starts no engine after the task that did it[look0] (+20 more) |
| HT02 | PASS | offline test | 5 passed: what came during the work is found by the first look (+4 more) |
| HT03 | PASS | offline test | 2 passed: a look that fails before the work stops nothing and is not trusted (+1 more) |
| HT04 | PASS | offline test | 11 passed: checks that now pass finish a waiting task without an engine[retry] (+10 more) |
| HT05 | PASS | offline test | 52 passed: a kept message shows why and can be taken back and is answered by itse (+51 more) |
| HT06 | PASS | offline test | 29 passed: the person is told what to do[money-You have to add credit] (+28 more) |
| HT07 | PASS | offline test | 7 passed: timed work stops at its share and goes on after midnight (+6 more) |
| HT08 | FAIL | offline test | known, not met: at most one run in twenty is needless; 22 passed |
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
| HP14 | PASS | offline test | 8 passed: a job that leaves what the agent left is said to match (+7 more) |
| HB01 | PASS | offline test | 1 passed: shared one sign in serves two members and names each |
| HB02 | PASS | offline test | 2 passed: a run can use the connections it was given and no other (+1 more) |
| HB03 | PASS | offline test | 5 passed: a person signs in once and the waiting call runs once (+4 more) |
| HB04 | PASS | offline test | 8 passed: a sign in that was declined or came elsewhere stores nothing (+7 more) |
| HB05 | PASS | offline test | 21 passed: private and odd addresses are refused hosted[http://notes.example/mcp] (+20 more) |
| HB06 | PASS | offline test | 8 passed: no token or secret reaches the page the database or the log (+7 more) |
| HB07 | PASS | offline test | 2 passed: results stay with the person and the chat (+1 more) |
| HB08 | PASS | offline test | 8 passed: a switch between two replies ends the session (+7 more) |
| HB09 | PASS | offline test | 2 passed: to shared changes nothing until the admin has signed in (+1 more) |
| HB10 | PASS | offline test | 1 passed: a schedule without its sign in waits once |
| HB11 | PASS | offline test | 1 passed: an expired token is refreshed once for many calls |
| HB12 | PASS | offline test | 7 passed: removing a member ends their sign in and their next call (+6 more) |
| HB13 | PASS | offline test | 19 passed: a changed tool is named as changed and the address and scopes can be e (+18 more) |
| HB14 | PASS | offline test | 11 passed: killed around the send[before the mark-1-ok] (+10 more) |
| HB15 | PASS | offline test | 18 passed: a service that names no account and more tools than an engine gets (+17 more) |
| HU01 | PASS | offline test | 108 passed: a server reads shorter texts (+107 more) |
| HU02 | PASS | offline test | 9 passed: what other programs have is listed (+8 more) |
| HU03 | PASS | offline test | 347 passed; 1 skipped: npm the newest becomes one exact version (+346 more) |
| HU04 | PASS | offline test | 18 passed: a value that is no secret is marked (+17 more) |
| HU05 | PASS | offline test | 5 passed: a server reads no settings of other programs (+4 more) |
| HU06 | PASS | offline test | 18 passed: a website that is no service (+17 more) |
| HU07 | PASS | offline test | 15 passed: a skill from a zip to a changed one (+14 more) |
| HU08 | PASS | offline test | 23 passed: the file has no secret (+22 more) |
| HU09 | PASS | offline test | 20 passed: the schema of version 5 does not change (+19 more) |
| HM01 | PASS | offline test | 37 passed: on only two tools are listed and off tools cannot be called (+36 more) |
| HM02 | PASS | offline test | 34 passed: more calls than a program may make (+33 more) |
| HM03 | PASS | offline test | 5 passed: worker mcp lists two tools and runs a program without the key (+4 more) |
| HM04 | PASS | offline test | 6 passed: a missing right pauses the program like a sign in (+5 more) |
| HM05 | PASS | offline test | 38 passed: an unknown outcome is not raised inside the program (+37 more) |
| HM06 | PASS | offline test | 13 passed: what ends a waiting program[no] (+12 more) |
| HM07 | PASS | offline test | 3 passed: a result with instructions stays data (+2 more) |
| HM08 | PASS | offline test | 1 passed: the table is the stored one and shows where code mode is worse |
| HM09 | PASS | offline test | 12 passed: the switch and the self test refuse (+11 more) |
| HF01 | PASS | offline test | 18 passed: it takes no part in other work[access] (+17 more) |
| HF02 | PASS | offline test | 13 passed: a bad model is stopped[0] (+12 more) |
| HF03 | PASS | offline test | 45 passed: whether the model that answered is the one asked for[haiku-claude-haik (+44 more) |
| HF04 | PASS | offline test | 15 passed: until the usual cost is known every failed try is a loss (+14 more) |
| HF05 | PASS | offline test | 6 passed: a fall from 90 to 45 is noticed within 4 weeks (+5 more) |
| HF06 | PASS | offline test | 6 passed: first tries failed ones and their cost (+5 more) |
| HK11 | PASS | offline test | 6 passed: a report is compared and does not change the task (+5 more) |
| HK12 | PASS | offline test | 67 passed: an unknown runner after a failure leaves it open[python scripts/check. (+66 more) |
| HK13 | PASS | offline test | 1 passed: the development statements keep their goals |
| HK14 | PASS | offline test | 7 passed: an engine without steps is never contradicted by missing ones (+6 more) |
| HK15 | PASS | offline test | 5 passed: no notice when all is shown or only not shown (+4 more) |
| HK16 | PASS | offline test | 1 passed: unprotected test files and check settings are named |
| HQ01 | PASS | offline test | 24 passed: every grouping adds up to what is stored[0] (+23 more) |
| HQ02 | PASS | offline test | 2 passed: what was not reported is said and jobs are counted (+1 more) |
| HQ03 | PASS | offline test | 2 passed: purposes and the day of the person (+1 more) |
| HQ04 | PASS | offline test | 6 passed: the range holds the true week in 80 of 100[steady] (+5 more) |
| HQ05 | PASS | offline test | 4 passed: fewer than five runs are not enough (+3 more) |
| HQ06 | PASS | offline test | 1 passed: what will not fit is said first with one thing to do |
| HQ07 | PASS | offline test | 1 passed: worker usage says the totals and the week |
| HQ08 | PASS | offline test | 2 passed: a hosted person sees only their own usage (+1 more) |
| HG01 | PASS | offline test | 51 passed: an ignored file is not removed after another run took its picture[own  (+50 more) |
| HG02 | PASS | offline test | 10 passed: a save that the listing does not show is not put back over[open handle (+9 more) |
| HG03 | PASS | offline test | 1 passed: the persons git is untouched and nothing of theirs runs |
| HG04 | PASS | offline test | 1 passed: links and junctions are never followed |
| HG05 | PASS | offline test | 8 passed: a failed undo never loses work and never says nothing changed[undo-loc (+7 more) |
| HG06 | PASS | offline test | 19 passed: a process of a run is refused[undo] (+18 more) |
| HG07 | PASS | offline test | 4 passed: forgetting a task takes its pictures (+3 more) |
| HG08 | PASS | offline test | 2 passed: undo shows then does and redo does it again (+1 more) |
| HG09 | PASS | offline test | 4 passed: files of a repository inside stay when the run removes its git (+3 more) |
| HG10 | PASS | offline test | 5 passed: commits of the run stay and the command to see them is said (+4 more) |
| HG11 | PASS | offline test | 1 passed: old pictures go and the size is kept and off takes none |
| HG12 | PASS | offline test | 181 passed: held[bash-git push] (+180 more) |
| HG13 | PASS | offline test | 9 passed: a yes leads to the command or the task is not done[False] (+8 more) |
| HG15 | PASS | offline test | 1 passed: a process of a run does not speak for the person |
| HG14 | PASS | offline test | 4 passed: the page shows what changes and does what was seen (+3 more) |
| HI01 | PASS | real process | built wheel, installed: 8 passed: the demo runs with no key and no network (+7 more) |
| HC01 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since |
| HV01 | PASS | offline test | 1 passed: the same job is decided by the exact rule |
| HV02 | PASS | offline test | 7 passed: a one off job is worth a script once it has come back (+6 more) |
| HV03 | PASS | offline test | 8 passed: the simulation counts the runs since a try as the code does (+7 more) |
| HV04 | PASS | offline test | 1 passed: no saved work where it could not be trusted |
| HV05 | PASS | offline test | 6 passed: checks that pass before any work get no script (+5 more) |
| HV06 | PASS | offline test | 11 passed: every pinned file is shown with its text and digest (+10 more) |
| HV07 | PASS | offline test | 1 passed: nothing runs without the yes and nothing waits for it |
| HV08 | PASS | offline test | 3 passed: a script that prints a check mark runs[stdout] (+2 more) |
| HV09 | PASS | offline test | 62 passed: code that the yes did not cover never runs[a module of a package impor (+61 more) |
| HV10 | PASS | offline test | 6 passed: a saved script is not judged by checks that pass already (+5 more) |
| HV11 | PASS | offline test | 7 passed: a script that passed is not said to have failed (+6 more) |
| HV12 | PASS | offline test | 2 passed: runs that were asked and saved nothing still give the commands (+1 more) |
| HV13 | PASS | offline test | 1 passed: the value of a named variable is stored nowhere |
| HV14 | PASS | offline test | 1 passed: a hosted server has no saved work |
| HV15 | PASS | offline test | 1 passed: forget takes the script with the job |
| HV16 | PASS | offline test | 1 passed: a month of a daily job |
| HV17 | PASS | offline test | 5 passed: a run cannot restore expire stop or run saved work (+4 more) |
| HV18 | PASS | offline test | 1 passed: the goal before the values is the same job |
| HV19 | PASS | offline test | 1 passed: a run of a script is no try of any model |
| HV20 | PASS | offline test | 2 passed: an approved skill runs by command and as a job (+1 more) |
| HV21 | PASS | offline test | 1 passed: saved lists switches and asks |
| HV22 | PASS | offline test | 1 passed: suspended skills are restored and expiry set by command |
| HV23 | PASS | offline test | 27 passed: a step that changes the shell gives no suggestion[Set-Location sub] (+26 more) |
| HV24 | PASS | offline test | 6 passed: a harmless read step does not stop a suggestion (+5 more) |
| HV25 | PASS | offline test | 9 passed: a script that uses the network is kept and the card says it[import req (+8 more) |
| HV26 | PASS | offline test | 6 passed: a schedule that would outlast its script is not asked[3] (+5 more) |
| HV27 | PASS | offline test | 2 passed: where nothing is to be saved the prompt is as before[1] (+1 more) |
| HV28 | PASS | offline test | 1 passed: no engine of a person may take the name of a kind of run |
| HV29 | PASS | offline test | 3 passed: the list of 2000 one off tasks takes about a second (+2 more) |
