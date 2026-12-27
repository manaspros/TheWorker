# Stored names help the search enough. Names given by the asker cost too much

The rule and the questions were fixed in [PROTOCOL-MEMORY-2.md](PROTOCOL-MEMORY-2.md) before anything was run. The test seeds
4 to 13 were run once, on December 27, 2026, with the code of commit b60e2da. No model was called. All numbers are in
[`results/memory-names.json`](results/memory-names.json).

**The shares are assumed.** Nobody has measured how often a real model gives the right other name, or how many names a person
stores.

- **Stored names passed, and they stay:** `worker names`, and the list on the Search page.
- **Names that the asker gives with the question did not pass, and they were taken out.** They helped enough with another name,
  but lost 5 or 6 of 700 questions that used the same name.

**Correction: on the same name this test could not fail for stored names.** Each pair here, also each false one, joined a service to a
word that stands in no message. So every question with the name of the messages got the same text with and without pairs, and
"690 of 700" says nothing about harm. An independent check found this, and found a question that lost its answer through a wrong pair.
What stored names cost the same name is measured in [RESULTS-MEMORY-3.md](RESULTS-MEMORY-3.md). The search was changed after it, so the
numbers for other names below are those of an older search too.

## Right present value in the returned text, 2,000 tokens, after 12 months

| What the search was given | Same name, of 700 | Other name, of 700 | The change names nothing, of 300 |
|---|---|---|---|
| the question alone | 690 | 220 | 290 |
| asker, 0% right names | 685 | **125** | 287 |
| asker, 30% | 684 | 255 | 287 |
| asker, 60% | 684 | 401 | 287 |
| asker, 90% | 684 | 542 | 287 |
| stored, 20% of the pairs | 690 | 289 | 290 |
| stored, 50% | 690 | 405 | 290 |
| stored, 80% | 690 | 541 | 290 |
| stored, 50%, a tenth of them false | 690 | 383 | 290 |

## The rule

Against the question alone, in points, with the 95% interval:

| | Same name (lower end above -1) | Other name (at least 25, lower end above 0) | |
|---|---|---|---|
| asker 0% | -0.7 (**-1.4** to -0.1) | -13.6 (-16.3 to -10.9) | |
| asker 30% | -0.9 (**-1.6** to -0.3) | 5.0 (1.3 to 8.9) | |
| asker 60%, which decides | -0.9 (**-1.6** to -0.3) | 25.9 (21.7 to 30.1) | did not pass |
| asker 90% | -0.9 (**-1.6** to -0.3) | 46.0 (42.0 to 50.0) | |
| stored 20% | 0.0, could not fail | 9.9 (7.6 to 12.1) | |
| stored 50%, which decides | 0.0, could not fail | 26.4 (23.3 to 29.7) | passed, by half a test |
| stored 80% | 0.0, could not fail | 45.9 (42.1 to 49.7) | |
| stored 50%, a tenth false (no vote) | 0.0, could not fail | 23.3 (20.1 to 26.6) | |

## What gets worse

- **Wrong names from the asker do real harm.** With three wrong names, 99 questions that used another name lost their answer and 4
  gained one. Even at 60% right names, 46 were lost and 227 won. The names share 2,000 tokens, and wrong ones take room.
- **The same name can only lose from an asker's names here:** its other name stands in no message. In real talk it sometimes would.
- **False pairs cost about 3 points:** with a tenth of the pairs false, 383 of 700 and not 405. That is below 25 points.
- **Stored pairs lose a few too:** at 80%, 326 questions were won and 5 lost.
- **The margin of the part that passed is small.** 26.4 is 1.4 points above what was asked for, and the interval goes below 25.
- **Most of the gap is still there.** With half of the pairs stored, 295 of 700 questions with another name have no right answer in
  the text. Without any pair the search is as it was.

The text had 1,790 to 1,800 tokens on average and at most 1,847. Where the present value was found, it was nearly always the first
one named for the thing: 405 of 405 with half of the pairs stored.

## What was tuned

On seeds 101 to 103 only, 210 questions of each kind. First all hits were put in one order, which lost answers with the same name (67
of 70 on one seed, not 69) and helped little. Then the names took turns for the room. How large the share of the asked name is, and
that the good hits of every name come before weak ones, was chosen there among nine settings. The one that was kept had 206 of 210
with the same name in every arm, as the search alone, and 28 to 29 points more on other names in the two arms that decide. **Those
seeds did not show the loss that the test found.** After the test nothing was tuned and the test was not run again.

## Speed

With a million texts, 199 questions, on one Windows computer that was busy with other work; one measurement:

| | Median | 95th percentile |
|---|---|---|
| no pairs | 38 ms | 58 ms |
| with 599 pairs stored | 88 ms | 139 ms |

HF08 asks for less than 250 ms.

## Limits

- The messages are made up from some 40 sentence patterns, and each thing has exactly two names.
- We wrote the search, the names and the questions. The rule was fixed first, but nobody else checked it.
- That a value stands in the text does not mean that a model uses it.
- Nobody has tried whether people store pairs, or whether agents propose good ones.

`uv run python -m bench.memory_names --seeds 4 5 6 7 8 9 10 11 12 13` repeats the part about stored names. For the names from the asker,
take the code of commit b60e2da. Taking that part out changed no count of the stored names on seeds 101 to 103.
