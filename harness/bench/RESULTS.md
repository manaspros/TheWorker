# Results of the live run, 25 December 2026

Model `sarvam-105b`. 3 generated repositories, 27 conversations and 96 questions an arm, 384 answers.
The plan and the rule for the default were written before the run, in [PROTOCOL.md](PROTOCOL.md). The rows
are in `results/live.jsonl`. `uv run python -m bench.compare results/live.jsonl` prints the tables again.

## In short

- **Cutting the search out (`cut`) is the default.** By the rule fixed in advance: 91 of 96 correct
  against 90 for keeping everything, at 13% lower cost (Rs 2.86 against Rs 3.29).
- **The whole gain comes from the long sessions.** In twelve-question sessions `cut` had 36 of 36
  correct against 31, and cost Rs 0.43 against Rs 1.63. In the shorter conversations it lost: 55 of 60
  correct against 59, and Rs 2.44 against Rs 1.65.
- **The scout (`find`) had the most correct answers, 94 of 96, but did not save money.** It cost 31%
  more than keeping everything, so it failed the rule.
- **Clearing old results was the worst arm.** It used about half the input tokens, cost 75% more because
  it breaks the cache, and had 74 of 96 correct.

The totals do not establish a cost saving for `cut`: the interval of the difference includes zero.

## Totals

| Arm | Correct | Calls | Input tokens | of which cached | Output tokens | Cost, Rs |
|---|---|---|---|---|---|---|
| `keep` | 90/96 | 233 | 2,421,477 | 2,166,752 | 7,830 | 3.285 |
| `clear` | 74/96 | 225 | 1,166,818 | 627,968 | 8,492 | 5.758 |
| `find`, scout included | 94/96 | 412 | 1,234,827 | 897,920 | 28,292 | 4.301 |
| `cut` | 91/96 | 313 | 922,996 | 689,184 | 14,033 | 2.861 |

Arm less `keep`, mean per conversation, with a 95% bootstrap interval over the 27 conversations:

| Arm | Input tokens | Cost, Rs | Correct answers |
|---|---|---|---|
| `clear` | -46,469 (-99,232 to -7,297) | +0.092 (+0.032 to +0.165) | -0.59 (-1.00 to -0.22) |
| `find` | -43,950 (-113,668 to +7,077) | +0.038 (-0.008 to +0.086) | +0.15 (-0.15 to +0.59) |
| `cut` | -55,499 (-128,383 to -1,650) | -0.016 (-0.083 to +0.046) | +0.04 (-0.33 to +0.52) |

## By length of the conversation

This split was made after seeing the numbers.

| Conversations | Arm | Correct | Input tokens | Cost, Rs |
|---|---|---|---|---|
| one question (15) | `keep` | 15/15 | 157,337 | 0.892 |
| | `clear` | 15/15 | 129,170 | 1.088 |
| | `find` | 14/15 | 341,071 | 1.009 |
| | `cut` | 13/15 | 312,132 | 1.471 |
| five questions (9) | `keep` | 44/45 | 473,564 | 0.761 |
| | `clear` | 32/45 | 347,947 | 1.510 |
| | `find` | 45/45 | 466,346 | 1.757 |
| | `cut` | 42/45 | 326,006 | 0.966 |
| twelve questions (3) | `keep` | 31/36 | 1,790,576 | 1.632 |
| | `clear` | 27/36 | 689,701 | 3.160 |
| | `find` | 35/36 | 427,410 | 1.535 |
| | `cut` | 36/36 | 284,858 | 0.425 |

## Every task

