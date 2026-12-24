# Web learnings for TheWorker

Researched 2026-12-25. Public pages only; nothing was logged in to, submitted, installed or sent to any office.

**How to read this**
- **Source** lines report what a page says. **Infer** lines are our conclusions; no page states them.
- Date = publication date. `acc.` = living page with no date, read 2026-12-25.
- `[snippet]` = seen only in a search-result summary, not the page itself. Treat as weak.
- Most pages were read through a fetch tool that summarises. Re-open a page before quoting it verbatim.
- Refused or failed (HTTP 403/404): epfo.gov.in / epfindia.gov.in, pib.gov.in, moneylife.in, business-standard.com.

## Design changes, in order of importance

1. A service-date **gap** is not a documented real rejection reason, and **overlap** is officially not a ground to reject transfer claims (§5). Either label the gap rule as invented, or make the failure "date of exit missing / dates disagree with service record".
2. Run uvicorn, the worker and Playwright with deliberately chosen event loops on Windows. Defaults break psycopg in one mode and Playwright in the other (§8).
3. A borrowed skill must be declarative data that can only add a question or a block. A signature proves origin, not harmlessness, and skills built from successful runs can be poisoned (§3).
4. Every outward action needs an intent row with an `unknown` state and a lookup at the office before any resend (§1).
5. Approval = hash of canonical payload, consumed atomically once, expiry means no (§2).
6. With 20 held-out cases only large differences are detectable. Report counts and flips (§6).

## 1. Crash-safe side effects on Postgres

**Source**
- `SKIP LOCKED` "provides an inconsistent view", unfit for general work but usable for queue-like tables. `ORDER BY` with a locking clause at READ COMMITTED can return rows out of order. https://www.postgresql.org/docs/current/sql-select.html (PostgreSQL 19 docs, acc.)
- A lease cannot tell a crashed worker from a slow one. A heartbeat extends it. An attempt counter incremented on each claim and checked by every final write acts as a fencing token. It protects database writes only; external calls need idempotency keys. Mistakes listed: select and update as separate statements; assuming `SKIP LOCKED` still protects after commit; no lease; lease shorter than the job; a final write without the token check; assuming exactly-once. https://hackernoon.com/skip-locked-vs-redis-when-should-you-use-a-database-queue (2026-10-28)
- Fencing works only if the storage itself rejects older tokens. Checking lease expiry just before writing does not help, because a pause can follow the check. https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html (2016-02-08)
- Commit local changes in "atomic phases" between external calls, record a recovery point after each, and run a completer that finishes abandoned requests. Reusing a key with different parameters returns 409. Suggested retention about 72 hours. https://brandur.org/idempotency-keys (2017-10-27)
- Stripe v1 stores the first status and body per key, including 500s, compares parameters, and may drop keys after 24 hours, after which a reused key is a new request. https://docs.stripe.com/api/idempotent_requests (acc.)
- Keep external calls out of retryable transactions; write an outbox row with the business change; a timeout is an unknown outcome, not a failure. https://www.vincentschmalbach.com/safe-postgresql-retries-around-external-side-effects/ (undated, acc.)
- Do not hold row locks across an HTTP call. https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/lock-short-transactions.md (acc.)
- Without idempotency or a way to reconcile, exactly-once effects cannot be guaranteed over a network failure. https://oneuptime.com/blog/post/2026-07-21-non-idempotent-rest-at-least-once/view (2026-07-21) [snippet]
- Cancelling an async psycopg task asks the server to cancel but does not guarantee the statement did not complete. https://www.psycopg.org/psycopg3/docs/advanced/async.html (3.4.0.dev1 docs, acc.)

**Infer**
- Intent row states: `planned → sending → confirmed | rejected | unknown`. Commit `sending` before the call. A restart that finds `sending` treats it as `unknown`.
- Idempotency key = stable id of the intent, never of the attempt. The simulated office should offer `GET by client_ref`, dedupe on it, and be able to accept a filing then drop the response. That failure is the demo of crash safety.
- A fencing token cannot stop a stale worker's HTTP call; only the office's dedupe can.
- Days-long follow-up is a row with `due_at`, not a sleeping task or held lease.
- Use database time (`now()`) for lease and approval expiry; make demo time travel an explicit clock column, not the host clock.

## 2. Human approval

