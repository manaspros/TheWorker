# The benchmark: what should happen to old searches in a conversation?

When an agent searches files, everything it reads stays in its conversation and is sent again with each
later call. The idea was to keep only what was found. We tried it in four rounds with `sarvam-105b`, on
generated repositories whose answers are known. Each plan was written before its run.

**The answer: remove nothing while there is room.** In three rounds every way of removing a search early lost
answers or money somewhere. **When the room runs out, use `auto`, the default:** it keeps the lines that were
used and takes out the rest. It did better than the usual remedies, on little evidence, and clearly worse than
having the room.

| Round | What was tried | Right answers, against `keep` | Cost in Rs, against `keep` | Default by the rule |
|---|---|---|---|---|
| 1: [plan](PROTOCOL.md), [results](RESULTS.md) | `clear`: blank old results | 74 against 90 of 96 | 5.76 against 3.29 | |
| | `find`: a second model searches | 94 against 90 of 96 | 4.30 against 3.29 | |
| | `cut`: the model reports, then its search is removed | 91 against 90 of 96 | 2.86 against 3.29 | `cut` |
| 2: [plan](PROTOCOL-2.md), [results](RESULTS-2.md) | `cut`, repaired: short | 102 against 117 of 120 | 3.42 against 3.04 | |
| | long | 96 against 96 of 96 | 1.80 against 3.53 | `keep` |
| 3: [plan](PROTOCOL-3.md), [results](RESULTS-3.md) | `after`: code removes the search once the question is answered: short | 111 against 117 of 120 | 3.12 against 2.90 | |
| | long | 91 against 96 of 96 | 3.20 against 3.22 | |
| | long, each question building on the last | 83 against 79 of 96 | 2.70 against 1.65 | `keep` |
| 4: [plan](PROTOCOL-4.md), [results](RESULTS-4.md) | at a limit of 10,000 tokens: `auto` | 44 against 56 of 58 | 2.09 against 1.66 | `auto` |
| | `clear`: blank old results | 33 against 56 of 58 | 2.26 against 1.66 | |
| | `summary`: the model sums up | 31 against 56 of 58 | 2.15 against 1.66 | |

In round 4 `keep` is only the ceiling. It has no limit, and past the model's window it cannot go on. The rivals
of `auto` are `clear` and `summary`.

## The story

1. **Round 1** made `cut` look best. But three long sessions decided it, and `cut` sometimes searched for
   the same thing in a circle.
2. **Round 2** repaired the circle and asked more. `cut` halved the cost of long sessions of unrelated
   questions. In short conversations it was often wrong: asked to say when it was done, the model stopped
   too early and then believed its own report. Most of the saving came from reading less, not from the
   removal.
3. **Round 3** did not ask the model. Up to the first removal the answers were as good as with `keep`.
   After it, the model had to look again, sometimes failed to, and paid the full price for text that
   `keep` still had in the cache.
4. **Round 4** asked what to do when there is no more room. Round 3 had been called the last one, and the
   owner reopened the question: a conversation must be able to go on. `auto` had more right than the two usual
   remedies, for a little less money. But it rests on four conversations, and on one of two long edit tasks
   `auto` changed the wrong files. The mistake came before the rebuild, but only `keep` corrected it.

## What we learned

- With a cache at 1/40 of the price, old text costs little. Reading it once more costs as much as
  keeping it for 40 calls.
- A quote that is really in the file does not prove the answer.
- One good round is not enough. The winner of round 1 lost round 2.
- Questions survive a rebuild well. A long task may not recover from a wrong turn after one.

## When to change the setting

`search` under `[engines.native]` in config.toml:

- `auto` is the default. Until the limit it sends exactly what `keep` sends.
- `keep` never removes anything. A conversation that outgrows the window then fails.
- `cut` and `find` are the ones of round 1. Neither has won since.

`limit_tokens` under `[context]` sets when `auto` acts. Without it the limit is where a call is cheapest on
average, about 50,000 tokens at Sarvam's price, and at most three quarters of the model's window. The
arithmetic is in `load_limit` in `native/config.py`. It counts money and not lost work, so for long tasks a
higher limit is the safer choice.

## Running it

`uv run python -m bench.run`, `bench.round2` and `bench.round4` run offline with a scripted model, at no cost.
`--report` prints the recorded numbers of rounds 2, 3 and 4. The product no longer has `after`, so playing round
3 needs the code of commit 9bf5cb0. The search tool has changed since rounds 1 to 3 (it ignores case and takes
a path), so playing those again would not give the same numbers. The raw rows are in `results/`, and every live
call is in `spend*.jsonl`: Rs 76.13 before tax in all.
