# Code mode

Decided on 25 December 2026, not built yet. Sources: `docs/research/bot-setup-and-code-mode.md` in the
repository.

## What it is for

Without it, each tool description and each result goes into the conversation and is paid for again in every
request. In code mode the model writes a small program. The program calls the bot's tools, and only what it
prints reaches the model. It is one switch for each bot, off at first, because with few tools it can cost more.

## Two tools, the same for every engine

- `find_tools(words)` gives short descriptions of the bot's tools that are on.
- `run_code(code)` runs a small Python program that can call them as functions.
- Direct calls stay possible. With code mode on, the long list of direct tools is not sent.

## The program

- It runs in Monty, a small Python interpreter, in a separate process with limits on time, memory, output and
  the number of calls. It has no files, no network, no variables of the computer, and no key.
- The only way out is a call of one of the bot's tools. **Each call goes through the broker like a direct
  one**: the same checks, account, record and limits. The program gets no other power (R13, R14, R15).
- Monty had an escape in 2026, which is fixed. So it is one wall, not the only one. The version is fixed, the
  process holds no secret, and the page does not call it unbreakable.
- Results are data, not instructions. Text that the program prints is marked as such for the model (R9).

## "Ask first" in the middle

1. The program stops at the call. Its state is saved, encrypted, and the run ends. Nothing waits in memory.
2. The card shows this one call with its exact arguments, whose account is used, and what the program has done
   so far. One yes covers this call only (R4).
3. After the yes, the broker makes the call once. The saved state is taken and deleted in the same transaction,
   and the program goes on once from there. **It is never run again from the beginning.**
4. After a no, the program ends. The model learns which calls were made.
5. If nobody knows whether a call was done, the program ends too, and the call is not sent again (R15).
6. If the harness stopped after the program went on, the program is not started again. The record of its calls
   is what the model gets.
7. If the saved state cannot be read, the approved call is still made once, and the program ends.
8. Calls happen one after another. While a program waits, the same chat or task cannot start another one.

There is no "approve all" and no dry run, because made-up results lead the program to other arguments.

## Does it save anything?

A benchmark with the same tasks, engine and limits, with and without code mode: correct results, all tokens with
those from the cache listed apart, time, and number of requests. Few tools and many tools, short and long results.
The page shows numbers only from a bot's own tasks or from this benchmark, and says which.

## Acceptance

| ID | What must be shown |
|---|---|
| HM01 | A program can reach nothing but the bot's tools that are on: files, network, variables, processes and imports fail |
| HM02 | Endless loops, much memory, much output and many calls end at their limit, and the harness goes on |
| HM03 | Each call from a program has the same checks and record as a direct call |
| HM04 | "Ask first" stops the program, one yes makes one call, and no earlier call is repeated |
| HM05 | A crash at any point never makes a call twice and never continues a program twice |
| HM06 | No, expiry, a tool switched off and a changed account end a waiting program |
| HM07 | Results that contain instructions or code are handled as data |
| HM08 | The benchmark table, also where code mode is worse |
