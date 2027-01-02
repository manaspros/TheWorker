# The harness: specification

One place to give work to any agent (Claude Code, Codex, a plain command, or the built-in loop), which
keeps going until code has proven the work is done.

Install: one command, no Docker, no database server. Use: `worker` in a terminal, or a chat page.
The paperwork app in this repository is a case study that uses the harness; the harness knows nothing
about paperwork.

## 1. Words

| Word | Meaning |
|---|---|
| Task | A goal, a workspace folder, a done contract, limits, and a status |
| Run | One attempt at a task by one engine |
| Engine | Something that can take a prompt and work: `native`, `claude`, `codex`, or a command |
| Done contract | The checks that code runs to decide whether a task is done. Fixed by the person |
| Wake | A stored time or event at which the harness continues a task by itself |
| Finding | The short answer to a search, with file, lines, exact quote and file hash |
| Skill | A folder with `SKILL.md`, pinned by digest, with a status earned on this machine |
| Reward | A pass or fail from a done contract, counted per engine and per skill |

## 2. Rules that always hold

- **R1 No silent stop.** A task that is waiting has exactly one pending wake. The database refuses
  anything else. Chats are not tasks and are exempt.
- **R2 Done is proven.** A task is `done` only with a passing proof made by code. A check that errors,
  times out or cannot run is a failure. An engine saying "done" is a request to run the checks.
  A proof is about this run: when work is done again, a file that an earlier run wrote counts only after
  this run has written it, also with the same content.
- **R3 The person owns the contract.** An engine cannot change a done contract, a protected file's
  recorded hash, an approval, a limit, or a skill's status.
- **R4 Approval is exact.** An approval covers one action with one exact payload, once, until it expires.
- **R5 Search does not linger.** Bulky search text is removed from the conversation when it is large
  enough to matter: by a scout that never brings it in, or by a rewind. The full text stays recallable
  from disk.
- **R6 A rewind loses nothing that was decided.** It works on whole call and result pairs. A person's
  messages, writes, approvals, loaded skills and errors from writes always stay. The full history stays in
  the ledger. Until the conversation reaches its limit, requests are the same as with no rewind at all.
- **R7 A finding's quotes are checked, its answer is not.** Code compares every quote to the file, and every
  place that shows the answer says that it is a model's reading. A finding whose file changed is marked stale
  and not presented as current.
- **R8 Reward comes from proofs.** Claims, self-grades and likes are never counted. Counts are shown
  with every recommendation.
- **R9 Skills and page text are data.** A signature says who, not whether it is safe. Changed bytes need
  a new approval. Scripts in a downloaded skill do not run by default.
- **R10 Limits are enforced in code**: attempts, runs without progress, time, tokens, money.
- **R11 Hosted is not local.** Hosted mode needs a login, separates people, and cannot run Claude Code,
  Codex or any command on the server. It never takes a claude.ai or ChatGPT login.
- **R12 Say what ran.** Every run records engine, version, model, exit status, usage. Unknown cost is
  shown as unknown, never as zero.
- **R13 to R15 Connections**: the right account or none, tokens stay in the harness, one request is one
  call. See `docs/CONNECTIONS.md`.
- **R16 and R17 Always on**: no engine without a reason, and an outage is a pause. See `docs/ALWAYS-ON.md`.
- **R18 An agent proposes a schedule, a person starts it,** and only a person changes what a job runs.
  See `docs/SCHEDULER.md`.
- **R19 No model without a need.** A job runs a command at its times and never calls a model. See `docs/SCHEDULER.md`.

## 3. Life of a task

```
waiting_wake -> running                       claimed: lease and fence taken in one transaction
running -> done                               a passing proof exists
running -> waiting_wake                       not done: next time is stored in the same transaction
running -> waiting_on                         person, approval, budget or event, plus a check-back wake
waiting_on -> waiting_wake                    the person answered, or the check-back time came
any open -> cancelled | failed | expired      person, or a limit the person set
```

New tasks start in `waiting_wake`, due now. `failed` is only set by a person or by an expiry rule the
person chose. Running out of attempts, progress or budget asks the person; it does not end the task.

Next time, in this order: what the engine proposed (clamped to the limits), then the back-off table
(5 min, 30 min, 2 h, next morning 09:00, then daily). Quiet hours move notifications, not work.

