# Evidence for SPEC.md section 4

Made by `scripts/verify.py` on 2027-01-02T11:14:22+00:00 at d7dbd73, on win32.

210 PASS, 1 FAIL, 3 NOT RUN.
A live record is the saved result of an earlier run, not a run made now.
The offline tests ran at 2027-01-02T16:25:24+05:30.

| ID | Result | How shown | Evidence |
|---|---|---|---|
| HL01 | PASS | offline test | 6 passed: random operations never break the rules[0] (+5 more) |
| HL02 | PASS | real process | worker processes killed mid-run: 30 passed: random operations never break the rules[0] (+29 more) |
| HL03 | PASS | offline test | 2 passed: a missed wake fires once (+1 more) |
| HL04 | PASS | offline test | 20 passed: raising the parents limit wakes the subtasks it stopped (+19 more) |
| HL05 | PASS | offline test | 3 passed: a wait does not forget the runs that changed nothing (+2 more) |
| HL06 | PASS | offline test | 6 passed: a typed repeat keeps local time across a clock change (+5 more) |
| HL07 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since; 5 offline tests pass |
| HL08 | PASS | offline test | 4 passed: the feed is valid and has one event per pending wake (+3 more) |
| HD01 | PASS | offline test | 9 passed: a passing trial and then a breaking edit is not done (+8 more) |
| HD02 | PASS | offline test | 2 passed: errors and timeouts are failures (+1 more) |
| HD03 | PASS | offline test | 292 passed: a check script in another form waits for the person too[an archive] (+291 more) |
| HD04 | PASS | offline test | 1 passed: the same contract gives every engine the same verdict |
| HD05 | PASS | offline test | 2 passed: without a contract only the person ends it (+1 more) |
| HD06 | PASS | offline test | 5 passed: done needs a passing proof of this task (+4 more) |
| HD07 | PASS | offline test | 30 passed: a link to an older result is not this run (+29 more) |
| HA01 | PASS | offline test | 3 passed: an approval is exact and used once (+2 more) |
| HA02 | PASS | offline test | 7 passed: a trial does not tell what the person said (+6 more) |
| HA03 | PASS | offline test | 3 passed: settings that count only in the work folder start no program[onbranch: (+2 more) |
| HX01 | PASS | offline test | 2 passed: find keeps the search out from the start (+1 more) |
| HX02 | PASS | offline test | 5 passed: a quote that is not in the file is refused (+4 more) |
| HX03 | PASS | offline test | 5 passed: a finding goes stale when its file changes (+4 more) |
| HX04 | PASS | offline test | 2 passed: tools cannot approve and a cut keeps a loaded skill (+1 more) |
| HX05 | PASS | offline test | 7 passed: below the limit every request is byte for byte that of keep[openai] (+6 more) |
| HX06 | PASS | offline test | 2 passed: recall returns the original text to its owner only (+1 more) |
| HX07 | PASS | offline test | 1 passed: a known answer needs no search |
| HX08 | PASS | offline test | 2 passed: the table has the raw counts of every arm (+1 more) |
| HF07 | PASS | offline test | 6 passed: a note is found by the person and by an agent in its folder (+5 more) |
| HF08 | PASS | offline test | 3 passed: a larger record finds as much in the same room (+2 more) |
| HF09 | PASS | offline test | 2 passed: a newer note comes first and both have their day (+1 more) |
| HF10 | PASS | offline test | 4 passed: a finding in the record is shown as a reading (+3 more) |
| HF11 | PASS | offline test | 14 passed; 1 skipped: many runs leave no program (+13 more) |
| HF12 | PASS | offline test | 128 passed: a pair goes with its folder its person and its chat[project] (+127 more) |
| HF13 | PASS | offline test | 6 passed: what one finds is the same with and without another (+5 more) |
| HE01 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_resume) |
| HE02 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: codex_resume; date from the Claude captures, Codex writes none) |
| HE03 | PASS | real process | a real child process: 2 passed: a plain command works as an engine (+1 more) |
| HE04 | PASS | real process | stand-in CLI processes: 13 passed: timeout kills the grandchild (+12 more) |
| HE05 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_tools, codex_tools); 3 offline tests pass |
| HE06 | PASS | real process | stand-in CLI processes: 19 passed: every run ends with exactly one finish[replay-claude] (+18 more) |
| HE07 | PASS | real process | stand-in CLI processes: 6 passed: clean env drops keys and the surrounding agents variables (+5 more) |
| HS01 | PASS | offline test | 3 passed: one changed byte blocks loading until approved again (+2 more) |
| HS02 | PASS | offline test | 1 passed: a skill from elsewhere starts as candidate whatever it claims |
| HS03 | PASS | offline test | 6 passed: one unlucky failure does not suspend (+5 more) |
| HS04 | PASS | offline test | 1 passed: rollback skips versions that may not run |
| HS05 | PASS | offline test | 58 passed: scripts are off by default (+57 more) |
| HS06 | PASS | offline test | 9 passed: place and remove cleanly[claude-.claude] (+8 more) |
| HS07 | PASS | offline test | 4 passed: supported needs three separate tasks and shows counts (+3 more) |
| HS08 | PASS | offline test | 10 passed: publish search and install through a folder (+9 more) |
| HS09 | PASS | offline test | 10 passed: two places of one name are told apart by their own id (+9 more) |
| HS10 | PASS | offline test | 9 passed: private things are found (+8 more) |
| HS11 | PASS | offline test | 5 passed: paused skills can be taken back and github ones looked up (+4 more) |
| HS12 | PASS | offline test | 6 passed: without versions the order of the place decides (+5 more) |
| HS13 | PASS | offline test | 3 passed: the daily look tells of withdrawals and wakes the open tasks (+2 more) |
| HS14 | PASS | offline test | 22 passed: runs without the skill do not find it in the folder[.claude/skills/tid (+21 more) |
| HS15 | PASS | offline test | 2 passed: all measurements of the same bytes are added up (+1 more) |
| HS16 | PASS | offline test | 4 passed: up to twenty every skill is listed (+3 more) |
| HS17 | PASS | offline test | 1 passed: a load of an unchanged placed copy counts |
| HS18 | PASS | offline test | 9 passed: a run pins no publisher key (+8 more) |
| HR01 | PASS | offline test | 7 passed: an unearned pass never counts for a skill (+6 more) |
| HR02 | PASS | offline test | 9 passed: counts are by engine and model (+8 more) |
| HR03 | PASS | offline test | 2 passed: why shows the counts that moved the choice (+1 more) |
| HO01 | PASS | offline test | 2 passed: needs run in order and the rest together (+1 more) |
| HO02 | PASS | real process | real git worktrees: 1 passed: two writers get their own worktrees and both are merged |
| HO03 | PASS | real process | real git merges: 24 passed: a submodule the engine checked out is no obstacle (+23 more) |
| HF14 | PASS | offline test | 2 passed: the asked agent does the same as without questions (+1 more) |
| HF15 | PASS | offline test | 13 passed: the hook of a copy refuses every call (+12 more) |
| HF16 | PASS | offline test | 12 passed: only quotes that code finds are shown as found (+11 more) |
| HF17 | PASS | offline test | 8 passed: a planted fact is found in a session outside[claude] (+7 more) |
| HF18 | PASS | offline test | 1 passed: a stored finding answers and no model starts |
| HF19 | PASS | offline test | 18 passed: a hit by another name says so (+17 more) |
| HF20 | PASS | offline test | 40 passed: a stored pair is used both ways and said in the hit (+39 more) |
| HF21 | PASS | offline test | 7 passed: a pair of somebody or somewhere else changes no byte (+6 more) |
| HF22 | PASS | offline test | 7 passed: false pairs join two services that are both talked about (+6 more) |
| HF23 | PASS | offline test | 38 passed: another version gets all texts anew after a yes (+37 more) |
| HF24 | PASS | offline test | 42 passed: a lie shows nothing that the asker may not read (+41 more) |
| HF25 | PASS | offline test | 25 passed: what is on is what the test run allows (+24 more) |
| HF26 | PASS | offline test | 4 passed: a note replaces another one (+3 more) |
| HF27 | PASS | offline test | 1 passed: the words alone answer as before |
| HW01 | PASS | offline test | 16 passed: a person chats and sees the answer arrive (+15 more) |
| HW02 | PASS | offline test | 16 passed: a row says at once that an open request needs its own person (+15 more) |
| HW03 | PASS | offline test | 21 passed: what concerns the computer is only there locally (+20 more) |
| HW04 | PASS | offline test | 12 passed: requests from another site or host are refused[headers0] (+11 more) |
| HW05 | PASS | real process | a real browser: 3 passed: phone width with readable contrast[light] (+2 more) |
| HT01 | PASS | offline test | 21 passed: a look that finds no change starts nothing and adds no rows (+20 more) |
| HT02 | PASS | offline test | 5 passed: a change during the run is found by the next look (+4 more) |
| HT03 | PASS | offline test | 2 passed: a failing look is neither changed nor unchanged (+1 more) |
| HT04 | PASS | offline test | 11 passed: checks that now pass finish a waiting task without an engine[retry] (+10 more) |
| HT05 | PASS | offline test | 52 passed: three hours without a provider (+51 more) |
| HT06 | PASS | offline test | 29 passed: the person is told at once and a named engine waits[refusal0] (+28 more) |
| HT07 | PASS | offline test | 7 passed: timed work stops at its share and goes on after midnight (+6 more) |
| HT08 | FAIL | offline test | known, not met: at most one run in twenty is needless; 22 passed |
| HP01 | PASS | offline test | 14 passed: a schedule is added from the form and looked after (+13 more) |
| HP02 | PASS | offline test | 9 passed: a job edit shows what will run and needs a yes (+8 more) |
| HP03 | PASS | offline test | 5 passed: tokens that were not reported are not shown as none (+4 more) |
| HP04 | PASS | offline test | 13 passed: an agents proposal is approved on the page[light] (+12 more) |
| HP05 | PASS | offline test | 1 passed: add and the list say first that nothing runs due work |
| HP06 | PASS | offline test | 1 passed: three failures for one reason are told once and it goes on |
| HP07 | PASS | offline test | 5 passed: the newest result comes first with the number not judged (+4 more) |
| HP08 | PASS | offline test | 7 passed: a job is added from the form (+6 more) |
| HP09 | PASS | offline test | 5 passed: a job gets only the named variables and stores no value (+4 more) |
| HP10 | PASS | offline test | 3 passed: a changed script does not run until the person accepts it (+2 more) |
| HP11 | PASS | offline test | 2 passed: a failing job tells once for each reason (+1 more) |
| HP12 | PASS | offline test | 8 passed: runs that did the same get the exact job (+7 more) |
| HP13 | PASS | offline test | 1 passed: every kind of schedule is in the feed with its last result |
| HP14 | PASS | offline test | 8 passed: replaces notes what the agent schedule left (+7 more) |
| HB01 | PASS | offline test | 1 passed: shared one sign in serves two members and names each |
| HB02 | PASS | offline test | 2 passed: per person each uses only their own (+1 more) |
| HB03 | PASS | offline test | 5 passed: killed between the service and the note (+4 more) |
| HB04 | PASS | offline test | 8 passed: anothers page and callback are refused (+7 more) |
| HB05 | PASS | offline test | 21 passed: private and odd addresses are refused hosted[http://notes.example/mcp] (+20 more) |
| HB06 | PASS | offline test | 8 passed: no child gets the key of the vault (+7 more) |
| HB07 | PASS | offline test | 2 passed: results stay with the person and the chat (+1 more) |
| HB08 | PASS | offline test | 8 passed: the old tokens of the same account are ended (+7 more) |
| HB09 | PASS | offline test | 2 passed: the switch asks too if the bot had another account (+1 more) |
| HB10 | PASS | offline test | 1 passed: a schedule without its sign in waits once |
| HB11 | PASS | offline test | 1 passed: an expired token is refreshed once for many calls |
| HB12 | PASS | offline test | 7 passed: removing a member ends their sign in and their next call (+6 more) |
| HB13 | PASS | offline test | 19 passed: another account waits for a yes with both names (+18 more) |
| HB14 | PASS | offline test | 11 passed: a sent call is never sent again unless it was refused (+10 more) |
| HB15 | PASS | offline test | 18 passed: a service that names no account and more tools than an engine gets (+17 more) |
| HU01 | PASS | offline test | 108 passed: a server reads shorter texts (+107 more) |
| HU02 | PASS | offline test | 9 passed: what other programs have is listed (+8 more) |
| HU03 | PASS | offline test | 347 passed; 1 skipped: npm two checksums do not let another package in (+346 more) |
| HU04 | PASS | offline test | 18 passed: only the named variables (+17 more) |
| HU05 | PASS | offline test | 5 passed: a server leaves the programs out (+4 more) |
| HU06 | PASS | offline test | 18 passed: a website that is no service (+17 more) |
| HU07 | PASS | offline test | 15 passed: a skill from a zip to a changed one (+14 more) |
| HU08 | PASS | offline test | 23 passed: the file has no secret (+22 more) |
| HU09 | PASS | offline test | 20 passed: the schema of version 5 does not change (+19 more) |
| HM01 | PASS | offline test | 37 passed: on only two tools are listed and off tools cannot be called (+36 more) |
| HM02 | PASS | offline test | 34 passed: more calls than a program may make (+33 more) |
| HM03 | PASS | offline test | 5 passed: worker mcp lists two tools and runs a program without the key (+4 more) |
| HM04 | PASS | offline test | 6 passed: a missing right pauses the program like a sign in (+5 more) |
| HM05 | PASS | offline test | 38 passed: killed while a program goes on[before the claim-notes0-None] (+37 more) |
| HM06 | PASS | offline test | 13 passed: another account at a service it read from ends a waiting program (+12 more) |
| HM07 | PASS | offline test | 3 passed: a result with instructions stays data (+2 more) |
| HM08 | PASS | offline test | 1 passed: the table is the stored one and shows where code mode is worse |
| HM09 | PASS | offline test | 12 passed: the switch and the self test refuse (+11 more) |
| HF01 | PASS | offline test | 18 passed: it takes no part in other work[access] (+17 more) |
| HF02 | PASS | offline test | 13 passed: the usual model gets every second task until its cost is known (+12 more) |
| HF03 | PASS | offline test | 45 passed: nothing changes without a yes (+44 more) |
| HF04 | PASS | offline test | 15 passed: it stops by itself and says so (+14 more) |
| HF05 | PASS | offline test | 6 passed: a drop is told once (+5 more) |
| HF06 | PASS | offline test | 6 passed: counted and left out are all ended tasks (+5 more) |
| HK11 | PASS | offline test | 6 passed: a report is compared and does not change the task (+5 more) |
| HK12 | PASS | offline test | 67 passed: an unknown runner after a failure leaves it open[python scripts/check. (+66 more) |
| HK13 | PASS | offline test | 1 passed: the development statements keep their goals |
| HK14 | PASS | offline test | 7 passed: an engine without steps is never contradicted by missing ones (+6 more) |
| HK15 | PASS | offline test | 5 passed: the task shows what the log contradicts (+4 more) |
| HK16 | PASS | offline test | 1 passed: unprotected test files and check settings are named |
| HQ01 | PASS | offline test | 24 passed: every grouping adds up to what is stored[0] (+23 more) |
| HQ02 | PASS | offline test | 2 passed: what was not reported is said and jobs are counted (+1 more) |
| HQ03 | PASS | offline test | 2 passed: purposes and the day of the person (+1 more) |
| HQ04 | PASS | offline test | 6 passed: the range holds the true week in 80 of 100[steady] (+5 more) |
| HQ05 | PASS | offline test | 4 passed: fewer than five runs are not enough (+3 more) |
| HQ06 | PASS | offline test | 1 passed: what will not fit is said first with one thing to do |
| HQ07 | PASS | offline test | 1 passed: worker usage says the totals and the week |
| HQ08 | PASS | offline test | 2 passed: the page shows the days the list and the week (+1 more) |
| HG01 | PASS | offline test | 51 passed: a run that is stopped still gets its second picture (+50 more) |
| HG02 | PASS | offline test | 10 passed: a file that the person made with other capitals stays (+9 more) |
| HG03 | PASS | offline test | 1 passed: the persons git is untouched and nothing of theirs runs |
| HG04 | PASS | offline test | 1 passed: links and junctions are never followed |
| HG05 | PASS | offline test | 8 passed: a failed undo never loses work and never says nothing changed[undo-loc (+7 more) |
| HG06 | PASS | offline test | 19 passed: nothing is undone while a run works in the folder (+18 more) |
| HG07 | PASS | offline test | 4 passed: forget after an undo that was cut off leaves no byte (+3 more) |
| HG08 | PASS | offline test | 2 passed: undo shows then does and redo does it again (+1 more) |
| HG09 | PASS | offline test | 4 passed: a run goes on without a picture and the person is told (+3 more) |
| HG10 | PASS | offline test | 5 passed: a task can be undone and stays done (+4 more) |
| HG11 | PASS | offline test | 1 passed: old pictures go and the size is kept and off takes none |
| HG12 | PASS | offline test | 181 passed: held[bash-git push] (+180 more) |
| HG13 | PASS | offline test | 9 passed: a held command waits for a yes and runs once (+8 more) |
| HG15 | PASS | offline test | 1 passed: a process of a run does not speak for the person |
| HG14 | PASS | offline test | 4 passed: the page shows what changes and does what was seen (+3 more) |
| HI01 | PASS | real process | built wheel, installed: 8 passed: the wheel ships the starter skills and the built page (+7 more) |
| HC01 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since |
| HV01 | PASS | offline test | 1 passed: the same job is decided by the exact rule |
| HV02 | PASS | offline test | 7 passed: a one off job is worth a script once it has come back (+6 more) |
| HV03 | PASS | offline test | 8 passed: the simulation counts the runs since a try as the code does (+7 more) |
| HV04 | PASS | offline test | 1 passed: no saved work where it could not be trusted |
| HV05 | PASS | offline test | 6 passed: checks that pass before any work get no script (+5 more) |
| HV06 | PASS | offline test | 11 passed: code refuses what must not be saved[args0-key or password] (+10 more) |
| HV07 | PASS | offline test | 1 passed: nothing runs without the yes and nothing waits for it |
| HV08 | PASS | offline test | 3 passed: after the yes it runs with no model and uses no attempt (+2 more) |
| HV09 | PASS | offline test | 62 passed: code that the yes did not cover never runs[a module of a package impor (+61 more) |
| HV10 | PASS | offline test | 6 passed: a saved script is not judged by checks that pass already (+5 more) |
| HV11 | PASS | offline test | 7 passed: a script that passed is not said to have failed (+6 more) |
| HV12 | PASS | offline test | 2 passed: runs that were asked and saved nothing still give the commands (+1 more) |
| HV13 | PASS | offline test | 1 passed: the value of a named variable is stored nowhere |
| HV14 | PASS | offline test | 1 passed: a hosted server has no saved work |
| HV15 | PASS | offline test | 1 passed: forget takes the script with the job |
| HV16 | PASS | offline test | 1 passed: a month of a daily job |
| HV17 | PASS | offline test | 5 passed: a run cannot approve and saved work can be switched off (+4 more) |
| HV18 | PASS | offline test | 1 passed: the goal before the values is the same job |
| HV19 | PASS | offline test | 1 passed: a run of a script is no try of any model |
| HV20 | PASS | offline test | 2 passed: an approved skill runs by command and as a job (+1 more) |
| HV21 | PASS | offline test | 1 passed: saved lists switches and asks |
| HV22 | PASS | offline test | 1 passed: suspended skills are restored and expiry set by command |
| HV23 | PASS | offline test | 27 passed: a step that changes the shell gives no suggestion[Set-Location sub] (+26 more) |
| HV24 | PASS | offline test | 6 passed: a harmless read step does not stop a suggestion (+5 more) |
| HV25 | PASS | offline test | 9 passed: a person reads the script and lets it run[light] (+8 more) |
| HV26 | PASS | offline test | 6 passed: a piece not used for 90 days expires and can be made again (+5 more) |
| HV27 | PASS | offline test | 2 passed: where nothing is to be saved the prompt is as before[1] (+1 more) |
| HV28 | PASS | offline test | 1 passed: no engine of a person may take the name of a kind of run |
| HV29 | PASS | offline test | 3 passed: the list of 2000 one off tasks takes about a second (+2 more) |
| GC01 | PASS | offline test | 6 passed: without draft nothing is drafted (+5 more) |
| GC02 | PASS | offline test | 17 passed: an answer of another shape makes no task[Here are the checks.] (+16 more) |
| GC03 | PASS | offline test | 114 passed: a card that asks too much is refused and nothing runs[check0-not a pro (+113 more) |
| GC04 | PASS | offline test | 1 passed: without a work check the plain way is offered |
| GC05 | PASS | offline test | 55 passed; 1 skipped: without a terminal the card is shown and nothing runs (+54 more) |
| GC06 | PASS | offline test | 4 passed: checks that change a protected file start no engine[unlink()] (+3 more) |
| GC07 | PASS | offline test | 2 passed: after the yes the task is done by the frozen checks (+1 more) |
| GC08 | PASS | offline test | 2 passed: a process of a run cannot draft (+1 more) |
| GC09 | PASS | offline test | 3 passed: the drafting run is counted once (+2 more) |
| GC10 | PASS | offline test | 2 passed: a drafting run that wrote makes its card worthless (+1 more) |
