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

## C. More than 20 skills (written after part B was reported, before any run of this part)

Part B's rule listed 3 of more than 5 skills. With 6 to 20 skills the earlier list held all of
them, so that was a loss. Up to 20, every skill is listed again. This part decides what is listed
above 20.

- Set: the skills of `skill_offer_set.py` and `skill_offer_set_2.MORE`. A trial takes one goal, N
  skills (the right one and N-1 others drawn from all), in a random order. N = 21, 30, 50, 80, 120;
  200 draws for each goal and N, seed 1.
- Choosing goals: all English goals of part B, its held ones too, as they were looked at.
- Held goals: `skill_offer_set_2.HELD` and `OTHER_HELD`, new, asking for skills of `MORE`. They
  run once, after the choice, with seed 2.
- Variants: at most k = 5, 10, 15 or 20 skills are listed, best fit first; either only those that
  fit (the earlier list when nothing fits well), or filled up to k with the others in their order.
- Chosen before: among the variants that list the right skill more often than the first 20 do at
  every N on the choosing goals, the one that lists the fewest on average. If none does, the list
  stays as it was.
- Reported on the held goals, at every N: right skill listed, skills listed on average, and the
  first 20 beside it. Other languages are shown apart. Published also if worse.
