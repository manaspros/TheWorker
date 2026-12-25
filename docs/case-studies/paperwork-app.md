# Case study: the paperwork app

A demo that handles paperwork and keeps following up. You tell it in Hindi or English what you need.
It reads your papers, shows you what it will send and asks before sending, follows up for days, and
stops only when the office has accepted it (or you tell it to stop).

It is a local demo for two tasks, a provident fund (PF) withdrawal and an exam form, with a simulated
office. It cannot file anything with a real one.

It also shows [TheWorker](../../README.md), the harness in this repository, waiting on an office. The
harness knows nothing about paperwork: [how the app runs as one of its tasks](../../case-studies/paperwork/README.md).

## Asha and Ravi

Asha, Ravi, their papers, the offices and the rules are all invented, and office screens and letters
are labelled simulated.

1. Asha says "मेरा पीएफ निकलवा दो" (get my PF out). Her agent reads her papers, drafts the claim and
   shows it to her. She approves, and it files.
2. It sends reminders on days 3 and 7, then weekly.
3. The office refuses. In the simulation, a gap of more than 60 days between jobs must be declared.
   This rule is the simulation's own and is not a claim about any real provident fund office.
4. Her agent turns the refusal letter into a small check, and code confirms that the refused claim
   fails it. Her passbook has a wrong end date, and her service letter has the right one. The
   corrected claim passes, she approves it, and an officer accepts it.
5. With her approval, the check goes on her agent's public page. Ravi's agent asks for it, verifies
   it and tries it on his papers. It warns him before his first filing.
6. Later the exam board changes a rule. It affects Ravi, so his agent drafts a fix and asks him.
   It does not affect Asha, so hers says there is nothing to do and why.

## Why this is hard to do safely

A language model can misread a letter, believe an instruction hidden in it, or say a job is finished
when it is not. A process can crash after a filing has left and before the reply is recorded. A check
learned by one person's agent could carry their private details to someone else.

So the model only proposes, in a fixed JSON shape, and code decides. It has no tool that approves,
sends or closes a case. The guarantees below hold whatever the model says.

| Guarantee | Tests |
|---|---|
| An approval works once, for one action and the exact payload you saw, and expires. Only you can give it. | B01, B02, B03, B04, B05 |
| A crash or a lost reply does not produce a second filing. The agent looks the send up by its key, and asks you if it cannot tell. | C01, C02, C03, C04 |
| A case is done only with a receipt signed by the office's key for that filing and payload. | D01, D02, D03 |
| A learned check only warns. You can still file. | E09 |
| A shared check has no place for prose, links, phone numbers or personal values. | E01, E02, F01 |

The IDs are defined in [SPEC.md](../../SPEC.md), section 6, and used by the tests under `tests/` and by
`scripts/verify.py`. The no-duplicate guarantee relies on the office honouring the key that comes
with each filing, which the simulated office does.

## How it works

```mermaid
flowchart LR
  you[You] --> web[Web app :3100]
  web --> agent["Your agent: API and worker"]
  agent <--> db[("Its own Postgres database")]
  agent -->|"approved filings, reminders"| office["Simulated office :8100"]
  office -->|"signed decisions and notices"| agent
  agent <-->|"signed checks"| peer[Another person's agent]
  agent -.->|"only with a key"| sarvam[Sarvam APIs]
```

Each person has a separate agent, database and database role. Parts exchange data over HTTP only. All
waiting is stored as rows in Postgres, so timers survive restarts. The routes and data shapes are in
[docs/CONTRACTS.md](../CONTRACTS.md).

## Requirements

