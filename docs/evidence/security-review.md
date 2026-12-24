# Security and correctness review

Reviewed 25 December 2026, at commit `9ddd072` plus the uncommitted work of that day. The reviewer did
not build any of it. No Sarvam call was made and no real office was contacted.

**Result: 22 findings, each proven by a failing test in `tests/security/`.** Six are high, eight medium
and eight low. No way was found to send without the person's approval, to spend one approval twice, or to
mark a case done without a verified receipt.

The tests fail today on purpose: 40 cases in 32 test functions. Each should pass once its finding is
fixed. Five more tests pass and record attacks that did not work.

## High

### H1. The agent says "nothing to do" when there is something to do
- **Where:** `agent/steps.py:728-731`, and again at `297-301`. The check comes from `_take_notice`, `649-655`.
- **Cause:** one check that passes is taken as proof that the whole notice is met. Nobody asks whether the
  check covers the notice.
- **Reproduce:** `test_judgement.py`:
  `test_g01_a_model_that_misreads_a_notice_cannot_say_nothing_to_do` has a model answer "a photo is
  attached" to a notice about income certificates.
  `test_g01_a_notice_with_a_second_rule_is_not_nothing_to_do` needs no model mistake: the offline rules
  see the certificate rule and miss the sentence after it.
- **Effect:** Ravi's certificate is too old and Meena lacks a mark sheet. Both are told that they need do
  nothing, and both can be refused after the deadline.
- **Smallest fix:** say `NOTHING_TO_DO` only when the English and Hindi texts, read separately, give the
  same check and every sentence that sets a duty is covered by it. Otherwise ask `RULE_UNCLEAR`.

### H2. Cancelling an unclear send loses a filing that the office has
- **Where:** `agent/actions.py:182-194` and `278-285`; `agent/work.py:161-171`.
- **Cause:** `cancel` leaves the send `UNCLEAR`, but only `INTENT` and `IN_FLIGHT` wake a case, so nobody
  looks it up. `SEND_AGAIN` also turns the send back into `INTENT`, which `cancel` treats as never sent.
- **Reproduce:** `test_sends.py`: `test_i4_cancelling_an_unclear_send_still_finds_the_filing` and
  `test_i4_send_again_then_cancel_still_finds_the_filing`.
- **Effect:** the person sees "cancelled" with no filing number while a live claim sits at the office.
- **Smallest fix:** in `cancel`, move `UNCLEAR` to `IN_FLIGHT`. For `SEND_AGAIN`, keep `IN_FLIGHT` and
  record the choice to skip the lookup in its own column.

### H3. A cancelled case is filed afterwards
- **Where:** `agent/sends.py:212-216` and `264-268`.
- **Cause:** after a lookup says "absent", the send goes out again. `_transmit` looks at the send's state
  and not at the case's.
- **Reproduce:** `test_sends.py::test_a_cancelled_case_is_not_filed_afterwards`.
- **Effect:** the person cancels, and the agent then files their claim.
- **Smallest fix:** when the lookup says "absent" and the case is closed, set the send to `CANCELLED`.

### H4. A 4xx from something that is not the office leads to a second filing
- **Where:** `agent/wire.py:114-118`.
- **Cause:** any 4xx counts as a definite no, even with no office error code. `look_up` already distrusts
  such a 404; `send` does not. The person is then offered `PREPARE_AGAIN`, which makes a new key.
- **Reproduce:** `test_sends.py::test_i4_a_4xx_that_is_not_from_the_office_is_not_a_definite_no`. The first
  reply is lost, the person chooses to send again, and a proxy answers 404. The office ends with two.
- **Effect:** two claims for the same money. The approvals were real, but the second rested on a false
  statement that the office had refused the first.
- **Smallest fix:** return `Refused` only when `_code(reply)` is a code that the office is known to use.
  Otherwise return `Unknown`.

