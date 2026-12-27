# Evidence for SPEC.md section 4

Made by `scripts/verify.py` on 2026-12-27T02:27:24+00:00 at 31a1977, on win32.

116 PASS, 1 FAIL, 4 NOT RUN.
A live record is the saved result of an earlier run, not a run made now.

| ID | Result | How shown | Evidence |
|---|---|---|---|
| HL01 | PASS | offline test | 6 passed: every wait in a long life has one wake (+5 more) |
| HL02 | PASS | real process | worker processes killed mid-run: 28 passed: random operations never break the rules[0] (+27 more) |
| HL03 | PASS | offline test | 2 passed: a missed wake fires once (+1 more) |
| HL04 | PASS | offline test | 20 passed: waiting for someone else is not going in circles[NEXT: 2 h waiting for (+19 more) |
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
| HA02 | PASS | offline test | 7 passed: no engine tool can approve or loosen (+6 more) |
| HA03 | PASS | offline test | 3 passed: full access waits for the person (+2 more) |
| HX01 | PASS | offline test | 2 passed: only the finding comes back (+1 more) |
| HX02 | PASS | offline test | 5 passed: a wrong quote goes back to the scout (+4 more) |
| HX03 | PASS | offline test | 5 passed: a finding goes stale when its file changes (+4 more) |
| HX04 | PASS | offline test | 2 passed: tools cannot approve and a cut keeps a loaded skill (+1 more) |
| HX05 | PASS | offline test | 7 passed: anthropic accepts the conversation after each rewind (+6 more) |
| HX06 | PASS | offline test | 2 passed: recall returns the original text to its owner only (+1 more) |
| HX07 | PASS | offline test | 1 passed: a known answer needs no search |
| HX08 | PASS | offline test | 2 passed: the table has the raw counts of every arm (+1 more) |
| HF10 | PASS | offline test | 3 passed: a false answer with a true quote is not shown as checked (+2 more) |
| HF11 | PASS | offline test | 14 passed; 1 skipped: a child of a child over the limit ends the tree (+13 more) |
| HE01 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_resume) |
| HE02 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: codex_resume; date from the Claude captures, Codex writes none) |
| HE03 | PASS | real process | a real child process: 2 passed: a plain command works as an engine (+1 more) |
| HE04 | PASS | real process | stand-in CLI processes: 13 passed: timeout kills the grandchild (+12 more) |
| HE05 | NOT RUN | fixture only | passed when run on 2026-12-25, no saved record (fixtures: claude_tools, codex_tools); 3 offline tests pass |
| HE06 | PASS | real process | stand-in CLI processes: 19 passed: every run ends with exactly one finish[replay-claude] (+18 more) |
| HE07 | PASS | real process | stand-in CLI processes: 6 passed: only the search models key is added for the tool server (+5 more) |
| HS01 | PASS | offline test | 3 passed: digest covers paths and exact bytes (+2 more) |
| HS02 | PASS | offline test | 1 passed: a skill from elsewhere starts as candidate whatever it claims |
| HS03 | PASS | offline test | 6 passed: failed proofs suspend a skill and wake who used it (+5 more) |
| HS04 | PASS | offline test | 1 passed: rollback skips versions that may not run |
| HS05 | PASS | offline test | 58 passed: placing leaves scripts out until allowed (+57 more) |
| HS06 | PASS | offline test | 9 passed: place and remove cleanly[claude-.claude] (+8 more) |
| HS07 | PASS | offline test | 4 passed: publisher counts are claims and never promote (+3 more) |
| HS08 | PASS | offline test | 10 passed: publish search and install through a folder (+9 more) |
| HR01 | PASS | offline test | 7 passed: only proofs count (+6 more) |
| HR02 | PASS | offline test | 9 passed: a named engine always wins (+8 more) |
| HR03 | PASS | offline test | 2 passed: why shows the counts that moved the choice (+1 more) |
| HO01 | PASS | offline test | 2 passed: needs run in order and the rest together (+1 more) |
| HO02 | PASS | real process | real git worktrees: 1 passed: two writers get their own worktrees and both are merged |
| HO03 | PASS | real process | real git merges: 24 passed: a repository inside the work is refused (+23 more) |
| HF14 | PASS | offline test | 1 passed: the asked agent does the same as without questions |
| HF15 | PASS | offline test | 1 passed: a reader has no tools and what it calls is refused |
| HF16 | PASS | offline test | 12 passed: a question on the page shows what was found and what was not said (+11 more) |
| HF17 | PASS | offline test | 7 passed: a planted fact is found in a session outside[claude] (+6 more) |
| HF18 | PASS | offline test | 1 passed: a stored finding answers and no model starts |
| HW01 | PASS | offline test | 16 passed: every wait on the person has a way out (+15 more) |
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
| HP01 | PASS | offline test | 14 passed: run once leaves the plan and remove ends it (+13 more) |
| HP02 | PASS | offline test | 9 passed: a paused schedule keeps one wake and starts nothing (+8 more) |
| HP03 | PASS | offline test | 5 passed: the history explains every time (+4 more) |
| HP04 | PASS | offline test | 13 passed: only a run of a schedule is offered change (+12 more) |
| HP05 | PASS | offline test | 1 passed: add and the list say first that nothing runs due work |
| HP06 | PASS | offline test | 1 passed: three failures for one reason are told once and it goes on |
| HP07 | PASS | offline test | 5 passed: an unanswered run is replaced and counts neither way (+4 more) |
| HP08 | PASS | offline test | 7 passed: a job runs once at each time with no engine and no tokens (+6 more) |
| HP09 | PASS | offline test | 5 passed: a job gets only the named variables and stores no value (+4 more) |
| HP10 | PASS | offline test | 3 passed: a changed script does not run until the person accepts it (+2 more) |
| HP11 | PASS | offline test | 2 passed: a failing job tells once for each reason (+1 more) |
| HP12 | PASS | offline test | 8 passed: runs that did the same get the exact job (+7 more) |
| HP13 | PASS | offline test | 1 passed: every kind of schedule is in the feed with its last result |
| HB01 | PASS | offline test | 1 passed: shared one sign in serves two members and names each |
| HB02 | PASS | offline test | 2 passed: per person each uses only their own (+1 more) |
| HB03 | PASS | offline test | 5 passed: a card then the stored call once (+4 more) |
| HB04 | PASS | offline test | 8 passed: anothers page and callback are refused (+7 more) |
| HB05 | PASS | offline test | 21 passed: private and odd addresses are refused hosted[http://notes.example/mcp] (+20 more) |
| HB06 | PASS | offline test | 8 passed: no secret leaves the vault (+7 more) |
| HB07 | PASS | offline test | 2 passed: results stay with the person and the chat (+1 more) |
| HB08 | PASS | offline test | 8 passed: a switch during a run (+7 more) |
| HB09 | PASS | offline test | 2 passed: to shared changes nothing until the admin has signed in (+1 more) |
| HB10 | PASS | offline test | 1 passed: a schedule without its sign in waits once |
| HB11 | PASS | offline test | 1 passed: an expired token is refreshed once for many calls |
| HB12 | PASS | offline test | 7 passed: a removed person (+6 more) |
| HB13 | PASS | offline test | 19 passed: a shared write waits for an admin (+18 more) |
| HB14 | PASS | offline test | 11 passed: killed around the send[before the mark-1-ok] (+10 more) |
| HB15 | PASS | offline test | 18 passed: a service that names no account and more tools than an engine gets (+17 more) |
| HU01 | PASS | offline test | 108 passed: a server reads shorter texts (+107 more) |
| HU02 | PASS | offline test | 9 passed: what other programs have is listed (+8 more) |
| HU03 | PASS | offline test | 347 passed; 1 skipped: npm the newest becomes one exact version (+346 more) |
| HU04 | PASS | offline test | 18 passed: every value is hidden until a person says otherwise (+17 more) |
| HU05 | PASS | offline test | 5 passed: a server leaves the programs out (+4 more) |
| HU06 | PASS | offline test | 18 passed: a website that is no service (+17 more) |
| HU07 | PASS | offline test | 15 passed: a skill for one bot (+14 more) |
| HU08 | PASS | offline test | 23 passed: the file has no secret (+22 more) |
| HU09 | PASS | offline test | 19 passed: a process killed in the middle changes nothing[CREATE TABLE calls 6] (+18 more) |
| HM01 | PASS | offline test | 37 passed: an import of the computer fails[os.path] (+36 more) |
| HM02 | PASS | offline test | 34 passed: a runaway program ends at a limit[while True: pass-TimeoutError] (+33 more) |
| HM03 | PASS | offline test | 5 passed: worker mcp lists two tools and runs a program without the key (+4 more) |
| HM04 | PASS | offline test | 6 passed: a missing right pauses the program like a sign in (+5 more) |
| HM05 | PASS | offline test | 38 passed: killed while a program goes on[before the claim-notes0-None] (+37 more) |
| HM06 | PASS | offline test | 13 passed: another account at a service it read from ends a waiting program (+12 more) |
| HM07 | PASS | offline test | 3 passed: a result with instructions stays data (+2 more) |
| HM08 | NOT RUN | - | no test names this ID |
| HM09 | PASS | offline test | 12 passed: the switch and the self test refuse (+11 more) |
| HF01 | PASS | offline test | 18 passed: it takes no part in other work[access] (+17 more) |
| HF02 | PASS | offline test | 13 passed: a bad model is stopped[0] (+12 more) |
| HF03 | PASS | offline test | 45 passed: nothing changes without a yes (+44 more) |
| HF04 | PASS | offline test | 15 passed: until the usual cost is known every failed try is a loss (+14 more) |
| HF05 | PASS | offline test | 6 passed: a fall from 90 to 45 is noticed within 4 weeks (+5 more) |
| HF06 | PASS | offline test | 6 passed: counted and left out are all ended tasks (+5 more) |
| HI01 | PASS | real process | built wheel, installed: 8 passed: the demo runs with no key and no network (+7 more) |
| HC01 | PASS | live record 2026-12-25 at 36ea58a + uncommitted | 1 live test(s) passed; source changed since |
