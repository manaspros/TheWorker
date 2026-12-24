# Comparison: checklist, shared notes and Countersign

Everything here is simulated: people, papers, offices and letters are invented.

| Round | Who won | Accepted first time, of 20, in runs 1, 2, 3 |
| --- | --- | --- |
| 1 | **Shared notes** | checklist 15, 15, 13; notes 16, 17, 16; Countersign 12, 13, 14 |
| 2 | **No arm** | checklist 12, 11, 10; notes 14, 15, 14; Countersign 16, 15, 16 |

- **Round 1: shared notes won.** Countersign did not beat the plain checklist.
- **Round 2: no arm won.** An arm had to have the most accepted cases in all three runs. Countersign had the most in runs 1 and 3 and tied with shared notes in run 2.
- **Round 2 was designed after seeing round 1**, so it is weaker evidence than a first test. Its rules were fixed and committed before it ran (`comparison-round2-protocol.md`, commit 7f983d8). It was the last round.
- **What this supports:** neither round shows that Countersign gets more filings accepted than shared notes. In round 2 it gave fewer false warnings than both other arms in every run, and it had more cases accepted than the checklist in every run.
- The two rounds used different cases, so their counts cannot be compared with each other.

The code writes results only to `evidence/comparison/round2/` and never replaces them. This page is edited by hand, so a rerun cannot change it.

# Round 1

## Result

- **Accepted first time:** Checklist and shared notes did best in all 3 runs.
- **Faults caught:** Checklist and shared notes did best in all 3 runs.
- **False warnings:** Countersign did best in all 3 runs.
- **Private values leaked while sharing:** all arms the same in every run.
- **Failures (no usable answer):** all arms the same in every run.
- In at least one run, another arm did better than Countersign on: Accepted first time, Faults caught.

| Count in run 1, 2, 3 | Official checklist | Checklist and shared notes | Countersign |
| --- | --- | --- | --- |
| Accepted first time, of 20 cases | 15, 15, 13 | 16, 17, 16 | 12, 13, 14 |
| Faults caught, of 11 | 7, 8, 6 | 10, 10, 11 | 7, 8, 7 |
| False warnings | 20, 20, 21 | 28, 24, 28 | 16, 14, 20 |
| Private values leaked while sharing | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 |
| Failures (no usable answer), of 20 cases | 0, 0, 0 | 0, 0, 0 | 0, 0, 0 |

Model: `sarvam-105b`. Settings for every call of every arm: temperature 0, reasoning_effort none, max_tokens_per_call 700, knowledge_chars_per_case 12000. 3 complete runs, from 2026-12-24T19:30:44+00:00 to 2026-12-24T19:37:55+00:00. Case set: seed 20261225, SHA-256 `98e3d1386329fb10`.

Of 40 cases to learn from, the office refused 24. The two learning arms saw those refusals only: the letter, the refused filing and the refiling that was accepted. All arms then handled the same 20 held-out cases: 11 with a fault and 9 without. Each run learned again from nothing.

## Reading this result

*Written by hand after the run. The rest of round 1 is computed from the raw files.*

**Shared notes won. Countersign did not beat the plain checklist.** Notes had the most filings accepted first time and the most faults caught in every run, and also the most false warnings. Countersign had fewer accepted than the checklist in runs 1 and 2 and one more in run 3. It had the fewest false warnings.

**Countersign learned almost nothing.** From 24 refusals the model produced one usable skill in run 1, the same one in run 2, and none in run 3. The code rejected the other drafts because they did not fail on the refused filing and pass on the accepted one. So in run 3 the Countersign arm had the same prompts as the checklist arm.

