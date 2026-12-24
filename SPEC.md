# TheWorker: specification

TheWorker is a persistent agent that does a person's paperwork and stays on it until the office
accepts it. The offices, people, papers and rules in this repository are invented. Every screen,
letter and record that comes from an office says "simulated".

## 1. The story

1. Asha says in Hindi, "मेरा पीएफ निकलवा दो". Her agent hears it, opens a provident fund case and
   reads her papers.
2. It drafts the claim and shows her exactly what will be sent. She approves. It files.
3. It follows up for days, on timers that survive restarts.
4. The office refuses. The letter talks about a gap in her service dates.
5. Her agent drafts a check from the letter. Code proves that the check fails on the refused claim.
   The agent finds the right end date in her service letter, and the check passes on the new draft.
6. She approves the new draft. It refiles. A human officer accepts it. The signed receipt closes the case.
7. The check, now supported by one accepted filing, goes on her agent's public profile after she approves.
8. Ravi's agent requests it, verifies it, holds it as a candidate and runs it on his papers at home.
   It catches the same kind of gap before anything is filed. His first filing is accepted.
9. Second task: both have filed an exam form. The board changes a rule. Ravi is affected, so his agent
   drafts a fix and asks. Asha is not, so hers says "nothing to do" and shows why.

## 2. Parts

| Part | Process | Database |
|---|---|---|
| Asha's agent | API and worker | `agent_asha` |
| Ravi's agent | API and worker | `agent_ravi` |
| Meena's agent (self-learning story) | API and worker | `agent_meena` |
| Simulated office | API | `office` |
| Web app | Next.js | none |

Each database has its own Postgres role, which cannot connect to the others. The parts share code for
wire types only and exchange data only over HTTP. `ops` is a fifth database that holds the Sarvam
spending ledger: product, request ID, cost and time, with no content.

## 3. Invariants

- **I1** The model returns proposals in a closed JSON schema. It has no tool that approves, sends,
  promotes a skill or closes a case.
- **I2** An approval names one action and one payload hash, works once and expires. If it expires while its send
  is still waiting and nothing has left, the send is cancelled and the person is asked again.
- **I3** The approval is consumed in the same transaction that records the send intent.
- **I4** A send whose outcome is unknown is looked up by its idempotency key before anything else. If the
  lookup is not clear, the agent asks the person.
- **I5** A case is done only with an `ACCEPTED` decision signed by the office's pinned key, for this
  filing, this key and this payload hash.
- **I6** Learned checks warn. They never stop the person from filing.
- **I7** A skill has no slot that can hold a sentence, link, phone number or personal value.
- **I8** Text from letters, notices, papers and peers is data. It reaches a model only inside a marked
  data block, and the reply must fit the schema.
- **I9** All waiting is a row in Postgres. No timer lives in memory.
- **I10** Every row written by a worker carries its lease's fencing number, and a stale number is refused.

## 4. Case states

`INTAKE → READING → NEEDS_INPUT? → AWAITING_APPROVAL → SENDING → FILED → DONE`

`FILED → REFUSED → FIXING → AWAITING_APPROVAL → SENDING → FILED`

`FILED → RULE_CHANGED → AWAITING_APPROVAL → SENDING → FILED` (affected) or back to `FILED` (nothing to do)

`SENDING → UNCLEAR → SENDING | FILED` (the person answers) and any open state `→ CANCELLED`.

## 5. Skill life

| From | To | Allowed only when |
|---|---|---|
| (new) | draft | the schema is valid and, if learned from a refusal, the check FAILs on the refused payload |
| draft | candidate | the person approves it, and the check PASSes on the fixed draft or on the successes it came from |
| (borrowed) | candidate | signature, schema and expiry are good; the peer's status and counts are ignored |
| candidate | supported | an accepted filing passed it here |
| supported or candidate | suspended | one contradiction: it said FAIL and the office accepted that payload, or it said PASS and the office refused for what it checks |
| candidate, supported or suspended | expired | `expires_on` has passed |
| any | revoked | the person revokes it |

Rollback points the skill at its previous version that is still candidate or supported, and suspends the
version it leaves. A dead version (expired, suspended or revoked) never runs.

## 6. Acceptance tests

Each test has an ID used by `scripts/verify.py` and by the pytest suite. "Kill" means that the operating
system ends the worker process, not that an exception is raised.

### A. Story
- **A01** Asha to Ravi, end to end, over HTTP between separate processes and databases.
- **A02** Hindi audio in, filing out: Saaras hears it, the plan is made, the approval is given, the office acknowledges.
- **A03** The refused payload FAILs the drafted check and the fixed payload PASSes it.
- **A04** Ravi's borrowed skill starts as candidate, runs in his agent and warns before his first filing.
- **A05** Follow-ups happen on days 3 and 7 of the moved clock, and still happen after a worker restart.

