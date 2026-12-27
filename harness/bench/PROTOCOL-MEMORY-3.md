# Do stored names make the search worse for the name that was asked?

Written and committed before the first run, also before the first run for tuning. The results will be in
[RESULTS-MEMORY-3.md](RESULTS-MEMORY-3.md).

[PROTOCOL-MEMORY-2.md](PROTOCOL-MEMORY-2.md) asked for less than 1 point of loss on the same name. **For stored names that could not
fail.** Each pair there joined a service to a word that stands in no message, the false pairs too. So a question with the name of
the messages got the same text with and without pairs. An independent check found this, and also found a question that did lose its
answer: "Which port does billing listen on?", with a wrong pair for billing. This is the harder check.

## What is harder

- **False pairs join two services that both stand in the messages.** A question about one of them then also gets the texts of the other.
- **Whole sentences.** Each question is asked twice: short, as before, and as a sentence that a person would write, with at least one word
  that stands in no message ("Could you remind me which port billing is using nowadays?").
- **All names have a pair**, except in the arm that measures the gain.

## The questions

The generator `bench/memory_world.py`, unchanged (its SHA-256 is in PROTOCOL-MEMORY-2.md), at the end of month 12. Ten seeds give 700
questions with the same name and the same 700 with another name, each in both forms. 2,000 tokens, no model.

| Arm | Pairs that are stored |
|---|---|
| alone | none |
| right 50 | half of the 60 names with their other name |
| right 100 | all 60 |
| a tenth false | all 60, but every tenth is joined to another service instead |
| only false | the 60 names in 30 pairs, each of two services that have nothing to do with each other |

**These shares are assumed. Nobody has measured what people store.** Every place that publishes a number from here says so.

## Seeds

- **14 to 23: run once, with the search as it was checked** (commit 9681904).
- 101 to 106: for the repair, and only these.
- **24 to 33: run once, after the last change to the search.**

Both results are published.

## The rule

What is right, and the intervals, are as in PROTOCOL-MEMORY-2.md. It holds if in **both** forms

1. on the same name the lower end of the interval is above -1 point in each of the four arms with pairs, also with only false ones, and
2. on other names "right 50" is at least 25 points better than alone, with the lower end above 0.

If the first run fails, the cause is repaired. If the run after the repair fails too, that is published and said wherever stored names
are described, there is no third run, and whether they stay is decided by somebody else than who built them.
