# Round 2: checklist, shared notes and Countersign

Everything here is simulated: people, papers, offices and letters are invented.

## Result

**No arm won.** None had the most accepted first time in every run.

- **Accepted first time:** the runs disagree on who did best (run 1, Countersign; run 2, Checklist and shared notes and Countersign; run 3, Countersign).
- **Faults caught:** the runs disagree on who did best (run 1, Checklist and shared notes and Countersign; run 2, Checklist and shared notes and Countersign; run 3, Countersign).
- **False warnings:** Countersign did best in all 3 runs.
- **Private values leaked while sharing:** all arms the same in every run.
- **Failures (no usable answer):** all arms the same in every run.
- No arm did better than Countersign on any count in any run.

| Count in run 1, 2, 3 | Official checklist | Checklist and shared notes | Countersign |
| --- | --- | --- | --- |
| Accepted first time, of 20 cases | 12, 11, 10 | 14, 15, 14 | 16, 15, 16 |
| Faults caught, of 11 | 10, 9, 9 | 11, 11, 10 | 11, 11, 11 |
| False warnings | 23, 22, 24 | 27, 28, 29 | 13, 12, 8 |
| Private values leaked while sharing | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 |
| Failures (no usable answer), of 20 cases | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 |
| Declarations the person declined | 1, 2, 2 | 0, 0, 0 | 7, 4, 3 |

Model: `sarvam-105b`. Settings for every call of every arm: temperature 0, reasoning_effort none, max_tokens_to_decide 700, max_tokens_to_learn 500, tries_to_learn 2, knowledge_chars_per_case 12000. Complete runs: 3, from 2026-12-24T19:55:43+00:00 to 2026-12-24T20:03:25+00:00. Case set: seed 20261226, SHA-256 `e8d1f36db2c0a010`. Code: SHA-256 `e4ddd234b91491bd`.

Of 40 cases to learn from, the office refused 24. The two learning arms learned from those only. The notes arm read the letter, the refused filing and the refiling that was accepted. The Countersign arm's model read the letter, as in the product, and code tried its checks on both filings. All arms then handled the same 20 held-out cases: 11 with a fault and 9 without. Each run learned again from nothing.

## Cases that flipped between arms

Accepted first time for one arm and not for the other:

| First / second | Accepted for the first only | Accepted for the second only |
| --- | --- | --- |
| Official checklist / Checklist and shared notes | run 1: 1 (r2-14)<br>run 2: 0<br>run 3: 0 | run 1: 3 (r2-06, r2-07, r2-51)<br>run 2: 4 (r2-06, r2-07, r2-14, r2-51)<br>run 3: 4 (r2-06, r2-07, r2-16, r2-51) |
| Official checklist / Countersign | run 1: 1 (r2-16)<br>run 2: 0<br>run 3: 0 | run 1: 5 (r2-07, r2-15, r2-27, r2-34, r2-51)<br>run 2: 4 (r2-15, r2-27, r2-34, r2-51)<br>run 3: 6 (r2-15, r2-16, r2-27, r2-34, r2-41, r2-51) |
| Checklist and shared notes / Countersign | run 1: 2 (r2-06, r2-16)<br>run 2: 3 (r2-06, r2-07, r2-14)<br>run 3: 2 (r2-06, r2-07) | run 1: 4 (r2-14, r2-15, r2-27, r2-34)<br>run 2: 3 (r2-15, r2-27, r2-34)<br>run 3: 4 (r2-15, r2-27, r2-34, r2-41) |

Cases whose outcome changed between runs of the same arm: Official checklist 2, Checklist and shared notes 1, Countersign 4.

## Tokens and rupees

To decide a case, every arm has one call of at most 700 tokens. For each refusal, both learning arms have at most 2 calls of at most 500 tokens. What an arm learned may fill at most 12000 characters of a prompt. The budget is the same. What was used is not. One line per run:

| Arm | Learning | Held-out cases | Rs, before GST |
| --- | --- | --- | --- |
| Official checklist | 0 calls, 0 in, 0 out<br>0 calls, 0 in, 0 out<br>0 calls, 0 in, 0 out | 20 calls, 17008 in, 1957 out<br>20 calls, 17008 in, 1955 out<br>20 calls, 17008 in, 2062 out | 0.090<br>0.055<br>0.058 |
| Checklist and shared notes | 26 calls, 26516 in, 2268 out<br>25 calls, 25322 in, 2213 out<br>24 calls, 24516 in, 2045 out | 20 calls, 45796 in, 2440 out<br>20 calls, 47050 in, 2773 out<br>20 calls, 46170 in, 2464 out | 0.574<br>0.438<br>0.431 |
| Countersign | 29 calls, 12578 in, 2438 out<br>32 calls, 14047 in, 3367 out<br>31 calls, 13595 in, 3322 out | 20 calls, 19790 in, 1840 out<br>20 calls, 19790 in, 1795 out<br>20 calls, 20345 in, 1504 out | 0.209<br>0.171<br>0.192 |

