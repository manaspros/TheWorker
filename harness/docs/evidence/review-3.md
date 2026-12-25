# Third adversarial review: connections

Date: 2026-12-25. Code: `connect/` at commit 24aeea7, with the working tree of that day for `core/` and
`web/`. Windows 11, Python 3.12.9, mcp 2.4.1. Offline: only the stand-in service of `tests/connect`.

Tests are in `tests/review3/`. `test_review3_once.py` and `test_review3_hostile.py` hold the defects: 26
cases fail today, for 14 findings. `test_review3_holds.py` holds attacks that did not work: 14 pass, and
one more in `test_review3_once.py`.
Paths are under `src/theworker_harness/`. Fixes marked "tried" were loaded in memory only, and made the
finding's test pass.

## High

**1. After a crash, a write is made twice. (R15, HB14)** `connect/broker.py:226` (`_judge`).
The process dies while a call without a waiting person is `ready`. The harness tells the person "Send
your message again". The new run makes the call, and then `step` also makes the old one. The rule that
ends the calls of a dead run looks only at `asked`. The test kills a real process.
Test: `test_a_write_cut_off_by_a_crash_is_made_once`.
Fix (tried, the 42 tests in `test_once.py` and `test_calls.py` still pass): also end a `ready` call that
is not parked when its run is not running.

**2. A refused sign-in changes the account all the same. (R13, HB04)** `connect/signin.py:279`, `:304`, `:547`.
The SDK stores the new tokens over the old ones before our transaction decides. If the connection was
changed meanwhile and another connection of the bot shares the sign-in, the person reads "was changed
while you signed in", the page still shows the old account, and calls go out as the new one. The same
happens if the process dies before `record_sign_in`, until the browser loads the address again.
Approvals given for the old account then count for the new one.
Tests: `test_a_refused_sign_in_leaves_the_account_as_it_was`,
`test_a_sign_in_that_died_half_way_does_not_change_the_account`.
Fix: finish into a token row of its own, and move it in the transaction that records the sign-in.

**3. A small answer stops the whole harness.** `engines/redact.py:25`, `connect/broker.py:653`, `:147`, `connect/wire.py:142`.
All of this runs in the event loop, where no time limit can fire.
- `sk-` repeated: 50 KB take 13 s and 100 KB take 47 s. 8 MB are let in, and are cleaned before they are cut.
- An output schema with the pattern `^(a+)+$` and 26 letters: 5.6 s, doubling with each letter. The SDK
  checks results against it. The admin never sees that schema, and it is not part of the pin.
- An engine's arguments do the same inside the transaction that stores the call.
Tests: `test_an_answer_does_not_stop_the_harness`, `test_an_output_schema_does_not_stop_the_harness`,
`test_arguments_do_not_hold_the_database`.
Fix: a pattern for `sk-` that takes linear time; cut before cleaning, with a margin; compute `shown`
before the transaction; `Client(..., validate_tool_results=False)` (tried).

**4. A write that was done is reported as refused. (R15, HB14)** `connect/broker.py:558` (`_fail`).
For a 200 with another content type, such as a proxy's page, the SDK makes up an `INVALID_REQUEST`. We
read that as the service's own refusal. The engine is told "refused" and may try again.
Test: `test_a_write_that_was_done_is_not_called_refused`.
Fix: count it as refused only if the answer was JSON or an event stream. `Net` can note the content
type next to `call_status`. (Tried by the SDK's message text, which is too weak to keep.)

## Medium

**5. A yes on an old page approves another account. (R14, HB13)** `connect/broker.py:806` (`decide`).
Ann's page says "team". Another admin signs in as "ada", and `step` updates the call. Ann's yes now
counts for "ada". `decide` gets only the call's id, so it cannot tell. The page sends only `yes` (web,
in progress: `web/connect_routes.py:352`).
Test: `test_a_yes_on_an_old_page_is_not_for_the_new_account`.
Fix: the card carries its sign-in id, the page sends it back, and `decide` compares it.

**6. A chat remembers data of the old setting. (HB08)** `connect/broker.py:689` (`outdated`), `core/chat.py:369`.
Reply 1 reads with the bot's account. The setting changes during reply 2, which makes no call itself.
Reply 2 then stores its session again, and reply 3 resumes it.
Test: `test_a_session_does_not_outlive_the_setting_it_read_under`.
Fix: compare the epochs that the run started with, not those of its calls.