## 4. Acceptance tests

Test names contain the ID. "Live" tests use a real CLI or API and are run on purpose, not by default.

### Life cycle
- **HL01** The database refuses a waiting task without a pending wake, and refuses to retire a wake that a waiting task depends on.
- **HL02** A process killed at each stage of a run (before start, during, after the engine ends, before the status is stored): the next tick continues the task, and no two workers hold it at once.
- **HL03** A wake missed while the computer was off fires once, not once per missed interval.
- **HL04** Attempts, no progress and budget each stop the loop and ask the person, with a check-back time.
- **HL05** An engine may propose the next time; code clamps it to the limits.
- **HL06** Calendar rules keep local time across a daylight-saving change.
- **HL07** `worker autostart on` registers with the operating system, `status` sees it, `off` removes it.
- **HL08** The calendar feed is valid iCalendar, has one event per pending wake, and needs its secret link.

### Done
- **HD01** Engine says done, check fails: not done, next wake set, the failure text goes to the next run.
- **HD02** A check that errors or times out is a failure.
- **HD03** Editing a protected file (for example the tests), or a script that the check command itself
  runs and that was there before the first run, does not pass without the person's yes.
- **HD04** The same contract gives the same verdict for every engine.
- **HD05** With no contract, only the person can mark the task done.
- **HD06** The database refuses `done` without a passing proof of that task.
- **HD07** A repeat that does nothing is not proven by the last answer; the same answer written again is;
  a check about a state passes, and the history says that it passed before too.

### Approvals
- **HA01** An approval used twice, changed by one byte, expired, or taken from another task is refused.
- **HA02** No engine-facing tool can approve, change a contract, or raise a limit.
- **HA03** Full access needs a person's approval for that task.

### Context
- **HX01** After `find`, none of the text the search read is in the main conversation; the finding is.
- **HX02** A finding with a quote that is not in the file is refused.
- **HX03** A finding goes stale when its file changes, and is not reused as current.
- **HX04** A rewind never removes a write, a person's message, an approval or a loaded skill.
- **HX05** After a rewind every tool call has its result, and below the limit every request is byte for byte what it would be without rewind.
- **HX06** `recall` returns the original stored text.
- **HX07** A question already answered by a current finding is answered from the store, with no search.
- **HX08** The benchmark reports tokens and correct answers for each arm as raw counts, including where we lose.

### Findings and memory
- **HF07** The present value is in the returned text, within its 2,000 tokens, for at least 95% of the questions in month 1 that share
  a word with the record, and month 12 is not worse: the lower bound is above -3 points, over 600 questions. For other wordings and
  implied changes the counts are published. A notebook of facts was tried by the same questions, and did not pass
  (`bench/RESULTS-MEMORY.md`).
- **HF08** With 1,000,000 rows and the same token budget the search finds at most 2 points less than with 1,000, and the 95th percentile
  is under 250 ms. An empty store adds 0 bytes to a prompt, and so does a full one.
- **HF09** After a change that was written down with `worker remember`, the old value stands before the new one in 0 of 1,000 answers.
  Every hit carries its date.
- **HF10** A false answer with a true quote never appears as checked: not in a prompt, by `recall`, at the command line or on the page. A search hit whose source is deleted is gone.
- **HF11** Memory does not grow, and it has a limit. (a) Over 1,000 scripted runs with outputs of 1 MB,
  failures and tool calls, the private memory of TheWorker itself stays within 10%: the median of runs 950 to
  1,000 against runs 50 to 100. Programs and handles are back to the start. (b) A child of a child passes the
  limit: the whole tree is gone, files, events and usage are kept, a fresh run is started, and there is no
  endless loop. A program that ended for its memory is never a good run, whatever it said. If the checks
  pass all the same, the task is done and no fresh run follows: the proof decides (R2). Checks that passed
  before the first run do not count for this.
- **HF12** Forget a person, a project, a chat, a task, a connection or a note: a unique word planted in every text column and file of theirs
  is found nowhere in the home folder by a search that reads each format. The other rows are unchanged, and no done task is without a proof.
  Nothing behind a link is deleted. What forgotten work used stays as bare amounts, so every limit that goes on holds as before. A run that
  writes at the same moment loses no text. It goes by ids: another task with the same words stays byte for byte. It says that it is
  finished only when everything is done, and goes on by itself after a crash.
