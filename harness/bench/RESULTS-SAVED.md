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

## Round 2 (bench/PROTOCOL-SAVED-2.md): passed its protocol, but see round 3

Same jobs and shares, new test seeds 201 to 220. Chosen on the tuning seeds: `K` = 1, wait 1, give up after 5 tries; and a script that
did 2 runs is no failed try. Numbers: `results/saved.json` of that commit.

| population | never | at once | the rule | rule below never | rule below at once |
|---|---:|---:|---:|---:|---:|
| ends soon | 148,885 | 122,105 | 130,945 | 20 of 20 | 0 of 20 |
| rare | 585,217 | 140,607 | 182,572 | 20 of 20 | 0 of 20 |
| judgement | 1,510,031 | 2,737,870 | 1,702,438 | 0 of 20 | 20 of 20 |
| stable | 2,939,105 | 182,802 | 233,385 | 20 of 20 | 0 of 20 |
| drifting | 2,960,125 | 1,231,984 | 1,537,988 | 20 of 20 | 0 of 20 |
| **mix** | 859,907 | 579,734 | 457,590 | 20 of 20 | 20 of 20 |

## Round 3 (bench/PROTOCOL-SAVED-3.md): the rule is kept

Round 2's comparison was unfair and is withdrawn as a reason for the rule: given the same limit of 5 tries, "at once" spent less than
that rule on every seed (a review measured this), so its waiting only cost. The simulation also counted runs of the script as proven
runs, counted the wait after a try one run short, and had no job that is done once. Round 3 counts as the code does.

The rule now: a schedule is asked from its first run; a one-off job once it has come back once; both give up. Chosen on mix A, tuning
seeds 1 to 5: `K` = 1, wait 1, give up after 5. Test seeds 301 to 320. Numbers: `results/saved.json`.

| mix | never | at once | at once, limited | the rule | rule below limited | seeds below limited |
|---|---:|---:|---:|---:|---:|---:|
| A | 352,942 | 237,821 | 202,389 | 177,120 | 12.5% | 20 of 20 |
| B | 926,153 | 443,034 | 354,496 | 350,088 | 1.2% | 19 of 20 |
| C | 539,934 | 680,879 | 493,515 | 469,988 | 4.8% | 20 of 20 |

- A is mostly one-off work and chose the numbers; B (mostly schedules) and C (hard judgement) did not.
- On mix B the rule is nearly the simple policy: only 1.2% below it, just over the 1% asked. Almost all that is won there or elsewhere
  comes from giving up; the rest from not writing a script for a one-off job that may never come back.
- `K` = 1 and wait 1 are the lowest of the choices, so for a schedule whose runs are not cheap the rule is "ask at the first run".
- Each kind of job is not tuned alone, and the shares are assumed. A script that passes its checks and does the wrong thing is not in it.
- Made-up jobs. Nothing here is a measurement with a real model.

