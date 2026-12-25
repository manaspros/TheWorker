# Results of round 4, 25 December 2026

Model `sarvam-105b`, limit 10,000 tokens. The plan and the rule were written before the run:
[PROTOCOL-4.md](PROTOCOL-4.md). The run was stopped once, for a fault of ours, and the plan was amended before
any answer was read. `uv run python -m bench.round4 --report` prints the numbers again.

## In short

- **The default becomes `auto`**, by the rule: 44 of 58 right against 33 for the better rival, `clear`, at
  Rs 2.09 against Rs 2.26.
- **This is weak evidence.** We planned four or five seeds and paid for four conversations of each arm. The
  whole lead comes from one of them. In the other three `auto` and `clear` have the same number right.
- **Room to keep everything is much better than any remedy.** `keep` had 56 of 58, and cost less: Rs 1.66.
- **On the long edit task every remedy can fail completely.** `auto` did it once in full (13 of 13) and
  once not at all (0 of 13). `clear` had 2 and 0, `summary` 0 and 0, `keep` 12 and 13.
- On questions the remedies lost nothing against `keep`.

So `auto` is what to do when there is no more room. It is not a way to save money at this price, and it is no
reason to rebuild earlier than needed.

## The rule, applied

| Condition | `auto` | `clear`, the better rival | |
|---|---|---|---|
| at least as many right, less 3% of the points (1 of 58) | 44 | 33 | yes |
| no higher cost | Rs 2.093 | Rs 2.264 | yes |

`auto` less each other arm, mean for one conversation, with 95% bootstrap intervals over four conversations:

| Less | Right | Cost, Rs |
|---|---|---|
| `keep` | -3.00 (-9.75 to +0.75) | +0.108 (-0.068 to +0.376) |
| `clear` | +2.75 (0.00 to +8.25) | -0.043 (-0.312 to +0.184) |
| `summary` | +3.25 (0.00 to +9.75) | -0.014 (-0.246 to +0.225) |

All intervals include zero.

## All counts

| Conversations | Arm | Right | Calls | Input tokens | of which cached | Output | Largest call | Rebuilds | Cost, Rs |
|---|---|---|---|---|---|---|---|---|---|
| independent | keep | 15/16 | 30 | 411,932 | 390,560 | 1,084 | 24,145 | 0 | 0.338 |
| independent | auto | 15/16 | 30 | 198,283 | 171,616 | 1,052 | 9,740 | 3 | 0.336 |
| independent | clear | 15/16 | 30 | 178,297 | 153,856 | 1,017 | 9,614 | 2 | 0.308 |
| independent | summary | 15/16 | 36 | 218,827 | 185,920 | 5,144 | 11,855 | 3 | 0.504 |
| dependent | keep | 16/16 | 38 | 505,439 | 490,432 | 1,172 | 21,287 | 0 | 0.302 |
| dependent | auto | 16/16 | 36 | 214,891 | 188,608 | 1,148 | 10,783 | 4 | 0.339 |
| dependent | clear | 16/16 | 37 | 212,616 | 183,232 | 1,108 | 9,839 | 4 | 0.367 |
| dependent | summary | 16/16 | 43 | 259,958 | 213,184 | 5,676 | 11,174 | 3 | 0.663 |
| edit | keep | 25/26 | 20 | 482,685 | 415,168 | 9,620 | 37,994 | 0 | 1.019 |
| edit | auto | 13/26 | 23 | 260,062 | 144,768 | 9,182 | 26,498 | 7 | 1.419 |
| edit | clear | 2/26 | 33 | 284,466 | 160,096 | 12,204 | 21,354 | 8 | 1.589 |
| edit | summary | 0/26 | 22 | 177,715 | 105,024 | 9,134 | 29,179 | 3 | 0.982 |
| **all** | keep | 56/58 | 88 | 1,400,056 | 1,296,160 | 11,876 | 37,994 | 0 | 1.660 |
| **all** | auto | 44/58 | 89 | 673,236 | 504,992 | 11,382 | 26,498 | 14 | 2.093 |
| **all** | clear | 33/58 | 100 | 675,379 | 497,184 | 14,329 | 21,354 | 14 | 2.264 |
| **all** | summary | 31/58 | 101 | 656,500 | 504,128 | 19,954 | 29,179 | 9 | 2.149 |

Right answers, then Rs, then rebuilds:

| Seed | Kind | `keep` | `auto` | `clear` | `summary` |
|---|---|---|---|---|---|
| 401 | independent | 15/16, 0.34, 0 | 15/16, 0.34, 3 | 15/16, 0.31, 2 | 15/16, 0.50, 3 |
| 401 | dependent | 16/16, 0.30, 0 | 16/16, 0.34, 4 | 16/16, 0.37, 4 | 16/16, 0.66, 3 |
| 401 | edit | 12/13, 0.46, 0 | 13/13, 0.96, 5 | 2/13, 0.71, 4 | 0/13, 0.60, 2 |
| 402 | edit | 13/13, 0.56, 0 | 0/13, 0.46, 2 | 0/13, 0.88, 4 | 0/13, 0.38, 1 |

**Distance to the ceiling.** `auto` is 12 points of 58 behind `keep`, all of them on the edit task, and costs
Rs 0.43 more. It sends 52% fewer input tokens. The same tokens at other prices, as arithmetic and not as a
run: with cached text at 1/10 of the price `keep` costs Rs 2.63 and `auto` 2.47, and with no cache Rs 14.30 and
7.02.

## How `auto` failed

On seed 402 the task says to begin with the service that handles delivery slots, and to follow the queues from
there. All four arms first read the first six services of the alphabet. The model took atlas for the right one,
because two of its functions have "slot" in their names. That was wrong, and it was said before any rebuild.
`keep` went on with everything in view, looked at the other services, and found the right start.

In `auto` the conversation was rebuilt right after the mistake. The model read the same six files again and
changed those six services, without following the queues. The first line of each excerpt still said what the
service is for, and none of them said delivery slots. So the rebuild did not cause the mistake, but only the
arm without one put it right. `clear` and `summary` ended with the same six services.

One step of this task reads about 14,000 tokens, more than the whole limit. So a rebuild came every three or
four calls. The product's own limit makes that rarer but does not rule it out.

## Other things seen

- No search pattern was garbled, in 57 searches by all arms. The tool now takes a `path`. Without it, `keep`
  alone had 9 of 74 in round 2.
- `auto` read the same file again 27 times in 91 reads, `clear` 42 times in 111. The model never used `recall`.
  It went back to the files.
- One question was wrong in every arm: the last of the independent ones, a sum with an earlier answer.

## What went wrong in the run

- **The first run was stopped by hand.** The `summary` arm went in a circle on seed 401, because we had not
  given it the rule that the other two had. That took about Rs 5 of the Rs 16.41 there was. The repaired arm
  played the conversation again.
- **Rows of seed 401 were rebuilt from ledgers and bills**, without a model. All ledgers matched. Which of
  two similar calls belongs to which arm was worked out for `keep`, `clear` and `summary`, so their costs on
  the questions of this seed may be off by a little. Their right answers are not affected.
- **The dependent questions of seed 402 are left out.** The cap refused a call when Rs 1.15 was left, because
  it counts each call at the most it could cost. `keep` had not finished. `auto`, `clear` and `summary` had, with
  16 of 16 each, so leaving it out changes no comparison between them.

- **The code has changed since.** After the run `after`, `both` and `cut` were taken out of the engine and the limit
  got another rule, so some files no longer have the hashes in the plan. `uv run python -m bench.recover4` still plays eleven recorded
  conversations through `keep` and `auto` and gets the same ledgers.

## Money

Rs 28.45 before tax, Rs 33.57 with 18% GST, of at most Rs 35: replays 2.40, pilots 10.79, the counted seeds
15.27. The last figure includes the circle and the conversation that was left out. `spend-4.jsonl` has every
call.

## What this means for the setting

- `auto` is the default. Until its limit it is `keep`, byte for byte.
- The limit is three quarters of the model's window and at most 200,000 tokens, or 100,000 when the window is
  not known.
  **This was decided after the run and is not measured.** Before, the limit was where a call is cheapest: about
  50,000 tokens at Sarvam's price. This round shows that a rebuild can also cost the task, and that arithmetic
  did not count it. By our estimate the later rebuild adds at most about Rs 0.01 to a call at Sarvam's price.
  Where cached text is dearer, or the window much larger, it adds more.
  `limit_tokens` under `[context]` in config.toml sets the limit by hand.
- For a long task, a model with a larger window is worth more than any of these remedies.
