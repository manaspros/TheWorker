<picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/hero-dark.svg"><img alt="TheWorker. Give a job to an agent and get it back proven." src="./docs/readme/hero-light.svg" width="100%"></picture>

<p align="center">
  <a href="#install"><b>Install</b></a> &nbsp;·&nbsp;
  <a href="harness/docs/GUIDE.md">Guide</a> &nbsp;·&nbsp;
  <a href="harness/SPEC.md">Specification</a> &nbsp;·&nbsp;
  <a href="harness/docs/ARCHITECTURE.md">Architecture</a> &nbsp;·&nbsp;
  <a href="harness/docs/evidence/verify.md">Test evidence</a> &nbsp;·&nbsp;
  <a href="docs/case-studies/paperwork-app.md">Case study</a>
</p>

TheWorker is an agent harness for your own computer. You use it from the `worker` command, a web chat or a desktop
app. It gives work to Claude Code, Codex, a model of your own or any command, and one set of checks judges them all.

<picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/loop-dark.svg"><img alt="How a task runs: you give a goal and checks, an engine works, your checks decide." src="./docs/readme/loop-light.svg" width="100%"></picture>

### Install

You need [uv](https://docs.astral.sh/uv/) and a copy of this repository. The package is not published.

```powershell
uv tool install ./harness   # from the repository folder
worker init                 # writes config.toml, adds starter skills
worker demo                 # a scripted story: no key, no network
worker engines              # what can do real work here
```

Then, in your project folder, with Claude Code or Codex installed and signed in:

```powershell
worker do "make the tests pass" --check "python -m pytest -q" --protect "tests/*" --write
worker up                   # the web chat, and everything that is due
```

If `worker` is not found, run `uv tool update-shell` and open a new terminal.

### What it does

<p align="center">
<a href="harness/docs/GUIDE.md#choose-what-proves-it"><picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/card-proof-dark.svg"><img alt="Proof. Done means that your checks passed. An agent that says it is done only makes the checks run: a command, a file, a web address, a signed receipt or your own word. A check that breaks counts as failed. Tests and check scripts can be locked." src="./docs/readme/card-proof-light.svg" width="49%"></picture></a>
<a href="harness/docs/ALWAYS-ON.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/card-always-on-dark.svg"><img alt="Always on. It wakes when there is work. Code watches files, addresses and commands without a model. When a provider is down it pauses, and it goes on by itself later. Each day can have a cap. Needless runs on a simulated day: 106 → 10." src="./docs/readme/card-always-on-light.svg" width="49%"></picture></a>
</p>
<p align="center">
<a href="harness/docs/SCHEDULER.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/card-schedules-dark.svg"><img alt="Schedules. The same command needs no model. A job runs a plain command at its times, proves it with the exit code and tells you when it fails. An agent can propose a schedule. Only you can start one. A job uses 0 tokens." src="./docs/readme/card-schedules-light.svg" width="49%"></picture></a>
<a href="harness/bench/README.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/card-rewind-dark.svg"><img alt="Rewind. Long conversations make their own room. Near the limit, old search results leave the conversation and the lines that were used stay. What was said, decided or changed is kept word for word. Right answers of 58: 44, a summary 31." src="./docs/readme/card-rewind-light.svg" width="49%"></picture></a>
</p>
<p align="center">
<a href="harness/docs/GUIDE.md#skills"><picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/card-skills-dark.svg"><img alt="Skills. A skill earns its record on your computer. You approve the exact bytes, and one changed byte asks again. Tasks that passed or failed with a skill are counted, and one that keeps failing is suspended. Share them through a folder, signed." src="./docs/readme/card-skills-light.svg" width="49%"></picture></a>
<a href="harness/docs/CONNECTIONS.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/card-bots-dark.svg"><img alt="Bots for a team. The right account, or none. Give a bot services over MCP and skills on one page. A sign-in is shared by the team, or each person uses their own from a pop-up. A write can wait for a yes. Paste what you were given, and it is read." src="./docs/readme/card-bots-light.svg" width="49%"></picture></a>
</p>
<p align="center">
<a href="harness/docs/CODE-MODE.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/card-code-mode-dark.svg"><img alt="Code mode. One small program, many calls. The model writes a short program that calls the bot&#x27;s tools in a closed sandbox, so long results never enter the conversation. Off until an admin turns it on. Input tokens, estimated: 27,389 → 3,894." src="./docs/readme/card-code-mode-light.svg" width="49%"></picture></a>
<a href="harness/desktop/README.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/card-desktop-dark.svg"><img alt="Desktop app, a trial. Work goes on with the window closed. An Electron app for Windows that brings its own Python, finds Claude Code and Codex, and starts with a first task. It sits beside the clock, where you can stop everything. You build it yourself for now." src="./docs/readme/card-desktop-light.svg" width="49%"></picture></a>
</p>

<sub>The measured numbers: needless runs are from a [simulated day](harness/bench/DAY.md) with a scripted model. The answers
of Rewind are from [round 4 of the benchmark](harness/bench/README.md) with a real model and a limit set very low; keeping
everything had 56 of 58. The tokens of code mode are [estimates](harness/docs/CODE-MODE.md#from-the-benchmark-hm08) for filtering
400 rows with 59 tools. One short call with 4 tools costs more with code mode than without.</sub>

### What it changes

<picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/impact-dark.svg"><img alt="What it saves, on simulated days and jobs or as estimates: needless wake-ups of a model 106 to 10, 16 times fewer tokens for a steady schedule with a saved script, 27,389 to 3,894 input tokens with code mode, and no tokens for a plain command on a schedule." src="./docs/readme/impact-light.svg" width="100%"></picture>

<sub>From a [simulated day](harness/bench/DAY.md) with a scripted model, [simulated jobs](harness/bench/RESULTS-SAVED.md)
and [estimates](harness/docs/CODE-MODE.md#from-the-benchmark-hm08). None of it is from daily use.</sub>

#### What we learned, and what we built from it

Ordered by our own judgement of how much each one changes cost or trust.

| | What we learned | What showed it | What we built |
|---|---|---|---|
| 1 | **"Done" has to be proved by code, and by this run** | A file left by an earlier run, or a check that already passed, could count as done | Old results [do not count](harness/docs/GUIDE.md#choose-what-proves-it), and a changed check script waits for your yes |
| 2 | **Someone trying to break the work finds what the builder's tests miss** | In one [review](harness/docs/evidence/review-3.md), 29 protections were taken out one at a time. The tests noticed 10 | Risky parts get a second agent that writes a failing test for each fault, and those tests stay |
| 3 | **Do not wake a model to find out there is nothing to do** | [Simulated day](harness/bench/DAY.md), calm: 106 of 158 runs had nothing to do, then 10 of 63. Input went from 597,772 to 352,724 tokens. The goal of 5% is not met | Code does the looking. An outage uses up no attempts. Caps for a day |
| 4 | **A repeated job should end up with no model** | [Simulated jobs](harness/bench/RESULTS-SAVED.md): a steady schedule used 2,954,967 tokens, and 184,198 with a saved script | Jobs and saved scripts run as code. If one fails its checks, the agent takes over |
| 5 | **List what is allowed, not what is forbidden** | A review got a drafted check past the list of forbidden commands, for example with `git diff --output` | [Drafted checks](harness/docs/GUIDE.md#let-the-harness-draft-the-checks) may only take known shapes, and nothing runs before your yes |
| 6 | **Fewer tokens is not the same as lower cost** | [78% fewer input tokens cost the same](harness/bench/RESULTS-3.md), as the removed text had been read from the cache. [Clearing old results cost 75% more](harness/bench/RESULTS.md). At 1/40 of the price for cached text | Nothing is removed until a conversation nears its limit. Tools and system text stay the same within it |
| 7 | **Keep the main agent small by never giving it the bulk** | In the simulated day, before the watches, about 85% of the input was system text and tools, sent again by each short run. What this design saves is not measured | Code directs the work, no model does. A task that splits starts afresh when its parts end, with at most 1,000 characters of each answer and 6,000 in all. Drafting checks is a run of its own |
| 8 | **Installing a service can run its code before any yes** | [A review](harness/docs/evidence/review-5.md) found ways for a package to act before approval | [Nothing of a package is fetched before your yes](harness/docs/BOT-SETUP.md), which covers the command, version and checksum |
| 9 | **Deleting and undoing are easy ways to destroy work** | A delete could be led outside its folder through a folder link | It follows no link. [Undo](harness/docs/UNDO.md) leaves what you changed after the run |
| 10 | **Saving tokens can quietly cost missed work** | Once old results stopped counting, 20 of 71 runs of the [simulated day](harness/bench/DAY.md) were needless and 2 events were missed, until that was repaired | A test fails when the published numbers are not those of the code as it is |
| 11 | **Test the clever version against the plain one** | A [notebook of extracted facts](harness/bench/RESULTS-MEMORY.md) won 3.8 points where 5 were needed. [Counting old texts less](harness/bench/RESULTS-MEMORY-4.md) failed 2 of 18 checks for harm. Both on made-up messages | The notebook was removed. Age is a setting, off by default |
| 12 | **Long results should not pass through the model** | [Code mode](harness/docs/CODE-MODE.md#from-the-benchmark-hm08), estimated: 27,389 input tokens became 3,894. One short call with 4 tools costs more | A short program calls the tools in a sandbox. Off until an admin turns it on |

### How it looks

<table>
<tr>
<td width="50%" valign="top"><a href="harness/docs/screens/65-new-dense-dark-1280.png"><img src="harness/docs/screens/65-new-dense-dark-1280.png" alt="The web page asks what should get done, with one task that needs a person and one that waits"></a><br><sub>The web page. One task needs you, one waits for its next time.</sub></td>
<td width="50%" valign="top"><a href="harness/desktop/report/pictures/5-result.png"><img src="harness/desktop/report/pictures/5-result.png" alt="The desktop app shows a checked result and offers to repeat it each day"></a><br><sub>The desktop app after its first task, from a test with invented files.</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><a href="harness/docs/screens/108-package-before-the-yes-desktop-dark.png"><img src="harness/docs/screens/108-package-before-the-yes-desktop-dark.png" alt="A bot page shows the exact command, version and checksum of a service before it is approved"></a><br><sub>A new service for a bot. Nothing is downloaded before your yes.</sub></td>
<td width="50%" valign="top"><a href="harness/desktop/report/pictures/1-first.png"><img src="harness/desktop/report/pictures/1-first.png" alt="The first screen of the desktop app, with a first task ready to start"></a><br><sub>The first screen of the desktop app. Enter starts the task.</sub></td>
</tr>
</table>

### Everything in it

#### Tasks and proof

| | |
|---|---|
| **Checks you choose** | A command, a file with a text in it, a web address, a receipt signed with a key, or your own word |
| **Drafted checks** | `worker do "the request" --draft` has a model [propose the checks](harness/docs/GUIDE.md#let-the-harness-draft-the-checks). You read the card and say yes; nothing it wrote runs before that. Drafted checks can be wrong or too weak, and so far only scripted models have drafted one |
| **Locked files** | `--protect "tests/*"` stops the task if the agent changes them. Known files that can steer a check, such as `conftest.py`, ask for your yes |
| **What the report says** | What an agent says it did, such as "all tests pass", is [compared with the log](harness/docs/REPORTS.md). Code only, English only. On three sets of invented statements, each run once, "contradicted" was right 16 of 16, 17 of 18 (below the goal of 95%) and 22 of 23 times |
| **No old results** | A file from an earlier run does not prove the next one. A check that had passed before the work is shown as "Done, but not checked" |
| **Questions** | An agent can ask you, and the task goes on when you answer |
| **Limits** | 12 attempts, 3 runs without progress and 30 minutes for each run, unless you change them. Tokens and money too, where the engine reports them |
| **Memory of a run** | An engine that uses too much memory is stopped with all it started. The work is kept and a new run goes on. After two in a row it asks you |
| **Many agents** | Subtasks run in order or at the same time, each in a git worktree of its own. Work is merged only after its proof passed |
| **Undo** | `worker undo` puts back what a run changed in its folder, and shows the list first. What you changed since is left alone. Files that git ignores are not covered ([what is](harness/docs/UNDO.md)) |
| **Commands that wait** | In runs with full access, `git push`, publishing, deploying and the like wait for your yes, once for exactly that command. It protects from mistakes, not from an attacker. Claude Code and the built-in engine only |

#### Going on by itself

| | |
|---|---|
| **A stored next time** | A task that is not finished always has one. The database refuses anything else |
| **Crashes** | If a run is cut off, the next look finds the task and goes on. Work that fell due while the computer was off runs once |
| **Watches** | Code looks at files, an address or a command, and an engine starts only when something changed |
| **Outages** | A provider that is down uses up no attempts. One task at a time tries whether it is back |
| **One switch for all** | `worker pause`, `stop`, `resume` and `status`, caps for a day, and `awake` against falling asleep |
| **Autostart** | The operating system goes on with the work after you sign in |

#### Schedules

| | |
|---|---|
| **Jobs** | A plain command at its times. It gets none of your keys except those you name, and waits for you if its script changed |
| **Agent schedules** | The same for work that needs a model. Each time is a task with its own proof |
| **Saved work** | A job that keeps coming back can leave a script. After your yes it runs with no model; if it fails or does not pass its checks, the agent takes over. In a [simulation](harness/bench/RESULTS-SAVED.md), not on real jobs, all that its rule gains over always asking for a script comes from one-off jobs done once. [How](harness/docs/SAVED-WORK.md) |
| **From agent to job** | `worker schedule suggest` finds agent schedules that do the same each time, and prints the job that replaces them |
| **Proposals** | An agent can propose a schedule with its `schedule` tool. Nothing runs before your yes |
| **History and calendar** | Every time that was due, why it was skipped, and what it used. A private link shows it all in your calendar app |
| **Where the tokens went** | `worker usage` adds up [every run, search and question](harness/docs/USAGE.md) once, and says whether your schedules fit your caps in the next 7 days |

#### Engines

| | |
|---|---|
| **Claude Code and Codex** | Found when they are installed and signed in, with the tools of the harness inside |
| **Your own model** | Any server that speaks Chat Completions, Anthropic's API, or one on your own computer |
| **Any command** | A program that takes a prompt can be an engine |
| **Choosing by results** | `auto` changes its choice only when your own proofs show that another engine does better on the same kind of task, after at least 10 tasks each. `worker why` shows the counts |
| **The cheaper model first** | `worker models` shows what each model proved on your own tasks and what a proven one cost. After your yes, a cheaper model tries first and the usual one goes on when a check fails. One task in five still starts with the usual model, so that the comparison stays honest, and the trial stops at a limit you set |
| **A model that got worse** | Told once a week from your own results. It needs at least 10 first tries in 4 weeks, and says nothing before |

#### Search and long conversations

| | |
|---|---|
| **Findings** | `find` brings back the lines that matter. Code compares each quote with the file. The answer stays a model's reading and is shown as that. A finding goes stale when its file changes |
| **Rewind** | At three quarters of the model's window, and at 200,000 tokens at most, old large results go. The full text stays on disk, and the model can ask for it |
| **Nothing sent twice** | A question that a current finding answers needs no new search |

#### Memory

| | |
|---|---|
| **Search** | `worker recall` and the Search page find what you and your agents said, with who said it and when. It needs no model. A million texts answered in 24 ms or less for 95 of 100 questions |
| **It looks for words** | In a simulated year it found the present value for 208 of 210 questions that used the same name, and for 77 of 210 that used another one |
| **Two names for one thing** | `worker names add invoices billing`: a search for one then finds the other. An agent can only propose a pair. In another simulated year, with half of the pairs stored, it found 376 of 700 values asked for by another name in a whole sentence, and 162 without pairs. That half are stored is assumed, not measured. A wrong pair takes no line from the name you asked for, if your texts have that name |
| **After years** | In three simulated years a search found the present value for 1,401 of 2,000 questions, and for 1,678 when older texts count less. That is [two lines in a file](harness/docs/MEMORY.md#older-texts-count-less) and off at first, since it failed 2 of the 18 parts of our own strict rule: there it lost as many answers as it won, or one more |
| **Swap the memory** | What finds the texts is [one class that you can replace](harness/docs/MEMORY-MODULE.md), with an example in one file: `worker memory check` tries it, `worker memory use` changes to it. It only names the texts that fit. TheWorker decides who may see them. It runs with your own rights, so use one that you trust |
| **Notes** | `worker remember` keeps a dated note for the folder. The newer one is shown first. With `--replaces`, an older one stands behind everything else |
| **Forget** | `worker forget` removes a task, chat, project, connection, person or note, shows first what goes, and says "Not finished yet" until all of it is gone. What was spent still counts for your limits |
| **Who finds what** | You find all of yours. An agent finds only what belongs to its folder, and nothing that was written after a connected service was used |

#### Agents asking each other

| | |
|---|---|
| **Without disturbing** | `ask` answers a question about another agent while that one works on. It is never sent the question |
| **Cheap first** | Its state and stored findings need no model. Only then a small model reads what the other one said and did, and code looks up each quote |
| **A copy, if you want it** | Off at first. For a question that the record does not answer, a copy of the built-in agent answers and every tool is refused to it. You set what copies may cost in a day. Copies of Claude Code stay locked until a small paid trial has passed for your version |
| **Your own sessions too** | `worker ask --session` does it for Claude Code and Codex sessions of the same project, also for their subagents. It only reads their files. Spending there is 0 until you set a limit |
| **Who may ask** | Only your own agents in the same piece of work. If the other one used a connected service, they learn its state and nothing more |
| **Closed to other sessions** | A Claude Code run started here refuses messages from your other sessions |

#### Skills

| | |
|---|---|
| **Exact approval** | You approve the bytes that you read. Scripts in a skill stay off unless you allow them |
| **A record** | Tasks that passed and failed with it are counted here. It becomes `supported` after three, and is suspended when it keeps failing |
| **A registry** | Publish, search and install through a folder or a git index, with signatures. Roll back or revoke a version |
| **In other tools** | `worker skills place` puts a skill where Claude Code or Codex reads it |
| **Does it help?** | Proven tasks are done again in copies, with and without a skill, and you see which passed more and what it cost, per model. The word `helps` or `hurts` follows a rule chosen by simulation; a few runs seldom see a difference. [How](harness/docs/SKILLS.md) |

#### Bots, services and sign-ins

| | |
|---|---|
| **One box to add a service** | Type a name or paste what you were given: JSON, a command or an address. It can also bring in what Claude Code, Codex, Cursor and others have |
| **Shared or per person** | The team's sign-in is the default. Each service can ask for the person's own account instead, and a pop-up signs them in |
| **Each call has an owner** | An agent can't choose the account. A tool is on, off or "ask first", and a yes is for exactly what was shown |
| **Programs as services** | You see the exact command, version and checksum before anything is downloaded. Its files are checked at each start |
| **A test that is kept** | Try a service before the bot uses it. A failed test says why and what to do next |
| **Bots as files** | Save a bot and open it elsewhere, without keys or sign-ins |
| **Code mode** | A short program calls the bot's tools in a sandbox without files, network or imports |

#### Where you use it

| | |
|---|---|
| **Terminal** | `worker` opens a chat in the folder. `/task` turns the talk into a task |
| **Web page** | Chats, tasks with their proof, approvals, schedules, bots and settings. Dark and light, also on a phone |
| **Desktop app** | For Windows. A setup file that you build installs it without admin rights, and it brings its own Python. Updates have to be signed and wait for running work |
| **Your servers in it** | Beside "This computer" it opens any TheWorker server by its https address, each with a sign-in of its own. The page of a server gets no power over your computer |
| **Hosted, for other people** | Logins, separate data for each person and an invite code. It never runs commands, Claude Code or Codex on the server |

### What was tested

<a href="harness/docs/evidence/verify.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./docs/readme/evidence-dark.svg"><img alt="214 acceptance tests: 210 passed, 1 failed, 3 were not run." src="./docs/readme/evidence-light.svg" width="100%"></picture></a>

The full run on 2 January 2027 had 4,849 tests on Windows and no unexpected failure. The one point that fails is a known
one: on the simulated day, 10 of 63 runs were needless. Five reviews of the code are in
[harness/docs/evidence](harness/docs/evidence). The case study is a [paperwork app](docs/case-studies/paperwork-app.md) that files
claims with a simulated office. There the harness stays on a claim until the office's signed receipt arrives.

### Limits

- An engine that may run commands has your own rights. It could do anything you can, including approving its own request.
  This covers command engines, and Claude Code or Codex when they may run commands.
- Codex and command engines report no cost, so a money limit cannot work for them. A task with one stops and waits.
- What a data-fetching shell command such as `gh` brought into a session is not recognised as a connected service when agents
  ask about it. A server that ignores the longest allowed answer can pass a money limit by one question.
- On Windows, a program that places a folder link in a work folder at the exact moment when git writes there, such as in a
  merge, could make a file of the same name elsewhere change or go. When TheWorker itself deletes, it follows no link.
- Forgetting goes by what belongs to a task, chat or person. If an agent repeated something in its own words elsewhere, that stays.
- Memory, asking and the cheaper model first were tested with scripted models and simulated tasks, not in daily use with real ones.
- A sleeping or switched-off computer does nothing.
- A check proves what it checks and no more. The list of files that can steer one cannot be complete, so protect what matters.
- The desktop app is not code-signed, so Windows warns before it is installed. It was tried without Python, Node and git on the
  path, and not on a clean computer.
- It has run on Windows only. Support for macOS and Linux is written and was not tried there.
- The ready-made settings for Linear, Notion, GitHub, Slack and Google were not tried with real accounts.
- Claude's and OpenAI's own terms apply when you host it for others
  ([summary](docs/research/harness-engines.md#terms-subscription-logins-versus-api-keys), not legal advice).

### Find your way

| | |
|---|---|
| [`harness/`](harness/) | The product: the `worker` command, the web page and the desktop app |
| [Guide](harness/docs/GUIDE.md) | Tasks, checks, engines, skills, hosting and troubleshooting |
| [Always on](harness/docs/ALWAYS-ON.md), [scheduler](harness/docs/SCHEDULER.md), [connections](harness/docs/CONNECTIONS.md), [bot setup](harness/docs/BOT-SETUP.md), [code mode](harness/docs/CODE-MODE.md), [asking](harness/docs/ASK.md), [memory](harness/docs/MEMORY.md), [desktop](harness/docs/DESKTOP.md) | The rules behind each part |
| [`harness/bench/`](harness/bench/README.md) | Four benchmark rounds with their plans, and the simulated day |
| [`docs/research/`](docs/research/) | What was read before building |
| The rest | The paperwork app of the case study |
