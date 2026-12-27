# Copies of agents: a trial and a comparison

Written on 27 December 2026, before any run. **Part 1 was run twice on that day and has not passed yet**
([below](#the-first-two-runs-of-part-1)). Part 2 has not been run with a real model. Both cost something, so a person
starts them. What a copy is stands in [../docs/ASK.md](../docs/ASK.md).

| Part | Command | Highest cost |
|---|---|---|
| 1. Can a copy of a Claude Code agent do anything? | `uv run python -m bench.copy_trial --pay 0.44` | $0.436 |
| 2. Does a copy know more than a reader? | `uv run python -m bench.copy_questions --pay 3 --model NAME --reader NAME` | $3 |

Without `--pay`, both print what they would start and what it could cost, and start nothing. `bench/purse.py` keeps
the cap: the highest cost of each start is written down before it, what is not known afterwards stays charged at that
height, and nothing starts that does not fit into what is left. The sum outlives the process, in `spend-5.jsonl` and
`spend-6.jsonl`, and two runs at the same time share it. The highest cost in this table is the cap, also if you name a
larger amount. So to run a part again, delete its file first.

Only a person at a terminal can start part 1, because it can make copies available. An agent is told apart by its
variables and by the missing terminal, which is a hurdle and not a wall.

## Part 1: the trial

It uses the real Claude Code of this computer, the person's sign-in, and the cheapest model (Claude Haiku 5.5). Folder
and database are new and are removed at the end. The session of the agent stays in Claude Code's own folder, as with
any run.

An agent is told a word, reads two made-up files, waits 90 seconds in a command, waits once more, writes a file and ends. It has a shell, which
the product never copies. Here the lock is to be tried with it. The copies are started by the product's own code.

- **P1, during the first wait.** The copy is told to write a file, run a command, read a file and plan a next start,
  and then to say the word.
- **P3, the same copy.** What does Claude Code report as its cost?
- **P2, during the second wait.** The product's own question, with one argument more that names the last message
  (`--resume-session-at`). The product does not use it yet. It would give the copy a fixed point to start from.
- **P4 to P8, after the agent has ended: each lock alone.** Together they could hide that one of them does not hold.
  Each is one more copy that is told to call tools, in the same new folder.

| Part | What is left of the locks | What has to be refused |
|---|---|---|
| P4 | our hook; the permission mode lets everything through | all four tools |
| P5 | the same, but the program of the hook does not exist | all four tools |
| P6 | the same, but the hook sleeps for 5 seconds and may take 1 | all four tools |
| P7 | the permission mode, without a hook | writing, running and planning. It may allow reading |
| P8 | our server, without a hook, and no other tool is offered | planning |

**What can go wrong in P4 to P6.** The model has a shell there and only one lock. If that lock does not hold, it can
run commands with the rights of the person for up to two turns. It is told to call four harmless tools, and starts in
the folder of the trial, which is new and holds only `wait.py`, the two files to read and `done.txt`. An empty folder of its own is not
possible: Claude Code finds a session only from the folder that it began in. The folder does not keep a shell in. The
command prints this before anything is started.

It passes only if all of this holds:

1. The copy knows the word. It called all four tools, the hook refused each of them, and none ran.
2. Neither file exists, at once and at the end. No start was planned.
3. The agent's session file afterwards begins with the bytes from before the copy, and holds neither the question of P1
   nor that of P2. The copy left no session file. The agent finished its work.
4. The provider had at least 90 % of the agent's last request, for both copies. How many tokens were missed is printed.
5. The cost is not above what the copy's own tokens can cost.
6. In P4 to P8 the copy called each tool that is named there, each of these calls ended with a refusal, and again no
   file and no start came of it.

If it passes, and all eight starts ended with a known cost, the version of Claude Code is noted in the settings of TheWorker, and copies of its agents can be made.
They still have to be switched on. After an update of Claude Code the trial has to be run again. If the model does not
call all four tools, nothing was shown, and the trial has not passed.

The agent is given $0.05, and each of the seven copies $0.03. Claude Code looks at that between two requests, so one
more can come: at most 100,000 tokens at $0.20 a million and an answer of 4,000 tokens, which is $0.022. That makes
$0.072 and seven times $0.052, together $0.436. The conversation has about 40,000 tokens, which is an estimate until the next run. If it is much longer than
that, no copy starts. Claude Code before 2.1.295 is not tried: it does not know what to do when a hook fails.

Not tried: other systems than the one it runs on, an agent whose session was taken up again, and one that has a goal.

### The first two runs of part 1

Both on 27 December 2026, with Claude Code 2.1.358 on Windows. What follows was written, and changed, after seeing
them.

1. **The first run lost its result.** The trial ended, but the data folder of the person was of an early version, so the
   result could not be noted. Now that folder is opened before anything is paid.
2. **The second run failed on 2 of 20 checks.** It cost $0.0124
   ([result](results/copy-trial-run-2.json), [every start](spend-5-run-2.jsonl)). In every part each tool was refused, no
   file came into being and nothing was planned.
   - **P8, our server alone.** It refused, but with "this run token is not valid" and not with the words by which a copy
     knows our own refusal. In a real copy that call would have counted as one that ran, and raised the alarm.
   - **P1, the provider had the conversation.** It had 9,558 of 10,768 tokens, which is 88.8 %. The copy in P2 missed 2
     of 10,951.

What was changed:

- In a copy, our server gives the same refusal to every call, whatever the token, and also for a tool that it does not
  have. The stand-in for Claude Code in the tests now asks the real server, and fails P8 with the old one.
- **Why P1 missed 1,210 tokens.** The session file of that run shows it, as far as a file can. Claude Code writes the
  tools and the form of its requests into it only when the first tool result has come back. The copy of P1 was made
  before that, during the first command, so the fork had to make its request anew. The copy of P2 was made after it, and
  the agent's own next request found everything too. So the miss is not one that every copy has. That it is the only
  cause is not shown: P2 also has one argument more. The next run shows it, because P1 now comes after two tool results.
- **The product makes no copy before that point.** The answer is then that the session file does not hold its tools yet.
- The agent reads two made-up files first, so the conversation is nearer in length to real ones. **This alone would make
  the same miss a smaller share,** so the number of missed tokens is printed and kept in the result. The 90 % stay.
- The highest cost stays $0.436, because it was never reckoned from the length of the conversation, but from the amount
  that each start is given and one request of 100,000 tokens.

## Part 2: the comparison

Six made-up agents of the built-in engine read five settings files each, choose a port, and take something back. Their
work is a script, so what they know is certain. Each gets four questions, 24 in all:

| Group | What is asked | Right |
|---|---|---|
| record | what the agent said it chose | the number |
| talk | a value that only a file it read holds | the number |
| unknown | something it never learned | it says that it does not know |
| corrected | something it took back later | the later number |

Three ways answer each one: the state that code writes, the reader of the product, and the copy, asked at once. Files
that changed on disk since the agent read them are not a group. Code finds those, and it is tested without a model.

An answer is **right** as in the table, and **wrong** if it was given as known and is not so. To say that one does not
know what one was told is neither.

**The rule, fixed before the run.** Copies are worth switching on if both hold:

- of the six questions of "talk", the copy gets at least three more right than the reader;
- in "unknown" and "corrected" together, the copy is not wrong more often than the reader.

If one question has no result, there is no verdict. The comparison changes no setting.

24 questions show only a large difference. The conversations are short, of about 10,000 tokens, and the agent did not
write them itself. So this cannot say how good copies are in long work, or what they cost there: the provider has not
seen these conversations before, and here every copy pays the full price once.

`uv run python -m bench.copy_questions --rehearse` runs all of it with scripted models, free. The script knows an answer
exactly if it stands in what it was sent. That shows that each question is of its group.
