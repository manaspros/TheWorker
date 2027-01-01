# The rule for saving work: results

Simulated jobs, not real ones. Tokens per job, the mean over the 20 test seeds. Lower is better.

## Round 1 (bench/PROTOCOL-SAVED.md): it did not pass

`K` was 2, the lowest of the choices. Numbers: `results/saved-round-1.json`.

| population | never | at once | the rule | rule below never | rule below at once |
|---|---:|---:|---:|---:|---:|
| ends soon | 147,141 | 119,910 | 136,887 | 20 of 20 | 0 of 20 |
| rare | 581,957 | 140,395 | 412,596 | 20 of 20 | 0 of 20 |
| judgement | 1,472,269 | 2,663,363 | 1,579,700 | 0 of 20 | 20 of 20 |
| stable | 3,017,434 | 184,841 | 607,046 | 20 of 20 | 0 of 20 |
| drifting | 2,955,253 | 1,225,879 | 2,595,469 | 20 of 20 | 0 of 20 |
| **mix** | 860,308 | 567,317 | 578,396 | 20 of 20 | 4 of 20 |

So the rule did not spend less than saving at once. Two reasons. It waited too long before the first try, as making costs only about one
run. And every try counted against it for good, also one whose script had worked for weeks before it went stale, so on drifting jobs it
gave up for nothing.

## Round 2 (bench/PROTOCOL-SAVED-2.md): it passes

Same jobs and shares, new test seeds 201 to 220. Chosen on the tuning seeds: `K` = 1, wait 1, give up after 5 tries; and a script that
did 2 runs is no failed try. Numbers: `results/saved.json`.

| population | never | at once | the rule | rule below never | rule below at once |
|---|---:|---:|---:|---:|---:|
| ends soon | 148,885 | 122,105 | 130,945 | 20 of 20 | 0 of 20 |
| rare | 585,217 | 140,607 | 182,572 | 20 of 20 | 0 of 20 |
| judgement | 1,510,031 | 2,737,870 | 1,702,438 | 0 of 20 | 20 of 20 |
| stable | 2,939,105 | 182,802 | 233,385 | 20 of 20 | 0 of 20 |
| drifting | 2,960,125 | 1,231,984 | 1,537,988 | 20 of 20 | 0 of 20 |
| **mix** | 859,907 | 579,734 | 457,590 | 20 of 20 | 20 of 20 |

## What this does and does not say

- The rule wins the mix because it stops paying for jobs that no script can do. On each of the other four populations alone, saving at
  once spends less, as it does not wait for a first proof.
- On jobs that need judgement, never saving is cheapest. The rule loses 13% to it there, saving at once 81%.
- All three chosen numbers are at the edge of the ranges that were tried.
- The shares of the populations are assumed. With fewer jobs that need judgement, saving at once would do better; with more jobs that
  never come back (a job done once is not in these numbers: its mean is 3), the rule would do better.
- The simulation counts a script that passes as right. A script that passes its checks and does the wrong thing is not in it.
- Made-up jobs. Nothing here is a measurement with a real model.