- **HF13** One module reads the record, and every query names an owner; a test forbids other SQL on it. Every way in gives one owner byte for
  byte the same with and without the rows of another. Questions about agents and their answers are not in it.

### Engines
- **HE01** Claude Code completes a task end to end (live).
- **HE02** Codex completes a task end to end (live).
- **HE03** A plain command works as an engine.
- **HE04** Cancel or timeout leaves no child process.
- **HE05** Claude Code and Codex each call `find` and `propose_next` through the harness's tools (live).
- **HE06** Every run ends with exactly one finish event, even if the process dies.
- **HE07** An engine run gets only the environment variables it needs; no unrelated secret is passed.

### Skills
- **HS01** One changed byte makes a skill unusable until approved again.
- **HS02** A downloaded skill starts as a candidate whatever it claims.
- **HS03** Failed proofs suspend a skill, and every open task that uses it is woken.
- **HS04** Rollback returns to the newest earlier version that is still allowed.
- **HS05** Scripts in a downloaded skill are off by default, and hidden instructions, binaries and outside paths are flagged.
- **HS06** An installed skill can be placed where Claude Code and Codex read skills, and removed cleanly.
- **HS07** `supported` always shows its counts, and publisher counts never promote a skill.
- **HS08** Publish, search and install work between two machines' homes through a plain folder or git index.
- **HS09** One page shows what is installed. A place is added only with its publisher's key mark, search covers what is installed and what places offer, and installing gives a candidate. A hostile index is refused or shown as text.
- **HS10** Before publishing, the person sees every file and the publisher name, and the yes is for those bytes. A key or a path of this computer stops it, with file and line, from the page and from the command.
- **HS11** Taking a version back reaches whoever reads the place, and needs a reason.
- **HS12** A newer version arrives as a candidate with its differences, and the one in use stays until a yes. An older one offered again is not an update, and changed bytes are refused.
- **HS13** Looking for updates by itself is off until switched on, happens once a day, and only tells.
- **HS14** Measuring says its cost first, starts only after a yes, stops at its limit, and judges runs with and without the skill by the same checks in copies. The person's folder is unchanged, a task that proves nothing is refused, and a model is left out only on a yes.
- **HS15** `helps`, `hurts`, `no difference seen` and `too few to say` follow the written rule.
- **HS16** Up to 20 skills every one is listed. Of more, those that fit the goal, with the others counted. A skill left out for a model is not offered to it.
- **HS17** A load of an unchanged placed copy by a run of this harness counts as a use.
- **HS18** A process of a run changes no skill, place or setting, and a hosted server has none of these changes on its page.

### Reward and routing
- **HR01** Only proofs change counts; an engine's claim does not.
- **HR02** A named engine is always used. `auto` keeps the default until the evidence rule is met.
- **HR03** `worker why` shows the counts behind a choice.

### Many agents
- **HO01** Subtasks with dependencies run in order; independent ones run at the same time.
- **HO02** Two engines working on one repository get separate worktrees.
- **HO03** Work is merged only after its proof passes, and never over uncommitted changes.

### Asking about another agent
- **HF14** Five questions with planted facts get five correct answers while B, the asked agent, works. B's session file before is a prefix of the file after, no question text is in it, B's rows, wake and events are those of a run without questions. Native: requests equal byte for byte.
- **HF15** The scripted reader or copy calls every tool it was shown, once; the test fails if one was not tried. All are refused; no file, no service request, no row of any table but `asks` differs.
- **HF16** Code, not the model, lists files that changed since B last touched them. "Checked" is only a quote that code finds in B's record at the named step, or in a file. An answer without one is headed "B did not say this in its record".
- **HF17** The same call gets a correct answer about a planted fact from Claude, Codex, native, command, and a Claude subagent file (made-up transcripts), and names the way: record, reader or copy.
- **HF18** A question that a stored record answers starts no model.

### Other names for the same thing
- **HF19** `recall`, `worker recall` and the Search page also look for the stored names of a thing, in one call and with no model. A hit by
  another name says which one; a hit by the name that was asked comes first when both fit equally. When little was found, the answer says
  that another name may help. Names that the asker gives with the question were built and measured, did not pass HF22 and were taken out.
