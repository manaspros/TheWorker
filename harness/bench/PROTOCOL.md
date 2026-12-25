# Does it pay to keep a search out of the conversation?

Written before the live run. Changes made after the pilot are listed at the end.

## Question

An agent that searches and reads files keeps all of that text in its conversation and sends it again
with every later call. Does removing it lower the tokens and the cost, and does it lose answers?

## Arms

All arms use the same loop (`NativeEngine`), model, questions, answer format and read-only file tools
(`search_text`, `read_file`, `list_files`). They differ only in what happens to what was read.

| Arm | What happens |
|---|---|
| `keep` | Everything stays. The usual agent |
| `clear` | Before each call, every tool result but the newest 3 is replaced by `[cleared]`. The usual remedy. It clears from the start, while vendor defaults wait for a large conversation |
| `find` | The agent asks `find`. A scout (same model) searches in its own conversation, and only its checked finding comes back. `search_text` is not offered; `read_file` and `list_files` are |
| `cut` | The agent searches itself, then calls `report`. The finding is checked and stored, and the search is cut from the conversation |

## Repositories and questions

`corpus.py` makes a repository from a seed: 12 services with 4 files each, shared limits, a queue
helper, and English and Hindi documents, about 55 files. Names, numbers and places come from the seed,
so no answer can be known without reading. Similar settings with other values are in the other 11
services.

Each repository has 9 conversations with 32 questions:

- 5 with one question: a setting; a value reached through another file; two facts joined; a question
  in Hindi; and one whose answer is absent.
- 3 with five questions in one session. Later questions say "that service" or "that queue", so they
  depend on earlier findings. One of the questions in the middle has no answer in the files. The last
  question of each can be answered from what was found before.
- 1 long session of twelve questions about ten services: limits inside functions, settings and error
  codes, one absent answer, and two questions about earlier answers.

## Method

- Model: `sarvam-105b`, `https://api.sarvam.ai/v2`, `reasoning_effort` `none`, temperature 0, at most
  1,500 output tokens a call, 14 turns a question.
- 3 repeats on 3 different repositories (seeds 1, 2 and 3), so 96 questions an arm. The order of
  arms and conversations is shuffled with the seed. Two conversations run at a time.
- Each conversation puts its own random line at the top of the system prompt, for the scout too, so no
  conversation reads a cache that another one filled. Caching inside a conversation works as usual.
- Each conversation has its own store, so no arm reuses another arm's findings.

## Judging

By code only. The last line `ANSWER: <value>` must equal the expected value after removing case,
quotes, commas and a final full stop. An absent answer must be `NOT PRESENT`. A question that ends in
an error, a limit or without that line is wrong.

## What is reported

For each arm and task, as raw counts: correct answers, calls, input tokens, cached input tokens, output
tokens, the largest single call, repeated looks (the same tool with the same arguments in one
conversation) and the cost from the provider's own usage at list price (Rs per million tokens: 10
input, 0.25 cached, 25 output, before tax). Everything the scout uses is counted in `find`.
Paired differences to `keep`, conversation by conversation, are given with a 95% bootstrap interval.

## Rule for the product default, fixed in advance

`find` or `cut` may be the default only if it has at most 3 fewer correct answers than `keep` of 96, and
costs less in total. If both pass, the one with more correct answers is the default; if they differ by
3 or less, the cheaper one. If neither passes, the default is `keep`.

## Spending

At most Rs 40 for everything live. `run.py` holds the most each call could cost (one token per byte)
before it is sent and refuses it if the total could pass Rs 33, which is Rs 38.94 with 18% tax. Every
live call is written to `spend.jsonl`, the first test of the connection and the pilot included. If the
cap stops a repeat, that repeat is left out of the totals and this is said.

## Pilot

Before the live run, one five-question conversation and one single question run once in each arm on
seed 900, to find faults in the program and the prompts. The pilot's rows are kept in
`results/pilot.jsonl` and are not part of the results.

## What this cannot show

One model, small invented repositories, conversations of at most twelve questions, no code changes and no long writing.
96 questions an arm show only large differences in correctness. Prices decide the cost order: with a
cached price of 1/40 of the input price, keeping everything is cheaper here than token counts suggest.

## Changes after the pilot, before the live run

- The pilot's conversations were so short that nothing had time to pile up: the largest call of `keep`
  was 4,200 tokens. The long session was added, and the counts above (96 questions, 3 fewer) with it.
- One more pilot conversation (`cut`, seed 901) was run to read a transcript. It showed the model
  sometimes answering without calling `report`, in which case nothing is cut. That is left as it is.
- No prompt, tool or judging rule was changed.