**7. A tool that an admin switched off comes back as allowed. (HB13)** `connect/connections.py:190`, `:199`.
If the service lists nothing once, all rows go. At the next reading every tool counts as seen for the
first time, and those it marks as read-only are allowed.
Test: `test_a_tool_that_was_switched_off_stays_off`.
Fix: keep the rows of tools that are gone, set to off.

**8. A slow service holds up everybody's tasks.** `connect/signin.py:489`, `core/tick.py:253`.
The sweep waits for each revocation in turn, and no new task starts meanwhile. The SDK allows 30 s for
each request. What fails is tried again at each sweep for a day.
Test: `test_a_slow_revocation_does_not_hold_up_other_work` (6 s of waiting for a 6 s answer).
Fix: run `revoke_ended` beside the loop, as `links.step` is.

**9. The limit of 8 MB does not hold for packed answers.** `connect/net.py:112`.
Bytes are counted before they are unpacked. 64 MB came through as a small gzip answer.
Test: `test_a_packed_answer_is_bounded_too`.
Fix: ask for `identity` and refuse any other `Content-Encoding`.

**10. A key and a browser sign-in at one address replace each other.** `connect/rows.py:162` (`existing`).
The lookup does not ask which kind it is. Giving a key for a second connection of the bot ends the
first one's sign-in. Allowing the second to use the browser sign-in ends that at the first call.
Tests: `test_a_key_does_not_replace_the_sign_in_of_another_connection`,
`test_a_key_connection_does_not_ask_to_use_a_browser_sign_in`.
Fix: make the kind part of the lookup and of the unique index.

## Low

**11. An approval card can leave things out. (R14)** `connect/broker.py:176`, `:182`.
Characters without a shape (U+3164, U+2800, variation selectors and others) are shown as they are. Two
argument names that look like keys become one `[hidden]`, and one value is not on the card. The card
does say that something is hidden.
Tests: `test_a_card_shows_characters_that_have_no_shape` (6), `test_a_card_shows_every_argument`.
Fix: escape these too; number the hidden names.

**12. On an own computer, a public service can open the private network.** `connect/net.py:76`.
One private address next to a public one makes its name count as a server at home. Hosted is safe.
Test: `test_a_public_service_cannot_open_the_own_network`. Fix (tried): `all` in place of `any`.

**13. Two tools can get one name.** `connect/names.py`.
A service can call a tool what our hash makes of another. The model then cannot tell them apart. Both
belong to the same service. Test: `test_two_tools_never_get_one_name`. Fix: leave out the second one.

**14. Old ways to write a private address count as public.** `connect/net.py:228`.
`::7f00:1`, `::ffff:0:7f00:1`, `fec0::1`. That a system still routes them is unproven.
Test: `test_old_ways_to_write_a_private_address` (3). Fix: refuse `::/96`, `::ffff:0:0:0/96`, `fec0::/10`.

## Unproven, from reading only

- 500 tools of 30,000 characters each reach the engine: about 15 MB in every request.
- A refresh that is under way during a sign-out may leave a token that is never revoked at the service.
- `skills/index.py:192` gives git the whole environment, which includes `WORKER_SECRET_KEY` if it is set.
- `connect.ask.*` rows that ran out are never deleted.

## Tests that pass without the protection

29 protections were taken out one at a time, in memory, and `tests/connect` was run each time. 10 were
noticed. 19 were not. `test_review3_holds.py` now notices 8 of those:
the second look in `_mark_sent`; the giver of a yes may still give it; a result fetched before a switch;
`OnlySigned`; recall after a switch; the 8 MB limit; hiding tokens by value; deleting the exact arguments.

Still without a test that notices: the account of a yes in `_judge` (`_place` also covers it) and in
`decide`; the hash of the arguments; `engine_session` in `rows.changed`; the epoch in `usable`; a
connection that is off, a tool that is off and a closed task in `_judge`; the list of connections in
`_ask`; the epoch in `_still_wanted`; the limit of 10 waiting calls. Some have a second layer. I did not
check each one. Tests of the CLI and the page were not part of this.

## Held up

With tests: another person's card or callback, or one from another browser; a tool, member, connection
or account that changes just before the mark; the yes of an admin who has left; no token, no request;
5,000 tools; an answer that never ends.
By reading: the actor comes from the task or chat, also for subtasks and schedules; shown and sent
arguments come from one parsed object, so key order, duplicate keys and big numbers agree; the vault's
nonces and row binding; one refresh for many calls; tokens go only to their own server; the callback
page takes the person and the session from the cookie.

## Not covered

A real service or a real engine; the page in a browser; file rights on Linux and macOS; leftover
database pages; the SDK's own cryptography; load with many people.
