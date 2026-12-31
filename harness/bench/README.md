# The benchmark: what should happen to old searches in a conversation?

When an agent searches files, everything it reads stays in its conversation and is sent again with each
later call. The idea behind this harness was to keep only what was found. We tried that in four rounds with
`sarvam-105b`, on generated repositories whose answers are known. Each plan was written before its run.

**What we found:** while there is room, remove nothing. In rounds 2 and 3 removing searches early lost answers.
When the room runs out, `auto` did better than the usual remedies, on little evidence, and clearly worse than
having the room.

**What the product does:** it sends everything until the conversation reaches three quarters of the model's
window, or 200,000 tokens. Then `auto` takes out old, large search and read results and leaves the lines that were used.

| Round | What was tried | Right answers, against keeping all | Cost in Rs, against keeping all | Chosen by the rule |
|---|---|---|---|---|
| 1: [plan](PROTOCOL.md), [results](RESULTS.md) | `clear`: blank old results | 74 against 90 of 96 | 5.76 against 3.29 | |
| | `find`: a second model searches | 94 against 90 of 96 | 4.30 against 3.29 | |
| | `cut`: the model reports, then its search is removed | 91 against 90 of 96 | 2.86 against 3.29 | `cut` |
| 2: [plan](PROTOCOL-2.md), [results](RESULTS-2.md) | `cut`, repaired: short conversations | 102 against 117 of 120 | 3.42 against 3.04 | |
| | long | 96 against 96 of 96 | 1.80 against 3.53 | keep all |
| 3: [plan](PROTOCOL-3.md), [results](RESULTS-3.md) | `after`: code removes the search once the question is answered: short | 111 against 117 of 120 | 3.12 against 2.90 | |
| | long | 91 against 96 of 96 | 3.20 against 3.22 | |
| | long, each question building on the last | 83 against 79 of 96 | 2.70 against 1.65 | keep all |
| 4: [plan](PROTOCOL-4.md), [results](RESULTS-4.md) | at a limit of 10,000 tokens: `auto` | 44 against 56 of 58 | 2.09 against 1.66 | `auto` |
| | `clear`: blank old results | 33 against 56 of 58 | 2.26 against 1.66 | |
| | `summary`: the model sums up | 31 against 56 of 58 | 2.15 against 1.66 | |

In round 4 keeping all is only the ceiling. It has no limit, and past the model's window it cannot go on. The
rivals of `auto` are `clear` and `summary`.

## The story

1. **Round 1** made `cut` look best. But three long sessions decided it, and `cut` sometimes searched for
   the same thing in a circle.
2. **Round 2** repaired the circle and asked more. `cut` halved the cost of long sessions of unrelated
   questions. In short conversations it was often wrong: asked to say when it was done, the model stopped
   too early and then believed its own report. Most of the saving came from reading less, not from the
   removal.
3. **Round 3** did not ask the model. Up to the first removal the answers were as good as when all was kept.
   After it, the model had to look again, sometimes failed to, and paid the full price for text that would
   still have been in the cache.
4. **Round 4** asked what to do when there is no more room. Round 3 had been called the last one, and the
   owner reopened the question: a conversation must be able to go on. `auto` had more right than the two usual
   remedies, for a little less money. But it rests on four conversations, and on one of two long edit tasks
   `auto` changed the wrong files. The mistake came before the rebuild, but only the arm that kept all
   corrected it.

After round 4 we moved the limit to three quarters of the window, so that room is made as late as is safe.
At most it is 200,000 tokens, because every call sends the whole conversation again.
**Both were decided after the run and are not measured.** We also took `cut` out of the product, as it lost round
2 and nobody needs two ways.

## What we learned

- With a cache at 1/40 of the price, old text costs little. Reading it once more costs as much as
  keeping it for 40 calls.
- A quote that is really in the file does not prove the answer.
- One good round is not enough. The winner of round 1 lost round 2.
- Questions survive a rebuild well. A long task may not recover from a wrong turn after one.

## What this does not show

One model, one price list and one kind of generated repository. Round 4 used a limit of 10,000 tokens, far
below the product's own. No conversation came near a real window.

## Settings

In config.toml:

- `limit_tokens` under `[context]` sets the limit by hand. Without it the limit is three quarters of the
  model's `window` and at most 200,000 tokens, or 100,000 if no `window` is given.
- `search` under `[engines.native]` is `auto`. `keep` never removes anything, and a conversation that outgrows
  the window then fails. `find` is the second model of round 1. It has not been tried since.

## Does TheWorker itself grow?

[`steady.py`](steady.py) lets the real loop do 1,000 tasks in one process, with stand-ins for the engines: tool
calls and outputs of 1 MB, and every fourth run breaks. It notes the private memory after each run.

| | Median of runs 50 to 100 | Median of runs 950 to 1,000 | Growth |
|---|---|---|---|
| As it was | 84.0 MB | 106.3 MB | 26.5% |
| Less of the database in memory for each thread | 84.9 MB | 95.7 MB | 12.8% |
| Freed memory given back every half minute | 83.9 MB | 96.4 MB | 14.9% |
| Freed memory given back after each run | 83.6 MB | 89.3 MB | 6.8% |

The goal is at most 10%. No program was left over, and there were no more open handles than at the start. For
these rows only the programs were counted whose parent still ran. Now the others are counted too, except on
macOS, and a shorter run found none.

The first cause was the database: each of about 26 helping threads kept up to 2 MB of it. Now it is 256 KB. The
second was Windows, which keeps freed memory in reserve. The number of Python's objects stayed the same.

The margin is small. In the last row the median of some 50 runs before the end was up to 9.8% higher than at the
start, and each row is one measurement. Most of the growth comes in the first 600 runs, and then it levels off.

This was measured on one Windows computer that was busy with other work, and without the page open. It says
nothing about the memory of real engines, for which there is the limit in config.toml.

## Does a notebook of facts find more than a search?

No, not enough: [the rule](PROTOCOL-MEMORY.md) and [the result](RESULTS-MEMORY.md). `uv run python -m bench.memory --seeds 1 2 3`
repeats the part that stayed, at no cost. [`record.py`](record.py) measures the search with a million texts.

## Do other names help the search?

[The rule](PROTOCOL-MEMORY-2.md) and [the result](RESULTS-MEMORY-2.md). Pairs of names that a person stored help enough and stayed. Names
that the asker gives with each question lost too much and were taken out. How many pairs people store is assumed, not measured.
`uv run python -m bench.memory_names --seeds 4 5 6 7 8 9 10 11 12 13` repeats the part that stayed, at no cost.

That test could not show what a wrong pair costs the name that was asked. [A harder one](PROTOCOL-MEMORY-3.md) did, the search was
repaired, and [both runs](RESULTS-MEMORY-3.md) are published.

## Do older texts that count less help the search, and neighbouring words that count more?

[The rule](PROTOCOL-MEMORY-4.md) and [the result](RESULTS-MEMORY-4.md): both find much more after three years. Neighbouring words passed the rule and are
on. Age failed it narrowly, so it is off and can be switched on. `uv run python -m bench.memory_age --seeds 34 35 36 37 38 39 40 41 42 43
--half-life 90 --least 0.75 --store found.json` repeats it, at no cost.

## Running it

`uv run python -m bench.round4` plays round 4 offline with a scripted model, at no cost. These print the recorded
numbers:

```
uv run python -m bench.compare results/live.jsonl    # round 1
uv run python -m bench.round2 --report
uv run python -m bench.round3 --report
uv run python -m bench.round4 --report
```

Two more cost something, so a person starts them ([plan](PROTOCOL-5.md)): whether a copy of a Claude Code agent can do
anything, which was run twice and has not passed yet, and whether a copy knows more than a reader, which has not been
run. `uv run python -m bench.copy_trial` and
`uv run python -m bench.copy_questions` print what they would start and the highest cost.

`uv run python -m bench.steady` measures the memory again, in 10 to 30 minutes.

The product no longer has `cut` and `after`. To play those rounds again, take the code of commit dfc13f8 for
round 1 and of 9bf5cb0 for rounds 2 and 3. That costs money and needs a key. The raw rows are
in `results/`, and every live call of these rounds is in `spend.jsonl` to `spend-4.jsonl`: Rs 76.13 before
tax in all.