### H5. One slow peer stops all of a person's work
- **Where:** `agent/wire.py:64` and `101-108`.
- **Cause:** the HTTP timeout applies to each read, not to the whole reply. A server that sends a byte now
  and then holds the only worker for as long as it likes.
- **Reproduce:** `test_sends.py::test_i10_a_slow_peer_cannot_hold_the_worker_past_its_lease`. One request
  took over 10 seconds against a 5 second lease, and ended only because the test server stopped.
- **Effect:** filings, reminders and decisions wait. The step loses its lease and its result, so from
  reading the code it is then tried again.
- **Smallest fix:** stream the reply under one deadline for the whole request, and stop at `MAX_REPLY`.

### H6. Forbidden numbers are stored
- **Where:** `common/pii.py:30` and `32-34`; `agent/actions.py:241`; `agent/reading.py:36` and `54`.
- **Cause and proof**, all in `test_personal_data.py`:
  - An Aadhaar-shaped number is missed when its groups are set apart by two spaces, a spaced dash, a new
    line, a dot, a slash, an en dash, a no-break space or a zero-width space. One with two spaces was
    stored through `/tell`.
  - An OTP read out as separate digits is missed.
  - A number given as the claim amount is not scanned, because only text answers are.
  - Only the first 30 pages of a PDF are scanned, and the whole file is stored.
- **Effect:** an Aadhaar number stays in the database, and can go to a model or to the office.
- **Smallest fix:** drop format characters and allow up to three separators between digits; scan every
  answer as text; refuse a PDF with more than `MAX_PAGES` pages.

## Medium

### M1. An acceptance that crosses an amendment is lost
- **Where:** `office/app.py:291-307`, which accepts an amendment to a decided filing; `agent/sends.py:377-386`,
  which then follows only the new filing.
- **Reproduce:** `test_office.py`: `test_a_decided_filing_cannot_be_amended` and
  `test_an_acceptance_that_crosses_an_amendment_is_not_lost`.
- **Effect:** Ravi's form was accepted, but the app shows it as waiting and goes on sending reminders.
- **Smallest fix:** the office answers 409 for a decided filing. From reading the code, the agent would then
  find the decision on its next look.

### M2. A declaration stays after the facts change
- **Where:** `agent/drafting.py:192-223`; `agent/actions.py:240-252`; `agent/steps.py:271-272`.
- **Reproduce:** `test_judgement.py`: `test_a_declaration_about_one_name_is_not_kept_for_another` and
  `test_a_declaration_about_one_gap_is_not_kept_for_another`.
- **Effect:** "these two names are the same person", said of one name, is attached to "Ramesh Gupta". It
  also makes the name check pass, so there is no warning. The approval page does ask for a tick beside each
  declaration, which is the only thing between the person and a false statement.
- **Smallest fix:** when a field that a declaration is about changes, remove the declaration and its edit.

### M3. A wrong learned check blocks the next filing (I6)
- **Where:** `agent/drafting.py:315-316`; `agent/steps.py:291-294`.
- **Cause:** `NEED_FIELD` has no "file it anyway" answer, and the same question returns each time.
- **Reproduce:** `test_judgement.py::test_i6_a_wrong_learned_check_cannot_block_the_next_filing`.
- **Effect:** the person can enter a false balance or give up the case.
- **Smallest fix:** once the person repeats a value, record a skip, as `NEED_PAPER` does.

### M4. An approval outlives its day
- **Where:** `agent/sends.py:311-328`. The approval is spent when the intent is written.
- **Reproduce:** `test_sends.py::test_i2_an_approval_does_not_outlive_its_day_while_the_office_is_unreachable`.
- **Effect:** a claim approved today is sent 30 days later, when the person's facts may have changed.
- **Smallest fix:** if nothing has left and `expires_at` has passed, cancel the send and ask again. SPEC.md
  does not say which is meant, so the coordinator should confirm this one.

### M5. A large number strands a case without a word
- **Where:** `agent/reading.py:135-149`, with no upper bound in `contracts.py`; it fails at
  `common/canonical.py:17`.
