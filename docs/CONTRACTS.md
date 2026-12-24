# HTTP and module contracts

Types are in `src/theworker/contracts.py`. Times are UTC ISO 8601. Errors are
`{"error": {"code": "UPPER_SNAKE", "message": "..."}}` with a 4xx or 5xx status.

## Ports, databases and tokens

| Part | Port | Database and role | Tokens (created in `var/local.json`, git-ignored, by setup) |
|---|---|---|---|
| office | 8100 | `office` | `officer`, `clerk`, and one `agent` token per citizen |
| asha | 8101 | `agent_asha` | `owner` |
| ravi | 8102 | `agent_ravi` | `owner` |
| meena | 8103 | `agent_meena` | `owner` |
| web | 3100 | none | holds tokens on the server side only |

Postgres is on 127.0.0.1:5544. Use synchronous `psycopg` 3 with a pool and plain `def` endpoints: async
psycopg does not work on Windows' default event loop.

`uv run python -m theworker.stack up|down|reset [--no-web]` creates roles, databases, keys and tokens, applies
migrations (`<part>/schema.sql`), then runs and supervises all processes. It restarts a worker that dies.
Settings come from the environment: `TW_ROLE`, `TW_DATABASE_URL`, `TW_PORT`, `TW_CITIZEN`, `TW_LAB=1`,
`TW_BRAIN=sarvam|rules`, `TW_MANAGED_AGENTS=1` (off by default), `SARVAM_API_KEY`. For agents also `TW_OWNER_TOKEN`,
`TW_SIGNING_SECRET`, `TW_OFFICE_URL`, `TW_OFFICE_TOKEN`, `TW_OFFICE_PUBLIC_KEY` (pinned), `TW_PEERS`
(`{"asha": {"url", "public_key"}}`) and `TW_OPS_DATABASE_URL`. `TW_LOCAL` points at `local.json`, which holds
`office.{url,tokens}` and `agents.<citizen>.{url,owner_token}`. `--prefix` starts a second, private stack.

## Office API (8100)

Public: `GET /public/info` → `{name, simulated, public_key}` · `GET /public/checklists/{task}` → `Checklist` ·
`GET /public/notices?task=` → `[SignedNotice]`

Agent token (`Authorization: Bearer`), own filings only:
- `POST /filings` body `FilingPayload`, header `Idempotency-Key` → 201 `Ack`. The same key and payload → 200 with the
  same `Ack`. The same key with another payload → 409 `KEY_REUSED`.
- `POST /filings/{id}/amendments`: the same rules. The amendment gets its own `Ack` with its own `filing_id`.
- `POST /filings/{id}/reminders` body `{}` with `Idempotency-Key` → `Ack` (`payload_hash` is the hash of `{}`).
- `GET /sends/{idempotency_key}` → `Ack`, or 404 `NOT_FOUND` if the office has never committed that key.
- `GET /filings/{id}` → `FilingView`.

Desk (`officer` or `clerk`): `GET /desk/queue` · `GET /desk/filings/{id}` · `POST /desk/filings/{id}/draft` →
`{draft_id, proposed_outcome, letter_text, reasons, drafted_by}`.
Officer only: `POST /desk/filings/{id}/decision` `{outcome, letter_text, letter_lang, internal_note?}` → `SignedDecision` ·
`POST /desk/notices` `{task, new_edition, text_en, text_hi, respond_by}` → `SignedNotice`.

Lab: `POST /lab/clock` `{advance_seconds}` · `POST /lab/fault` `{fault: "NONE"|"DROP_REPLY_AFTER_COMMIT"|"LOOKUP_500", times}` ·
`POST /lab/rule-change` publishes the prepared exam rule as the officer · `GET /lab/counts` → records per send kind.

Unwritten rules the office applies and the checklist omits: a gap over 60 days between consecutive service periods
is refused unless `SERVICE_GAP_EXPLAINED` is declared; account and member names must match unless
`NAME_VARIANT_SAME_PERSON` is declared; the claim may not exceed the passbook balance. Prepared exam rule change
(`2026-A` → `2026-B`): anyone with `fee_concession` true needs an income certificate issued on or after 2026-04-01.
The public exam checklist asks only for a photo.
The refusal letter is prose. It carries no machine-readable reason.

## Agent API (8101 to 8103)

