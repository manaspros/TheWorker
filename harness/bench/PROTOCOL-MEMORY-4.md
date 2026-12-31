# Does it help when older texts count less, and when neighbouring words count more?

Written and committed before either part was built or measured. The results will be in RESULTS-MEMORY-4.md, whatever they are.

Two changes to the order of what the search finds:

- **Age.** The relevance of a text is multiplied by `least + (1 - least) * 0.5 ** (age in days / half_life_days)`. Age changes only the order
  and who gets the room. It never turns a match into no match.
- **Neighbouring words.** The relevance of the best 200 texts rises by at most half, by the share of the question's neighbouring word
  pairs that the text keeps side by side in the same order.

## What could go wrong

Age can bury the only text that answers, because it is old. Our earlier tests can hardly show that: a year is short, and with 2,000
tokens there is room for much. So this test has a longer time and a smaller room.

## The worlds

- **One year:** `bench/memory_world.py`, unchanged (its SHA-256 is in PROTOCOL-MEMORY-2.md), asked at the end of month 12.
- **Three years:** the same year, then 24 more months of talk that names the same things and attributes and decides nothing, as many
  messages in each month as in the year before. Asked at the end of month 36. Every present value is then at least two years old. No value
  of any fact stands in the added talk.

Each question is asked in the two forms of PROTOCOL-MEMORY-3.md, short and as a sentence. Kinds: changed, unchanged and implied, with the
name of the messages. No stored pairs of names. No model.

## What is measured

- **Right in 2,000 tokens:** the present value stands in the returned text. The room that an agent gets today.
- **Right in 400 tokens:** the same with a room of 400. Order matters here.
- **First:** of the values that this fact ever had, the first one in the text is the present one.

Arms: `before` (both off), `age`, `neighbours`, `both`. All differences are to `before`, paired by question, in points, with the 95% interval
over whole facts as in `bench/memory.py`.

## Seeds

- 101 to 106: for choosing `half_life_days` and `least`, and only these. All combinations that were tried are published.
- **34 to 43: run once, after the last change to the search.**

## The rule

**No harm**, for each arm, in both worlds and both forms: for unchanged facts, the lower end of the interval is above -1 point at 2,000 tokens
and above -3 points at 400 tokens. For changed and implied facts at 2,000 tokens also above -1.

**Gain**, in the mean over both worlds and forms, for changed facts: First or Right in 400 tokens rises, with the lower end above 0.

- **Neighbouring words** stay only with no harm and a gain, and if 95 of 100 searches over 1,000,000 texts still answer in under 250 ms (HF08).
  Otherwise they are taken out.
- **Age** was asked for by the owner of the project, so it is on if it does no harm. If there is no gain, that is said wherever it is described. If it does
  harm, it is off and can be switched on.
- If both stay, `both` must also do no harm. Otherwise only age stays.
- There is no second run on the test seeds. If a fault in the test itself is found after it, that is published with both results.

HF07, HF09 and HF22 must still pass with what stays.

## Limits known before

The messages come from some 40 sentence patterns, by us. Real talk is messier. We wrote the search, the test and this rule.
