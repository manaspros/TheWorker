# Pairing: a server gives work to this computer

**Not planned for now.** The owner decides whether this gets built at all. This page keeps the design for that day.

A design, changed after a first security review. **Nothing of it is built.** It covers HK08 to HK10; sources are in
`docs/research/local-and-hosted.md`. **The server asks, the computer decides, and we plan as if the server has been taken over.**

## Words

- An **order** is a whole task: a goal in words, the *name* of a folder, an engine, the access, checks by *name*, an end (24 hours, at most 7 days).
- A **pairing** has a random id that the computer makes. Pairing again gives a new one. An order is known here by pairing id **and** order id.
- The **fence** is a number of each order on the server. It starts at 1, and only the person raises it, with "give up on that computer".
  The computer keeps the highest that it saw. Lower: refused. Higher, for an order that it holds: it stops, and never starts that order again.
- **Accepting** claims an order for one computer until its end, also while it sleeps. A result counts once, with the present fence, before the end.

## Messages

All go from the computer to the server, over https with a checked certificate and no redirects, with the secret of the computer. An answer with an unknown field is refused.

| Message | The computer sends | The server answers |
|---|---|---|
| `pair/start`, `pair/poll` | its name and the hash of its own random secret, then the secret | a short code for 10 minutes, then the id of the person |
| `poll`, waits up to 30 s | names of folders and engines, orders it holds | one offer, cancels |
| `accept` | order, fence, hash of the order, a random number for this try | yes, gone, or "accepted before with another number" |
| `report` | order, fence, numbered reports | the highest number it has, or gone |
| `leave` | | nothing that matters |

**Pairing needs two yeses:** the code on the server's page, and on the computer "Take work from NAME at HOST?", with the HOST it is really
connected to. **Up** go the state, the short last answer, pass or fail, and token use. Files, paths, tool output, conversations and keys stay here.

## What the computer refuses, whatever the server says

1. Orders of anybody but the paired person (HK08). A server can lie about that, so the rest holds for that person too.
2. A command, path, variable, skill or service: the messages have no field for them. An order gets no connections of a bot.
3. Any engine but Claude Code and Codex. An engine that is a command is never taken.
4. An engine whose reading cannot be kept inside the opened folder, see below. A folder that was not opened for this server, or more access than was given. Reading only is the default, full access never.
5. A check that is not on the list made on this computer.
6. **A start without a yes here, for each order.** There is no standing yes in the first version.
7. More than its own limits: tasks at once and in a day, tokens, 20,000 characters of goal, 256 KB of answer. Everything, while work is paused.

**What the yes is for:** the whole goal, the folder as it really is (all links followed), engine, access, and each check with its exact command. Hidden and
direction-changing characters are shown as their code, such as `<U+202E>`. A hash of all that is compared right before the start.
If the folder now leads elsewhere, or a check was changed, it is asked again.

**Who can give it:** only the person, in the app's own window. The page, the command line and the tools of a run have no call for it. The token of the local page
is in no log and no plain file. **The limit:** an engine that runs with full access under the person's account can do what the person can, also press a button.
So orders never get full access, and **no yes is taken while any run on this computer can execute commands**, whatever its access: also a
Codex run that only reads can.

**"One folder" is not true by itself.** Looked up on 27 December 2026, for Codex: its [documentation](https://learn.chatgpt.com/docs/agent-approvals-security)
says that read-only mode reads files *and runs commands*, and names no limit for reading. An answer in its
[repository](https://github.com/openai/codex/issues/5237) (15 November 2025, again 16 January 2026) says that the sandbox stops writing and does not stop reading.
So it can read whatever the person's account can, also keys. [Permission profiles](https://learn.chatgpt.com/docs/permissions) can deny reading (beta), and there was a
[report](https://github.com/openai/codex/issues/42184) (September 2026, closed) that this did not hold on Windows. We tried none of it, and did not look this up for Claude Code. So an engine
takes orders only after a test on that system shows that it cannot read a planted file outside the folder.

## One result, never two starts (HK09)

The row of an order goes only forward: `seen, accepting, asked, yes, running, ended, reported`, or `refused`, `cancelled`, `unknown`.
The task is made in the same transaction that writes `running`, and each report in the one that writes what it tells.

| It breaks | Then |
|---|---|
| before `accept` arrives, or before its answer | sent again with the same number: yes |
| after the yes, before the task | the row says `yes`, so the task is made once at the next start |
| while it runs, reading only | the run is lost and tried again: it changed nothing, and it has nothing to send with |
| while it runs, with writing | `unknown`. Never tried again by itself. The person sees the folder and decides |
| while a report is on its way | sent again. The server ignores a number that it has |
| the server goes back to an old backup | it offers the order again. The row is there, so nothing starts, and the last report is sent again |
| the computer goes back to an old backup | its row is gone, but `accept` has a new number, and the server says "accepted before": `unknown`, not started |
| both go back at once | cannot be told. The yes for each order is the last guard |

An engine that can reach the network while it only reads could repeat a request in a second try, so it takes no orders.

## Unpairing (HK10)

One press: no order starts any more, their runs are stopped, `leave` is sent with 3 seconds to answer, and then **in any case** the secret, the rules, waiting
orders and the outbox are deleted. If the server did not hear it, the app says so, and to remove the computer there too.

A 401 deletes nothing, because a broken server or a wrong backup can send one. No new order starts, the app says that the server does not know this computer, and it
asks again, more and more seldom. The person unpairs, or it goes on when the server knows it again.

## Attacks it must survive, each with a test

| Attack | Why it fails |
|---|---|
| The server is taken over | at worst a goal in words, after a yes that shows it, for an engine that is shown to stay in the opened folder |
| A goal talks the engine into giving away what it reads | **only limited:** what it can read can be in the answer, and that goes up. The app says so before a folder is opened |
| Writing, then a check that runs what was written | **not stopped: this is running code as you.** Said before a folder is opened for writing |
| The order, the folder or a check changes after the yes | the hash, compared right before the start |
| Somebody makes me type *their* code | the page names the computer and warns; one use, 5 tries |
| The secret is copied | two start numbers under one pairing: both are refused, the person is told |
| A server floods with 401, offers or old messages | nothing is deleted; one offer at a time; fence and number |
| The server's page presses the yes in the app | no bridge, no way to the local port (HK05, tested) |

**Open before building:** a written answer on whether a server may queue work for a person's own Claude or ChatGPT plan (until then, only with an API key),
and whether the yes can come from the system (Windows Hello, Touch ID), which an engine cannot press.
