# Future work

Not built. Each part says what it is for, how it should behave, what could go wrong, and how to accept it.

## F1. The harness tests models by itself and suggests which one to use

### What it is for

Models and prices change every few weeks. Which model is good enough, and cheapest, for *your* tasks cannot be
read from a public ranking. The harness has what is needed to find out: past tasks, the checks that proved
them, and what each run used. Now and then it should try other models on your own past work and say, for
example: "For `code` tasks, move from A to B: 19 of 20 proven against 18 of 20, at a third of the cost."

### How it should work

1. **Collect.** When a task is proven, keep what is needed to play it again: goal, contract, a snapshot of the
   workspace before the first run, engine, model, usage. Only tasks that can be played again count: no
   connections, no address checks, no task judged by the person, no snapshot over a size limit.
2. **Choose the cases.** For each task class a fixed, spread-out set of recent cases, including ones that failed
   first. Part of it is held out and used only for the final comparison.
3. **Play.** Each case runs in a throwaway copy, with connections and network tools off, by the present model and
   by each candidate, in a mixed order, at least twice. The same code that proves tasks judges them.
4. **Compare.** Proven or not, then cost, tokens and time. Raw counts and an interval, never one score. It uses
   the rule of `core/reward.py`: no suggestion before enough trials and clearly separate intervals.
5. **Suggest, never switch.** The person sees the counts, what the test cost, and what would change. A yes sets
   the model for that task class, and a no is remembered for these versions.
6. **Watch the change.** After a switch the first real tasks are compared with what the test promised. If they are
   clearly worse, it suggests going back.

### When it runs

- once a month, by an ordinary schedule (`worker schedule`), when the computer is idle;
- when a model is added to the config, or a price or a model's version changes;
- when a task class starts to fail more often than before, which can mean that the provider changed the model;
- by hand: `worker models test [--class code] [--candidates a,b] [--max-usd 2]`, and `worker models` for the
  last result.

It has its own budget, which is zero until the person sets one, and stops when it is spent.

### What could go wrong

| Risk | Rule |
|---|---|
| Old work contains private data, and a new provider would see it | A candidate from a provider that has not seen this data needs the person's yes, with the list of cases |
| Playing a task again acts on the real world | Throwaway copy, no connections, no network tools; what cannot be isolated is not played |
| Few cases, large noise | Show the counts and "not enough yet"; no suggestion |
| The present model has an advantage, because the cases are tasks that it solved | Include tasks that it failed, and say how the cases were chosen |
| Checks that a model can satisfy without doing the work | The rules for steering and protected files hold; some proven results are shown to the person |
| Skills, notes and limits that suit the present model | Give every model the same ones, and say so |
| The test costs more than it can save | Estimate both before it starts, and do not start if it cannot pay back in three months |
| Cheaper on tokens, dearer in all, because of retries | Compare the cost of a *proven* task, with failed attempts included |

### Acceptance

- **HF01** Playing a case again changes nothing outside its throwaway copy.
- **HF02** With two scripted models of known quality it suggests the better one, and suggests nothing for two equal
  ones in at least 95 of 100 simulated tests.
- **HF03** It never switches by itself, and never sends a case to a new provider without a yes.
- **HF04** The budget holds, also when it is stopped half way, and a stopped test goes on later.
- **HF05** A provider that quietly made a model worse is noticed on a simulated month.
- **HF06** The suggestion shows the counts, the cases left out and why, and the price of the test.

### To find out first

How others choose models from their own results (routers, evaluation tools, shadow traffic); how to snapshot a
workspace cheaply (git objects, file-system copies); whether playing cases twice is enough; which of Claude Code,
Codex and the built-in loop can be compared fairly.

## F2. Memory that lasts for years and does not get worse

### What it is for

Two problems share the word memory, and an agent that runs all the time meets both.

1. **The program grows.** The owner has seen an agent's process reach 8 to 9 GB on a long run. We have not measured
   this, neither there nor here. A harness that is on for months must stay small.
2. **The knowledge decays.** What an agent keeps about its work is usually notes in text. They pile up, contradict
   each other, and get summarised again and again, and each summary loses something. After a year nobody knows
   which note is true. We want the opposite: knowledge that is as exact after a year as on the first day, and
   easier to find because it is connected.

### How it should work