| Task | Arm | Correct | Calls | Input tokens | of which cached | Output | Largest call | Repeated looks | Cost, Rs |
|---|---|---|---|---|---|---|---|---|---|
| chain-compare | keep | 15/15 | 32 | 57,358 | 50,944 | 655 | 2,742 | 0 | 0.093 |
| chain-compare | clear | 9/15 | 33 | 132,683 | 77,888 | 933 | 10,788 | 0 | 0.591 |
| chain-compare | find | 15/15 | 51 | 75,172 | 45,472 | 1,978 | 6,973 | 0 | 0.358 |
| chain-compare | cut | 15/15 | 45 | 97,112 | 82,112 | 1,272 | 6,647 | 0 | 0.202 |
| chain-error | keep | 15/15 | 32 | 216,677 | 190,016 | 794 | 13,581 | 4 | 0.334 |
| chain-error | clear | 14/15 | 30 | 142,328 | 87,136 | 1,105 | 8,601 | 0 | 0.601 |
| chain-error | find | 15/15 | 77 | 319,773 | 251,008 | 13,531 | 18,649 | 0 | 1.089 |
| chain-error | cut | 14/15 | 45 | 162,834 | 108,544 | 2,542 | 12,958 | 5 | 0.634 |
| chain-queue | keep | 14/15 | 36 | 199,529 | 173,504 | 1,187 | 12,486 | 1 | 0.333 |
| chain-queue | clear | 9/15 | 34 | 72,936 | 44,832 | 1,009 | 6,425 | 2 | 0.317 |
| chain-queue | find | 15/15 | 52 | 71,401 | 46,816 | 2,118 | 5,797 | 0 | 0.311 |
| chain-queue | cut | 13/15 | 41 | 66,060 | 57,600 | 1,235 | 2,516 | 2 | 0.130 |
| long-session | keep | 31/36 | 79 | 1,790,576 | 1,676,736 | 2,965 | 46,693 | 0 | 1.632 |
| long-session | clear | 27/36 | 74 | 689,701 | 390,144 | 2,694 | 16,420 | 0 | 3.160 |
| long-session | find | 35/36 | 145 | 427,410 | 298,816 | 6,958 | 16,163 | 0 | 1.535 |
| long-session | cut | 36/36 | 84 | 284,858 | 255,616 | 2,729 | 6,343 | 3 | 0.425 |
| one-absent | keep | 3/3 | 12 | 33,419 | 19,808 | 571 | 6,219 | 0 | 0.155 |
| one-absent | clear | 3/3 | 11 | 23,880 | 5,216 | 710 | 5,634 | 0 | 0.206 |
| one-absent | find | 3/3 | 31 | 234,558 | 178,496 | 1,205 | 22,061 | 0 | 0.635 |
| one-absent | cut | 1/3 | 36 | 157,891 | 86,112 | 2,581 | 14,135 | 33 | 0.804 |
| one-followed | keep | 3/3 | 11 | 60,998 | 28,544 | 530 | 12,889 | 0 | 0.345 |
| one-followed | clear | 3/3 | 11 | 49,130 | 4,992 | 855 | 9,734 | 0 | 0.464 |
| one-followed | find | 3/3 | 12 | 10,021 | 7,296 | 588 | 981 | 0 | 0.044 |
| one-followed | cut | 3/3 | 15 | 74,373 | 43,584 | 812 | 10,776 | 0 | 0.339 |
| one-hindi | keep | 3/3 | 9 | 7,722 | 5,440 | 242 | 1,079 | 0 | 0.030 |
| one-hindi | clear | 3/3 | 9 | 7,732 | 5,440 | 155 | 1,076 | 0 | 0.028 |
| one-hindi | find | 3/3 | 12 | 9,683 | 7,200 | 394 | 951 | 0 | 0.036 |
| one-hindi | cut | 3/3 | 11 | 13,522 | 10,688 | 338 | 1,536 | 0 | 0.039 |
| one-joined | keep | 3/3 | 13 | 29,711 | 16,576 | 527 | 7,234 | 0 | 0.149 |
| one-joined | clear | 3/3 | 14 | 23,817 | 8,128 | 605 | 3,762 | 1 | 0.174 |
| one-joined | find | 2/3 | 20 | 74,838 | 55,072 | 924 | 11,726 | 0 | 0.235 |
| one-joined | cut | 3/3 | 23 | 45,631 | 31,904 | 1,945 | 7,614 | 4 | 0.194 |
| one-setting | keep | 3/3 | 9 | 25,487 | 5,184 | 359 | 10,205 | 0 | 0.213 |
| one-setting | clear | 3/3 | 9 | 24,611 | 4,192 | 426 | 9,775 | 0 | 0.216 |
| one-setting | find | 3/3 | 12 | 11,971 | 7,744 | 596 | 2,235 | 0 | 0.059 |
| one-setting | cut | 3/3 | 13 | 20,715 | 13,024 | 579 | 5,747 | 0 | 0.095 |

## Where the arms lost

- `cut` ended two of its three one-question "absent" conversations at the 14-turn limit with no
  answer. In each it reported, the search was cut, and it searched again, four times over, with 13 and
  16 repeated looks. With the search gone it seems not to trust that it has looked. This is a known
  fault of the default. It was not repaired after the run, because the numbers would then describe
  another program.
- `cut` had three more wrong answers, all in repeat 3. One of them followed from another.
- `keep` lost five of its six in one conversation, the long session of repeat 2: it said the page size
  was not in the files, and two later questions built on that. So its count rests on few events.
- `find` paid for absent answers: 9 to 11 calls each time, scout included. One of its two wrong answers
  held the right name inside a sentence, which the judging rule counts as wrong.
- `clear` gave 9 wrong numbers when asked for a page size. In 8 of them the number was the limit inside a
  function with `page` in its name. The question can be misread that way, in every arm.

## What this does not show

- Three long sessions decided the result. Without repeat 2, `cut` costs slightly more than `keep`
  (Rs 2.08 against Rs 2.01) and has 59 correct against 63 of 64.
- One model and one price list. A cached token costs 1/40 of a fresh one here, which favours keeping
  everything. With dearer cached tokens the arms that send less would do better. That is arithmetic,
  not a test.
- Invented repositories of about 55 files, read-only questions, at most twelve in a conversation. No
  code was changed and no real project was used.
- Nothing about Claude Code or Codex calling `find`: only the built-in loop was measured.
- `clear` started clearing at once. A remedy that waits for a large conversation may do better.
- `both` (scout and cut together) was not measured.

## The run

- Rs 17.17 before tax for every live call: the test of the connection, the pilot, one transcript and
  this run. With 18% tax that is Rs 20.26, by usage and list price; no bill was checked. The cap was not
  reached and no repeat was left out.
- `compare.py` was written while the run was going, after its rule was in PROTOCOL.md. An option for extra
  tools was added to the engine meanwhile. The running process had already loaded the older code.
- To choose another way: `search = "find"` (or `"keep"`, `"both"`) under `[engines.native]` in
  config.toml.
