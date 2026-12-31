# Older texts that count less win back what three years had buried, and still fail the strict rule. Neighbouring words pass

The rule was fixed in [PROTOCOL-MEMORY-4.md](PROTOCOL-MEMORY-4.md) before anything was built, and made harder before the new search was measured. This is the one run
on the test seeds 34 to 43, with commit 82b6edd. No model was called. The messages are made up by us from some 40 sentence patterns.

- **Age: off, and can be switched on.** With it 1,678 of 2,000 questions after three years got the present value, and 1,001 without. But 2 of its
  18 gates for harm fail, both for implied facts after one year in 2,000 tokens: one answer won and one lost, and four won and five lost of 300. The rule
  allows no more than one point at the lower end of the interval, so age is off.
- **Neighbouring words: on.** All 18 gates hold: 1,401 of 2,000 after three years, and 1,848 instead of 1,840 after one.
- **Both together do harm** by the same rule, in 4 gates. So whoever switches age on should switch neighbouring words off: `half_life_days = 90` and
  `neighbours = false`. That is what the arm `age` measured. With the first line alone it is `both`.

Present values in the returned text, short questions and whole sentences together:

| | Time | Before | With it | Won, lost |
|---|---|---|---|---|
| Neighbouring words, 2,000 tokens | one year | 1,840 of 2,000 | 1,848 | +10 −2 |
| | three years | 1,001 of 2,000 | 1,401 | +407 −7 |
| Neighbouring words, 400 tokens | one year | 1,173 of 2,000 | 1,268 | +111 −16 |
| | three years | 74 of 2,000 | 170 | +107 −11 |
| Age, 2,000 tokens | one year | 1,840 of 2,000 | 1,880 | +48 −8 |
| | three years | 1,001 of 2,000 | 1,678 | +697 −20 |
| Age, 400 tokens | one year | 1,173 of 2,000 | 1,460 | +377 −90 |
| | three years | 74 of 2,000 | 424 | +367 −17 |
| Both, 2,000 tokens | one year | 1,840 of 2,000 | 1,881 | +49 −8 |
| | three years | 1,001 of 2,000 | 1,689 | +706 −18 |
| Both, 400 tokens | one year | 1,173 of 2,000 | 1,448 | +390 −115 |
| | three years | 74 of 2,000 | 504 | +448 −18 |

The gates by kind and form, with the intervals, are in [memory-age.json](results/memory-age.json).

## The gates that failed

| Arm | Gate | Before | With it | Won, lost | Points (95%) | Had to be above |
|---|---|---|---|---|---|---|
| age | one year, short, implied, 2,000 tokens | 282 of 300 | 282 | +1 −1 | 0.0 (−1.0 to 1.0) | −1 |
| age | one year, sentence, implied, 2,000 tokens | 243 of 300 | 242 | +4 −5 | −0.3 (−2.3 to 1.7) | −1 |
| both | one year, short, implied, 2,000 tokens | 282 of 300 | 282 | +1 −1 | 0.0 (−1.0 to 1.0) | −1 |
| both | one year, sentence, implied, 2,000 tokens | 243 of 300 | 243 | +5 −5 | 0.0 (−2.0 to 2.0) | −1 |
| both | one year, short, changed, 400 tokens | 336 of 400 | 337 | +30 −29 | 0.2 (−3.5 to 4.0) | −3 |
| both | one year, short, implied, 400 tokens | 207 of 300 | 206 | +20 −21 | −0.3 (−4.7 to 3.7) | −3 |

## What this says and what it does not

- After one year hardly anything is lost, so age has little to win there and any exchange of answers fails the gate. The rule was ours and strict, and it was not
  changed after that. In the made-up talk of three years age finds 1,678 and the search as it comes 1,401.
- On the tuning seeds neighbouring words failed 2 of the 18 gates, by one answer each, and on the test seeds none. A gate this narrow can go either way by chance.
- Three years here are one year of talk and two more in which nothing is decided. That is the hard case for old answers. Real talk is messier, and
  nobody has measured it.
- Age knows nothing of what is true. Of 800 changed facts asked after three years 679 were found with it, and the other ones were still missed.