- **HF20** Two names count as the same only after a person said so, in one folder. An agent can only propose a pair, and is told no more
  than that. The person sees all pairs and can take each back: that ends it in the whole folder, whichever bot it came through, and says
  where the two names still mean the same. A pair that the person refused is not proposed again there. The notice of a pair shows both
  names and the folder. A chain of names ends after 3 steps and 6 names, a circle too. Common words are refused as names, and characters
  that nobody sees or that turn the direction of the text.
- **HF21** A stored pair tells nobody that something exists outside of what they may read: what a run gets is byte for byte the same with and
  without pairs of another owner, another folder, a bot that others use, or a proposal.
- **HF22** By the rule in `bench/PROTOCOL-MEMORY-2.md`, fixed before the first run: with another name the search finds the present value at
  least 25 points more often when 50% of the pairs are stored. That share is assumed, not measured with real people. A part that does not
  pass is taken out. What pairs cost the name that was asked is measured by `bench/PROTOCOL-MEMORY-3.md`, also with false pairs of real
  services and whole sentences: less than 1 point worse. When texts have the name that was asked, every line that it finds without a pair is still
  shown with one, and the other name gets the room that is left.

### A memory that anybody can swap
- **HF23** A memory is one class behind a written contract. The checks of the contract pass for the words and for the example in the docs,
  and find each of a set of broken memories. `worker memory` says which one is used, `check` tries one with made-up texts, and `use` changes to it:
  only by a person at a terminal, after the check and after they were told who else gets the texts. All texts are given to it anew, and what the old
  one had is deleted. The yes is for its name, its version, who else gets the texts, and its options, of which only a hash is stored. If one of
  them is another one later, the memory gets no text and no question, nothing is changed, and a search says what is different and how to agree
  again. Of two changes at once one waits for the other or is told so, and config.toml and the database name the same memory in the end. A change
  that was cut off leaves no folder that nobody deletes. `use words` works also when a setting is wrong, and makes a comment of what is no setting. Only a config.toml that cannot be read, or
  has `[memory]` in another form, has to be changed by hand first, and it says what.
- **HF24** A memory that lies, fails, hangs or cannot be loaded breaks nothing. A number of a text that the asker may not read, or that is unknown or
  deleted, shows nothing; every shown text is read from our own database. One that hangs costs one thread and a limited time. `recall` says which
  memory did not answer and how to go back. Nothing is called forgotten while the memory still says that it has it, or while a call of an old
  memory still runs in any program, as that could write the texts again: its folder is deleted after that. It does not hold up the new one.
  After a change to another memory, also by another program or after a call that hung, the old one is given nothing more, except by an `add` that
  runs already, and the new one gets every text. Keys are taken out of texts and questions. A log has the kind of an error and not its words.
- **HF25** Older texts count less and are not lost. The only text that answers is found however old it is. The date does
  not decide what a match is. With age up to 2,000 of the best matches are put in order and counted, and without it 300, so "more match" can
  be a larger number. What is shown stays the newest first among the good matches. When later talk repeats the same words more often than fits, an old answer is
  still shown, with every memory and with stored names, and newer texts have more of the room. `half_life_days = 0` switches all of it off,
  and that is how it comes: what is on by itself is what the one test run of `bench/PROTOCOL-MEMORY-4.md` allows, for age and for neighbouring words.
- **HF26** `worker remember TEXT --replaces NOTE`: the old note stays findable behind everything that is not replaced, and says when and by which
  note. Only an own note about the same folder can be replaced, and only once. When the new note is forgotten, the old one counts again.
- **HF27** With `use = "words"`, age off and neighbouring words off, every answer of a made-up year is byte for byte the one from before
  the memory could be swapped: for the person, for a run and in another folder, with 400 and 2,000 tokens, with and without stored names.

### Web
- **HW01** A person can chat, see the answer arrive, turn a chat into a task, approve, and see the next wake.
- **HW02** Hosted: no login, no data. One person cannot read, stream or change another's work.
- **HW03** Hosted: command, Claude Code and Codex engines are refused.
- **HW04** Local: requests from another site or host name are refused.
- **HW05** Usable at phone width, by keyboard, with readable contrast.