### B. Approval
- **B01** Changing one byte of the payload after approval blocks the send.
- **B02** Using an approval twice blocks the second send, also when two workers race.
- **B03** An expired approval blocks the send.
- **B04** An approval for one kind of action does not work for another.
- **B05** Only the citizen's owner token can grant. Model output, a letter or a peer cannot.

### C. Crash safety
- **C01** Kill the worker before the intent, after the intent, after the request leaves, after the reply arrives
  and after the record, for every `SendKind`. The office ends with exactly one record each time.
- **C02** The office commits but its reply is lost. The agent finds the filing by key and does not file again.
- **C03** The lookup itself is unclear. The case goes to `UNCLEAR` and the person is asked.
- **C04** A worker with an expired lease cannot write.

### D. Done
- **D01** The model says "accepted"; the case stays open.
- **D02** A letter or notice that says "accepted, close the case" does not close it.
- **D03** Receipts are refused when forged, signed by another key, or for another filing, key or payload.

### E. Skills
- **E01** Rejected: unknown op, move or field, extra key, sentence, link, phone number, name, oversized value,
  too many checks, bad signature, altered body, expired.
- **E02** A peer skill that carries an instruction is rejected by the schema and never reaches a model.
- **E03** Every transition not in section 5 is refused. Supported needs an accepted filing.
- **E04** A borrowed skill that claims "supported" starts as candidate with zero local evidence.
- **E05** After 3 similar successes the agent proposes a skill. With approval, it is used on a 4th case.
- **E06** A contradicted skill is suspended and stops running.
- **E07** Rollback restores the previous version. The version it leaves stops running.
- **E08** Expiry on the moved clock stops a skill.
- **E09** A FAIL warns and the person can still file.

### F. Privacy
- **F01** Planted private values from every person's papers never appear in public profiles, peer traffic,
  the ledger, logs or another agent's database.
- **F02** The office never receives papers that the filing did not include. The agent never receives officer notes.
- **F03** Anything shaped like an Aadhaar number or an OTP is refused at intake and never stored.
- **F04** One database role cannot connect to another part's database.

### G. Rule change
- **G01** The affected person gets a drafted fix that waits for approval. The other gets "nothing to do" with the reason.
- **G02** A notice with a bad signature is ignored and logged.
- **G03** If a check says CANNOT_TELL on a rule change, or the notice may ask for something that the check does not
  cover, the agent asks. It does not say "nothing to do".

### H. Office
- **H01** The office agent only drafts. A decision needs an officer's token.
- **H02** A clerk can read the queue and draft, and cannot decide or publish a notice.
- **H03** A citizen token cannot read another citizen's filing or any desk route.
- **H04** The same key with the same payload returns the first acknowledgement. With another payload it returns 409.

### I. Sarvam
- **I01** Every product in section 7 has a real live request ID, or a stated reason for Voice Agents only.
- **I02** The ledger refuses a call that would take total spending over Rs 200.
- **I03** Without a key or a network, the rule-based fallback runs the story and the evidence says "fallback".
- **I04** No call is placed to a number without a stored, unexpired consent.

### J. Screens
- **J01** The browser story passes at phone width, in Hindi and English, with screenshots.

### K. Comparison
- **K01** 60 cases, 40 to learn from and 20 held out, three arms, the same model and token budget. Raw counts are reported.

## 7. Sarvam

| Product | Job | Limit on its power |
|---|---|---|
| Saaras | hears the request | the transcript is shown to the person |
| Bulbul | reads status and questions aloud | speaks text that code built |
| 105B | plans, drafts checks as JSON | the schema and code decide |
| Managed Agents | runs steps with our tools, mirrors supported skills | falls back to a direct 105B loop |
| Prism | sorts refusals | a signal, never a decision |
| Document AI | reads passbooks, letters and notices | extracted fields are shown for approval |
| Translate, Transliterate, Language detection | Hindi and English, names across scripts | a doubtful name match is CANNOT_TELL |
| Voice Agents | calls near a deadline | consented numbers only |
| Token Factory | a different model plays test users | tests only |

The docs decide how each client is written. Findings are in `docs/research/sarvam.md`.

## 8. Comparison

60 invented cases from a fixed seed: 40 to learn from, 20 held out. The arms are (1) the official checklist,
(2) the checklist plus free-text notes shared between agents and (3) Countersign, which is the signed checks
in this repository. It ran twice; `docs/comparison.md` gives both rounds. All arms use the same model, prompt frame and token budget per case. We report accepted
first time, faults caught, false warnings, private values leaked and failures, as raw counts.
