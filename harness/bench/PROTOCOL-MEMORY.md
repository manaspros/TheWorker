# Does a notebook of decisions find more than a search over the messages?

Written before anything was tuned or run. The results are in [RESULTS-MEMORY.md](RESULTS-MEMORY.md).

`worker recall` searches what was said. A notebook would hold single facts beside it, each with who said it,
when, and what replaced it, and put them into the prompt of a run. A fact gets there without a model only
when the person says so: at the command line, on the page, or with a tick beside an answer. That is a door,
and most of what people say does not pass one. So the notebook has to earn its place against the search alone.

## The questions

`bench/memory_world.py` writes a year of messages about made-up services: 14,400 of them, decisions said in
passing, talk that repeats them, talk that only names the service, and noise. It writes messages and not facts.
Its SHA-256, with line ends as `\n`, was fixed before the first tuning:

`7836dc177a2d97e04446cd0dfc0463b0ccb0033af51ff47af200bf9010b7f7f3`

Each seed asks 200 questions, so three seeds ask 600:

| Kind | Questions | What it is |
|---|---|---|
| changed | 240 | 120 values that changed one to three times. Each is asked for twice, once with the name used in the messages and once with other words for it |
| unchanged | 180 | 90 values, asked for in the same two ways |
| implied | 90 | the change does not name what it is about ("it is 4117 now") |
| unanswerable | 90 | nobody ever said it |

Seeds 101, 102 and 103 are for tuning. Seeds 1, 2 and 3 are run once, after the last change to the code.

## The arms

All get the same questions and the same room, 2,000 tokens. No model is called.

| Arm | What it returns |
|---|---|
| record | the record search alone. What passed a door is in it as a dated note of the person, with the same words |
| facts | at most 400 tokens of facts, then the record search in the room that is left. What passed a door is a fact |
| nothing | the empty text |
| perfect | as facts, with every statement through the door |
| false | as facts at 20%, but every tenth fact holds a wrong value |

A statement passes the door by a number that the generator drew for it, so a share of 40% contains the
statements of 20%. Shares of 5, 10, 20 and 40% are all reported.

## What counts as right

The value that holds at the time of the question stands in the returned text. For questions without an answer,
no fact is given for that name and attribute.

We also report, without a vote: the same with room for 400 tokens in all, and how often the first value of this
service and attribute in the text is the present one. An outdated fact at the top would show there.

## The rule

Facts stay if, at a door share of 20%, over 600 questions,

1. on changed values `facts` has at least 5 points more right than `record`, and the lower end of the 95%
   interval of the difference is above 0, and
2. on unchanged values the lower end of the interval is above -3 points.

The intervals come from 10,000 paired draws of whole facts, not of questions.

If they do not pass, the table of facts, its command and its part of the prompt are taken out. `worker remember`
then stores a dated note that the search finds. We expect that this can well happen: a search that shows the newest first
finds most changes, and the notebook helps only where a door was used.

## The search by itself (HF07)

For the arm that stays, at 20%: at the end of month 1 at least 95% right on the questions of changed and
unchanged values that use the name in the messages; and at the end of month 12 no worse, with the lower end of the
interval above -3 points. Other wordings and implied changes are published as counts.
