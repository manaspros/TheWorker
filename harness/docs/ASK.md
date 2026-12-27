# Ask without disturbing

Built in December 2026 (`core/asking.py`, `core/answering.py`, `core/reading.py`, `core/copying.py`, `core/outside.py`, `sessions/`,
`ask_server.py`). Tested on Windows with scripted models, stand-in programs and made-up session files, and not yet
with a real model.

A message to an agent at work lands in its conversation. It costs a turn, and it can turn the agent from its goal.
With `ask`, another agent or you learn how it stands and why it did something, and it never hears of it: its session
file, its requests to the model, its task, its wakes and its events are those of a run without questions.

## How a question is answered

1. **From what is stored, by code.** How the task stands: the step, the open tool call, the files it wrote, its last
   words. And a finding (`find`) that answers the question and whose quotes still hold. This starts no model.
2. **By a reader.** A cheap model gets the record of the agent and the question. It has no tools. It gives an answer
   and quotes with the number of the step. Code looks up every quote in the record.

3. **By a copy of the agent,** if you switched that on and the reader found that the record does not say it. See
   below.

The record is what the agent was told, what it said, and which tools it used on what. Results of tools are not in
it, and neither is its thinking. At most 30,000 tokens of it are read: what it was told, then lines that share words
with the question, then the newest ones.

## What the answer says, and what it does not

- What the reader says is a claim that nobody checked. Only the quotes were found by code, at the step shown.
- Without a quote that holds, the answer is headed "It did not say this in its record." The agent may still know it.
- Files that changed since the agent last touched them are named, because it may be wrong about them. Code sees the
  files that its file tools name. What its commands read or wrote is not seen.
- It is information, and neither an instruction to the one who asked nor a promise of the one who was asked.

## Who may ask about whom

- **You** may ask about every task of yours, on the task's page and with `worker ask`.
- **An agent in a task** may ask about the others of the same work: the task that you made and what was split off
  from it. Other tasks do not exist for it. It is offered the tool `ask` only if there is somebody to ask.
- It gets the state only, without any words, about a task that may do more than its own, or that used somebody's
  account at another service. It is not shown the title of such a task either, and cannot find the task by it.
- **Another provider** gets an agent's words only after your yes for that pair: a button in the answer on the page,
  or `worker ask-rules --allow openai anthropic`. It holds for all tasks until `--forbid`.
- "It must know this" does not reach the other agent. You get a notice with the text, and tell it yourself if you
  agree.

## Your own Claude Code and Codex sessions

```powershell
worker ask --sessions                                  # those of this folder or repository
worker ask --session 3f9a1c2e "why port 4117?"         # by the start of its id, or its name
worker ask --session 3f9a1c2e --agent "find the bug"   # an agent that this session started
worker ask-rules --outside-usd 1                       # what a model may cost for this, for one day
worker ask-server                                      # shows how to give your own agents the tool
```

How a session stands is always free. A model reads only after you set an amount for a day, which is nothing at
first. `worker ask-server` prints the line that adds the tool to Claude Code or Codex. TheWorker does not change
their settings.

An agent there may ask about sessions that worked only in its own folder or repository, about tasks of TheWorker
there, and about the agents that it started itself. It gets the state only if the session used a connected service.
Every tool that is not on a list of known local ones counts as one, a new tool too. So does a skill whose name begins
with something else than a plugin that you installed, a message from another session or from an agent that this one does not
have, because it is not known what that one used, and a note that a service may have been used where the file does not hold the calls. What a command
such as `gh` fetched cannot be seen, so it does not count.

Only a person at a terminal counts as you. A program that an agent started is told apart by its variables and by
the missing terminal. That is a hurdle and not a wall, because an agent with a shell has your own rights.

The files of these programs are read and never written, and files that hold keys are not opened. A file that is
broken is passed over. Links inside the folders of sessions are not followed, so sessions that you moved elsewhere
and linked one by one are not found. If agents of a session are behind such a link, its words are kept back as if it
had used a service. A folder that a session worked in counts by where its links lead. A link in place of the whole
folder is fine. Their form is internal to the programs and can change with any version. Seen were Claude Code 2.1.226
and 2.1.348 to 2.1.358, and Codex 0.149, 0.178 and 0.180. For any other form the answer is "I cannot read this
version", and never a guess. The page and the hosted server cannot reach these sessions at all.

## Who reads, and what it costs

The reader is the first of these that may have the words. One of the provider that has them already comes first:

- a model of your settings: `scout`, then the default, then the one that the asked task ran on;
- Claude Code with its smallest model, without tools, settings or a session file.

Codex is no reader, because it always has a shell. So a question about a Codex agent needs a model of OpenAI in
your settings, or your yes for the pair. A command engine is no reader either. Without a reader, you get the state.

