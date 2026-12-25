# The benchmark: is it worth keeping a search out of the conversation?

When an agent searches files, everything it reads stays in its conversation and is sent again with each
later call. The idea was to keep only what was found. We tried it in three rounds with `sarvam-105b`, on
generated repositories whose answers are known. Each plan was written before its run.

**The answer for now is no. The default is `keep`: nothing is removed.** Each way of removing the search
saved tokens somewhere, and none kept the answers as good and the cost lower in every kind of
conversation we tried.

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

## What we learned

- With a cache at 1/40 of the price, old text costs little. Reading it once more costs as much as
  keeping it for 40 calls.
- A quote that is really in the file does not prove the answer.
- One good round is not enough. The winner of round 1 lost round 2.

## When to change the setting

`search` under `[engines.native]` in config.toml:

- `after` where cached input is dear or not offered, or the context window is small. In long sessions it
  sent 78% fewer tokens, and its largest call was 13,085 tokens against 32,517. Expect some more wrong
  answers.
- `cut` for long sessions of unrelated questions, at a price like Sarvam's. Not for questions that build on
  each other.
- `find` had the most right answers in round 1, at a higher cost. It was not run again.

One long task without further messages gets nothing from `after`: no question is answered until the end,
so there is nothing to remove. No round tested such a task.

## Running it

`uv run python -m bench.run`, `bench.round2` and `bench.round3` run offline with a scripted model, at no
cost. `--report` prints the recorded numbers of rounds 2 and 3. The raw rows are in `results/`, and every
live call is in `spend*.jsonl`: Rs 47.68 before tax in all.
