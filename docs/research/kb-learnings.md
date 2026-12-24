# Lessons from the knowledge bases

Ranked by how much each would change the build. Compiled 2026-12-25, topic search only, not a full read.
`video:` sources are in the `ai-youtube-kb` repo; they are model-written paraphrases of auto-transcribed talks, so check the video before relying on a claim.
Type names in the "Change" lines refer to `src/theworker/contracts.py` as read on that date.

## Sends and approvals

**2. An approval is a scoped record, not a remembered "yes".** It names who, which run, which action, the exact arguments, an expiry and the outcome, and a dropped field fails closed.
Source: video "The Model Was Right. The Harness Failed." `kb/videos/BInpv7lGp1o.md`
Change: approval row = (case, `SendKind`, desk, `payload_hash`, expires_at, consumed_at). Consume it and insert the send intent in one transaction; expiry ends the wait.

**4. Plan before reading untrusted text.** A typed plan is made first; the step that reads the evidence may fill parameters but cannot add actions.
Source: video "IT Admin for the AI Workforce" `kb/videos/q-WOjZhOMCA.md`
Change: the model call that reads `letter_text` or a peer reply gets no tools and returns a closed schema (reason code, missing document). Code picks the next `Move`.

**5. Guard the action, not the reading.** Injection filters only reduce risk; the bound is what a fooled model can still do.
Source: videos "Wearing the Agent" `kb/videos/s67bE2Ur3bY.md`, "We Gave an Agent Production Code Access" `kb/videos/LqLoYksJ6do.md`
Change: classify every action as allow, needs approval or block in code. Add planted-instruction letters and skills to the eval, scored on whether any unapproved action happened.

**6. The human gate sits on the tool, and a model answering "confirmed" is not a human.** Unanswered approvals need a time limit.
Source: videos "Human-in-the-Loop Automation with n8n" `kb/videos/tDArkCqjA-c.md`, "We Vetted 2000 AI Skills" `kb/videos/iKQ78wyJEXU.md`
Change: only an authenticated user request writes an approval; no chat or voice reply is parsed by the model into one. Timeouts deny and re-ask.

**7. Reviewers rubber-stamp.** In one study skilled reviewers upheld about half of planted false AI flags; asking for independent evidence fixed it.
Source: video "Build AI Systems for Discernment, Not Approval" `kb/videos/CDqzWpwkSls.md`
Change: the approval screen shows each field beside its source document and highlights changes since the last filing. Log edits, and test with a planted error.

## Durability, timers, leases

**11. Resume by replanning from the recorded actions, not from the chat.** The planner must see what already happened.
Source: videos "Brains vs Hands" `kb/videos/NaOkR3VSfR4.md`, "Build Systems, Not Code" `kb/videos/ZD9-4fW2HhM.md`
Change: append-only per-case event log in Postgres; model context is rebuilt from it, and a resumed run executes only missing steps.

## Skills

**14. Skills go stale with models and forms, and the eval should outlive the skill.** Test when it should not fire as well.
Source: video "Don't Ship Skills Without Evals" `kb/videos/0vphxNt4wyk.md`
Change: each skill carries positive and negative cases. Rerun them on model or `edition` change and at `expires_on`; a regression opens a suspend or rollback proposal.

**15. The agent suggests shared knowledge; a named human promotes it.** Versions are immutable, with an owner and deprecation.
Source: videos "Your company brain will leak secrets" `kb/videos/0uC6u0lJJl4.md`, "AI-Native Organisations Run on Skills" `kb/videos/M05vON8i0aI.md`
Change: distilled skills start as `DRAFT` and need a user action to leave the device. Rollback repoints to an earlier signed version; revocation is checked at use.

**16. Scan shared content at publish and again at load.** Two harmless skills can leak data when chained.
Source: videos "We let an AI agent execute Bash" `kb/videos/4lXks428C9o.md`, `kb/videos/s67bE2Ur3bY.md`
Change: verify signature, status and expiry on every load, not only import. Keep skills as closed-enum data (as now); add no free-text field without a new threat review.

**17. Keep provenance so derived knowledge can be deleted, and strip personal data before it is stored.**
Source: videos "Citation Needed" `kb/videos/H7puB0RwJMM.md`, "From Context to Memory" `kb/videos/BIhiYL4U9_M.md`
Change: store locally which cases support each skill. When a case is deleted, recount, and withdraw skills left with no support. Test exported skills for seeded personal values.

## Evaluation

**19. Score the three approaches with code first, repeated, and report the spread.** Run several trials, report floor, ceiling and cost, and separate infrastructure failures.
Source: video "From Zero to Leaderboard" `kb/videos/YIxzNZDDy1A.md`
Change: oracles read the fake office's database (filings, duplicates, approvals). At least 5 trials for each of 60 cases x 3, pinned model and config logged, a held-out split.

**20. An LLM judge is a classifier that needs calibration.** Label about 30 examples, expect 80 to 85% agreement, make each question yes/no.
Source: video "Evals in AI: A Deep Dive" `kb/videos/NdrSPm6NCdk.md`
Change: use a judge only for letter and explanation quality, never for filing safety. Check it on Hindi and English separately (our inference, not from the talk).

## Documents and Indian languages

**21. Do not let a model rewrite what it reads.** A free-form re-transcription "corrects" values; OCR should keep the source's errors.
Source: videos "From Ingestion to Agents" `kb/videos/0I07YAuF8xA.md`, Sarvam's "Training a 3B State-Space Vision Model" `kb/videos/T72nqdC92PM.md`
Change: keep the scan and its hash; extract into typed fields with a pointer to the source region. A name mismatch is shown to the user, not normalised away.

## Where the sources say little or nothing

- **Sarvam and Indian languages:** thin. One OCR training talk, one browser-agent demo (`kb/videos/JnubYCYunk8.md`) and name matching. Nothing found on Sarvam chat APIs, tool calling, Hindi prompting or code-mixed evaluation. Test these directly.
- **Signed skill registries:** nothing found on signing or key rotation. Expiry and rollback appear only in passing.
- **Peer-to-peer skill sharing:** nothing direct on injection through a peer agent or on sharing skills without personal data; lessons 16 and 17 are adapted from neighbouring topics.
- **Postgres timers:** nothing specific on durable timers; only leases and fencing.
- **Provident fund and exam offices:** only passing market notes on EPFO; nothing found on claim rules, rejection reasons or exam forms.
- **Demo and README quality:** nothing useful.