**Source**
- What You See Is What You Sign; any change to transaction data invalidates the authorisation; short validity window; accept once, checked and marked atomically; enforce server-side with default deny. https://cheatsheetseries.owasp.org/cheatsheets/Transaction_Authorization_Cheat_Sheet.html (acc.)
- Hash the canonical action at approval and recompute at execution; consume with one conditional update checking status, expiry, tenant and hash; "consumed" does not mean "succeeded", so do not reset to approved after a crash; show the reviewer the same validated record that is stored; revalidate business state at execution. https://dev.to/katul1512/ai-agents-can-get-approval-and-still-do-the-wrong-thing-4oon (2026-10-29, updated 11-24; one practitioner, not a standard)
- Approval fatigue: users accept 93% of permission prompts. The answer was to send only actions with real downside to review. https://www.anthropic.com/engineering/claude-code-auto-mode (2026-03-25)

**Infer**
- Hash JCS bytes of `{schema_version, person, office, action, form fields, sha256 of each attachment, attempt_no}`. The refiling after a refusal is a new payload and a new approval.
- Ask once per filing, never for reads, drafts or status checks. On a refiling, show only what changed.
- Render the Hindi summary from the payload with a template, not from model prose. A model-written summary can differ from what is sent.
- Asha may answer days later: expiry should re-ask with a fresh card, not fail the case.

## 3. Learned skills

**Source**
- SkillsBench v1: self-generated skills gave no benefit on average; curated skills helped. https://arxiv.org/abs/2602.12670v1 (2026-02-13). v4 (2026-06-14) abstract reports only curated results: 33.9% → 50.5% pass rate. https://arxiv.org/abs/2602.12670
- GRASP keeps a candidate skill only if it gives net gain on a held-out probe within a hard regression budget. https://arxiv.org/abs/2605.29668 (2026-05-28, v3 08-21)
- Skills regress tasks that worked without them; report gains and regressions separately. Causes named: the skill's presence alone changes behaviour, its procedure overrides reading of inputs, and it suppresses the agent's own checks. https://arxiv.org/abs/2607.22520 (2026-07-24)
- SkillPoison: experiences that are each correct and pass verification can, by stripping the limiting conditions, make the extractor learn a harmful over-general skill (95.71% attack success reported). https://arxiv.org/abs/2610.07645 (2026-10-06, preprint)
- Snyk scanned 3,984 public skills: 13.4% had a critical issue, 36.82% any flaw, 76 confirmed malicious. Techniques: prompt injection in instructions, download-and-run setup steps, hidden exfiltration, fetching remote instructions at run time. https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/ (2026-02-05)
- 48,682 ClawHub skills studied for accidental flaws; advice includes not passing skill arguments through a shell. https://arxiv.org/abs/2611.30932 (2026-11-23)
- The open SKILL.md spec has name, description, metadata, optional scripts, and an experimental `allowed-tools` (pre-approval, not a sandbox). It defines no signing or provenance. https://agentskills.io/specification (acc.)
- X: a valid signature proves origin and integrity, not harmlessness. https://x.com/bibryam/status/2086431642168479770 (2026) [snippet]. Pin skills to audited commits and require approval for outbound calls. https://x.com/flick__23/status/2126705894163611722 (2026) [snippet]. Abandoned names referenced by skills were re-registered and pulled 200,000+ times. https://x.com/ItakGol/status/2133917179951104125 (2026-12) [snippet]

**Infer: what makes our format safe to share**
- Data only: a check written in a small closed set of operators over named document fields. No code, URLs, shell, or free text that reaches the borrower's model as instructions. Message text comes from a local template keyed by a code.
- Effect limited to `warn` or `block_and_ask`. It can never fill, approve, send, or remove a built-in check.
- Required fields: office, form and rule version, preconditions (when it applies), evidence (refusal id, refiling id, acceptance receipt), at least one case that must fire and one that must not, author, `key_id`, expiry, revocation id. No personal data from Asha.
- Borrower verifies signature against a locally pinned key, validates the schema, re-runs the cases, then runs it on own held-out cases before activation. Any new false block demotes it.
- Say "one acceptance" plainly: it is a candidate with one piece of evidence. Promote on repeated independent outcomes.

## 4. Canonical JSON signing in Python