Windows with PowerShell, Docker Desktop, [uv](https://docs.astral.sh/uv/) (it uses Python 3.12),
Node.js 22 and pnpm. Ports 3100, 5544 and 8100 to 8103 must be free. Voice and model-based reading
need a Sarvam API key.

## Setup and run

From the repository folder. To use Sarvam, set `SARVAM_API_KEY` in `.env` before the last command.

```powershell
docker compose up -d --wait
uv sync
pnpm --dir web install
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uv run python -m theworker.stack up
```

`up` creates the databases, keys and tokens, then runs the office, three agents (Asha, Ravi and
Meena) and the web app until you press Ctrl+C. From a second window,
`uv run python -m theworker.stack down` stops it, and `reset` in place of `down` also removes its
databases, keys, tokens and logs. Add `--no-web` to `up` to run without the web app, or `--web-port`
to move it off 3100.

Without a key, the agents use offline rules. You type your request, and there is no voice in or out.
To force this when `.env` has a key, run `$env:TW_BRAIN = "rules"` before `up`.

## Open the web app

Go to http://127.0.0.1:3100. To try the story:

1. Choose Asha's helper and type `मेरा पीएफ निकलवा दो`.
2. When asked for papers, upload them from `demo/papers/asha/`, then read the claim and approve it.
3. Open the office desk, sign in as officer, and refuse the filing using the drafted letter.
4. Return to Asha's case. Add the service letter if asked, answer the questions and approve again.

The lab page moves the clock, kills a worker, loses an office reply, changes the exam rule and sends
malformed checks to an agent.

## Test it

The browser tests need Chromium once: `uv run playwright install chromium`.

`uv run python scripts/verify.py` checks the acceptance list in SPEC.md against private copies of the
services and prints a PASS or FAIL table. A full run writes `docs/evidence/verify.md`. A row that
cannot run counts as a failure: A02 needs a key, and I01 needs the request IDs in
`docs/evidence/sarvam-live.json` to be in your own spending ledger. On a fresh clone, expect both to
fail until you have a key and have run `sarvam_live.py`.

`uv run python scripts/check.py` runs lint, format and type checks, the tests, the browser story and
the web build. Logs go to `var/check/`. The browser story rewrites the screenshots in
`docs/evidence/screens/`.

`uv run python scripts/sarvam_live.py` makes small paid calls to Sarvam (limit Rs 4 per run) and
rewrites `docs/evidence/sarvam-live.md` and `.json`. It needs a key and Postgres.

## What Sarvam does here

| Product | Job |
|---|---|
| Saaras | Hears your spoken request. The transcript is shown to you. |
| Bulbul | Reads status and questions aloud. |
| 105B | Plans, reads paper fields and drafts checks as JSON. |
| Document AI | Reads passbooks, letters and other papers. |
| Language detection, Transliterate | Tells Hindi from English and compares names across scripts. |
| Prism | Sorts refusals. The result is noted and decides nothing. |
| Managed Agents | Optional (`TW_MANAGED_AGENTS=1`): proposes draft fixes and holds copies of checks. |
| Translate | Shows an office letter in your language, marked as a machine translation beside the original. |
| Token Factory | Plays test users. |
| Voice Agents | Phone calls near a deadline, to consented numbers only. Not set up. |

Voice Agents needs a workspace key, an agent and a KYC phone number created in Sarvam's console. This
repository cannot do that, and no call has been made. The steps are in
[docs/research/sarvam.md](../research/sarvam.md). When a Sarvam call is unavailable, the agent
falls back to the offline rules where they can do the job, and records which one answered.

## Does sharing signed checks help?

It is not proven. The comparison sets the official checklist against the checklist with free-text notes
shared between agents, and against signed checks (called Countersign). All three use the same model and
token budget. Each round has 60 invented cases, 20 of them held out, and three runs.

| Accepted first time, of 20 | Checklist | Shared notes | Signed checks | Winner |
|---|---|---|---|---|
| Round 1, runs 1, 2, 3 | 15, 15, 13 | 16, 17, 16 | 12, 13, 14 | Shared notes |
| Round 2, runs 1, 2, 3 | 12, 11, 10 | 14, 15, 14 | 16, 15, 16 | None |

Shared notes won round 1, where the signed checks did not beat the plain checklist. Round 2 used new
cases and the product's own drafting prompt. It was designed after round 1, with its rules fixed before
it ran. No arm won it, because signed checks and notes tied in run 2. Signed checks gave the fewest
false warnings in every run of both rounds. The drafting of checks has changed since, and has not been
compared again. [docs/comparison.md](../comparison.md) has the method, every count and the limits.

## Limits

- There is no citizen login and no officer password. Anyone who can open the web app on this machine
  can act as Asha, Ravi or Meena, approve their filings, and sign in as the officer.
- Tokens and signing keys are stored in plain text under `var/`, the Postgres password is in
  `compose.yaml`, and the lab controls are on.
- With a key, your audio, requests, papers, office letters and some names go to Sarvam's API.
- Text containing something shaped like an Aadhaar number or an OTP is refused. A PDF's text is
  checked before it leaves. A photo, scanned page or recording is sent to Sarvam before it can be
  checked.
- A paper that shows an Aadhaar number is rejected whole. There is no masking.
- It handles only the two tasks and three demo people. Each office rule and paper is simulated.
- The offline reader reads only PDFs with a text layer and the exact `Label: value` lines documented
  in [demo/README.md](../../demo/README.md). It cannot read photos of papers.
- Sarvam does not always spell a name the same way. When a name in Hindi and in English cannot be matched
  with certainty, the agent asks you, even if both are yours.
- Signed checks can express only a fixed list of rule types. A rule outside it cannot be shared.
- Nothing notifies you. Open the web app to see questions and approvals. An approval expires after
  24 hours.
- Follow-ups happen only while the stack is running. Missed weekly reminders are not all sent later.
- Sarvam spending is capped at Rs 200 in total, recorded in a local database that `reset` keeps.
  The cap is fixed in code. Once it is reached, paid calls are refused.
- The web app runs as a Next.js development server. There is no production deployment setup.
