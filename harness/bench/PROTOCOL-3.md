# Round 3, the last: taking a search out after the answer

Written before the round 3 run, and **after seeing rounds 1 and 2** ([RESULTS.md](RESULTS.md),
[RESULTS-2.md](RESULTS-2.md)). The new mode, the new questions and the rule were chosen knowing those
results. This is the last round: whatever comes out decides the default, and no further version is tried.

## Why another design

In round 2 `cut` asked the model to say when a search had its answer. Two things went wrong:

- The invitation made the model stop too early. It reported from the wrong file.
- What was left behind called the finding checked and advised against looking again, so the mistake
  stayed.

`after` asks the model nothing.

- While a question is being worked on, the model gets exactly the bytes that `keep` sends. A test
  compares the requests of a first question, for both kinds of server. So the first answer of a
  conversation cannot be made worse, except by chance.
- When the question is answered, and its searches take 2,000 estimated tokens or more, code replaces
  them. The calls stay. In place of each long result stands one line: what was looked at, how much came
  back, that the text was removed, and that the files or `recall` with an ID have it. The answer stays
  as it was given. Results of up to 600 characters stay too, because their line would be as long.
- Nothing says that the answer is right or that no more looking is needed. No quotes are picked out as
  proof: code could only choose lines that share words with the answer, and that is not proof.
- The earlier rules hold: nothing before a write, an approval or a person's message is touched, calls
  and results stay paired, the ledger keeps everything.

`recall` is offered from the start in both arms, together with `note`, as the product does with either
setting. So the tools never change during a conversation, and the cache is lost only from the place of
the cut on.

**A long run of a single message gets nothing from this.** It has no point at which a question has been
answered, so nothing is removed from it.

The limit of 2,000 tokens is the one of round 2, not tuned again.

## What we expect

A pilot was run: one dependent session on seed 200, which is not counted, for Rs 0.39. It was to show
that the server accepts the shortened conversation and that the questions can be answered. `keep` had 11
of 12 right for Rs 0.154, `after` 12 of 12 for Rs 0.234: it sent a third fewer tokens and read files again
that `keep` still had. Nothing was changed because of it.

It shows the risk. At this price a cached token costs 1/40 of a fresh one, so text that has to be read
once more costs as much as keeping it for 40 calls. `after` can win only where later questions seldom
need the same files. We think it may well lose on cost in the dependent sessions.

## Arms and questions

`keep` and `after`, on seeds 201 to 208, never used before.

| Group | What | Seeds | Questions an arm |
|---|---|---|---|
| Short | the 5 single questions and the 3 five-question conversations of round 2 | 201 to 206 | 120 |
| Long | the twelve questions of round 2, on twelve services | 201 to 208 | 96 |
| Dependent | new: twelve questions along a chain of three services | 201 to 208 | 96 |

Round 2 said that a long session of dependent questions was not tested. In the new one nearly every
question needs an earlier answer ("that second service"), and several need another line of a file that was
read for an earlier question, which is where a removed text can hurt. The last question needs one number
found early and one not asked for yet.

Model, settings, limits, judging and separate caches and stores are those of round 2. Three
conversations run at a time, shuffled inside each seed, seed after seed.

## The rule for the default, fixed before the run

It is `judge` in `round3.py`, and it is tested. The default becomes `after` if all of this is true:

1. **Right answers:** in each of the three groups `after` has at most 3% fewer than `keep`: 3 of 120
   short, 2 of 96 long, 2 of 96 dependent.
2. **Cost:** in the long group and in the dependent group, each by itself, the total cost of `after` is
   lower than that of `keep`, over at least 6 finished sessions.

Otherwise the default is `keep`. Cost in the short group is reported and does not decide.

## What is reported, but does not decide

- Input tokens and the largest single call, which matter for models with a small context window.
- The cost of the same tokens if cached input cost 1/10 of fresh input, and with no cache at all. This
  is arithmetic on this run, not a run at those prices.
- How many of the sessions were cheaper, paired differences with 95% bootstrap intervals, cuts made, and
  tokens read and not sent again, from the ledgers.
- Every wrong answer.

## Money

At most Rs 25 with tax for everything live in round 3. `round3.py` refuses a call that could take the
total past Rs 21 before tax (Rs 24.78 with 18% tax). `spend-3.jsonl` has every live call, the pilot
included. If the cap stops a seed, that seed is left out and this is said.
