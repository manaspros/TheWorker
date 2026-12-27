# A notebook of decisions did not find enough more than the search

The rule and the questions were fixed in [PROTOCOL-MEMORY.md](PROTOCOL-MEMORY.md) before anything was run. The
test seeds 1, 2 and 3 were run once, on December 27, 2026. No model was called, so this says what stands in the
returned text and not what a model makes of it. All numbers are in [`results/memory.json`](results/memory.json).

**Facts did not pass, and they were taken out.** `worker remember` stores a dated note instead, which the search finds.

## Right present value in the returned text, 2,000 tokens, after 12 months

A fifth of the decisions had passed a door (20%). The other arms are below.

| Questions | search alone | facts + search | perfect notebook |
|---|---|---|---|
| changed, same name | 118 of 120 | 118 of 120 | 120 of 120 |
| changed, other words for it | 54 of 120 | 63 of 120 | 120 of 120 |
| unchanged, same name | 90 of 90 | 90 of 90 | 90 of 90 |
| unchanged, other words for it | 23 of 90 | 33 of 90 | 90 of 90 |
| the change names nothing | 87 of 90 | 87 of 90 | 90 of 90 |

For the 90 questions without an answer, no arm showed a fact that does not exist. With nothing at all, 0 of 510 are
right.

## The rule

Facts minus search, in points, with the 95% interval:

| Door share | changed (at least 5, interval above 0) | unchanged (interval above -3) |
|---|---|---|
| 5% | 0.4 (0.0 to 1.2) | 0.6 (0.0 to 1.7) |
| 10% | 1.7 (0.4 to 3.3) | 2.8 (0.6 to 5.6) |
| **20%, which decides** | **3.8 (1.2 to 6.7)** | 5.6 (2.8 to 8.9) |
| 40% | 7.5 (4.2 to 11.2) | 13.9 (9.4 to 18.9) |

At 20% the gain is real but smaller than the 5 points that were asked for. **40% is the smallest share measured that
pays**: two of five decisions would have to be written down by hand. Nobody has measured what share people reach.

## What the table does not show at first

- **The notebook often put an old value first.** A change that did not pass the door leaves the old fact standing as
  present. Among the 120 changed values asked by name, the first value in the text was the present one 83 times with
  facts at 20%, and 112 times with the search alone. It gets worse with a larger share: 67 times at 40%. This had no vote in
  the rule, but it is the stronger reason against facts in a prompt.
- **The whole gain comes from other words, and partly from the small size of the test.** When the question uses another
  name for the thing, only the word "port" matches. A notebook of some 40 facts can then simply show all its ports, and the right one
  is among them. A notebook of a thousand facts could not.
- **False facts do harm.** With every tenth fact wrong, facts were right on 178 of 240 changed values, not 181. The
  search alone had 172.
- **With room for 400 tokens in all**, facts were right on 120 of 240 changed values and the search alone on 107. On
  unchanged values asked by name facts lost: 61 of 90, not 73.

## The search by itself (HF07)

| | Month 1 | Month 12 |
|---|---|---|
| Same name, changed and unchanged | 209 of 210 | 208 of 210 |
| Other words, changed and unchanged | 152 of 210 | 77 of 210 |
| The change names nothing | 89 of 90 | 87 of 90 |

It holds: at least 95% were asked for in month 1, and month 12 is 0.5 points lower (interval -1.9 to 1.0; above -3
was asked for). **With other words the search fails for most questions after a year.** It looks for words and does not know
that "invoices" means billing. Whoever asks has to try the other name. What was
built against that since: [RESULTS-MEMORY-2.md](RESULTS-MEMORY-2.md).

## What was tuned

On seeds 101 to 103 only. The search put newer lines that share just the common word before older ones with the rare
word. Changing that raised it from 200 to 206 of 210 at month 12 there. For facts, a word counts as common from half
of the names on, not from a fifth, which gave them 0.4 points more. Before the first run the types of two variables in
the generator were corrected. Every message and question stayed the same, but the file has a new hash.

## Limits

- The messages are made up from some 40 sentence patterns. Real talk is messier.
- We wrote the search, the notebook and the questions. The rule was fixed first, but nobody else checked it.
- That a value stands in the text does not mean that a model uses it.

`uv run python -m bench.memory --seeds 1 2 3` repeats the part about the search. For the facts, take the code of commit
1ee0fb4.
