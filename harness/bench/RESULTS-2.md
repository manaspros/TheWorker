# Results of round 2, 25 December 2026

Model `sarvam-105b`. 8 new repositories, 56 conversations and 216 questions an arm, 432 answers. The plan
and the rule were written before the run and after seeing round 1: [PROTOCOL-2.md](PROTOCOL-2.md). Round 1
is in [RESULTS.md](RESULTS.md), unchanged. `uv run python -m bench.round2 --report` prints the numbers again.

## In short

- **The default is now `keep`: nothing is removed.** The rule asks `cut` to hold in short and in long
  conversations. It held only in the long ones.
- **Short conversations: `cut` lost.** 102 of 120 correct against 117, and it cost 12% more. It was better
  than `keep` in none of the 48 conversations and worse in 8.
- **Long sessions: `cut` won.** 96 of 96 correct in both arms, at about half the cost (Rs 1.80 against
  Rs 3.53), and cheaper in 8 of 8 sessions.
- **Most of that saving is not the cut itself.** `cut` also read half as much. See below.
- **The loop of round 1 did not come back.** All 20 questions with an absent answer were right in both
  arms, none took `cut` more than 7 calls, and no run met its turn limit.

## The rule, applied

| Group | Condition | `keep` | `cut` | |
|---|---|---|---|---|
| Short | at most 3 fewer correct of 120 | 117 | 102 | no |
| | cost at most 10% above `keep` | Rs 3.043 | Rs 3.417 (+12%) | no |
| Long | at most 2 fewer correct of 96 | 96 | 96 | yes |
| | total cost lower | Rs 3.533 | Rs 1.804 | yes |
| | cheaper in at least 6 of 8 sessions | | 8 of 8 | yes |

Only long holds, so the default is `keep`, and `cut` is a setting for long sessions: `search = "cut"`
under `[engines.native]` in config.toml. Read the next section before using it.

`cut` less `keep`, mean per conversation, with 95% bootstrap intervals:

| Group | Input tokens | Cost, Rs | Correct answers |
|---|---|---|---|
| Short (48) | -4,662 (-12,920 to +2,638) | +0.008 (-0.008 to +0.024) | -0.31 (-0.58 to -0.10) |
| Long (8) | -338,656 (-397,468 to -288,596) | -0.216 (-0.253 to -0.175) | 0 |

## Why `cut` gave wrong answers

15 of its 18 wrong answers are in one kind of conversation, `chain-queue`. The ledgers show the same
steps for 5 of the 6 seeds: asked how often a service retries, the model reads the wrong file,
`handlers.py`. That file is large, so the harness says that the search is large and that the model should
report if it has its answer. It reports "no fixed number of retries", with real lines from that file. The
text is cut, and it answers from its own report.

`keep` opened the right file, `config.py`, at once for 4 of the 6 seeds. For the other two it opened
`handlers.py` as well: once it searched on and was right, once it stopped and was wrong.

Four things follow:

- **Part of the damage comes before any cut.** These were the first cuts of their conversations, so when
  `cut` chose the wrong file nothing had been removed yet. What differed until then was that arm's
  instructions and its two extra tools. With 6 seeds, chance is possible too.
- **The invitation to report makes the model stop too early.** In the 33 short questions where a cut was
  made, `cut` had 22 right and `keep` 32 on the same questions.
- **A checked quote is not a proven answer.** The check shows that the lines are in the file. It does not
  show that they answer the question. These wrong findings passed it.
- **The mistake stays.** Later questions built on the wrong finding, and the text that could have
  corrected it was gone.

The repair may have made this worse. What a cut leaves behind now says not to repeat the steps and to
answer if the finding settles the question. That ended the loop, and it also gives a wrong finding more
weight. This round cannot tell, because the unrepaired cut was not run on these seeds. In round 1, on
other seeds, it had 13 of 15 on `chain-queue`.

Without `chain-queue`, `cut` had 87 of 90 against 90 of 90, at about the same cost (Rs 2.55 and Rs 2.60).
One of its wrong answers was "147 seconds" where only the number was asked for.

## Where the saving in long sessions came from

The rows and the ledgers of the 8 long sessions together:

| | `keep` | `cut` | Difference in cost, Rs |
|---|---|---|---|
| Fresh input tokens | 254,980 | 137,284 | -1.177 |
| Cached input tokens | 3,372,768 | 781,216 | -0.648 |
| Output tokens | 5,602 | 9,440 | +0.096 |
| Tokens of tool results that came in (estimate) | 169,884 | 82,019 | |
| Tokens not sent again because of cuts (estimate) | 0 | 1,524,690 | |

About two thirds of the saving is fresh input: `cut` read about half as much text to begin with. A cut
removes only text that would have been read from the cache afterwards, at 1/40 of the price. By the
harness's estimate, which runs low for code, that is worth about Rs 0.4 of the Rs 1.73 saved.

**So the cut removes many tokens, and at this price little money. The larger part comes with the model
searching more narrowly.** That may be caused by the cut, which leaves no example of reading whole files
in the conversation, or by the different instructions of that arm, which changed the choice of files in
`chain-queue` before any cut. An arm with the same instructions
and no cuts would tell; it was not run. This also corrects round 1, whose RESULTS.md credits the long
sessions to cutting: each of them had only one cut, in the first question.

## All counts

### Short: one and five questions