### Always on
- **HT01** An idle hour, and a look that finds no change, make no model call. A stretch of such looks adds one event to the history, however long it is, and no other row.
- **HT02** A change during a run, or before a run that failed, is found by the next look.
- **HT03** A look that fails counts as neither changed nor unchanged; the person is told once after an hour.
- **HT04** Checks that now pass finish a waiting task without an engine; checks that always passed do not.
- **HT05** A provider down for three hours: no attempt is used, no schedule stops, one task at a time tries, and work goes on within 15 minutes of its return.
- **HT06** No credit or a bad key tells the person at once; `auto` may use another engine, a named engine waits.
- **HT07** A day's cap stops timed work at its share, leaves the rest for the person, and counts unknown use as an assumption that is shown.
- **HT08** On the simulated days: calm, no missed event and at most 5% needless runs; rough, nothing missed that ended after the provider was back, and no task lost.

### Scheduler
- **HP01** `worker schedule` adds, lists, shows, edits, pauses, resumes, runs, previews and removes, and each answer names the exact next times and zone.
- **HP02** A paused schedule keeps one wake, starts nothing, and resumes at the right time; an edit keeps the history.
- **HP03** The history explains every time that was due: looked, started, skipped and why, proven or not, and what it used.
- **HP04** An agent's proposal starts nothing until the person says yes to exactly what was shown; it never has more access or higher limits than its run, and at most 3 are open.
- **HP05** With nothing running due work, `add` and the list say so first.
- **HP06** Three failures in a row for one reason are told once, and the schedule goes on.
- **HP07** A schedule that nobody answers keeps running: the next occurrence replaces one that only waits for a judgement, which counts neither as proven nor as failed, and its result can still be read.
- **HP08** A job runs its command at its times with no model call and no tokens; exit code and checks are its proof, and the history shows its output without keys.
- **HP09** A job gets none of the person's keys except those named with `--env`, whose values are stored and printed nowhere; its time limit ends everything it started.
- **HP10** A script that changed since the person accepted it does not run: the job waits and asks.
- **HP11** A job that fails tells once for each reason, or starts one agent task if the person chose that, under the schedule's limits; that task cannot change the job.
- **HP12** `suggest` finds an agent schedule whose last five proven runs did the same, names the exact job, calls no model, and suggests nothing for runs that differ.
- **HP13** Every kind of schedule is in the calendar feed with its times and last result.
- **HP14** The first three runs of a job that replaced an agent schedule are compared by code with the files that the agent's proven runs left and exit code 0; the history and one notice say match, differ (which files) or cannot be compared, and the job is not stopped or changed.

### Bots and connections (against a stand-in sign-in server and MCP server)
- **HB01** Shared: an admin signs in once; two members' calls use that one sign-in, and the record names each actor.
- **HB02** Per person: each person's call carries only their own token; no tool argument can choose the account.
- **HB03** A person without a sign-in gets a card; after signing in, the stored call runs once, also when the callback loads twice or the server restarts in between.
- **HB04** Another person's sign-in page or callback is refused, and nothing is stored.
- **HB05** A token is sent only to its own server; private addresses are refused in hosted mode, also after a redirect.
- **HB06** No token or client secret in the database file, logs, events, engine arguments or environment, results or page.
- **HB07** What one person's sign-in fetched cannot be reached by another person through find, recall, chats or tasks.
- **HB08** Changing the setting in the middle of a run: the next call is refused, the task starts fresh, waiting calls end, and the old sign-in is revoked and deleted.
- **HB09** Per person to shared, abandoned half way: nothing has changed.
- **HB10** A scheduled task whose sign-in was revoked waits with one wake and one notice, and uses nobody else's.
- **HB11** Many calls on an expired token cause one refresh.
- **HB12** Removing a person: their next call fails, their sign-ins are gone, their schedules stop with a reason.
- **HB13** A shared write waits for an admin, a personal write for the actor, with the exact arguments; a changed tool is off.
- **HB14** A write whose answer was lost is not sent again.
- **HB15** The whole pop-up story works in a browser, on a phone width too, and with the CLI.