**The program stays small.** Everything that must last is on disk, and a process keeps only what the present run
needs. A run ends its engine process, so whatever that process held is given back. A limit on memory for each engine
process ends a run that passes it, keeps its work, and goes on in a fresh one. `worker doctor` shows the sizes.

**Knowledge is facts in a graph, not a pile of notes.** This is the ontology: a small, fixed set of kinds of things
and of relations between them.

| Part | Example |
|---|---|
| Thing: person, project, file, service, task, decision, term | the service `billing` |
| Relation: owns, depends on, decided, replaces, is part of, is called | `billing` depends on `ledger` |
| Source of each fact | the file and line, the run or the message it came from, with a hash |
| Time, twice | when it was true in the world, and when we learned it |
| State | checked by code, said by a person, or only claimed by a model |

- **Nothing is rewritten.** A new fact closes an old one and names it. The old one can still be read, so "what did
  we believe in March, and why" has an answer.
- **A summary is a view and never the source.** It is made from facts, says which, and can be thrown away and made
  again. So summaries of summaries, which lose a little each time, do not exist.
- **Facts are checked again.** A fact from a file is stale when the hash of the file changes, as findings are today.
  One that a model only claimed ranks below one that was checked, and is never shown as certain.
- **Recall costs a fixed number of tokens.** Start from the things that the task names, follow relations for one or two
  steps, rank, and stop at a budget. The size of the store must not change the size of the prompt.
- **New kinds are proposed.** The harness may suggest a kind or relation, and a person accepts it. Otherwise the
  ontology becomes a pile as well.
- **It belongs to someone.** Each fact has an owner and a scope (a person, a bot, a project), with the rules of
  `CONNECTIONS.md`. What came through one person's sign-in never becomes a fact for another.
- **Forgetting is a decision.** Raw records may be packed or deleted after a time that the person sets, but not the
  facts drawn from them. Asked to forget a person or a project, it removes the facts, their history and their sources.

### What is there already

Findings with quotes that code checks and that go stale with their file, large texts stored once by hash, a log of
events, notes, and a text index (FTS5) in SQLite. A graph fits in the same database, so no graph server is needed to
begin. Missing are things and relations, the two times, conflicts between facts, packing of old events, and limits on
the memory of processes.

### What could go wrong

| Risk | Rule |
|---|---|
| A wrong fact spreads through its relations | Each fact keeps its source and state; closing one marks all that were drawn from it for a new check |
| Text in a file or an answer plants a "fact" (poisoning) | Such text is data; it can only become a claim with its source shown, never an instruction or a checked fact |
| Two names for one thing, or one name for two | Merging is proposed with evidence, can be undone, and keeps both names |
| The ontology grows until nobody understands it | A small fixed core; a new kind needs a person's yes and at least a few real facts |
| Building the graph costs more tokens than it saves | Code first: files, git, tasks and tools give many facts without a model; the rest is measured against plain search |
| It is no better than searching the raw text | Compare with plain full-text search first, and do not build what does not win |

### Acceptance

- **HF07** On a simulated year, answers about facts from month 1 are as often right in month 12 as in month 1, with raw
  counts, and against plain text search over the same records.
- **HF08** The prompt for a recall stays within its budget for 1,000 facts and for 1,000,000.
- **HF09** When a fact changes, the old one is never given as present, and can still be found as past.
- **HF10** Every fact shown leads to its source, and a claim never appears as checked.
- **HF11** 1,000 runs in one harness process: its memory at the end is within 10% of that after run 50, and an engine that
  passes its limit is ended with its work kept.
- **HF12** Forgetting a person leaves nothing about them in the database file, the index or the packed records.
- **HF13** One person's facts cannot be reached by another, by any path through the graph.

### To find out first

- Measure the growth: which process, after how long, on what work. It may be the engine, our harness, or both.
- What the known designs reach on public tests of long-term memory, and how fair those tests are: graphs with two times,
  notes in files, summaries in levels, search by vectors.
- Whether a small ontology for software work can be taken from an existing standard.
- Whether SQLite is fast enough at a million facts with two steps of relations.

## F3. Smaller parts, known and not built

- Engines that may run commands in a container or under another computer user, so that they cannot act as the
  person. Until then `worker` says that they can.
- Bots in a chat app such as Slack, with groups: personal results go to the person who asked first.
- Autostart and process control tried on macOS and Linux.
- Publishing the package, and updating a running harness without stopping its work.
