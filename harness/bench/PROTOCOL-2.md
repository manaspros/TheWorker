# Round 2: the repaired cut against keeping everything

Written before the round 2 run, and **after seeing round 1** ([PROTOCOL.md](PROTOCOL.md),
[RESULTS.md](RESULTS.md)). The repair, the limit, the questions and the rule below were all chosen
knowing those results. Round 1 stays as it was published.

## Why a second round

1. Round 1 found a fault: after a cut, `cut` often searched for the same thing again until it ran out
   of turns.
2. Round 1 was decided by three long sessions.
3. Its rows hold something RESULTS.md does not say. In each of the three long sessions `cut` made one
   cut, in the first question, of about 3,500 tokens. That is far too little to explain the difference
   of 1.5 million input tokens. After that first question `cut` searched with narrow patterns and `keep`
   read whole files. So most of the gain came with reading less, and round 1 cannot say
   whether the cut caused that. Round 2 keeps every conversation's ledger so that the two can be told
   apart.

## What changed in the product since round 1

- What a cut leaves behind now lists the steps taken, each with its number of hits or lines, the
  status, and a sentence saying that the steps were done and their text removed.
- The same look again after a cut, with the same result, is answered in one or two sentences. Asked for
  once more, the text is given in full. A new message from the person ends this: another question may
  need the same file.
- A second "absent" report of the same question stores nothing new and asks for the answer.
- A search under 2,000 estimated tokens is not cut, and the model is asked to report only from that size
  on. It is one number in config.toml: `cut_over_tokens` under `[context]`.

### Why 2,000

In round 1 the conversations with a single cut removed between 222 and 1,210 tokens (10 of them), or
3,325 and more. Nothing lay between, so every limit in that gap would have treated those rows alike.
2,000 is a plain number inside it. What the rows say about the two sides:

- In the 11 conversations whose cuts removed 1,210 tokens or less on average, `cut` made 1 to 7 more
  calls than `keep` and cost more in 8.
- Above the gap only the three long sessions gained clearly. Large cuts near the end of a short
  conversation lost money too, because no later call earned them back. At this price a cut of 3,000
  tokens needs about 9 later calls to pay for its report. So **the size limit removes one kind of
  loss, not the other**, and the short conversations are judged separately below.

The fault was replayed live on the old code before the repair (seeds 1 and 3, 4 of 4 runs looped) and
once more after it (5 of 5 answered). The recorded calls are a test now.

## Arms and questions

`keep` and the new `cut`, as in round 1. `find` is left out: with its price in round 1 it does not fit
the money.

- Seeds 101 to 108, never used before.
- **Long**: the twelve-question session, on all 8 seeds. 8 sessions and 96 questions an arm.
- **Short**: the 5 single questions and the 3 five-question conversations, on seeds 101 to 106. 48
  conversations and 120 questions an arm.
- One question is worded differently from round 1. "How large is a page in the X service?" was often
  taken to be about functions with `page` in their names, in both arms, and later questions built on
  the wrong answer. It is now "What page size is configured for the X service?".

Model, settings, limits, judging and separate caches and stores are those of round 1. Three
conversations run at a time instead of two, in a shuffled order inside each seed, seed after seed.

## The rule for the default, fixed before the run

It is `judge` in `round2.py`, and it is tested. Short and long are judged separately:

| Group | `cut` holds if all of these are true |
|---|---|
| Short | at most 3% fewer correct answers than `keep` (3 of 120), and total cost at most 10% above `keep` |
| Long | at most 3% fewer correct answers than `keep` (2 of 96), and total cost below `keep`, and cheaper than `keep` in at least 3 of every 4 sessions (6 of 8), and at least 6 sessions finished |

- Both hold: the default is `cut`.
- Only long holds: the default is `keep`, and `cut` is recommended for long sessions, as a setting.
- Only short holds, or neither: the default is `keep`.

There is no automatic mix by length: the program cannot know how long a conversation will become, and
a switch in the middle of one would be something this round did not measure. The 10% for short
conversations is there because `cut` carries two more tools in its prompt, which short conversations
cannot earn back. Six of eight sessions are asked for so that one session cannot decide.

## What is reported

The counts of round 1 for each group, every long session by itself, paired differences with 95%
bootstrap intervals, and from the ledgers: cuts made, tokens of tool results that came in, and tokens
not sent again because of cuts. If the arms differ in how much they read, this is said, and that part of
the difference is not credited to the cut.

## Money

At most Rs 25 with tax for everything live in round 2. `round2.py` refuses a call that could take the
total past Rs 21 before tax (Rs 24.78 with 18% tax). `spend-2.jsonl` has every live call, the replays of
the fault and the checks of the repair included: Rs 1.54 before this run. If the cap stops a seed, that
seed is left out and this is said.
