# Code mode

Decided and built on 25 December 2026 (`codemode/`), tried on Windows only and not yet with a real model. The
switch is on a bot's page under "How it works", and the card of a call that a program makes shows the program.
Sources: `docs/research/bot-setup-and-code-mode.md` in the repository.

## What it is for

Without it, each tool description and each result goes into the conversation and is paid for again in every
request. In code mode the model writes a small program. The program calls the bot's tools, and only what it
prints reaches the model. It is one switch for each bot, off at first, because with few tools it can cost more.

## Not on a hosted server

Code mode does not run on a hosted server in this version, by any way in. The interpreter's process runs as
the same user of the computer as the harness, so a program that got out of it could read what the harness can.
On a person's own computer that is their own data and their risk. On a server it would be the data and sign-ins
of everybody.

There the switch and its self-test refuse, a bot whose switch is stored as on gets its direct tools, and a
program that waits is ended and its saved state deleted without being loaded. Before it may run there, the
interpreter needs another operating system user or a container of its own.

The switch also stays off, and says why, where the interpreter cannot be started: no Python to run its worker
(as in a packed desktop app), or no `monty` program. The page learns this from
`GET /api/bots/{id}/code-mode` (`on`, `possible`, `why`), which looks at files and starts nothing, and shows
the reason in place of the switch.

## Two tools, the same for every engine

- `find_tools(words)` gives short descriptions of the bot's tools that are on.
- `run_code(code)` runs a small Python program that can call them as functions.
- With code mode on, the bot's direct tools are not listed, so a run of it cannot call them directly. With the
  switch off they are as before. An admin turns it on with `worker bots code-mode BOT on`; a self-test runs
  first, and the switch stays off if it fails.

## The program

- It runs in Monty, a small Python interpreter, in a separate process with limits on time, memory, output and
  the number of calls. It has no files, no network, no variables of the computer, and no key.
- The limits, per program, pauses and all: 30 s of computing, 8 minutes of running and of waiting for services,
  100 tool calls, 10 pauses for a person, 20,000 characters of code, and 128 MB. Waiting for a person is not
  counted. The model gets at most 16,000 characters of what it printed.
- The interpreter is `pydantic-monty` 1.7.0. Its process inherits open handles of the one that starts it, so the
  harness starts it through a small process of its own that holds none.
- The only way out is a call of one of the bot's tools. **Each call goes through the broker like a direct
  one**: the same checks, account, record and limits. The program gets no other power (R13, R14, R15).
- Monty had an escape in 2026, which is fixed. The version is fixed and the process is given no secret, but
  against files and network the interpreter is the only wall: an escaped program would run as the user of the
  harness and could read its database and key. The page does not call it unbreakable.
- A name in a program means one exact tool, never another one later: `<service>__<tool>`, with a hyphen of
  the service's name as `_`. A tool whose own name cannot stand in Python as it is, such as `add-note`, or that
  holds `__` or starts with `_`, ends in a mark: `notes__add_note_0123456789ab`.
- A stop of the harness ends its programs: nothing more is sent, and a call that was on its way is recorded as
  sent with an unknown outcome. A pause of all work starts no program; those the harness had already taken up finish.
  Only a stop ends a program that goes well: another error of the harness is logged, and it looks again.
- Four programs go on at a time, on threads of their own. The others wait their turn.
- What a program differs in from Python on this computer: numbers with decimals in a JSON result are read as
  floats, so long ones lose digits (the card shows the number that is sent), and `datetime.now()` gives UTC.
- The program and the list of its calls stay in the database after it ends, without the keys that the harness
  recognises.
- Results are data, not instructions. Text that the program prints is marked as such for the model (R9).

## "Ask first" in the middle

1. The program stops at the call. Its state is saved, encrypted, and the run ends. Nothing waits in memory.
   A call that needs a sign-in or more rights stops it in the same way.
2. The card shows this one call with its exact arguments, whose account is used, and what the program has done
   so far, and the program itself. One yes covers this call only (R4).
3. After the yes, the broker makes the call once. The saved state is taken and deleted in the same transaction,
   and the program goes on once from there. **It is never run again from the beginning.**