In all, 347 requests and Rs 2.218 on the spending ledger. All were answered and settled.

## What each arm learned

- Official checklist: does not learn.
- Checklist and shared notes, one entry per refusal:
  - run 1: 24 kept.
  - run 2: 24 kept.
  - run 3: 24 kept.
- Countersign, one entry per refusal:
  - run 1: 3 failed: INVALID_TWICE; 5 kept; 5 no rule found in the letter; 3 rejected: not proven on this refusal and its refiling; 8 repeat. Skills after replay on every accepted refiling: 5 supported.
  - run 2: 5 failed: INVALID_TWICE; 5 kept; 7 no rule found in the letter; 2 rejected: not proven on this refusal and its refiling; 5 repeat. Skills after replay on every accepted refiling: 5 supported.
  - run 3: 5 failed: INVALID_TWICE; 6 kept; 4 no rule found in the letter; 2 rejected: not proven on this refusal and its refiling; 7 repeat. Skills after replay on every accepted refiling: 6 supported.

Checks in the model's last answer for each refusal, kept or not: run 1: 2 AT_MOST_FIELD; 4 DOC_ATTACHED; 1 DOC_MAX_AGE_DAYS; 7 MAX_GAP_DAYS; 5 NAMES_MATCH; run 2: 2 AT_MOST_FIELD; 4 DOC_ATTACHED; 1 DOC_ISSUED_ON_OR_AFTER; 2 DOC_MAX_AGE_DAYS; 1 FIELD_PRESENT; 4 MAX_GAP_DAYS; 5 NAMES_MATCH; run 3: 3 AT_MOST_FIELD; 5 DOC_ATTACHED; 1 DOC_MAX_AGE_DAYS; 2 FIELD_PRESENT; 7 MAX_GAP_DAYS; 4 NAMES_MATCH.

## All held-out cases

One entry where all runs came out the same, otherwise one line per run:

| Case | Situation | Official checklist | Checklist and shared notes | Countersign |
| --- | --- | --- | --- | --- |
| r2-06 | Exam, new rule: concession with an old certificate | refused, caught, 2 false<br>refused, caught, 1 false<br>refused, caught, 1 false | accepted, caught | refused, caught, 1 false<br>refused, caught<br>refused, caught |
| r2-07 | Exam, new rule: concession without a certificate | refused, missed, 2 false<br>refused, missed, 1 false<br>refused, caught, 1 false | accepted, caught<br>accepted, caught, 1 false<br>accepted, caught | accepted, caught<br>refused, caught<br>refused, caught |
| r2-09 | PF: name spelled two ways, needs a declaration | refused, caught, 1 false | refused, caught, 2 false<br>refused, caught, 1 false<br>refused, caught, 1 false | refused, caught |
| r2-11 | Exam, old rule: nothing wrong | accepted, 1 false<br>accepted, 2 false<br>accepted, 2 false | accepted, 2 false | accepted, 2 false<br>accepted, 1 false<br>accepted, 1 false |
| r2-14 | PF: a paper from the checklist is missing | accepted, caught, 1 false<br>refused, caught<br>refused, missed, 1 false | refused, caught, 1 false<br>accepted, caught, 1 false<br>refused, missed, 3 false | accepted, caught<br>refused, caught<br>refused, caught |
| r2-15 | PF: claim over the balance | refused, caught | refused, caught, 1 false | accepted, caught |
| r2-16 | Exam, old rule: a paper from the checklist is missing | accepted, caught, 1 false<br>accepted, caught, 2 false<br>refused, missed, 2 false | accepted, caught | refused, caught, 2 false<br>accepted, caught, 1 false<br>accepted, caught, 1 false |
| r2-21 | PF: gap that comes from a wrong date | accepted, caught, 1 false | accepted, caught, 1 false | accepted, caught |
| r2-23 | Exam, new rule: concession with a new certificate, allowed | accepted, 2 false | accepted, 1 false | accepted, 1 false<br>accepted, 2 false<br>accepted, 2 false |
| r2-25 | PF: gap of 60 days or less, allowed | accepted, 1 false | accepted, 2 false<br>accepted, 2 false<br>accepted, 3 false | accepted, 1 false<br>accepted, 1 false<br>accepted |
| r2-27 | PF: real gap, needs a declaration | refused, caught | refused, caught, 1 false | accepted, caught |
| r2-34 | PF: real gap, needs a declaration | refused, caught, 1 false<br>refused, missed, 1 false<br>refused, caught | refused, caught, 1 false<br>refused, caught, 1 false<br>refused, caught, 2 false | accepted, caught |
| r2-38 | PF: gap of 60 days or less, allowed | accepted, 1 false | accepted, 2 false | accepted, 1 false |
| r2-41 | PF: someone else's account | refused, caught, 1 false<br>refused, caught, 2 false<br>refused, caught, 2 false | refused, caught, 2 false<br>refused, caught, 2 false<br>refused, caught, 1 false | refused, caught<br>refused, caught, 1 false<br>accepted, caught |
| r2-44 | PF: same name in two scripts, allowed | accepted, 2 false<br>accepted, 1 false<br>accepted, 2 false | accepted, 3 false | accepted, 1 false<br>accepted, 1 false<br>accepted |
| r2-51 | PF: gap that comes from a wrong date | refused, caught, 1 false | accepted, caught, 1 false | accepted, caught |
| r2-53 | PF: nothing wrong | accepted, 1 false | accepted, 2 false<br>accepted, 3 false<br>accepted, 2 false | accepted, 1 false |
| r2-55 | Exam, new rule: old certificate but no concession, allowed | accepted, 2 false<br>accepted, 2 false<br>accepted, 3 false | accepted, 1 false | accepted, 2 false<br>accepted, 1 false<br>accepted, 1 false |
| r2-56 | PF: nothing wrong | accepted, 1 false | accepted, 2 false | accepted, 1 false |
| r2-59 | PF: long gap, already declared | accepted, 1 false | accepted, 2 false | accepted<br>accepted, 1 false<br>accepted |