Owner token:
- `POST /tell` `{text}` or `POST /tell/voice` multipart `audio` → `{case_id, heard, lang, task, brain}`
- `GET /cases` · `GET /cases/{id}` → `{case_id, task, state, draft: FilingPayload?, warnings: [{skill_id, version, check, result, moves}],
  field_sources: {field: doc_kind}, questions: [{question_id, code, field?, declaration?}], approval: Approval?, timeline: [{at, code, data}],
  next_wake_at?, receipt?: SignedDecision}`. Timeline entries are codes and typed data. The web app turns them into sentences.
- `POST /cases/{id}/answers` `{question_id, value}` · `POST /cases/{id}/moves` `{move: Move}` (the person edits the draft) ·
  `POST /cases/{id}/cancel`
- `GET /papers` · `POST /papers` multipart `file`, `kind`
- `GET /approvals` · `POST /approvals/{id}/grant` `{payload_hash}` · `POST /approvals/{id}/deny`.
  `Approval` = `{approval_id, action, payload_hash, preview, status, expires_at, now, case_id?, skill_id?}` (`now` is the agent's own time, which the lab can move) with action
  `FILE | REFILE | AMEND | ACTIVATE_SKILL | PUBLISH_SKILL`.
- `GET /skills` → `[{skill, status, origin: "learned"|"self_proposed"|"borrowed", evidence, claimed_evidence?, active, published, versions}]` ·
  `POST /skills/{id}/publish` → `Approval` · `/unpublish` · `/revoke` · `/rollback`
- `POST /peers/request-skill` `{peer: "asha", task}` → queues a `SKILL_REQUEST` send · `GET /peers/requests`
- `GET /cases/{id}/speech?lang=hi-IN` → `audio/wav` · `POST /consents` `{phone, expires_at}` · `DELETE /consents`

Public, no token: `GET /public/profile` → `PublicProfile` · `POST /peer/skill-requests` body `SkillRequest` → `SkillResponse`

Lab (owner token and `TW_LAB=1`): `POST /lab/clock` `{advance_seconds}` ·
`POST /lab/kill` `{point: "BEFORE_INTENT"|"AFTER_INTENT"|"AFTER_REQUEST_SENT"|"AFTER_REPLY"|"AFTER_RECORD"|"NOW", kind: SendKind?}` arms one kill:
the worker calls `os._exit(137)` there · `POST /lab/inject-skill` with any JSON → what the registry said · `GET /lab/worker` → `{pid, lease, restarts}`

## Sends

One transaction consumes the approval (when the kind needs one) and inserts
`sends(send_id, kind, idempotency_key, payload_hash, body, state=INTENT)`. The key comes from the approval ID, or for
`REMIND` and `SKILL_REQUEST` from the timer or request ID; it never comes from drafted text. Then `INTENT → IN_FLIGHT → RECORDED`.
A send found `IN_FLIGHT` by a new lease holder is looked up first: found → record; a definite 404 → send again with the same key;
no clear answer after 3 tries → `UNCLEAR`, and the person is asked. `SKILL_REQUEST` looks up by repeating the request with the same
`request_id`, which the peer answers from its log.

## Python seams

- `theworker.common`: `canonical.dumps(obj) -> bytes` (RFC 8785), `canonical.sha256_hex(obj)`, `signing.Keypair`, `signing.verify`,
  `clock.now(conn)`, `db.pool(url)`, `errors.ApiError`, `pii.scan(text)`.
- `theworker.skills`: no database and no network. `checks.evaluate(check, payload, on: date, match_names) -> CheckResult`,
  `parse.parse_signed_skill(raw: bytes) -> SignedSkill` (raises `SkillRejected(code)`), `life.next_status(current, event) -> SkillStatus`,
  `induce.from_successes(traces) -> SkillBody | None`, `sign.sign_skill(...)`.
- `theworker.agent.brain.Brain` (protocol): `plan(text)`, `read_paper(kind, bytes, mime)`, `draft_check(letter, payload)`,
  `check_from_notice(text, task)`, `sort_refusal(text)`, `names_match(a, b) -> CheckResult`, `hear(audio)`, `speak(text, lang)`,
  `translate`. `RulesBrain` is offline. `SarvamBrain` uses `theworker.sarvam` and falls back to rules per call, recording which ran.
- `theworker.sarvam`: one module per product. Each call reserves its cost in `ops.ledger` first, then records the request ID.
