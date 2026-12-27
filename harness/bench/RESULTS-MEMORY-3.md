# Wrong pairs of names cost answers to the name that was asked. Repaired, and measured again

The rule and the questions were fixed in [PROTOCOL-MEMORY-3.md](PROTOCOL-MEMORY-3.md) before anything was run. No model was called.
**What is stored in each arm is assumed.** Nobody has measured what pairs people store, or how many of them are wrong.

- **The first run failed.** With the search as an independent check had it (commit 9681904), whole questions with the name of the messages
  lost 48 of 700 answers when all pairs were false, and 9 when a tenth was.
- **The second run, after the repair and on new seeds, passed.** No question with the name of the messages lost its answer in any arm.
  With half of the pairs stored, questions with the other name were right 423 of 700 times instead of 217 (short) and 376 instead of 162
  (whole sentences). Pairs also cost some of those: up to 9 of 700 lost an answer that was found without them.

Present values in the returned text, each of 700 questions, month 12 of a simulated year. The last column has the 95% interval, from
draws of whole facts.

### First run: the search as checked, seeds 14 to 23

| Question | Pairs stored | Same name | won, lost | Other name | won, lost | Points for other names |
|---|---|---|---|---|---|---|
| short | none | 692 |  | 216 |  |  |
| short | half, all right | 692 | +0 −0 | 428 | +216 −4 | 30.3 (26.9 to 33.9) |
| short | all, all right | 692 | +0 −0 | 642 | +430 −4 | 60.9 (57.1 to 64.6) |
| short | all, a tenth false | 691 | +0 −1 | 593 | +380 −3 | 53.9 (50.1 to 57.6) |
| short | 30, all false | 690 | +0 −2 | 216 | +0 −0 | 0.0 (0.0 to 0.0) |
| whole sentence | none | 646 |  | 144 |  |  |
| whole sentence | half, all right | 646 | +0 −0 | 394 | +252 −2 | 35.7 (32.3 to 39.3) |
| whole sentence | all, all right | 646 | +0 −0 | 637 | +495 −2 | 70.4 (67.0 to 73.9) |
| whole sentence | all, a tenth false | 637 | +0 −9 | 580 | +439 −3 | 62.3 (58.6 to 66.0) |
| whole sentence | 30, all false | 598 | +0 −48 | 144 | +0 −0 | 0.0 (0.0 to 0.0) |

### Second run: the repaired search, seeds 24 to 33

| Question | Pairs stored | Same name | won, lost | Other name | won, lost | Points for other names |
|---|---|---|---|---|---|---|
| short | none | 686 |  | 217 |  |  |
| short | half, all right | 686 | +0 −0 | 423 | +206 −0 | 29.4 (26.1 to 32.9) |
| short | all, all right | 686 | +0 −0 | 641 | +426 −2 | 60.6 (57.0 to 64.3) |
| short | all, a tenth false | 686 | +0 −0 | 608 | +393 −2 | 55.9 (52.1 to 59.6) |
| short | 30, all false | 686 | +0 −0 | 217 | +0 −0 | 0.0 (0.0 to 0.0) |
| whole sentence | none | 619 |  | 162 |  |  |
| whole sentence | half, all right | 619 | +0 −0 | 376 | +221 −7 | 30.6 (27.1 to 34.1) |
| whole sentence | all, all right | 619 | +0 −0 | 612 | +459 −9 | 64.3 (60.6 to 68.0) |
| whole sentence | all, a tenth false | 619 | +0 −0 | 563 | +410 −9 | 57.3 (53.4 to 61.1) |
| whole sentence | 30, all false | 619 | +0 −0 | 162 | +0 −0 | 0.0 (0.0 to 0.0) |

## What was wrong

1. A word of the question that stands in no message, such as "remind", was taken for an unknown name. The asked name then kept only 30%
   of the room, not 80%.
2. With that repaired, false pairs still cost 9 of 420 on the tuning seeds. The answers that were lost stood in the last lines, and any
   share for another name takes those. Two other ways were tried there: 90% for the asked name lost 2 and 4 of 420, and letting texts
   with nothing but the other name wait lost 13.
3. So the asked name now shares no room, if texts have it: everything that the search shows without pairs stays. The other name gets
   what is left of the 2,000 tokens.

**After that the same name cannot lose by a pair while texts have it. A zero in the second run says that the rule works as written, not
that wrong pairs were measured to be harmless.** What it costs is on the other side, and this test does not see it: when both names are in
the texts, as after a rename, only a few lines are left for the name that was not asked. How often that hides a newer value was not
measured.

If no text has the asked name, the other names get 80% of the room and share it. So a wrong pair can still take room from a right one there.

## Speed

A million texts, 599 pairs, 200 questions, one Windows computer that was busy with other work: 95 of 100 answers took 133 ms or less with
pairs, and 51 ms without. The slowest took 173 ms.

## Limits

- The messages are made up from some 40 sentence patterns, the whole questions from 8.
- We wrote the search, the pairs and the questions. The rule was fixed first. Somebody else found what this repairs.
- That a value stands in the text does not mean that a model uses it.

Raw numbers: [`results/memory-names-2-before.json`](results/memory-names-2-before.json) and
[`results/memory-names-2.json`](results/memory-names-2.json). `uv run python -m bench.memory_names_2 --seeds 24 25 26 27 28 29 30 31 32 33` repeats
the second run, at no cost. For the first, take the code of commit 36964b3 and seeds 14 to 23.
