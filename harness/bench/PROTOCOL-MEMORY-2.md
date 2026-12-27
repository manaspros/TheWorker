# Do other names help the search find what was said under another word?

Written and committed before the first run, also before the first run for tuning. The results will be in
RESULTS-MEMORY-2.md.

After a year the search had the present value for 208 of 210 questions that use the same name, and for only 77 of 210
that use another one ([RESULTS-MEMORY.md](RESULTS-MEMORY.md)). Two things are built against that, and each has to earn
its place by itself:

- **The asker gives other names.** Whoever calls `recall` may add a short list of other names for the thing.
- **Stored names.** A person says once that two names mean the same, and the search uses it from then on.

## The questions

The same generator, `bench/memory_world.py`, unchanged. Its SHA-256, with line ends as `\n`:

`7836dc177a2d97e04446cd0dfc0463b0ccb0033af51ff47af200bf9010b7f7f3`

Seeds 101, 102 and 103 are for tuning. **Seeds 4 to 13 are the test, new and run once**, after the last change to the
search. They ask, at the end of month 12:

| Questions | How many |
|---|---|
| the name used in the messages ("same name"), values that changed or did not | 700 |
| another name for it ("other name"), the same 700 values | 700 |
| the change names nothing ("implied"), asked with the same name | 300 |

As before, a fifth of the decisions are also written down as a dated note. Questions without an answer are left out: this
protocol says nothing about them.

## The arms

All get the same questions and the same room, 2,000 tokens. No model is called.

| Arm | What the search is given |
|---|---|
| alone | the question |
| asker 0, 30, 60, 90 | the question and three other names. In that share of the questions one of the three is the right one, at a place drawn by chance. All others are wrong |
| stored 20, 50, 80 | the question. For that share of the 60 names, the pair (name in the messages, other name) is stored |
| stored 50, a tenth false | as stored 50, but every tenth stored pair joins the other name to a wrong service |

**A wrong name is the worst kind:** the name of another service that is talked about in the same messages, so that it finds
texts, and texts of the same form. A wrong guess of a real asker often stands nowhere and does nothing.

The right other name for a question with the same name is the word from the other list. It stands in no message, so there an
asker can only lose. The shares are exact in each seed, and what gets a right name at 30% also gets it at 60%.

**These shares are assumed. Nobody has measured how often a real model gives the right other name, or how many names a
person stores.** Every place that publishes a number from here says so.

## What counts as right

The value that holds at the time of the question stands in the returned text.

Reported without a vote: how often the first value of this service and attribute in the text is the present one, the mean
and the largest number of tokens returned, and the implied questions.

## The rule

Differences are against `alone`, for the same questions, in points. The 95% intervals come from 10,000 paired draws of whole
facts.

**The asker's names stay** if

1. on the same name the lower end of the interval is above -1 point in each of the four arms, also with only wrong names, and
2. on other names the arm at 60% is at least 25 points better, with the lower end above 0.

**Stored names stay** if

1. on the same name the lower end is above -1 point at 20, 50 and 80%, and
2. on other names the arm at 50% is at least 25 points better, with the lower end above 0.

The arm with false pairs has no vote and is published. A part that does not pass is taken out, and the results say so. All
raw counts are published, also where it gets worse.