4. After a no, the program ends. The model learns which calls were made.
5. If nobody knows whether a call was done, the program ends too, and the call is not sent again (R15).
6. If the harness stopped after the program went on, the program is not started again. The record of its calls
   is what the model gets.
7. If the saved state cannot be read, the approved call is still made once, and the program ends.
8. Calls happen one after another. While a program waits, the same chat or task cannot start another one.
9. A waiting program ends if any service it has used was removed or set up anew, or has another account, not
   only the one it waits at. At a service that names no account, a sign-in that the card asked for is taken as
   the same account. A report that was not told yet is held to the same: after such a change, what the program
   printed and passed to tools is not given, only which tools it called and how each call ended.
10. A card can be approved, and its call sent, only while the program is saved at it. If the harness dies
    before that, the card cannot be approved and the call is withdrawn when the program is ended, at the latest
    when the message is sent again. So one write is not asked for twice.
11. Only the process that carries a program can end it. Another one ends it after it has given no sign of
    itself for 60 seconds.

There is no "approve all" and no dry run, because made-up results lead the program to other arguments.

## Does it save anything?

A benchmark with the same tasks, engine and limits, with and without code mode: correct results, all tokens with
those from the cache listed apart, time, and number of requests. Few tools and many tools, short and long results.
The page shows numbers only from a bot's own tasks or from this benchmark, and says which.

### From the benchmark (HM08)

`uv run python -m bench.codemode --save`, 27 December 2026, Windows 11. **Estimated sizes with a scripted stand-in
model**: they say how much is sent and how often, not whether a real model finds the tools or writes a program
that works. The numbers are stored in `bench/results/codemode.json`. Real engine, broker and sandbox, a local stand-in service. Every run made the right writes. Each
cell is direct / code mode. Input tokens are the sum over all requests; "cached" is the part of them that
repeats the request before.

| Task | Tools | Requests | Input tokens | of them cached | Output tokens | Seconds |
|---|---|---|---|---|---|---|
| one short call | 4 | 2 / **3** | 1,841 / **3,042** | 901 / 1,947 | 15 / **36** | 0.2 / **0.6** |
| one short call | 59 | 2 / **3** | 12,841 / 3,825 | 6,401 / 2,330 | 15 / **36** | 0.3 / **0.7** |
| filter 20 rows | 4 | 3 / 3 | 3,336 / 3,111 | 2,100 / 1,963 | 31 / **78** | 0.4 / **0.8** |
| filter 20 rows | 59 | 3 / 3 | 19,836 / 3,894 | 13,100 / 2,346 | 31 / **78** | 0.4 / **0.7** |
| filter 400 rows | 4 | 3 / 3 | 10,889 / 3,111 | 5,868 / 1,963 | 48 / **78** | 0.3 / **0.7** |
| filter 400 rows | 59 | 3 / 3 | 27,389 / 3,894 | 16,868 / 2,346 | 48 / **78** | 0.3 / **0.7** |
| 10 records of 200 characters | 4 | 3 / 3 | 4,693 / 3,101 | 2,780 / 1,967 | 114 / 66 | 1.3 / **1.8** |
| 10 records of 200 characters | 59 | 3 / 3 | 21,193 / 3,884 | 13,780 / 2,350 | 114 / 66 | 1.5 / **1.8** |
| 10 records of 4,000 characters | 4 | 3 / 3 | 23,693 / 3,101 | 12,280 / 1,967 | 114 / 66 | 1.3 / **1.6** |
| 10 records of 4,000 characters | 59 | 3 / 3 | 40,193 / 3,884 | 23,280 / 2,350 | 114 / 66 | 1.4 / **1.9** |

**Where code mode is worse** (bold): a single short call needs one request more and, with few tools, sends two
thirds more. It is slower in every task, because the interpreter has to start. Writing the program costs more
output than a few small calls. With a provider that charges much less for cached input, the difference in cost
is smaller than the difference in tokens. The scripted model reads the ten records in one answer; a model that
reads them one by one would send more without code mode.

## Acceptance

`SPEC.md` section 4 lists them as HM01 to HM09, and `scripts/verify.py` shows the evidence for each.
