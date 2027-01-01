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
