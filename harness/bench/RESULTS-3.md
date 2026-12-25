# Results of round 3, 25 December 2026

Model `sarvam-105b`. 8 new repositories, 64 conversations and 312 questions an arm, 624 answers. The plan
and the rule were written before the run and after seeing rounds 1 and 2:
[PROTOCOL-3.md](PROTOCOL-3.md). This was the last round. `uv run python -m bench.round3 --report` prints
the numbers again.

## In short

- **The default stays `keep`: nothing is removed.** `after` met the rule in none of the three groups.
- **`after` gave fewer right answers** in the short group (111 of 120 against 117) and in the long one (91
  of 96 against 96). In the dependent group it had more (83 of 96 against 79).
- **It saved many tokens and no money.** In the long sessions it sent 78% fewer input tokens, for the same
  cost (Rs 3.20 against Rs 3.22). In the dependent sessions it cost 64% more.
- **Never asking the model did remove the fault of round 2.** Up to the first cut the arms were equal.
  What was lost was lost after a cut.

## The rule, applied

| Group | Condition | `keep` | `after` | |
|---|---|---|---|---|
| Short | at most 3 fewer correct of 120 | 117 | 111 | no |
| Long | at most 2 fewer correct of 96 | 96 | 91 | no |
| | total cost lower, over at least 6 sessions | Rs 3.216 | Rs 3.201 | yes, by 0.5% |
| Dependent | at most 2 fewer correct of 96 | 79 | 83 | yes |
| | total cost lower, over at least 6 sessions | Rs 1.645 | Rs 2.701 | no |

Two of the wrong short answers of `after` were "47 seconds" and "169 seconds" where only the number was
asked for. With them it would have 113, still one too few.

`after` less `keep`, mean per conversation, with 95% bootstrap intervals:

| Group | Input tokens | Cost, Rs | Correct answers |
|---|---|---|---|
| Short (48) | -7,003 (-12,718 to -1,664) | +0.005 (-0.007 to +0.016) | -0.12 (-0.29 to +0.04) |
| Long (8) | -322,268 (-398,701 to -230,253) | -0.002 (-0.122 to +0.150) | -0.62 (-1.88 to 0.00) |
| Dependent (8) | -21,538 (-149,819 to +153,690) | +0.132 (+0.042 to +0.222) | +0.50 (-2.38 to +3.00) |

The intervals for correct answers include zero. The round does not prove that `after` is less
accurate. It fails to show that it is as accurate, which is what the rule asks.

## All counts

| Group | Arm | Correct | Calls | Input tokens | of which cached | Output | Largest call | Cost, Rs |
|---|---|---|---|---|---|---|---|---|
| Short | keep | 117/120 | 299 | 1,147,759 | 904,544 | 9,529 | 13,374 | 2.897 |
| Short | after | 111/120 | 316 | 811,637 | 538,080 | 10,085 | 11,302 | 3.122 |
| Long | keep | 96/96 | 196 | 3,317,950 | 3,087,712 | 5,670 | 32,517 | 3.216 |
| Long | after | 91/96 | 211 | 739,805 | 446,976 | 6,452 | 13,085 | 3.201 |
| Dependent | keep | 79/96 | 222 | 1,874,134 | 1,770,144 | 6,498 | 23,398 | 1.645 |
| Dependent | after | 83/96 | 233 | 1,701,826 | 1,488,128 | 7,673 | 33,483 | 2.701 |

The largest call of `after` in the dependent group comes from one question, on which the model repeated
one search until it reached its turn limit. Nothing had been cut in that conversation yet.

`after` was cheaper in 5 of 8 long sessions and in 1 of 8 dependent ones.

## Before and after the first cut

Right answers, split by whether anything had been cut earlier in that conversation of `after`. `keep` is
shown for the same questions:

| Group | Before any cut: `keep` | `after` | After a cut: `keep` | `after` |
|---|---|---|---|---|
| Short | 83/86 | 83/86 | 34/34 | 28/34 |
| Long | 8/8 | 8/8 | 88/88 | 83/88 |
| Dependent | 28/31 | 26/31 | 51/65 | 57/65 |

This split was not planned. It was made to understand the result.

## What went wrong after a cut

From reading the ledgers of the wrong answers:

- **5 of the 9 short ones are one question.** In `chain-error` the model is asked for the page size of a
  service. `keep` had read the small settings file for the question before and simply had the answer.
  `after` searched for `page_size`, got "No line matches", because the setting is written
  `PAGE_SIZE` and searches mind upper and lower case, and said the files do not have it. Giving
  up after one search is the model's fault. That it had to search at all came from the cut.
- **The 5 long ones are one session** (seed 208). The model read `handlers.py` for every question, also
  for the page size, and took its answers from functions with `page` in their names. The conversation
  before it showed a row of the same call. That may be why it kept to it. One session cannot show it.
- **More garbled searches.** The model sometimes put pieces of its own call syntax into a search pattern,
  which then matches nothing. In `after`: 12 of 76 searches after a cut, and 3 of 60 before one. In
  `keep`: 0 of 76. We do not know why.
- **The dependent questions are hard for this model with either setting.** One wrong service early on makes
  most later answers wrong, so a few slips decide a session: 6 to 12 right for `keep`, 3 to 12 for
  `after`. The advantage of `after` there is as uncertain as its losses. In its worst session (3 of 12) two
  early mistakes came before any cut.

## Why fewer tokens did not cost less

A cut removes text that would have been read from the cache, at 1/40 of the price of fresh input. Text
that is needed again is fresh.

| `after` less `keep`, Rs | Long | Dependent |
|---|---|---|
| Fresh input | +0.626 | +1.097 |
| Cached input | -0.660 | -0.070 |
| Output | +0.020 | +0.029 |
| All | -0.015 | +1.056 |

In the dependent sessions about 62,000 of the 134,000 tokens of tool results that `after` took in were
files whose text had been removed before. `keep` took in 64,000 in all. In the long sessions it hardly
read a file twice, but read about 25% more to begin with.

The same tokens at other prices. This is arithmetic on this run, not a run at those prices:

| | Short: `keep` | `after` | Long: `keep` | `after` | Dependent: `keep` | `after` |
|---|---|---|---|---|---|---|
| Sarvam 105B, cached at 1/40 | 2.897 | 3.122 | 3.216 | 3.201 | 1.645 | 2.701 |
| cached at 1/10 | 3.575 | 3.526 | 5.532 | 3.537 | 2.972 | 3.817 |
| no cache | 11.716 | 8.368 | 33.321 | 7.559 | 18.904 | 17.210 |

So `after` is worth trying where the provider has no cache or a dear one, or where the context window is
small: in the long sessions its largest call was 13,085 tokens, that of `keep` 32,517. It is a setting,
`search = "after"` under `[engines.native]`. The price is some wrong answers, as above.

## What this does not show

- One model, one price list and invented repositories with small files. Conversations of 12 questions.
  A conversation that no longer fits the window was not tested, and there `keep` cannot go on at all.
- **Nothing about a long run of a single message**, such as one big task. `after` never removes anything
  there, because no question is answered until the end.
- Nothing about writing code, or about Claude Code and Codex.
- `after` was not compared with other limits than 2,000 tokens, nor with other wordings of what stays.

## The run

- Rs 17.17 before tax for everything live in round 3, the pilot included. With 18% tax that is Rs 20.26, by
  usage and list price; no bill was checked. The cap was not reached and no seed was left out.
- PROTOCOL-3.md, the runner, the rule and the code in `context/` and `native/` had the same hashes after the
  run as before it. Afterwards only comments changed: the default was `keep` already.
- System prompt and tools were the same in both arms, as the ledgers in `results/round-3-ledgers/` show.
