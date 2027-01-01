# Does the rule for saving work spend less than never saving and than saving at once?

Written and committed before the simulation was run. The results will be in RESULTS-SAVED.md, whatever they are.

The rule (`core/worth.py`) says when a job that comes back is worth a saved script. This is a simulation of job populations. It tests
the rule and says nothing about any real model or any real person's jobs.

## A job

Each occurrence of a job is one of these:

- a **saved run**: a working script does it. It costs nothing;
- an **agent run**: it costs `c` tokens. If the script was tried first and failed, the agent run follows and costs `c` all the same;
- an agent run that also **tries to make a script**: it costs `c` plus the making, which is `max(c, 4,000)` times a factor drawn
  between 0.5 and 1.5 ("about one run more", and a script is never free to write).

`c` is drawn per job from a log-normal with median 30,000 tokens (sigma 1.0). A try gives a working script with probability `q`. Before
each saved run a working script goes stale with probability `b`: it then fails every time. After two failures in a row it is suspended.

## The populations

| name | times it occurs | due within 30 days | `q` | `b` |
|---|---|---|---|---|
| ends soon | geometric, mean 3 | no schedule | 0.75 | 0.01 |
| rare | geometric, mean 12 | 4 (weekly) or 1 (monthly), half each | 0.75 | 0.01 |
| judgement | geometric, mean 30 | 30 (daily) | 0.05 | 0.30 |
| stable | geometric, mean 60 | 30 (daily) | 0.85 | 0.01 |
| drifting | geometric, mean 60 | 30 (daily) | 0.75 | 0.15 |

The **mix** is 50% ends soon, 20% rare, 15% judgement, 10% stable, 5% drifting. The shares are assumed, not measured.

## The policies

- **never**: every occurrence is an agent run.
- **at once**: the first occurrence tries to make a script, and so does every later one that has no working script.
- **the rule**: before each agent run `worth.judge` is asked with what would be known then: how often the job was proven before, how
  often its schedule will bring it within 30 days, what a run costs, how many tries there were and how many proven runs since the last.

A saved run counts as "proven" like an agent run. Every policy sees the same jobs with the same random draws of `c`, of the number of
occurrences, and per occurrence of making and of staleness.

## Measured

Tokens spent, per population and for the mix, with 2,000 jobs for each seed.

- **Tuning seeds 1 to 5:** the break-even number `K` of the rule (a job is worth it when `K` times the cost of making, in runs, are
  expected) is chosen among 2, 3, 4, 6 and 8 by the least tokens for the mix.
- **Test seeds 101 to 120:** with that `K`, once.

## Passes if

For the mix, on each of the 20 test seeds, the rule spends less than "never" and less than "at once". For each population alone the
numbers are published, also where the rule is worse than one of them.