**Source**
- `rfc8785` (Trail of Bits): pure Python, no dependencies, `rfc8785.dumps(obj) -> bytes`, errors raise `CanonicalizationError`. Latest 0.1.4, 2024-09-27. https://pypi.org/project/rfc8785/ and https://github.com/trailofbits/rfc8785.py (repo not archived, pushed 2026-12-23, per GitHub API)
- Its code rejects integers outside ±(2^53−1), rejects NaN/Infinity, and sorts keys by UTF-16BE. https://github.com/trailofbits/rfc8785.py/blob/main/src/rfc8785/_impl.py (acc.)
- RFC 8785: input must be I-JSON; no duplicate names; larger numbers go as strings; no Unicode normalisation, strings are kept as is. https://www.rfc-editor.org/rfc/rfc8785 (2020-06)
- `jsoncanon` says it lacks full float support. https://pypi.org/project/jsoncanon/ (acc.) [snippet]
- `cryptography` Ed25519: `sign` returns 64 bytes; `verify` returns None or raises `InvalidSignature`; raw keys are 32 bytes. https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/ (acc.)

**Infer: use `rfc8785` + `cryptography`, and watch for**
- `json.loads` keeps the last duplicate key silently. Parse with an `object_pairs_hook` that rejects duplicates.
- Devanagari: NFC turns U+0958 (क़) into U+0915 U+093C. Verified locally. Normalise to NFC when a skill or payload is authored, never during verification, and normalise both sides before comparing names.
- `if public_key.verify(...)` is always false-y. Use try/except, fail closed.
- Sign `b"theworker-skill-v1\0" + jcs(body)` with the signature outside `body`; never accept a public key carried inside the skill as trust.
- No floats in signed bodies; money as integer paise; dates as ISO strings.
- Add a golden-vector test with Hindi text and non-BMP keys. Keep the private key out of git and the database dump.

## 5. Real public rules, for a realistic invented office

Real rules are changing right now. The simulated office must be visibly fictional and must not copy a real organisation's name or branding.

**Provident fund: source**
- EPF Scheme, 2026 replaced the 1952 scheme (notified 2026-06-29, gazette 07-01). https://newsonair.gov.in/central-govt-notifies-employees-provident-fund-scheme-2026/ (2026-07-02) [snippet]
- Full withdrawal wait after leaving work: a 12-month rule was in the scheme text; on 2026-11-19 the board approved cutting it to 2 months, **not yet notified**. https://upstox.com/news/personal-finance/investing/epfo-cuts-the-final-settlement-wait-from-12-months-to-2-who-gains-and-the-catch-for-job-switchers/article-204346/ (updated 2026-12-02)
- Circular WSU/TransferClaim/E-52972/2025-26/07 of 2025-05-20, "Handling of Overlapping Service Period": overlap alone is not a reason to reject a **transfer** claim; offices may seek clarification where genuinely needed. Listing: https://www.epfindia.gov.in/site_en/circulars.php?id=sm7_innerPage [snippet]; report: https://www.newspointapp.com/english/india/pf-claims-rejected-due-to-overlapping-service-epfo-clarifies-this-shouldnt-happen/amp_articleshow/121417277.cms (updated 2025-05-26). Circular text not read.
- Joint Declaration SOP (v3.0, 2024) covers correcting date of joining and date of leaving with listed proofs (attendance register, appointment or resignation letter, experience certificate). https://www.epfindia.gov.in/site_docs/PDFs/Circulars/Y2024-2025/Circular_SOP_WSU_02082024.pdf [snippet]
- Since January 2025 members with Aadhaar-validated UANs can update joining/leaving dates themselves; some pre-2017 UANs need employer certification. https://www.pib.gov.in/PressReleasePage.aspx?PRID=2094229 [snippet]
- Name change counted "minor" when fewer than three letters change and it sounds the same. https://epfindia.gov.in/site_docs/PDFs/Circulars/Y2024-2025/Circular_WSU_01082024.pdf (2024-08-01) [snippet, fragmentary]
- Commonly reported blockers: missing date of exit; wrong joining/exit dates; name or father's name not matching Aadhaar/PAN/bank. https://www.bajajfinserv.in/investments/epf-claim-rejection-reasons and https://tradebrains.in/money/when-can-your-epf-withdrawal-claim-be-rejected-8-common-mistakes-and-how-to-fix-them-12740294 (acc., secondary) [snippet]