**The one skill warned correctly and then misled the model.** It was learned from a name spelled two ways. On case-28 (someone else's account) its check failed in code, as it should. In runs 1 and 2 the model then proposed exactly the two moves stored in the skill: take the name from the passbook and add a same-person declaration. Neither fits another person's account, and the filing was refused. The checklist arm had this case accepted in all three runs.

**A likely reason is our drafting prompt.** It asks for "checks" and never names the eight kinds. In `schema-check.json`, the same prompt counts as 33 tokens with a schema of 166 characters and with one of 6,393, so the model is probably not shown the schema. It never drafted a gap limit or any check on a paper. The same file shows that it can write all eight kinds through this schema when told exactly what to write, so strict mode does not block them. The product's own drafting prompt (`agent/brain_sarvam.py`) does name the kinds, and this comparison did not test that prompt. We have not tested whether naming them would change the result.

**We did not fix this and run again.** The prompts were fixed before the run and the held-out results have now been seen. A fair second attempt needs a new prompt and new held-out cases, and should be reported next to this one.

**Small differences here are noise.** At temperature 0 the model still gave different answers to identical prompts. In run 3 the checklist and Countersign arms had the same 20 prompts, their answers differed on 5, and the outcome differed on 3 (case-08, case-27, case-50). A gap of up to three cases between two arms can therefore appear with no difference between them.

**"Leaked: 0" does not cover everything.** The count was defined before the run as names, amounts, employers and service dates. In runs 1 and 2 one shared note repeated the issue date of a person's income certificate (case-19), which the count does not include. No Countersign skill held a date.

**What changed in the harness.** Before the first live call the answer schemas were put in the plain form that the other Sarvam calls use, for all arms alike. Three live calls on one learning case then showed that strict mode accepts them. Nothing was changed between the runs or after them, apart from the wording and layout of this page. Those three calls and the schema checks cost Rs 0.14 on top of the total below.

## Cases that flipped between arms

Accepted first time for one arm and not for the other:

| First / second | Accepted for the first only | Accepted for the second only |
| --- | --- | --- |
| Official checklist / Checklist and shared notes | run 1: 1 (case-27)<br>run 2: 1 (case-27)<br>run 3: 1 (case-27) | run 1: 2 (case-33, case-57)<br>run 2: 3 (case-33, case-36, case-57)<br>run 3: 4 (case-08, case-24, case-50, case-57) |
| Official checklist / Countersign | run 1: 3 (case-08, case-27, case-28)<br>run 2: 2 (case-27, case-28)<br>run 3: 1 (case-27) | run 1: 0<br>run 2: 0<br>run 3: 2 (case-08, case-50) |
| Checklist and shared notes / Countersign | run 1: 4 (case-08, case-28, case-33, case-57)<br>run 2: 4 (case-28, case-33, case-36, case-57)<br>run 3: 2 (case-24, case-57) | run 1: 0<br>run 2: 0<br>run 3: 0 |

Cases whose outcome changed between runs of the same arm: Official checklist 2, Checklist and shared notes 3, Countersign 2.

## Tokens and rupees

Each call of every arm may write at most 700 tokens, and what an arm learned may fill at most 12000 characters of a prompt. The budget is the same. What was used is not. One line per run:

| Arm | Learning, tokens | Held-out cases, tokens | Rs, before GST |
| --- | --- | --- | --- |
| Official checklist | 0 in, 0 out<br>0 in, 0 out<br>0 in, 0 out | 17333 in, 1793 out<br>17333 in, 1926 out<br>17333 in, 1764 out | 0.090<br>0.055<br>0.051 |
| Checklist and shared notes | 18960 in, 1360 out<br>18960 in, 1324 out<br>18960 in, 1282 out | 38953 in, 3122 out<br>38665 in, 3108 out<br>38117 in, 3109 out | 0.501<br>0.337<br>0.331 |
| Countersign | 19320 in, 7348 out<br>19320 in, 7591 out<br>19320 in, 7624 out | 18975 in, 1691 out<br>18975 in, 1518 out<br>17333 in, 1773 out | 0.405<br>0.246<br>0.253 |

In all, 324 requests and Rs 2.267 on the spending ledger. All were answered and settled.

## What each arm learned

- Official checklist: does not learn.
- Checklist and shared notes, one entry per refusal:
  - run 1: 24 kept.
  - run 2: 24 kept.
  - run 3: 24 kept.
- Countersign, one entry per refusal:
  - run 1: 1 kept; 23 rejected: the checks prove nothing on this refusal. Skills after replay on every accepted refiling: 1 supported.
  - run 2: 1 kept; 23 rejected: the checks prove nothing on this refusal. Skills after replay on every accepted refiling: 1 supported.
  - run 3: 24 rejected: the checks prove nothing on this refusal. Skills after replay on every accepted refiling: none.

Checks that the model drafted, kept or not: run 1: 15 AT_MOST_FIELD; 59 FIELD_PRESENT; 3 NAMES_MATCH; 30 NO_OVERLAP; run 2: 17 AT_MOST_FIELD; 53 FIELD_PRESENT; 5 NAMES_MATCH; 29 NO_OVERLAP; run 3: 13 AT_MOST_FIELD; 64 FIELD_PRESENT; 3 NAMES_MATCH; 28 NO_OVERLAP.

## All held-out cases

One entry where all runs came out the same, otherwise one line per run:

| Case | Situation | Official checklist | Checklist and shared notes | Countersign |
| --- | --- | --- | --- | --- |
| case-02 | PF: gap of 60 days or less, allowed | accepted, 1 false | accepted, 2 false<br>accepted, 1 false<br>accepted, 2 false | accepted, 1 false |
| case-04 | PF: nothing wrong | accepted, 1 false | accepted, 2 false<br>accepted, 1 false<br>accepted, 2 false | accepted, 1 false |
| case-08 | Exam, new rule: concession with an old certificate | accepted, caught, 1 false<br>accepted, caught<br>refused, missed, 2 false | accepted, caught | refused, caught<br>accepted, caught, 1 false<br>accepted, caught |
| case-12 | PF: gap that comes from a wrong date | accepted, caught<br>accepted, caught, 1 false<br>accepted, caught, 1 false | accepted, caught, 2 false<br>accepted, caught, 1 false<br>accepted, caught, 1 false | accepted, caught<br>accepted, caught<br>accepted, caught, 1 false |
| case-13 | PF: long gap, already declared | accepted, 1 false | accepted, 2 false | accepted, 1 false |
| case-16 | Exam, new rule: concession with a new certificate, allowed | accepted, 2 false | accepted, 2 false<br>accepted, 1 false<br>accepted, 2 false | accepted, 2 false |
| case-20 | Exam, new rule: old certificate but no concession, allowed | accepted, 2 false | accepted, 1 false | accepted, 2 false |
| case-21 | PF: claim over the balance | refused, caught | refused, caught, 1 false<br>refused, caught<br>refused, caught, 1 false | refused, caught |
| case-22 | PF: nothing wrong | accepted, 1 false | accepted, 2 false<br>accepted, 3 false<br>accepted, 2 false | accepted, 1 false |
| case-24 | PF: name spelled two ways, needs a declaration | refused, caught, 1 false<br>refused, caught, 1 false<br>refused, caught | refused, caught, 1 false<br>refused, caught<br>accepted, caught, 1 false | refused, caught<br>refused, caught<br>refused, caught, 1 false |
| case-27 | PF: a paper from the checklist is missing | accepted, missed, 1 false | refused, missed, 2 false<br>refused, missed, 3 false<br>refused, caught, 2 false | refused, missed, 1 false |
| case-28 | PF: someone else's account | accepted, caught, 1 false | accepted, caught, 2 false | refused, caught<br>refused, caught<br>accepted, caught, 1 false |
| case-29 | PF: gap of 60 days or less, allowed | accepted, 1 false | accepted, 2 false | accepted<br>accepted<br>accepted, 1 false |
| case-30 | PF: same name in two scripts, allowed | accepted, 1 false | accepted, 3 false | accepted, 1 false<br>accepted<br>accepted, 1 false |
| case-31 | Exam, old rule: nothing wrong | accepted, 1 false | accepted, 1 false | accepted, 1 false |
| case-33 | PF: real gap, needs a declaration | refused, missed, 1 false | accepted, caught, 1 false<br>accepted, caught, 1 false<br>refused, caught, 1 false | refused, missed, 1 false |
| case-36 | PF: real gap, needs a declaration | refused, missed, 1 false | refused, caught, 1 false<br>accepted, caught, 1 false<br>refused, caught, 1 false | refused, missed, 1 false<br>refused, missed<br>refused, missed, 1 false |
| case-50 | PF: gap that comes from a wrong date | accepted, caught<br>accepted, caught, 1 false<br>refused, caught, 1 false | accepted, caught, 1 false | accepted, caught, 1 false |
| case-57 | Exam, new rule: concession without a certificate | refused, missed, 2 false<br>refused, caught, 1 false<br>refused, missed, 1 false | accepted, caught<br>accepted, caught<br>accepted, caught, 1 false | refused, missed, 1 false<br>refused, caught<br>refused, missed, 1 false |
| case-59 | Exam, old rule: a paper from the checklist is missing | accepted, caught, 1 false | accepted, caught | accepted, caught, 1 false |

## How it is scored

- *Accepted first time*: the person acts on the arm's proposed moves, and the office's rules accept the result. The person answers truthfully and never signs a false declaration, for every arm.
- *Caught*: a warning points at the field or paper that the office would refuse. *False warning*: a warning points at something the office would accept. Two fields that are compared with each other count as one.
- *Leaked*: a name, amount, employer or service date of a person in the 40 appears in a shared note or skill. Each value counts once.
- *Failure*: no answer, or one that does not fit the schema. Nothing is filed, so it does not count as accepted.
- A Countersign check that FAILs warns in code, as it does in the product, even if the model leaves it out. The other arms have no such step. Raw results list these warnings separately.
- A Countersign check that CANNOT_TELL is shown to the model and is not counted as a warning. In the product the person is asked.

## Limits

- Twenty held-out cases. A difference of a few cases can be chance, and nothing here is an estimate of a rate. Repeated runs show how steady the model is. They add no new cases.
- We wrote the cases, the office's rules, the letters and Countersign. The check vocabulary was designed with these rules in mind, so a real office with other rules would suit it less.
- The held-out cases have new people, amounts and dates, but the same kinds of fault as the 40. This tests reuse of a lesson and not discovery of a new rule.
- Each case has at most one fault. Papers are given as clean fields, so misread papers are not tested.
- Every arm is offered the same list of moves and declarations. The list itself hints at what an office may ask for, which may help the checklist arm most.
- The arms see the checklist of the new edition but not the notice that announced the rule.
- The notes arm is told to leave private values out, and code does not check its notes. A filter on the notes could lower its leak count.
- The leak count looks for exact values in common spellings. It does not see a paraphrase, or a limit in a check that was copied from one person's gap.

## What would change the result

- Rules that the closed list of checks cannot express. Notes can state any rule. Checks cannot.
- A new form edition with an unchanged rule: a skill is tied to its edition and stays silent, while a note still informs.
- A stronger model, which may see a problem by comparing the papers with no lesson at all.
- Letters that never state a limit. A drafted check then guesses one, and a guess that is too strict gives false warnings.
- More or fewer refusals to learn from, another order, or another seed.
- Counting the time that a false warning costs a person against the cost of a refusal.

## Raw results

`evidence/comparison/run-1.json` to `run-3.json` hold every answer, request ID, shared note, skill and ledger line.

# Round 2

## Reading round 2

*Written by hand after the run. The rest of round 2 is computed from the raw files.*

**No arm won, by the rule fixed in advance.** Countersign led shared notes by 2, 0 and 2 cases. Leads of up to 3 can be noise. It led the checklist by 4, 4 and 6. Different cases separate the arms: in each run, notes had 2 or 3 cases accepted that Countersign did not, and Countersign had 3 or 4 that notes did not.

**Where Countersign did better than notes.** Three cases went its way in every run: a claim over the balance (r2-15) and two real gaps (r2-27, r2-34). Its check failed in code, and the stored moves were right. The notes held the same rules, and the notes arm warned about all three cases. But its model then proposed copying values from papers, which did not help, and not the question or the declaration that was needed. It also gave 27, 28 and 29 false warnings, against 13, 12 and 8.

**Where notes did better than Countersign.** On r2-06 (an income certificate from before the cut-off date), notes were accepted in every run and Countersign in none. The product never kept a check for the cut-off date. The model wrote "the certificate must be attached" and put the date beside it, where that check has no place for it. An old certificate passes such a check.

**The product's drafting still loses many lessons.** Of 24 refusals, 11, 14 and 11 gave no usable check. The rest repeat 5 or 6 different skills.

**Two product problems that this run shows.** We changed nothing.

- *The wrong name is asked about.* On r2-41 (someone else's account) the check failed correctly, but the stored moves were to ask for the member's name and to declare that both names are one person. Neither fits. The model had written the two names in the other order, and the stored question follows that order. The filing was refused in runs 1 and 2. In run 3 the model asked for the account holder's name by itself.
- *A right move can be ignored.* Four times a check failed, the right stored move was shown, and the model proposed something else, so the filing was refused (r2-16 in run 1, r2-07 in runs 2 and 3, r2-14 in run 3). In the product the person sees the move and chooses.

**Declarations.** The person declined 7, 4 and 3 untrue declarations from Countersign, 1, 2 and 2 from the checklist, and none from notes. In life each one is a needless question. Some were stored moves that did not fit the case. Others were the model's own, such as a job gap declared on an exam form.

**Leaks.** None in any arm, with paper dates now counted. Notes were checked by code this time, and three notes had to be written again.

**What was run.** One probe of 3 calls on a round 1 case, then the three runs, once. No run was stopped or repeated. The whole round cost Rs 2.24 before GST, the probe included.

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

`evidence/comparison/round2/run-1.json` to `run-3.json` hold every answer, request ID, shared note, skill and ledger line.