- A question costs at most $0.05. It counts for the day of this computer and for the limits of the task that asks,
  never for the one that is asked. What a run costs is known only when it ends, so three questions of it can pass a
  money limit by up to $0.15.
- While a question is at work it holds back $0.05 and 35,000 tokens of every limit that it counts for, so that
  questions at the same moment cannot pass a limit together. One that this leaves no room for waits up to a minute.
  Runs are not held back by it. A question of unknown use counts for 35,000 tokens of a hosted person's day.
- What it can cost at the most is reckoned before it starts: a high count of the tokens that are sent, and the
  longest answer of 2,000 tokens with its thinking, each at its price. If that is more than $0.05, or more than what
  is left, it is not started. The request says the longest answer, and it switches thinking off where Anthropic's
  models allow that. The prices are those in your settings. A server that bills more than its price, or does not keep
  to the longest answer, can pass a limit by that one question.
- Claude Code gets an answer of 4,000 tokens at the most, because its smallest model always thinks. It can ask again
  by itself for the rest of an answer that was cut off, so it is started only if two requests fit. Its price is that
  of Claude Haiku 5.5 in December 2026. If you pass it variables that lead to another provider, its price is not known.
- If there is a limit in money, also one for the day, and the reader has no known price, it is not started.
- A run may ask three questions that start a model. Two are answered at once on this computer, for at most two
  minutes each. A question ends with the run that asked it, and then the most that one may cost is charged for it.
- Each question is kept with who asked, how it was answered, the step, its age and its cost.

## A copy of the agent

What a tool gave back is in the agent's conversation and not in its record. So the agent can know what no reader
finds. A copy starts from the same conversation, gets the question, and answers in its place. The agent goes on with
its work, and nothing of the copy enters its conversation, its files or its task.

```powershell
worker ask-rules --copies on --copies-usd 2        # off at first. Only you can switch it, and name its amount for a day
worker ask 3f9a "which port has the scanner?"      # a reader first, then a copy if the reader finds nothing
worker ask 3f9a "which port has the scanner?" --exact    # a copy at once
```

- **It can do nothing.** The copy is told which tools the agent has, because the request must begin like the agent's
  last one. Their code is not there, and every call is refused. After two requests it ends.
- **It is not the agent.** What it says is a claim, headed as one. Code looks for its quotes in the record. An answer
  without a quote is shown too, because the copy may know it from a tool, and then code cannot find it.
- **Only while the provider still keeps the conversation,** which is five minutes after the agent's last request, less
  one minute. For Claude Code it can be an hour, if its session file says so. Then reading it again costs a small part of its price. Otherwise there is no copy.
  Of a Claude Code agent there is also none before its first tool result has come back, and after its conversation was
  shortened not before the next one: until then a fork does not begin like the agent.
- **Its likely cost must be at most $0.06.** That is if the provider still has the conversation. If it has not, the
  copy costs much more: with Claude Opus and a conversation of 100,000 tokens up to about $1.80.
- **Copies have an amount of their own for one day,** which you name when you switch them on. The highest cost of a
  copy has to fit into what is left of it, and into every other limit, or it is not made. One at work, and one whose
  use is not known, takes its highest cost. Without a known price there is no copy. To switch them on again does not
  give back what was used today. `--exact` says the highest cost before it starts. With a subscription the same
  numbers are used, although it counts for its limits instead.
- **Two misses among the last five stop copies** with that version of the engine, and you are told. A miss is a copy
  that did not show that the provider had the conversation: also one that took too long, or broke. To try again,
  switch them on once more.
- One copy in a run, and it counts as one of the three questions. Agents that TheWorker did not start get none.
- No copy of an agent that may run commands or has full access, that has a bot's accounts or used one, whose model,
  tools or engine version changed, or that belongs to somebody else.
- **Claude Code agents: built, and not available yet.** The copy would be a fork of the session that keeps no file,
  with a hook that refuses every tool call, no permission for any tool, and a server of ours that only says no. That
  the real program keeps to this has not been shown. The trial has been run and has not passed yet
  (`bench/PROTOCOL-5.md`). It has to pass for the installed version, which must be 2.1.295 or newer, and again after an
  update. Until then the answer says that Claude Code has not been tried for this. A session with a goal of Claude Code is never copied.
- If a tool ran in a copy in spite of all this, its answer is thrown away, copies of that engine stop, and you are
  told where to look. Only you can end that, by switching them on again. Every call of a Claude Code copy that did
  not end with our own refusal counts as one that ran, also one that ended with another error or without a word. So a
  tool name that the model made up, or an answer that was cut off during a call, raises the alarm too, although
  nothing happened. That is on the safe side, but it also takes back that this version of Claude Code has passed the
  trial, so the trial has to be run, and paid, once more.
- There are no copies of Codex agents, of command engines, of your own
  sessions, or on a hosted server.

## Not built

- Asking a hosted server's operator about other people's tasks: nothing passes between people.