- **Reproduce:** `test_judgement.py::test_a_number_that_json_cannot_carry_is_refused_at_once` and
  `test_a_number_that_json_cannot_carry_does_not_strand_the_case`. The office answers 500 to the same
  number: `test_office.py::test_a_number_that_json_cannot_carry_is_a_422_and_not_a_crash`.
- **Effect:** one typing slip, and the case fails on every try while the person sees "reading".
- **Smallest fix:** bound integers to 0 up to 2^53 - 1 in the wire type.

### M6. Two different Hindi names pass as one
- **Where:** `agent/names.py:57-60` and `137-141`. Long and short vowels are folded together even when both
  names are in Devanagari.
- **Reproduce:** `test_judgement.py::test_two_different_names_in_one_script_are_not_the_same`
  (कमाल and कमल, कला and काला).
- **Effect:** a real mismatch between passbook and bank gives no warning, and the claim can be refused.
- **Smallest fix:** when both names are in one script and differ, answer `CANNOT_TELL` at most.

### M7. A peer can put a message in its error code (I7)
- **Where:** `agent/wire.py:175-182`; stored at `agent/sends.py:339-342`.
- **Reproduce:** `test_peers.py::test_i7_a_peer_cannot_put_a_message_in_its_error_code` stores
  `CALL_RAMESH_ON_9876543210_TO_PAY`.
- **Effect:** a stranger's words and phone number are kept in the agent and returned by its API. No current
  web page was found to show them.
- **Smallest fix:** keep a peer's code only if it is one that this product defines; otherwise `NO_CODE`.

### M8. A stranger can see when a person's claim is accepted
- **Where:** `agent/registry.py:383-394`, called by `agent/api.py:464-467`.
- **Reproduce:** `test_peers.py::test_a_stranger_cannot_watch_a_person_through_the_profile`.
- **Effect:** the public count rises when the office accepts, so anyone who polls the page learns the day.
  The person approved sharing a skill, not this.
- **Smallest fix:** publish the counts as they stood when the person approved. A suspended skill must still
  disappear.

## Low

| | Finding | Where | Test | Effect | Smallest fix |
|---|---|---|---|---|---|
| L1 | A worker that lost its lease can still move a timer (I10) | `agent/worker.py:100-107` | `test_i10_a_worker_that_lost_its_lease_cannot_move_a_timer` | Work is delayed by up to the longest back-off | Write through `job.tx()` |
| L2 | Reminders for day 3 and day 7 go out together after an absence | `agent/sends.py:155-160` | `test_one_reminder_after_a_long_absence` | The office gets two reminders at once | Skip every follow-up day that has passed |
| L3 | A negative claim is accepted | `agent/reading.py:135-149` | `test_a_negative_claim_is_refused` | A slip goes to the office | As M5 |
| L4 | A learned limit can be the person's own gap less one day | `skills/induce.py:290` | `test_i7_a_learned_limit_does_not_spell_out_the_persons_own_gap` | A published limit of 79 reveals an 80 day gap. Rare: it needs a gap with no round number under it | Propose nothing when no round number fits |
| L5 | Anyone can add rows to `peer_log` without limit | `agent/api.py:469-490` | `test_a_stranger_cannot_fill_the_peer_log` | The disk can be filled. The test's limit of 200 is the reviewer's choice | Limit new rows by time |
| L6 | An edition typed in Devanagari digits is published | `office/app.py:73` | `test_an_edition_typed_in_devanagari_digits_is_refused` | Agents cannot build a payload for that edition | Use `[0-9]` |
| L7 | `local.json` is not private on Windows | `stack.py:190-195`; `ops.json` at `198-204` | `test_the_file_with_every_token_is_readable_only_by_its_owner` | In a folder that others can read, they can read every token. On this machine the inherited rights are already narrow | Set the ACL with `icacls` before writing |
| L8 | Any part that spends can delete ledger rows (I02) | `stack.py:590` | `test_i02_a_part_that_spends_cannot_erase_what_it_spent` | A faulty agent can undo the Rs 200 cap | A role with `INSERT`, `SELECT` and `UPDATE` only |

