# The rule for saving work, second round

Written and committed after round 1 (RESULTS-SAVED.md) failed and before this round was run. The results go into RESULTS-SAVED.md
whatever they are. The jobs, the populations, the shares and the three policies of PROTOCOL-SAVED.md are unchanged.

## What changes in the rule

- A script that did `PAID` = 2 runs has paid for its making. The count of failed tries then starts again at 0, so a script that goes
  stale after it has earned its keep is not a failed try.
- Three numbers are chosen on the tuning seeds 1 to 5, by the least tokens for the mix: `K` among 1, 2, 3, 4; the wait after a failed
  try among 1, 3, 6 proven runs; the number of tries before giving up among 2, 3, 5.

## Passes if

On each of the **new** test seeds 201 to 220, once, with the chosen numbers: for the mix the rule spends less than "never" and less than
"at once". Each population is published alone.
