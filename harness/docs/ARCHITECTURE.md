# How the harness is put together

Python 3.12, one SQLite file, no server needed. `types.py` and `store/schema.sql` are the shared
contract; change them only through the coordinator.

```
worker CLI ─┐                       ┌─ native loop ── models (OpenAI-compatible, Anthropic, scripted)
web page ───┼─ core (tasks, wakes, ─┼─ claude CLI ─┐
OS timer ───┘  proofs, approvals)   ├─ codex CLI ──┼─ worker mcp ── toolbox (find, recall, propose_next…)
                    │               └─ any command ┘
                 SQLite
```

## Modules and their public functions

Synchronous unless marked. `Db` comes from `store/db.py`.

| Module | Owner | Public surface |
|---|---|---|
| `store/db.py` | core | `Db(path)`; `db.tx()` context manager (`BEGIN IMMEDIATE`, returns a connection with dict-like rows); `db.read()`; `now()`; `new_id(prefix)`; `canonical(obj)`. WAL only on SQLite versions without the known WAL bug, else rollback journal; `foreign_keys=ON`, `synchronous=FULL` |
| `store/events.py` | core | `emit(conn, owner, type, data, task_id=, chat_id=, run_id=)`, `after(db, owner, seq, task_id=, chat_id=, limit=)` |
| `home.py` | core | `Home.open(path=None)`: `WORKER_HOME` or the platform's data folder; `.db`, `.config`, `.owner` (the local person) |
| `core/tasks.py` | core | `create(home, owner, goal, workspace, *, title, engine, model, access, contract, limits, task_class, start_at, rule, tz, parent_id, needs) -> id`, `get`, `list_`, `cancel`, `wake_now`, `reschedule(home, owner, task_id, at)`, `answer(home, owner, task_id, text)`, `confirm_done(home, owner, task_id, yes, note)`, `set_contract`, `raise_limits` |
| `core/tick.py` | core | `async tick(home, engines, max_parallel) -> list[task_id]`: claim due wakes, run, prove, store the next state; sweeper. `async serve(home, engines, stop)` repeats it |
| `core/contracts.py` | core | `record(workspace, checks, protected_globs) -> Contract`, `async prove(home, task, run_id) -> Proof` |
| `core/schedule.py` | core | `next_time(...)`, `clamp(...)`, `next_occurrence(rule, tz, after)`, `propose(home, task_id, at, reason)` |
| `core/approvals.py` | core | `ask`, `decide` (person only), `consume(conn, task_id, action, payload)` |
| `core/reward.py` | core | `record(conn, proof, ...)`, `counts(db, task_class, arm_kind)`, `choose(home, task_class, candidates) -> Choice` |
| `core/models.py`, `core/model_counts.py` | core | which model an engine would use and which one answered; counts by kind of work, folder and model, first tries only |
| `core/cheaper.py`, `core/choices.py`, `core/suggestions.py` | core | the rule for a cheaper model first (numbers only), the person's choice with its draw and account, the suggestion |
| `core/drops.py`, `core/replays.py` | core | a model that is proven less often than before; which ended tasks could be done again |
| `core/pictures.py`, `core/undo.py` | core | `around(home, folder, run_id, owner)` pictures a folder before and after; `plan`, `diff`, `apply` (person only), `recover`; `forget`, `tidy`. See `docs/UNDO.md` |
| `engines/outward.py`, `core/hold.py`, `hold_hook.py` | engines, core | `held(command, shell)` says which commands cannot be undone; `refusal(...)` asks the person and lets one run once; the hook that Claude Code asks |
| `core/worth.py`, `core/saved.py`, `core/piece.py`, `core/pins.py`, `core/guard.py` | core | saved work: when a script pays (numbers only); the job, the yes and the outcome; the checked bytes and how they run; which files of the folder they run. See `docs/SAVED-WORK.md` |
| `core/orchestrate.py` | core | subtasks, git worktrees, merge after proof |
| `core/chat.py` | core | `create_chat`, `async send(home, engines, owner, chat_id, text)` yields `EngineEvent`, stores messages and events; `to_task(...)` |
| `core/asking.py` | core | `Asker`, `Other`, `listing`, `open_task(home, asker, wanted) -> Other`, `state`, `ask(home, asker, wanted, question)` (for the tool; waits for the process that holds the run), `must_know`, `told(other, ask)`. See `docs/ASK.md` |
| `core/answering.py` | core | `async offered(home, run_id, engines, pays)`: answers a run's questions while it is open; `async ask_now(...)`, `put`, `answer`: for the command line, the server and the page |
| `core/reading.py` | core | `choose(...) -> Reader \| Answer`, `async read(reader, record, question)`, `checked(record, said) -> Answer`: only quotes that code finds count |
| `core/asks.py` | core | the table `asks`, the pairs of providers a person allowed, the day limit for agents outside, `used(...)` for the sums |
| `core/outside.py` | core | the same for the person's own Claude Code and Codex sessions; only the command line and `ask_server.py` use it |
| `context/records.py`, `context/place.py` | context | `Records(db).search(owner, words, reach, limit) -> Found`, `render`, `take_out`; `Reach` and `reach_of(db, ctx)`: which folder, bots and engine a reader may see. Only this module reads the table `records`. See `docs/MEMORY.md` |
| `memory/`, `core/memories.py` | context, core | `port.py` (the contract of a memory), `words.py` (the one that is used, by words), `load.py` (which one, and calling somebody else's within a time limit), `check.py` (the contract as checks). Only `context/records.py` asks a memory for a search. See `docs/MEMORY-MODULE.md` |
| `context/names.py`, `core/names.py` | context, core | names that mean the same: `meant(question, pairs)`, `Names(db).propose` for an agent; `add`, `yes`, `undo` for the person. Only these two and `core/forget.py` use the table `same_names` |
| `core/notes.py` | core | `remember(home, owner, folder, text, replaces) -> id`: a dated note, and which older one holds no more |
| `core/forget.py`, `core/leftover.py`, `core/used_up.py` | core | `plan`, `forget(home, kind, ident) -> Done`, `finish(home)` goes on with what is left; `TABLES` has a rule for every table, and a test fails for a table without one; the search for what is left |
| `sessions/` | sessions | `places.py` (`Sessions.near`, `look`, `read`; `same(one, other)`), `claude.py` and `codex.py` (`read(path) -> Found`, or `CannotRead`). Read only |
| `ask_server.py` | cli | `serve(home, asker)`: `worker ask-server`, one tool over MCP |
| `context/` | context | `ledger.py` (`Session`: append-only ledger, view), `rewind.py` (makes room at the limit), `scout.py` (`async find(...) -> Finding`), `verify.py` (`check(evidence, workspace)`), `findings.py` (store, reuse, stale), `record.py` (what an agent was told, said and did; `quoted`, `view`, `changed`), `own_log.py` (that record from our events), `blobs.py`, `search.py` (ripgrep if present, else Python; FTS5), `tools.py` (`context_tools(home) -> list[ToolSpec]`) |
| `native/` | context | `engine.py` (`NativeEngine`), `models.py` (`ChatModel` protocol, `OpenAICompatible`, `Anthropic`, `Scripted`), `files.py` (read, list, write, edit, run-command tools) |
| `toolbox.py` | engines | `toolbox(home) -> list[ToolSpec]`: joins context, skill and control tools (`propose_next`, `ask_person`, `request_done`, `add_subtask`) |
| `engines/` | engines | `registry.py` (`load(home) -> dict[str, Engine]`), `claude.py`, `codex.py`, `command.py`, `process.py` (process tree, Job Object on Windows, clean environment), `memory.py` (what a tree uses, and its limit) |
| `mcp_server.py` | engines | `worker mcp`: stdio MCP server over `toolbox`, scoped by a run token in the environment |
| `skills/` | skills | `package.py` (read, digest, scan), `registry.py` (add, approve, status, rollback, revoke, search, evidence), `sign.py`, `index.py` (publish and fetch: folder, git), `place.py` (Claude Code and Codex folders), `tools.py` (`skill_tools(home)`) |
| `cli/` | cli | argparse; one file per command group; `main() -> int` |
| `autostart/` | cli | `windows.py`, `macos.py`, `linux.py`, `current()`: `on`, `off`, `status` |
| `ics.py` | cli | `feed(home, owner) -> bytes` |
| `web/` | web | `app.py` (`create_app(home, engines, hosted)`), `auth.py`, `static/` (built page, shipped in the wheel) |
| `webui/` (outside `src`) | web | Vite, React, TypeScript; builds into `web/static` |

Imports go one way: `cli`, `web` → `core` → `engines`, `context`, `skills` → `store`, `types`.
`context`, `skills` and `engines` never import `core`; where control tools need it, `core` passes
functions in.

## One run

1. `tick` claims a due wake: in one transaction the wake becomes `fired`, the task becomes `running`
   with a lease and `fence + 1`, and a run row is written.
2. The prompt is built from the goal, the contract in words, the last proof's failures, answers from the
   person, the task's newest notes, current findings and the names of active skills. Not from the old transcript.
3. The engine runs. The lease is renewed while it does. Events are stored as they arrive.
4. `prove` runs the checks. Rewards are written with the proof.
5. One transaction, guarded by the fence, stores the run result **and** the next state: `done`, or a
   wait with its wake.

A crash at any step leaves a `running` task with an expired lease. The next tick marks the run `lost`
and gives the task a retry wake.

## Web API

JSON under `/api`, cookies or a local token for auth, `X-Worker: 1` required on every change.

| Method and path | Meaning |
|---|---|
| `GET /api/me`, `POST /api/login`, `POST /api/logout`, `POST /api/signup` (hosted, invite code) | session |
| `GET /api/overview` | open tasks, what needs the person, next wakes |
| `GET/POST /api/chats`, `GET /api/chats/{id}`, `POST /api/chats/{id}/messages`, `POST /api/chats/{id}/task` | chat |
| `GET/POST /api/tasks`, `GET /api/tasks/{id}`, `POST /api/tasks/{id}/{wake,cancel,answer,confirm,schedule,limits,accept}` | tasks |
| `POST /api/approvals/{id}` `{ "yes": bool }` | decide |
| `GET /api/record?words=`, `GET/POST /api/names`, `POST /api/names/{pair_id}/{yes,undo}` | what was said, and names that mean the same |
| `GET /api/calendar`, `POST /api/calendar/rotate`, `POST /api/chats/{id}/stop` | coming wakes, new secret link, stop a reply |
| `GET /api/events?after=&task=&chat=` | server-sent events, resumes by `seq` |
| `GET /api/engines`, `GET /api/skills`, `POST /api/skills/{digest}/{approve,suspend,rollback}`, `GET /api/rewards` | manage |
| `GET /calendar/{secret}.ics` | calendar feed |