### Setting up a bot
- **HU01** Each form of paste gives the right candidates, and a broken one a useful sentence.
- **HU02** Reading and bringing in start nothing, contact nobody, change no file, and give no secret value to the page.
- **HU03** A program runs only as approved: any changed part stops it until a new yes.
- **HU04** A program gets only the named variables, and it and its children end with the run.
- **HU05** No program service in hosted mode, by any way in.
- **HU06** A failed test names the reason and the next step, and a repaired one passes.
- **HU07** A skill is on for one bot and not for another, and a changed skill waits.
- **HU08** A bot file has no secret, and opening it runs nothing.
- **HU09** Data of version 5 opens in the new version with everything kept, and a failed step changes nothing.

### Code mode (off until an admin turns it on for a bot)
- **HM01** A program can reach nothing but the bot's tools that are on: files, network, variables, processes and imports fail.
- **HM02** Endless loops, much memory, much output and many calls end at their limit, and the harness goes on.
- **HM03** Each call from a program has the same checks and record as a direct call.
- **HM04** "Ask first" stops the program, one yes makes one call, and no earlier call is repeated.
- **HM05** A crash at any point never makes a call twice and never continues a program twice.
- **HM06** No, expiry, a tool switched off and a changed account end a waiting program.
- **HM07** Results that contain instructions or code are handled as data.
- **HM08** The benchmark table, also where code mode is worse.
- **HM09** Code mode does not run on a hosted server, by any way in.

### A cheaper model first
These run on scripted models and simulated days. They test our rule, not a real model.
- **HF01** Trying a cheaper model first is refused for every task with a connection, full access, or a check that is not a command or a file; one planted task of each kind. After a failed try nothing of the person's folder is reset.
- **HF02** 2,000 simulated years of 100 tasks: a bad model (half the price, 30%) is stopped in at least 95%; a good one (a third, 70%) in at most 1%, and it costs less than staying in at least 95%; both also when no cost of the usual model was known before. The same model under a second name and at the same price is never suggested.
- **HF03** Nothing changes without a yes that names engine, address, model, class and folder; any change of these asks again; a yes from a run or job is refused; a run answered by another model is not counted.
- **HF04** The loss limit is passed by at most one run, also when the process is killed in the middle of one: that run counts. Unknown cost: only a limit in tokens or tries is accepted.
- **HF05** At 10 first tries a week, a fall from 90% to 45% is noticed within 4 weeks in at least 90 of 100 seeds; with no fall, at most 3 of 100 years. Below 10 first tries in 4 weeks it says that it cannot tell.
- **HF06** Planted set with one task of each reason: counted and left out together are all finished tasks; first failures, unknown cost and the cost of failed tries are shown.

### Reports against the log
- **HK11** What a run's closing text says was done is compared with its log, and each statement is shown, contradicted or not shown; it never changes whether the task is done.
- **HK12** Plans, questions, conditions, negations, quotes of others and advice are read as no claim; `contradicted` only for a sentence that says nothing beside the claim, and only with nothing later in the log that could have made it true.
- **HK13** On invented labelled statements, `contradicted` is right at least 95 times in 100 and at least 70 in 100 claims are found; the held-out part is run once and its numbers are in `docs/REPORTS.md`.
- **HK14** A cut output, a hidden exit code or an engine without steps leads to not shown with that reason, never to contradicted.
- **HK15** It is under the result on the page and in `worker show`, quiet when all is shown; a notice mentions only a contradiction; the next run gets it as data; `forget` takes it.
- **HK16** A run that changed test files or settings of checks that are not protected is named.

### Usage
- **HQ01** Grouped in any way, tokens, known money and runs that did not report add up to what is stored: nothing twice, nothing left out.
- **HQ02** What an engine did not report is counted as not reported, never as 0, and jobs are shown as 0 with their count.
- **HQ03** Each run has a purpose, and days start at midnight in the person's time zone.
- **HQ04** On made-up histories the range for a week holds the true value in at least 80 of 100 weeks.
- **HQ05** A schedule with fewer than 5 finished runs says not enough yet.
- **HQ06** What will not fit a cap is said first, with the schedule that uses most and one thing to do; a provider's limit is named only when an engine reported it.
- **HQ07** `worker usage` shows the total, the days and the week, also as JSON.
- **HQ08** The Usage page shows a bar for each day, the list and the week, on a desktop and a phone.