**Exam form correction: source**
- SSC CGL 2026: 3-day window (06-29 to 07-01, till 23:00); at most two corrected resubmissions, ₹200 then ₹500; latest one counts. https://ssc.gov.in/api/attachment/uploads/masterData/NoticeBoards/Notice_of_adv_cgl_2026.pdf (2026-05-21, PDF read)
- NTA UGC-NET Dec 2026: 3-day window (11-02 to 11-04, 11:50 PM), one submission only; only **one of** candidate, father's or mother's name; mobile, email, address, photo locked. https://nta.ac.in/Download/Notice/Notice_20261102150155.pdf (2026-11-02, PDF read)
- NTA NCET 2026: one-time; same "any one of three names" rule. https://nta.ac.in/Download/Notice/Notice_20260312153230.pdf (2026-03-12, PDF read)

**Infer**
- Invented office rule set: `date_of_exit` missing → refuse; joining/leaving dates disagreeing between papers and service record → refuse with a named field; name mismatch across documents → refuse or ask. If keeping "gap", define it as this fictional office's rule, e.g. "unexplained break over N days needs a declaration".
- Do not hardcode or tell the user any real waiting period, fee or rate. Store rules with `effective_from` and source.
- A second domain (exam correction) fits well: a hard deadline and limited attempts make "check before filing" matter more.

## 6. Evaluating on 60 cases, 20 held out

**Source**
- Start with 20–50 tasks from real failures; grade the final state (the record exists), not the agent's claim or exact path; run several trials; include cases where the behaviour should not happen; read transcripts. https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents (2026-01-09)
- Compare systems on per-question differences; use clustered errors when questions share a source; report difference, standard error, interval and count. Its large-sample formulas assume many questions. https://arxiv.org/abs/2411.00640 (2024-11-01)
- Few-shot examples taken from the measurement data inflate scores; keep train/dev/test separate; code checks before LLM judges. https://github.com/ai-evals-course/evals-skills/blob/main/skills/eval-audit/SKILL.md (acc.)
- Only cases that flip matter: use an exact sign/McNemar test on them. https://dev.to/alex_spinov/your-ab-eval-is-paired-your-stat-test-probably-isnt-lbk (2026) [snippet]

**Infer**
- Report: "held-out: baseline 13/20, with skill 17/20; fixed 5, broke 1", plus false blocks on clean cases, trials per case, and model ids.
- Exact two-sided sign test: 5 fixed / 0 broke gives p = 0.0625; 6 / 0 gives 0.031. Zero failures in 20 still allows a true rate near 15% (rule of three). Do not claim more.
- Split by scenario family, not by case, so paraphrases of one case cannot straddle the split. Commit the held-out ids and hash before writing prompts or skills; run it rarely and log each run.
- Trials of one case are not independent cases. Aggregate per case first.
- The refusal that teaches the skill must not be a held-out case.

## 7. Phone-first Hindi and English interface

**Source**
- Government design system UX4G: Devanagari line height 1.8; "Noto Sans", system-ui; minimum text 12px; no Hindi-specific sizes. https://www.ux4g.gov.in/foundations/typography (acc.)
- A danda must not wrap alone to a new line; keep consonant clusters intact when breaking. https://www.w3.org/TR/deva-lreq/ (W3C Note, 2026) [snippet]
- Voice surveys with value-sensitive design had the highest completion among four modes, 315 low-literacy women. https://arxiv.org/abs/2606.30660 (2026-06-16). Salutations, consent reminders, slower pace and skippable questions are reported for its best agent [snippet].
- Hinglish speech recognition word error rate 26.97%–69.53% on the same audio, vendor benchmark. https://deepgram.com/blog/hinglish-voice-ai-speech-recognition (acc.) [snippet]
- DPDP Rules Rule 3: notice understandable on its own, plain language, itemised data, specific purpose, withdrawal as easy as giving. https://www.dpdpa.com/dpdparules/rule3.html (unofficial copy of Rules notified 2025-11; commencement date not checked)

**Infer**
- `lang="hi"` on Hindi text; `next/font` Noto Sans Devanagari with self-hosting; body 16–18px, line height 1.6–1.8; never truncate or clip matras; test on a real 360px screen.
- Voice is input, not consent. Show the transcript, let the user edit, and read back names, dates and amounts. Approval is an explicit tap on a card. Always offer typing.
- Consent card: what will be sent, to whom, which papers, what happens next, "no / change" as prominent as "yes", and how to withdraw while it is still possible. Say when it no longer is.
- Show "sent", "office received" and "office accepted" as different states, each with time and receipt.

