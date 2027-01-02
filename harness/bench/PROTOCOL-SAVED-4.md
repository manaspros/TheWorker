# The rule for saving work, fourth round

Written and committed before the round was run. The results go into RESULTS-SAVED.md whatever they are.

## Why again

A review split round 3 by kind of job. On schedules alone the rule spent 1.4% more than "at once, limited" (on 20 of 20 seeds), and on
one-off jobs that do come back 17% more. All it gained came from one-off jobs that are done once. The mixes hid both losses.

## What changes

- A schedule is asked exactly as the simple policy asks: at every run without a working script until G tries, with no wait and no count
  of what its schedule brings.
- A one-off job is asked as before: once it has come back once, with the wait after a failed try.

G = 5 and W = 1 are those of round 3. Nothing is chosen in this round. Jobs, mixes, policies and counting are those of
PROTOCOL-SAVED-3.md. Test seeds 401 to 420, once, 2,000 jobs of each kind.

## Published

Tokens a job for each kind alone, and for each mix.

## What decides

The one-off part of the rule is kept only if, on each of the three mixes, the rule's mean is below "at once, limited" and it is below on
at least 15 of the 20 seeds. Otherwise the code uses "at once, limited" for everything. Round 3 asked for 1% as well. It is not asked
here: the two now differ only on one-off jobs, so a mix with few of them cannot show 1%.