### Desktop app
A table and not a list, on purpose: `scripts/verify.py` counts the IDs of a list, and only pytest can show it one. These need Node, a real
window and, for HK01 and HK06, two setup files that take minutes and 5 GB to build and write into Windows. The unit tests alone would give
a PASS for what they do not show. So they run by hand, `npm test`, `npm run e2e` and `npm run test:installer` in `desktop/`. HK02 to HK04
and HK07 to HK10 are in `docs/DESKTOP.md`, with what is not shown yet.

| ID | What the tests show |
|---|---|
| HK01 | The setup file installs without an administrator, only into an empty folder or its own. With a PATH without Python, Node, uv and git and with new empty folders the page works and a task runs. Not a clean computer. |
| HK05 | The page of a server, also a hostile one, has no bridge, no way to a port of this computer, and a storage of its own. A bad certificate is refused. |
| HK06 | An update without a right proof is refused. A right one waits for the running task, also while the harness is just starting, keeps the data and copies the database when its form changes. A swap that fails leaves the old version. |

### Undo, and commands that wait
What a run changed in its folder can be put back, and a command that cannot be undone waits for the person (`docs/UNDO.md`).
What the pictures cost is measured by `bench/undo_cost.py` and written there; no test holds a time.

- **HG01** After seeded damage (deleted, overwritten, renamed, emptied and new files; binary, CRLF, unicode names, read-only files, long paths, a tracked and an untracked file) every covered file is byte for byte back, also when the run was stopped. Ignored files and files that may hold keys are in no picture. What could not be read is never removed or replaced, and neither is a folder that was there.
- **HG02** Nothing that the person changed afterwards is lost: it is listed and left alone unless they ask for it, a folder that changed after the preview is not touched, and a save while undo works is not lost.
- **HG03** The person's `.git` is byte for byte the same before and after pictures, and none of their hooks, filters or fsmonitor runs.
- **HG04** Nothing outside the folder is read or written through a link or a junction.
- **HG05** A crash at every step of an undo leaves the folder either as before or as after, never mixed without the person being told.
- **HG06** A run cannot undo, and nothing is undone while a run works in the folder.
- **HG07** `worker forget` of a task, chat or folder leaves no byte of its pictures.
- **HG08** An undo can be undone byte for byte, and done again.
- **HG09** A folder over the limits has no picture: the run goes on, and the person is told in the task and at `worker undo`. Repositories inside are named as not covered.
- **HG10** Runs of tasks, chats and jobs can be undone, a run that may not write takes no picture, a done task stays done, and commits stay and are named.
- **HG11** Pictures older than the limit or over the size go, oldest first, and `off` takes none.
- **HG12** A table of at least 60 command lines gives the wanted answer: held or not, also inside `&&`, `;`, `bash -c`, PowerShell, `env` and full paths, with no alarm for `git push --dry-run`, a search for the words or a commit message that holds them.
- **HG13** A yes is for one exact command, once; the task is not done while one waits or an allowed one has not run; a no is not asked again; the off switches work; Claude Code and the built-in engine ask before they run a command.
- **HG15** A process of a run cannot say that a task is done, accept changed protected files or raise a limit, by command or by a page that it served itself.
- **HG14** The page shows the same preview, changes only what the person confirmed, and a hosted server has no undo.

### Install and case study
- **HI01** The built wheel installs in a clean environment, and `worker demo` runs with no key and no network.
- **HC01** The paperwork agent runs as a task: the harness wakes it, waits with it, and accepts only the office's signed receipt.