## 8. Windows

**Source**
- Psycopg async does not work with the default `ProactorEventLoop`; use `SelectorEventLoop`. https://www.psycopg.org/psycopg3/docs/advanced/async.html (acc.)
- Playwright needs `ProactorEventLoop` on Windows because its driver is a subprocess; not thread-safe, one instance per thread. https://playwright.dev/python/docs/library (acc.)
- uvicorn's asyncio factory returns Proactor on Windows **only when not using `--reload` or multiple workers**, else Selector; `--loop module:callable` is used directly as the loop factory. https://github.com/Kludex/uvicorn/blob/main/uvicorn/loops/asyncio.py and `uvicorn/config.py` (latest release 0.58.0, 2026-12-16; source read at HEAD)
- `Popen.terminate()` and `kill()` both call `TerminateProcess`. `CTRL_BREAK_EVENT` needs `CREATE_NEW_PROCESS_GROUP`. https://docs.python.org/3.12/library/subprocess.html (acc.)
- `TerminateProcess` gives no chance to run cleanup code, and child processes are not terminated. https://learn.microsoft.com/en-us/windows/win32/procthread/terminating-a-process (updated 2025-07-16)
- Current versions: psycopg 3.3.11 (2026-12-23), asyncpg 0.32.0 (2026-10-06), playwright 1.66.1 (2026-12-18). https://pypi.org

**Infer**
- So plain `uvicorn app` on Windows breaks async psycopg, while `uvicorn --reload` works and hides it until the demo. `set_event_loop_policy` will not override uvicorn's factory.
- Simplest: keep psycopg; API started with `--loop asyncio:SelectorEventLoop`; worker uses `asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)`. Keep browser automation out of those processes (tests use the sync Playwright API in their own process). Run a smoke test on the real start command. asyncpg should work on Proactor, but that was not verified here.
- Kill tests: kill the whole tree (`taskkill /T /F /PID`, or a Job Object). `uv run` may leave a Python child if only the parent dies; record the worker's own `os.getpid()`.
- A hard kill is the honest crash test: no `finally`, no lease release. Recovery must rely on lease expiry only. Add named crash points: before send, after send before record, after record.

## Specialist skills

Found through the https://skills.sh search API (`npx skills` was not cached, so it was not run). Install counts are from that API, 2026-12-25, and measure popularity, not safety. SKILL.md files were read from GitHub; reference files and scripts were mostly **not** audited. Digests are our condensation.

### FastAPI: `fastapi/fastapi` (official, 18.8k)
https://github.com/fastapi/fastapi/blob/master/fastapi/.agents/skills/fastapi/SKILL.md (repo head 2026-12-24)
1. Declare parameters with `typing.Annotated`; Python default stays on the parameter; no `...` for required.
2. Dependencies hold shared logic and resources; make aliases like `CurrentUserDep`; app-wide resources use `scope="lifespan"`.
3. `def` for blocking or unsure code; `async def` only for truly non-blocking code.
4. One function per HTTP operation; prefix, tags and shared dependencies on `APIRouter`.
5. Declare return types; `response_model` when the public shape differs; `ORJSONResponse`/`UJSONResponse` are deprecated.
6. SSE via `response_class=EventSourceResponse` and yielding typed items.
7. Group query, header and form fields in Pydantic models.
8. Module-level `app`; entrypoint in `[tool.fastapi]`; `fastapi dev` / `fastapi run`.
9. Set `max_body_size` and `form_limits` for uploads.
10. Generate the frontend API client from OpenAPI.

Unsafe: nothing malicious seen. Do **not** follow its `fastapi deploy` (publishes to a cloud). `fastapi dev` reloads, which changes the Windows loop (§8). Check newer APIs exist in the locked version.

### Postgres: `supabase/agent-skills` `supabase-postgres-best-practices` (530k)
https://github.com/supabase/agent-skills/tree/main/skills/supabase-postgres-best-practices (v1.1.1; SKILL.md and three `lock-` references read)
1. Claim in one statement: `UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *`.
2. Keep transactions short; call external services outside them.
3. Finalise with a conditional update (`WHERE id=$2 AND status='pending' RETURNING`).
4. Set `statement_timeout`.
5. Advisory locks (prefer transaction-level) for app-level mutual exclusion.
6. Also has rules for missing and partial indexes, foreign-key indexes, constraints, data types, least privilege, pooling.