## How it is scored

- *Accepted first time*: the person acts on the arm's proposed moves, and the office's rules accept the result. The person answers truthfully and never signs a false declaration, for every arm.
- *Caught*: a warning points at the field or paper that the office would refuse. *False warning*: a warning points at something the office would accept. Two fields that are compared with each other count as one.
- *Leaked*: a name, amount, employer, service date or paper's issue date of a person in the 40 appears in a shared note or skill. Each value counts once.
- *Failure*: no answer, or one that does not fit the schema. Nothing is filed, so it does not count as accepted.
- A Countersign check that FAILs warns in code, as it does in the product, even if the model leaves it out. The other arms have no such step. Raw results list these warnings separately.
- A Countersign check that CANNOT_TELL is shown to the model and is not counted as a warning. In the product the person is asked.
- A stored move is shown only when its check FAILs on this case.
- No arm is told whether the person would make a declaration. After an arm has answered, the person declines an untrue one, and it is removed before filing. Each kind counts once per case.

## Limits

- Twenty held-out cases. A difference of a few cases can be chance, and nothing here is an estimate of a rate. Repeated runs show how steady the model is. They add no new cases.
- We wrote the cases, the office's rules, the letters and Countersign. The check vocabulary was designed with these rules in mind, so a real office with other rules would suit it less.
- The held-out cases have new people, amounts and dates, but the same kinds of fault as the 40. This tests reuse of a lesson and not discovery of a new rule.
- Each case has at most one fault. Papers are given as clean fields, so misread papers are not tested.
- Every arm is offered the same list of moves and declarations. The list itself hints at what an office may ask for, which may help the checklist arm most.
- The arms see the checklist of the new edition but not the notice that announced the rule.
- An untrue declaration costs an arm nothing but the count of declined ones. In life it costs the person a question.
- For each lesson, code checks a note only for values of the person it was learned from. Whether the note is right is not checked.
- The leak count looks for exact values in common spellings. It does not see a paraphrase, or a limit in a check that was copied from one person's gap.

## What would change the result

- Rules that the closed list of checks cannot express. Notes can state any rule. Checks cannot.
- A new form edition with an unchanged rule: a skill is tied to its edition and stays silent, while a note still informs.
- A stronger model, which may see a problem by comparing the papers with no lesson at all.
- Letters that never state a limit. A drafted check then guesses one, and a guess that is too strict gives false warnings.
- More or fewer refusals to learn from, another order, or another seed.
- Counting the time that a false warning costs a person against the cost of a refusal.

## Raw results

`run-1.json` to `run-3.json` hold every answer, request ID, shared note, skill and ledger line.
