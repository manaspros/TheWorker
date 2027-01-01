# Protocol: two numbers of the skill registry

Committed after the choosing runs and before the two reporting runs (seed 2, the held goals). All data here is invented or simulated. Neither
part says anything about a real model.

## A. "helps / hurts / no difference seen / too few to say" (`skills/verdict.py`)

- Rule: paired runs of the same task, with and without the skill. Only pairs with one pass and one
  fail count. A one-sided sign test decides. Below 6 pairs it is "too few to say".
- Question: how often does it say "helps" or "hurts" when the skill does nothing (wrong), and how
  often does it see a real effect?
- Simulation: `bench/skill_rule.py`, 20,000 trials a row, 6, 10, 20 and 40 pairs; each task has its
  own pass chance, drawn evenly from 0 to 1; effects +0.2, +0.4, -0.4 and none.
- Choosing: seed 1, levels 0.1, 0.05, 0.025. Chosen before: the largest level whose "helps" plus
  "hurts" stays under 10 in 100 with no effect. Reporting: seed 2, that level only.

## B. Which skills a run is told of (`skills/offer.py`)

- Set: `bench/skill_offer_set.py`, 30 invented skills, 30 English goals and 6 in other languages to
  choose on, and another 30 and 8 held back. The held goals are run once.
- Choosing: offered 3, 5 or 8, and the smallest score that counts 0, 1, 2 or 3. Chosen before:
  among variants that list the right skill at least as often as the best variant minus 5 points on
  the English choosing goals, the one that lists the fewest skills on average; ties go to the one
  that does better on the other languages.
- Reported on the held goals: share of goals whose right skill is listed, skills listed on average,
  share where the old list was used. Baselines: the first 20 (what a run was told before), and as
  many skills at random. Published also if worse.