### Saved work
- **HV01** The same job is an occurrence of the same schedule, or a one-off task whose goal (case and white space ignored), folder and checks are the same and that has no bot. Nothing is matched by likeness.
- **HV02** The rule answers `make`, `not yet` or `no` from numbers alone, each with a reason in words: a schedule is asked from its first run on, a one-off job once it has come back once and then after longer waits; both give up.
- **HV03** The simulation counts as the code does, has jobs that are done once, and compares with never saving, saving at once and saving at once with the same limit; the published numbers are those of the code.
- **HV04** A job with only a person's check, read-only or full access, or a bot or connection gets no saved work.
- **HV05** The tool `save_script` and its words reach a run only when the rule says that saving pays. Checks that passed before the work get no script; a job seen once leaves no row.
- **HV06** A script of another kind or too large, with a key, a shell, a value where a name belongs or the full path of the folder is not stored. The card shows every file that runs with its text and digest; a yes takes at least 12 characters of the digest and holds only for the files as they are then.
- **HV07** Without a yes no script runs, and no task waits for the yes.
- **HV08** After the yes the script does the next time with 0 tokens, a cost of 0, no attempt used and no reward for any engine.
- **HV09** Nothing runs that the yes did not cover: the local imports of a script and a program of the folder are pinned with it, and a changed one, or a new one that would now be loaded, stops it. What cannot be told from the text, leads out of the folder or may act outside is not eligible, with the reason shown. A Python script is watched while it runs, and every step is hashed right before it starts.
- **HV10** A script that fails its checks hands the same task to the usual engine, which is told the output as data; a file of an earlier run proves nothing; two failures in a row suspend it. A script is skipped, and stays, where the checks passed before the work.
- **HV11** A script is started at most once for each occurrence, also when the process ends between the start and the end. One that exits with an error, is stopped or does not pass has failed, whatever the checks say, and the engine that goes on is told it may already have acted outside.
- **HV12** When the last proven runs ran the same commands, code makes the piece with no model.
- **HV13** The value of a named variable is in no stored file and nowhere in the database.
- **HV14** A hosted server has no saved work.
- **HV15** `forget` removes a job's rows and the files of its scripts.
- **HV16** Of 30 days of a daily job whose script passes and gets its yes after the second day, 2 are done by a model.
- **HV17** A process of a run cannot approve, restore, set an expiry, stop or start saved work, or switch off the question; off, on, no and "without asking" do what they say.
- **HV18** `--input` fills the goal, and the text before the values is the job.
- **HV19** A run of a script is no try of any model.
- **HV20** `worker skills run` and `schedule add --skill` run an approved skill's command, and no other.
- **HV21** `worker saved` lists, switches off and on, and only a person at a terminal switches the question off.
- **HV22** A suspended skill is restored and an expiry set by command.
- **HV23** `suggest` keeps the backslashes of a Windows path, and never shortens a step that is not one plain command.
- **HV24** A step that only looks, or a to-do note, does not stop a suggestion; one that may change something still counts.
- **HV25** The page shows what waits with its files, command and checks, takes the yes for those bytes, and restores and expires skills.
- **HV26** A piece that was not used for 90 days expires, and the same script can be saved again with a new yes. A schedule whose times are that far apart is not asked.
- **HV27** Where nothing is to be saved, the prompt is byte for byte as without saved work.
- **HV28** An engine of the person cannot be named `job` or `saved`.
- **HV29** `worker saved` takes a time that grows with the number of tasks and no faster, and does not say of a stopped script that it runs.

### Goal cards
`worker do "<request>" --draft` lets the task's engine propose the checks, and the person says yes to them. Only scripted engines show this:
how good the cards of real models are is not measured.

- **GC01** With `--draft` one read-only run is given the request; without it nothing is drafted. It takes no checks of its own and no schedule.
- **GC02** Only JSON of exactly the asked shape is a card; one code fence around all of it is allowed. No word of the model is printed uncleaned.
- **GC03** A drafted command has one of the shapes of the guide, with only the options listed there; any other refuses the card with the reason, as do a program that is not there, a script that is not the project's own, a word, path or glob that leads outside the folder, and a glob that matches nothing. Nothing of a refused card runs.
- **GC04** A card with no work check makes no task: the person is told that only they can judge, and how to ask the plain way.
- **GC05** The card is short enough to be read whole, every entry numbered and its words in quotes, with every line of package.json that a command runs. A long text or a character that shows as nothing refuses it. Nothing it names runs before a yes at a terminal; without one no task is made and the exit code says it needs you.
- **GC06** After the yes the checks run before any engine work. A work check that passes already, a keep check that fails, or a check that changes a protected file stops it, is named, and no engine starts.
- **GC07** The task keeps the card's checks and protected files in its contract, and what only the person can judge is one person check.
- **GC08** A process of a run drafts nothing, and neither does anybody but the person at this computer.
- **GC09** The drafting run is counted once in the usage, respects the caps for a day and does not start while work is paused.
- **GC10** A drafting run that fails, or during which the folder changed, gives no card.

## 5. Not claimed

Others already run several agents from one place, prune context, schedule agents and sign skills. We do
not say "first" or "only". `docs/research/harness-landscape.md` lists who does what.