| Task | Arm | Correct | Calls | Input tokens | of which cached | Output | Largest call | Repeated looks | Cost, Rs |
|---|---|---|---|---|---|---|---|---|---|
| chain-compare | keep | 30/30 | 66 | 200,753 | 175,360 | 1,561 | 8,127 | 0 | 0.337 |
| chain-compare | cut | 30/30 | 69 | 276,504 | 242,720 | 1,571 | 8,294 | 0 | 0.438 |
| chain-error | keep | 30/30 | 66 | 461,704 | 403,424 | 1,916 | 13,724 | 3 | 0.732 |
| chain-error | cut | 28/30 | 75 | 181,895 | 116,000 | 3,411 | 7,071 | 5 | 0.773 |
| chain-queue | keep | 27/30 | 71 | 269,938 | 242,336 | 4,249 | 12,914 | 4 | 0.443 |
| chain-queue | cut | 15/30 | 84 | 210,947 | 144,320 | 6,769 | 7,400 | 5 | 0.872 |
| one-absent | keep | 6/6 | 24 | 117,548 | 64,288 | 1,041 | 11,117 | 0 | 0.575 |
| one-absent | cut | 6/6 | 31 | 85,361 | 56,896 | 1,286 | 10,837 | 1 | 0.331 |
| one-followed | keep | 6/6 | 23 | 71,633 | 38,208 | 880 | 10,315 | 0 | 0.366 |
| one-followed | cut | 6/6 | 32 | 138,601 | 89,568 | 1,788 | 10,918 | 0 | 0.557 |
| one-hindi | keep | 6/6 | 18 | 15,493 | 10,880 | 417 | 1,079 | 0 | 0.059 |
| one-hindi | cut | 6/6 | 19 | 25,099 | 19,840 | 797 | 1,755 | 0 | 0.077 |
| one-joined | keep | 6/6 | 28 | 50,380 | 35,808 | 1,468 | 4,724 | 3 | 0.191 |
| one-joined | cut | 6/6 | 26 | 48,583 | 37,504 | 1,213 | 3,101 | 1 | 0.150 |
| one-setting | keep | 6/6 | 19 | 43,180 | 11,200 | 742 | 10,283 | 0 | 0.341 |
| one-setting | cut | 5/6 | 21 | 39,868 | 20,352 | 704 | 10,683 | 0 | 0.218 |
| **all** | keep | 117/120 | 315 | 1,230,629 | 981,504 | 12,274 | 13,724 | 10 | 3.043 |
| **all** | cut | 102/120 | 357 | 1,006,858 | 727,200 | 17,539 | 10,918 | 12 | 3.417 |

### Long: twelve questions

| Seed | Arm | Correct | Input tokens | Cost, Rs | Cuts |
|---|---|---|---|---|---|
| 101 | keep | 12/12 | 519,268 | 0.464 | 0 |
| 101 | cut | 12/12 | 81,288 | 0.187 | 2 |
| 102 | keep | 12/12 | 423,317 | 0.434 | 0 |
| 102 | cut | 12/12 | 97,947 | 0.147 | 1 |
| 103 | keep | 12/12 | 379,301 | 0.388 | 0 |
| 103 | cut | 12/12 | 132,553 | 0.173 | 1 |
| 104 | keep | 12/12 | 615,997 | 0.519 | 0 |
| 104 | cut | 12/12 | 120,733 | 0.263 | 3 |
| 105 | keep | 12/12 | 423,090 | 0.436 | 0 |
| 105 | cut | 12/12 | 92,521 | 0.280 | 4 |
| 106 | keep | 12/12 | 422,242 | 0.429 | 0 |
| 106 | cut | 12/12 | 143,070 | 0.223 | 2 |
| 107 | keep | 12/12 | 422,768 | 0.434 | 0 |
| 107 | cut | 12/12 | 139,741 | 0.327 | 4 |
| 108 | keep | 12/12 | 421,765 | 0.430 | 0 |
| 108 | cut | 12/12 | 110,647 | 0.204 | 2 |

`keep` made 203 calls in these sessions and `cut` 257. The largest single call was 35,587 tokens for
`keep` and 8,821 for `cut`. With a model that has a small context window that matters by itself; it
was not tested.

## What this does not show

- One model, one price list and invented repositories. The questions of a long session name their
  service and hardly build on each other. Those of `chain-queue` do, and there `cut` failed. **A long
  session made of dependent questions was not tested, and `cut` could fail in it in the same way.**
- Nothing about writing code, about `find`, or about Claude Code and Codex.
- The limit of 2,000 tokens was not compared with another. The 52 cuts of this round took out 2,212
  estimated tokens or more each.
- The page-size question was reworded for both arms, so the counts of the two rounds should not be
  added up.

## The run

- Rs 13.34 before tax for everything live in round 2: replays of the fault, checks of the repair and the
  run. With 18% tax that is Rs 15.74, by usage and list price; no bill was checked. The cap was not
  reached and no seed was left out.
- PROTOCOL-2.md, the runner, the rule and the product code had the same hashes after the run as before it.
  Afterwards the default was set, with two comments that explain it.
- The ledger of every conversation is in `results/round-2-ledgers/`.

## Changes after the run

After a review, the product code was changed: keys are hidden before anything is stored or sent to a
model, more patterns are searched in a process of their own, paid searches made through `worker mcp`
are recorded for their run, and chats are not offered the tools of a task. The round was not repeated
and its numbers were not changed. We checked whether the changes could alter them:

- All 696 looks in the ledgers (searches, file reads, lists) were made again on the same generated
  repositories with the new code. Every result was the same text. One more look had been answered
  briefly in the run and was not compared.
- None of the 424 generated files holds anything that the new code hides.
- The tools offered to both arms have the same digest as in the ledgers, and the system prompts hold
  nothing that is hidden.

So we know of no way in which the changes affect the answers, tokens or cost. They can affect the time:
a pattern with a group, a set or a `?` now starts a process, which took about 0.3 seconds here.
