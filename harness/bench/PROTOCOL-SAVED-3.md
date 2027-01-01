# The rule for saving work, third round

Written and committed before the round was run. The results go into RESULTS-SAVED.md whatever they are.

## Why again

A review found that round 2 did not compare like with like: "at once" with the same limit of 5 tries spent less than the rule on every
seed. It also found that the simulation did not count as the code does, and that it had no one-off job that is done once only, which is
most one-off work.

## Counting, as the code does it

- Only runs of an agent are proven runs. A run of the script adds none.
- The runs since the last try leave out the run that tried.
- The agent run after a failed script is asked to repair it while the tries are below the limit, whatever the rule says.
- A run that failed twice in a row suspends the script and counts at least one try. Two passes in a row take the count back to 0.
- The tokens of a run are not known before the first proven run.

## Jobs

Each kind: times it is wanted (geometric, at least 1), what a schedule will bring within 30 days, and the chance that a script works and
that it goes stale before a time. Tokens of a run are lognormal, median 30,000, sigma 1. A try to make a script costs 0.5 to 1.5 runs,
at least 4,000.

| Kind | Schedule | Mean times | Due in 30 days | Works | Stale | Mix A | Mix B | Mix C |
|---|---|---|---|---|---|---|---|---|
| once | no | exactly 1 | none | 0.75 | 0.01 | 0.60 | 0.20 | 0.50 |
| again | no | 4 | none | 0.75 | 0.01 | 0.15 | 0.05 | 0.20 |
| ends soon | yes | 3 | 30 or 4 | 0.75 | 0.01 | 0.08 | 0.25 | 0 |
| rare | yes | 12 | 4 or 1 | 0.75 | 0.01 | 0.07 | 0.20 | 0.05 |
| judgement | yes | 30 | 30 | 0.05 | 0.30 | 0.04 | 0.10 | 0.20 |
| stable | yes | 60 | 30 | 0.85 | 0.01 | 0.04 | 0.15 | 0 |
| drifting | yes | 60 | 30 | 0.75 | 0.15 | 0.02 | 0.05 | 0.05 |

Mix A (mostly one-off) chooses the numbers. Mix B (mostly schedules) and mix C (hard judgement) are not used for choosing.

## Policies

- **never**: no script.
- **at once**: asked at every run without a working script, with no limit.
- **at once, limited**: the same, but no more after G tries. This is the simple policy.
- **rule**: a schedule is asked from its first run if it brings the job at least K times within 30 days (more where a run is cheaper than
  writing a script), else never. A one-off job is asked once it has come back once. After a try that gave no script that stayed it waits
  W proven runs, twice as many each further time, and stops after G tries.

K among 1, 2, 3, 4, 6, 8; W among 1, 3, 6; G among 2, 3, 5: chosen on mix A, tuning seeds 1 to 5, by the fewest tokens of the rule.
"At once, limited" uses the same G.

## What decides

Test seeds 301 to 320, once, 2,000 jobs of each kind. The rule is used only if, on **each** of the three mixes, its mean is at least 1%
below "at once, limited" and it is below on at least 15 of the 20 seeds. Otherwise the code uses "at once, limited".

This is a test of a rule with made-up jobs. It says nothing about any real model or any real person's jobs.