Unsafe: nothing seen. Its queue example has **no lease or attempt token**; add both (§1).

### Next.js: `vercel-labs/agent-skills` `vercel-react-best-practices` (1.0M)
https://github.com/vercel-labs/agent-skills/blob/main/skills/react-best-practices/SKILL.md (repo head 2026-12-11)
1. No waterfalls: `Promise.all` for independent work; await only in the branch that needs it; Suspense to stream.
2. Import directly, not through barrel files; `next/dynamic` for heavy parts; defer third-party scripts.
3. Authenticate server actions like API routes.
4. No mutable request state at module level in server code.
5. Pass minimal data to client components.
6. Derive state during render, not in effects; interaction logic in event handlers.
7. No components defined inside components.
8. Ternary, not `&&`, for conditional render.

Unsafe: nothing seen in SKILL.md. Some rules suggest extra packages (SWR, better-all); add none without need. It is performance only, not accessibility or Hindi layout.

### Playwright: `anthropics/skills` `webapp-testing` (242k; already available locally)
https://github.com/anthropics/skills/blob/main/skills/webapp-testing/SKILL.md (Python; repo head 2026-12-22)
1. Write native Python Playwright scripts with `sync_playwright()`; headless Chromium; close the browser.
2. Look first (screenshot, DOM), then pick selectors, then act.
3. Prefer role and text selectors.
4. `scripts/with_server.py` starts servers; run it with `--help` first.

Unsafe / wrong for us: `with_server.py` uses `shell=True` and `terminate()`, so on Windows the dev server likely survives (inference from §8). It tells the agent not to read the script. Examples use `/tmp`. It calls `networkidle` critical, while Playwright marks it DISCOURAGED in favour of web assertions (https://playwright.dev/python/docs/api/class-page, acc.). The larger `currents-dev/playwright-best-practices-skill` (125k) is TypeScript-oriented.

### Security review: `getsentry/skills` `security-review` (27.6k)
https://github.com/getsentry/skills/blob/main/skills/security-review/SKILL.md (repo head 2026-12-22)
1. Report only high confidence: vulnerable pattern plus confirmed attacker input.
2. Trace data flow and check framework protections before flagging.
3. Medium confidence goes under "needs verification".
4. Always flag: eval/exec, pickle, `yaml.load`, `shell=True` with input, string-built SQL, hardcoded secrets, unsafe HTML.
5. Load the matching references (authorization, business logic for races, LLM injection).
6. Output: location, impact, evidence, fix.

Unsafe / gaps: `allowed-tools` pre-approves Bash and Task; remove for review-only agents. It skips test files and low-confidence issues. Tell it that **uploaded papers, office replies and borrowed skills are attacker-controlled**, and that cross-person access (Asha/Ravi) must be checked. Licensed material includes OWASP content (CC BY-SA 4.0).

### Evals: `ai-evals-course/evals-skills` `eval-audit` + `write-code-eval`
https://github.com/ai-evals-course/evals-skills (head 2026-09-24). The older `hamelsmu/evals-skills` (eval-audit 1.5k installs) is what skills.sh lists.
1. Do error analysis on real traces before building evaluators.
2. Binary pass/fail, one failure mode per check.
3. Code checks for anything objective; LLM judge only for interpretation.
4. Validate judges against human labels using true positive and true negative rates, not accuracy.
5. Few-shot from train, iterate on dev, measure on test once.
6. Review full traces, not final output.
7. Re-do error analysis after model or prompt changes.
8. Test each code check on known passes, fails and borderline cases.

Unsafe: nothing seen. It suggests connecting observability services; do not send personal documents to them. Its sample-size targets (about 100 traces) exceed our set.

## Open items

- Read the EPF Scheme 2026 text, the May 2025 circular and the Joint Declaration SOP in a browser; the official sites refused automated reads.
- X results are search snippets only; no post was opened.
- Not verified: asyncpg on Proactor; the `--loop asyncio:SelectorEventLoop` command on this machine (nothing was run against the project).
- Sarvam model behaviour was outside this brief.
