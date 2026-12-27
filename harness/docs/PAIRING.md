# Pairing: a server gives work to this computer

A design of 27 December 2026. **Nothing of it is built**, and it gets its own security review first. It covers HK08
to HK10. Sources: `docs/research/local-and-hosted.md` in the repository. **The server asks, the computer decides, and we plan as
if the server has been taken over.** The harness on the computer does all of this, not the window and not the page of a server.

## Who claims what, for how long

- An **order** is a whole task: a goal in words, the *name* of a folder, an engine, the access, checks by *name*, an
  id, a `fence` (a number that only grows) and an end (24 hours, at most 7 days).
- An **offer** goes to one computer and binds nobody. **Accepting** claims the order until its end. A computer that sleeps keeps it.
  Only the person takes it back ("give up on that computer"), which raises the fence. Nobody else gets it before that.
- After the end, or an hour without contact, no new run starts for it. A result counts once, with the present fence and
  before the end. A later one is kept and shown as late.

## Messages

All go from the computer to the server, over https, with the secret of the computer. An answer with an unknown field is refused.

| Message | The computer sends | The server answers |
|---|---|---|
| `pair/start`, `pair/poll` | its name and the hash of its own random secret, then the secret | a short code for 10 minutes, then the id of the person |
| `poll`, waits up to 30 s | names of folders and engines, orders it holds | one offer, cancels |
| `accept` | order, fence, hash of the order it saw | yes, or gone. Asked again: the same |
| `report` | order, fence, numbered reports | the highest number it has, or gone |
| `leave` | | nothing that matters |

**Pairing needs two yeses:** the code on the server's page, and on the computer "Take work from NAME at HOST?", where
HOST is what it is really connected to. **Up** go the state, the short last answer, pass or fail, and token use. **Here** stay files,
paths, tool output, the conversation, keys and sign-ins. The server's page says "proven on NAME": it only repeats that.

## What the computer refuses, whatever the server says

The rules lie in the data folder of the computer, and no message changes them.

1. Orders of anybody but the paired person (HK08). A server can lie about who pressed, so 2 to 6 hold for that person too.
2. A command, path, variable, skill or MCP service: the messages have no field for them.
3. A folder or engine that was not opened for this server, or more access than was given. Reading only is the default, full access never.
4. A check that is not on the list made on this computer. A new one needs a yes there, with its exact command.
5. A start without a yes here to the exact order (its hash). A standing yes exists only for one folder, reading only, so many a day.
6. More than its own limits: tasks at once, tasks and tokens in a day, 20,000 characters of goal, 256 KB of answer.
7. Everything, while the work is paused or stopped.

An agent, a bot or a schedule makes no orders. Only the server can check that, so it protects against mistakes and not against a bad server.
Who opens a folder for writing reads: **writing plus a check that runs a command lets the other side run code as you.**

## One result, never two starts (HK09)

`remote_orders` on the computer has the order id as its key. (1) Check the rules. (2) Write down the id; if it is there, make nothing.
(3) `accept`, and go on only after a yes. (4) Get the person's yes, and make the task in the same transaction that ties it to the order.
(5) Write each report into an outbox with the change it tells of, and send it until it is confirmed.

| It breaks | Then |
|---|---|
| before or after `accept` | offered again, or asked again with the same answer |
| between the yes and the task | the row has no task, so it is made once at the next start |
| while it runs | the harness's own rule: the run is lost and tried again. The engine may repeat a step |
| while a report is on its way | sent again. The server ignores a number that it has |
| the server goes back to an old backup | the key stops a second start |

A send through a connection keeps its rule (R15): never again without a known outcome.

## Unpairing (HK10)

One press on the computer deletes the secret and the rules, ends waiting orders and stops their runs. The server is told after that, so it
works without a network and against a server that says no. Unpaired on the server, the next message gets a 401, and the computer does the same.

## Attacks it must survive, each with a test

| Attack | Why it fails |
|---|---|
| The server is taken over | at worst a goal in words, in an opened folder, after a yes that shows it |
| A goal talks the engine into giving away what it reads | **only limited:** reading only, one folder, but the answer goes up. The app says so before a folder is opened |
| The order changes between the yes and the start | the yes is for its hash |
| Somebody makes me type *their* code | the page names the computer and warns; one use, 5 tries |
| A false server, or one in between | checked certificate, no way around it, no redirects |
| The secret is copied | two start numbers under one id: both are refused, the person is told |
| Old messages again, or very many | fence and number; the computer's own limits |
| A program or an engine here says yes for me | pairing and yes need the session of the window, which no engine has |
| The server's page presses the yes in the app | no bridge, no way to the local port (HK05, tested) |

**Open before building:** a written answer on whether a server may queue work for a person's own Claude or ChatGPT plan (until then,
only engines with an API key), and whether a yes for each order is bearable every day. Build the rules first, against a false server that sends all of the above.