## Suspected, not proven

- A letter that names the person's own gap ("more than 88 days") becomes the limit in a skill that can be
  published (`agent/reading.py:306-319`). Nothing in the letter separates a limit from a personal fact.
- `expires_on` is the learning date plus 180 days, so a published skill shows the day of the refusal.
- `/peer/skill-requests` has no limit on body size, and a small PDF that unpacks to a large one may hold the
  API. Neither was tried.
- Photographs of papers are stored without a scan of what they show.
- An unclear reminder may delay reading the office's decision (`agent/steps.py:475`).
- `caught_before_filing` may count a filing that was in fact sent and refused (`agent/steps.py:531-535`).
- `SarvamBrain` may share M6 when both names are in one script. It was read and not run.
- On the web app, any local browser can take the officer role and open any citizen's pages, and lab controls
  use the officer's token without desk sign-in. This may be intended for a local demo. The web app was read,
  not attacked while running.
- Response times were not measured.

## Attacked, and held up

- **Approvals.** Sixteen grants at once gave one grant and one filing. Existing tests for a changed payload,
  another hash, another action, expiry on the moved clock and a grant without the owner's token pass. The
  approval page sends the hash of what is on screen and shows the fields, papers and declarations.
- **Sends.** A worker paused after the office's reply came back after its lease was taken over. It changed
  nothing, and the office had one filing. The kill tests at every point pass.
- **Done.** Forged, borrowed and altered receipts are refused, and the database refuses `DONE` without one.
  Reading found one write of that state, after full verification.
- **Skills.** The 311 tests for skills and the office pass, including strict parsing, pinned keys and
  suspended or expired versions. Borrowed counts are stored as claims only.
- **Injection.** A letter that asked for a declaration changed nothing. The data-block tests pass.
- **SSRF.** A peer that redirects elsewhere is not followed. Peer addresses come only from settings.
- **Office.** Every desk route refuses a citizen's token, a wrong token and no token. Existing tests cover
  clerk rights, racing sends with one key, and lab routes without `TW_LAB`.

## Commands and exit codes

Pytest ran as a subprocess from Python, which read the return code.

| Command | Result | Exit |
|---|---|---|
| `uv run pytest tests/security/test_sends.py` (in two parts) | 8 failed | 1 |
| `uv run pytest tests/security/test_judgement.py` (in two parts) | 10 failed, 1 passed | 1 |
| `uv run pytest tests/security/test_personal_data.py` | 13 failed | 1 |
| `uv run pytest tests/security/test_peers.py` | 4 failed | 1 |
| `uv run pytest tests/security/test_office.py` | 4 failed | 1 |
| `uv run pytest tests/security/test_ledger.py` | 1 failed | 1 |
| `uv run pytest tests/security/test_held_up.py` | 4 passed | 0 |
| `uv run pytest tests/agent/test_approvals.py tests/agent/test_privacy.py tests/agent/test_rules.py` | 38 passed | 0 |
| `uv run pytest tests/agent/test_crash.py` | 12 passed | 0 |
| `uv run pytest tests/agent/test_skills.py tests/skills tests/office` | 311 passed | 0 |
| `uv run pytest tests/sarvam/test_boundaries.py tests/sarvam/test_brain_sarvam.py` | 33 passed | 0 |
| `uv run ruff check tests/security`, `uv run ruff format --check tests/security`, `uv run mypy tests/security` | clean | 0 |

## Contract changes requested

- `contracts.py`: bound integer fields to 0 up to 2^53 - 1 (M5, L3).
- `docs/CONTRACTS.md`: an amendment to a decided filing answers 409 (M1); a closed list of the codes that the
  office and peers may answer with (H4, M7); evidence counts in a profile are those at approval (M8).
- `common/pii.py`: the wider patterns in H6.
- `SPEC.md`: say whether an approval covers a send that has been waiting longer than its life (M4).
