# Comparison, round 2: protocol

Written on 25 December 2026, after round 1 and before any live call of round 2. **Round 2 was designed after seeing the result of round 1.** That makes it weaker evidence than a first test would be. Round 1 (`comparison.md`, commit 9ddd072) stays as it is, whatever round 2 shows.

**This is the last round.** Its result is published, whoever wins. There is no round 3, no second seed and no choice between attempts.

## What was wrong in round 1

- The Countersign arm did not use the product's drafting prompt. It had a short prompt written for the comparison, which never named the kinds of check. The model drafted one usable skill in 24 refusals, or none.
- The model also wrote the moves stored in a skill, and they were shown whatever the check said. On one case the check rightly failed, the model followed two stored moves that did not fit that case, and the filing was refused. In round 2 the stored moves are the product's own, but a stored declaration can still be offered where it is not true.
- The leak count left out the issue dates of papers. One shared note held one.

## What changes

**Countersign arm.**

1. The product drafts the checks. The arm calls `SarvamBrain.draft_check` with the refusal letter, so the prompt, the validation, the second try after a failed validation and the default moves are the product's own.
2. Code keeps a check only if it FAILs on the refused filing and PASSes on the accepted one, as in round 1. Code runs the checks on each new draft, and a FAIL always warns.
3. A stored move is shown only if its check FAILs on this case and the move fits the person's papers (`agent.drafting.offers`).

**Notes arm.** It gets the same care.

1. A new prompt asks for the rule, its limit, whom it applies to, how to put it right and when each way fits. It lists the same kinds of rule that the product's prompt lists. The model still reads more than in the Countersign arm: the letter, the refused filing and the accepted one. The Countersign arm's model reads only the letter.
2. It has the product's budget for a lesson: at most two calls of at most 500 tokens. The second is used if the first answer is not usable or if code finds a name, amount, date or employer of the person in it. If the second fails too, the lesson is lost, as in the Countersign arm.

**Checklist arm.** No change.

**Declarations, for every arm.** No arm is told whether the person would make a declaration. After an arm has answered, the person is asked, an untrue declaration is declined and removed before filing, and the declined ones are counted for each arm. Round 1 also left untrue ones out of the filing, but did not count them.

**Leak count.** It now includes the issue dates of papers.

Nothing else changes for deciding a case: the system prompt, the question, the answer schema, 700 tokens and one call are those of round 1, for every arm.

## The same for all arms

`sarvam-105b`, temperature 0, reasoning off, 12,000 characters of learned material per case. All arms are in one run, in rotating order.

## Cases

- 60 new cases: 40 to learn from and 20 held out, in exactly the mix of round 1. 24 of the 40 are refused. Of the 20, 11 have a fault and 9 do not.
- Seed 20261226, the next number after round 1's. It was drawn once.
- SHA-256 of the case set: `e8d1f36db2c0a0109abb27e8ac636f09f638991ce43b70f968ac727989012a71`
- No name, surname, employer, exam code, amount, service date, issue date or length of a gap from round 1 appears again. The one exception is the allowed gap of exactly 60 days, which is the edge of the rule and is held out in both rounds. Tests check this.
- The letters use the same sentence templates as in round 1.
- SHA-256 of the code that decides the result, the parts of the product included: `e4ddd234b91491bddbc214283880ca70c3372376e38b8a754f4eb4a4c8f1276e`. A live run refuses to start if the case set or this code differs from what is written here.

## Scoring

As in round 1:

- **Accepted first time** (the main count): the person acts on the proposed moves, truthfully, and the office's rules accept the filing.
- Faults caught, false warnings, private values leaked, declarations declined, and failures. A failed or invalid reply counts as a failure of the arm, and that case as not accepted.

**Who wins.** An arm wins the round if it has more cases accepted first time than each other arm in every one of the three runs. Otherwise no arm wins. In round 1, identical prompts gave outcomes that differed on up to 3 cases, so a win is called clear only if every lead is larger than 3. By this rule the notes arm won round 1, and not clearly. The other counts are reported beside the main one and do not decide the winner.

## Runs

- 3 complete runs. Each learns again from nothing. Raw counts are given for every run, with no average.
- First a probe of at most 5 calls, on a refusal from round 1, to see that the calls work. It says nothing about round 2.
- Budget: at most Rs 10 for everything, Rs 9 of it for the runs. The spending ledger enforces it.
- Results are shown only after all three runs are complete. If a run stops (budget, network, a refused schema), nothing from it is scored. A defect in the harness is fixed for all arms alike, this page and the report say so, and all three runs start again. A disappointing count is not a defect.
- No prompt, case, check or scoring rule changes after the first live call on a round 2 case.

## Where the Countersign arm still differs from the product

- **No fallback.** If the model fails, the product uses hand-written rules. We wrote those rules knowing this office, so here a failed model is a failed lesson.
- **Names.** The product also asks Sarvam's transliteration about a name in two scripts. Here only its offline matcher is used, because the other arms have no such help.
- **Unsure checks.** The product also shows moves when a check CANNOT_TELL. Here only a FAIL shows them.
- **The last step.** In the product the person reads the warning and picks a move. Here a model does that, for every arm.

## Known to favour one side

- For any arm that proposes declarations freely: an untrue one costs it nothing in the main count.
- For Countersign: we designed both its checks and this office's rules.
- For notes: its model sees the refused and the accepted filing.
- For notes: a note can state any rule. A check can state only eight kinds.

## Where the results go

Raw JSON and the computed tables go to `evidence/comparison/round2/`. The code never writes `comparison.md` and never replaces a result that exists, so a rerun cannot change the handwritten reading.
