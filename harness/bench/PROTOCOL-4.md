# Round 4: what to do when a conversation reaches its limit

Written before the run. The results are in [RESULTS-4.md](RESULTS-4.md).

## Why there is a round 4

[PROTOCOL-3.md](PROTOCOL-3.md) called round 3 the last, and its result was to remove nothing. That no
longer holds. The owner of the product has since decided that removing old searches is a must, because a
conversation that passes the model's window cannot go on at all. So this round breaks a promise made in
public, and a reader should weigh its result with that in mind: it is the fourth look at the same subject.

It does not try the old idea again. Rounds 1 to 3 asked whether to remove a search as soon as it is
answered. This round asks what to do when there is no more room. `keep` cannot take part in that: it has
no answer. Rounds 1 to 3 stay published as they are.

## What was learned from the old ledgers

- **Removing early costs more than it saves** at a price of 1/40 for cached text. So nothing is removed
  below a limit, and until then every request is byte for byte that of `keep` (test HX05).
- **Small results cost nothing to keep.** Five of nine short losses of round 3 came from cutting a small
  settings file. Now a result of up to 2,000 characters always stays.
- **The garbled searches were not made by the cuts.** Round 3 suspected its own notes. Counted over both
  rounds, `keep` had 9 garbled patterns of 74 in round 2 and none of 76 in round 3. In every one the model
  tried to pass a `path`, which the search tool did not have, and the server put it into the pattern. We
  sent 26 recorded requests again: 10 were garbled as they were, and 0 with a `path` in the tool. The tool
  has it now, in every mode.
- **A failed search was taken for a proof.** `page_size` did not find `PAGE_SIZE`. Now a pattern without
  capitals matches any case, and "no match" names lines that come close.

## The arms

All have the same tools, prompts and limit. Each acts before a request once the conversation has reached the
limit, and leaves the results that the model has not seen yet.

| Arm | At the limit |
|---|---|
| `auto` | Code replaces old, large search and read results by the lines that later steps used, with line numbers, and by the ID of the stored text. The rest stays word for word. The newest quarter stays whole if that leaves the conversation at most half full. |
| `clear` | Code blanks the oldest tool results of every kind and keeps the newest three, or fewer if that leaves it more than half full. |
| `summary` | The model writes a summary. It replaces everything but the person's newest message, which stays word for word, and the newest steps, up to a quarter of the limit. |
| `keep` | Nothing, ever. It is shown as the ceiling, not as a rival. The conversations here still fit the model's real window, so it can be run. |

`auto` and `clear` act only if at least a third of the conversation goes. We wrote both rivals. We gave them
the rules that helped `auto`, where they apply.

## The conversations

Generated from a seed, with a new layout: 12 services, with handlers of about 2,200 tokens. All pass the
limit.

- **independent**: 16 questions, 12 of them about 12 services, one absent, three about earlier answers.
- **dependent**: 16 questions along a chain of four services. Most need an earlier answer. Two go back to
  other lines of a file that was read long before.
- **edit**: one message, one long run. Six services along a chain get two new settings each, and a file
  lists them all. Code checks the files afterwards: 13 points.

That is 45 points for each arm and seed. The limit is 10,000 tokens. The product would choose about 50,000 for this
model, with files and conversations of normal size. We cannot pay for that here, so files, conversations and
limit are all smaller. This is the largest difference between the test and real use.

Below the limit all arms send the same requests. Such a request is paid for once, and its answer goes to
every arm that sends it. So the four conversations of a seed part exactly where their remedies do. Each arm
is charged for all its calls, whoever paid.

## The rule

`auto` becomes the default if, over all points of all seeds,

1. it has at least as many right as the better of `clear` and `summary`, less a margin of 3% of the points,
   rounded down, and
2. it costs no more than that better rival, at Sarvam's list price.

The better rival is the one with more right answers. If both have the same number, it is the cheaper one. If
the rule does not hold, `keep` stays the default. Short conversations need no rule: they never reach the
limit. The report also says how far `auto` stays behind `keep`, for each kind of conversation.

## Seeds, money, stop

- Seeds 401 to 408, in order. The run stops before the first call that could pass the spending cap, and a seed
  that is not complete is left out. We expect to pay for four or five. The number depends on the money
  only: nobody looks at the answers in between.
- The cap for all of round 4 is Rs 29.60 before tax (Rs 34.93 with 18% GST), in code. Replays and
  pilots have used Rs 13.19 of it, so Rs 16.41 is left for the run.
- `sarvam-105b`, temperature 0, at most 1,500 tokens for each answer. An error of the server counts as a
  wrong answer.

## What was tuned, and on what

The rules of `auto` were set on recorded conversations of rounds 2 and 3, without a model, and on three
development seeds that are not counted:

- Seed 301, an earlier layout, all kinds: all arms 48 of 49. `auto` cost Rs 1.56, `clear` 1.28,
  `summary` 1.76, `keep` 1.39. After it, `auto` was made to act less often and to leave shorter excerpts,
  and the same "at least a third" was given to `clear`.
- Seed 302, edit: started by mistake with the old edit task and stopped. No result.
- Seed 303, edit, eight services: 17 of 17 for `auto`, `clear` and `keep`, 0 of 17 for `summary`, which
  worked on the wrong services. Cost: `auto` Rs 1.01, `clear` 1.33, `keep` 1.32, `summary` 0.80.

The present sizes and the limit of 10,000 were chosen after that, to pay for more seeds. They were not tried
with a model before the run.

## Amendment, written after the run was stopped and before any answer was read

We stopped the run by hand during seed 401. Nothing but the spending file had been looked at: which
conversation paid for how many tokens. The text above is as it was.

**What happened.** In the edit conversation the `summary` arm went in a circle. The model read six files in
one step. That step alone was larger than the limit, so the arm asked for a summary before each request,
the model read the six files again, and so on, at about Rs 0.50 for each round. This took about Rs 5, a
third of the money for the run. The model has its part in it, but so do we: `auto` and `clear` act only if
at least a third would go, and we had not given that rule to `summary`.

**What changes.**

1. `summary` gets the same rule. It favours the rival, not `auto`. Nothing else in any arm changes.
2. The other eleven conversations of seed 401 had finished. Their ledgers are complete, and every call they
   paid for is in `spend-4.jsonl`. `bench/recover4.py` rebuilds their rows from both, without a model. It
   plays the recorded answers through the same code again. All eleven ledgers came out the same, event for
   event. In the two kinds with questions every billed call found its place and none was left over. The
   ledgers do not say which arm a call belongs to, except for `auto`. For the others it was worked out from
   sizes, so a few similar calls may have changed places between two arms. The sums are exact.
3. The edit conversation of `summary` on seed 401 is run again with the repaired arm, from the point where
   the arms part. The stopped one is reported, and its cost is not charged to the arm. The cache of the
   stopped run is gone, so the call at that point is counted as if it had found there what the call before
   it had sent. Without this the arm would pay about Rs 0.15 for our mistake.
4. Then seed 402, one kind after the other: edit, dependent, independent. A kind is started only if the
   money that is left covers it (Rs 2.90, 1.90 and 1.60, from what seed 401 paid, with some room). A kind
   that does not finish is left out. Then the round ends. One call is made at a time instead of three, so
   that less money is held back for calls under way.
5. The texts of the summaries are now stored next to the ledgers. This changes no request.

**What this does to the result.** We planned four or five seeds and get between one and two. The rule is
applied as it was written, to whatever is complete. With so few conversations it can show a large
difference, not a small one, and the report has to say so.

## Frozen files

The first 16 digits of each SHA-256 before the run. They are compared again after it.

| File | SHA-256 |
|---|---|
| `src/theworker_harness/context/blobs.py` | `7a6fadd4ed7b440b` |
| `src/theworker_harness/context/clean.py` | `810a6c9d63561631` |
| `src/theworker_harness/context/findings.py` | `bdb4e9221ff4461a` |
| `src/theworker_harness/context/ledger.py` | `c3abda1817cf449b` |
| `src/theworker_harness/context/look.py` | `dc10d3ca1f4496cc` |
| `src/theworker_harness/context/messages.py` | `36c471d0e1cad1e9` |
| `src/theworker_harness/context/rewind.py` | `ea8335b40443202a` |
| `src/theworker_harness/context/scout.py` | `f42e53914c52534a` |
| `src/theworker_harness/context/search.py` | `4cdee67e3b113c3c` |
| `src/theworker_harness/context/tools.py` | `6f9ea5c38fd84307` |
| `src/theworker_harness/context/verify.py` | `63ccaa7b5b487388` |
| `src/theworker_harness/context/workspace.py` | `62ee1826e434aaaf` |
| `src/theworker_harness/native/config.py` | `e298944ceba7441a` |
| `src/theworker_harness/native/engine.py` | `538658eed7de625c` |
| `src/theworker_harness/native/files.py` | `35f9723dc9ddf393` |
| `src/theworker_harness/native/http.py` | `570364b3ca476365` |
| `src/theworker_harness/native/models.py` | `6093a19bd13cfb65` |
| `bench/long.py` | `52c33d0370ac1618` |
| `bench/round4.py` | `1e0bd952a3e558a9` |
| `bench/corpus.py` | `00169134b3075caf` |
| `bench/run.py` | `64f91fa20723ce11` |
| `bench/compare.py` | `b62e05bcbe850490` |

After the amendment, `long.py` and everything under `src` are as above. These are new:

| File | SHA-256 |
|---|---|
| `bench/round4.py` | `76b53021924ad65a` |
| `bench/recover4.py` | `c7a8f6cdc8fe95ab` |
