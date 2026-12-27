# What was said before: find it, add to it, forget it

Built in December 2026 (`context/records.py`, `core/notes.py`, `core/forget.py`, `core/leftover.py`). Tested on
Windows with scripted models and made-up texts, and not yet with a real model.

This is a search over what was said, and no memory that thinks. Nothing is summed up, merged or learned, and
nothing is put into a prompt by itself. No model is asked, so it costs nothing until an agent reads what it found.

## Find

```powershell
worker recall "billing port"            # in all your work
worker recall "billing port" --here     # only about this folder
```

The page has the same under **Search**. An agent that TheWorker runs has the tool `recall`: with words it searches,
with an id it returns a stored text.

Found are the goals of your tasks, what you wrote, what agents answered, their last words in a run, their notes, what
`find` found, and your own notes. Each line says who said it, when, and in which task or chat. The good matches come
first, the newest at the top. Keys and passwords are hidden.

- **It looks for words, not for meaning.** Who asks for "invoices" does not find "billing". In our test the search had the
  value that holds now for 208 of 210 questions that used the same name, a year later, and for only 77 of 210 that used
  another one ([numbers](../bench/RESULTS-MEMORY.md)).
- **It shows what was said, and not what is true.** If something changed and nobody said so, the old text is what it finds.
  Nobody checked what an agent said.
- What an agent wrote after it used a connected service is left out, because it may repeat what the service showed.
- With a million texts it found 199 of 200 planted lines and answered in 91 ms or less for 95 of 100 questions, on one
  busy Windows computer. The index of an old store is built little by little; until then it says how many texts are missing.

### Who finds what

- **You** find everything of yours, and nothing of anybody else.
- **An agent** finds only what belongs to the folder it works on. Of what agents said it finds only the words of its own
  engine, and for the built-in engine of its own model, because another provider must not get the others. It is told how
  many it did not get.
- **A bot that others use too** finds only what was said through that bot. A bot that only you use finds your own work
  as well. That ends when a second person is added.
- `worker recall` refuses to run for an agent, as it would show it everything. That is a hurdle and not a wall, because an
  agent with a shell has your own rights.

## Write a note

```powershell
worker remember "the billing port is 4117"
```

The note belongs to this folder and has today's date. Use the name that you will ask for. A new note does not
replace an old one: the search shows both, the newer first. Each note causes a notice, so that one that you did not write does
not stay unseen, and `worker forget note ID` takes it back. An agent is refused here too.

We also built a notebook of single facts, each with one present value, that went into prompts. It had to
find at least 5 points more than the search and found 3.8. It also often put an old value first, when a change was not
written down. So it was taken out ([the test](../bench/RESULTS-MEMORY.md)).

## Forget

```powershell
worker forget task 3f9a
worker forget chat 77c1
worker forget project                    # everything about this folder; or give a folder
worker forget connection notes           # a service, and what was fetched from it
worker forget person asha                # or `me`
worker forget note note_5d
```

It first lists what goes and what stays. Then you type `forget`. Only a person at a terminal can do it. There
is no button for it on the page.

What goes: the rows in the database, with subtasks, runs, proofs, notices and the words in the index; and the files
that TheWorker made for it, such as its own worktrees and session files. Then the database is written anew, so that the old
bytes are gone from the file, and a search looks through the database, the index and the files for what is left. If it finds something, it
names the place.

What stays, and is listed each time:

- Files in your own folders, and branches and commits in your repository.
- Session files of Claude Code and Codex, which are theirs.
- What was sent to a provider or a service. Only they can delete it.
- Backups, synced copies, and what the disk itself keeps of old files.
- `worker.db.version-N`, a copy of everything from before an update. You are asked about these apart.

It refuses, and changes nothing, while something of it is running, while another open task waits for it, for a single subtask,
and when a folder of ours holds a link to somewhere else. A file in use is deleted as soon as it is free. Deleting never
follows a link.

- "Project" is exactly that folder. Work about folders inside it is counted and stays.
- After `forget connection`, what agents wrote in the tasks that used it stays. Forget those tasks too if it must go.
- Runs that are gone no longer count in the sums of cost and in the limits for a day.
- "Not found" means not found by these searches, and no more.
