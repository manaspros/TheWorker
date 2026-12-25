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

## F2. Smaller parts, known and not built

- Engines that may run commands in a container or under another computer user, so that they cannot act as the
  person. Until then `worker` says that they can.
- Bots in a chat app such as Slack, with groups: personal results go to the person who asked first.
- Autostart and process control tried on macOS and Linux.
- Publishing the package, and updating a running harness without stopping its work.
