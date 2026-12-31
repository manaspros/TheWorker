# What was said before: find it, add to it, forget it

Built in December 2026 (`context/records.py`, `context/names.py`, `core/names.py`, `core/notes.py`, `core/forget.py`,
`core/leftover.py`). Tested on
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
first, the newest at the top. Keys and passwords are hidden. Of a question, the first 1,000 characters are looked for.

What an agent or a script gives with `worker do`, `answer` or `chat` is shown as "a program gave the task", and not as
yours. So is a task that an agent proposed. No agent of another engine finds it. An agent that hides its variables and
has a terminal cannot be told from you.

- **It looks for words, not for meaning.** Who asks for "invoices" does not find "billing", unless you said that they
  are the same: see [below](#when-a-thing-has-two-names). In our test the search had the value that holds now for 208 of 210
  questions that used the same name, a year later, and for only 77 of 210 that used another one
  ([numbers](../bench/RESULTS-MEMORY.md)).
- **It shows what was said, and not what is true.** If something changed and nobody said so, the old text is what it finds.
  Nobody checked what an agent said.
- Questions about agents (`worker ask`) and their answers are not searched. They repeat what is in the record already, and
  who may read an answer depends on who asked.
- What an agent wrote after it used a connected service is left out, because it may repeat what the service showed.
- With a million texts it found all 200 planted lines and answered in 24 ms or less for 95 of 100 questions, on one
  busy Windows computer. The index of an old store is built little by little; until then it says how many texts are missing.

### Older texts count less

The newest of the good matches is always at the top. After years of talk that is not enough: later talk that only repeats the same words
fills all the room, and the old answer that still holds does not fit any more. Two lines in `config.toml` change that:

```toml
[memory]
half_life_days = 90    # after so many days a text has lost half of what age can take. 0, as it comes: age does not count
neighbours = false     # words side by side count no more, see below
least = 0.75           # what a very old text still counts, from 0 to 1. This is how it comes
```

- **A weaker match that is newer comes before one that is older.** The oldest still counts three quarters.
- **Old answers keep some room.** The time back from now is cut into parts: the last 60 days, the 120 days before, then 240, and so on.
  Each part with good matches gets a share of the 2,000 tokens, a newer one more than an older one, and what one does not use goes to
  the others. A better match always goes before a weaker one, whatever their dates.

**It is off until you switch it on.** How many of 2,000 questions in made-up talk got the present value:

| | after one year | after three years | parts of our rule that failed |
|---|---|---|---|
| neither | 1,840 | 1,001 | |
| words side by side: how it comes | 1,848 | 1,401 | none of 18 |
| older texts count less: the two lines above | 1,880 | 1,678 | 2 of 18 |
| both | 1,881 | 1,689 | 4 of 18 |

The rule is from before the test and allows hardly any lost answer. In the two parts one answer was won and one lost, and four won and five lost
([the whole result](../bench/RESULTS-MEMORY-4.md)). With years of talk it is worth switching on.

Nothing is deleted or hidden because it is old, and an old text that is the only match is found either way. Age says nothing about what is
true: if a port changed and nobody said so, the old one is what you get.

### Words side by side

Words that stand side by side in your question count up to half more where a text keeps them together, so "night train" prefers a night
train to a train and a night. It passed every part of the rule and is on. Together with older texts that count less it lost more answers where there is little
room (400 tokens), so the two lines above switch it off.

These settings count from the next search. There is no switch for them on the Settings page.

### Another memory

What finds the texts is one small module that anybody can swap, for example for one with embeddings: [MEMORY-MODULE.md](MEMORY-MODULE.md). Who may
read what, forgetting, the order and what is shown stay as described here, whichever one is used. `worker memory` says which one it is.

### Who finds what

- **You** find everything of yours, and nothing of anybody else.
- **An agent** finds only what belongs to the folder it works on. Of what agents said it finds only the words of its own
  engine, and for the built-in engine of its own model, because another provider must not get the others. It is told how
  many it did not get.
- **A bot that others use too** finds only what was said through that bot. A bot that only you use finds your own work
  as well. That ends when a second person is added.
- `worker recall` refuses to run for an agent, as it would show it everything. That is a hurdle and not a wall, because an
  agent with a shell has your own rights.

### When a thing has two names

Say it once:

```powershell
worker names add invoices billing    # in this folder they mean the same
worker names                         # all pairs, and what agents propose
worker names yes same_3f9a           # agree to a proposal
worker names undo same_3f9a          # take a pair back, or say no
```

From then on a search for one finds the other too, for you and for your agents in that folder. No model is asked. The Search
page has the same. Nothing is renamed: both names stay in the texts and in the list. A line that the other name found says so:
"found as billing". A line with the name that was asked comes first when both fit equally. Without a pair, and if a word of the
question stands nowhere or little was found, the answer says that another name may help.

- **Only you decide.** An agent can propose a pair with its tool `note`, at most five at a time in one folder. That changes no
  search before your yes, and you get a notice with both names and the folder. A command that an agent or a script starts is
  refused.
- **What that does not close:** an engine with a full shell is the same user of the computer as you. If it finds the page's start
  token, it can sign in there as you, and then say yes to a pair as to anything else on the page. It is no easier here than for other
  approvals, and the harness cannot tell it from you. It tells you of each yes, so you see one that you did not give.
- **Undo ends the pair in the whole folder**, whichever bot it came through, and says in which other folders the two names still
  mean the same, or that other pairs still lead from one to the other. Your no is kept with the two names: an agent there cannot
  propose them again. `undo` on the no forgets it. It holds for exactly these names: "the invoices" can still be proposed, and so
  can a name with letters that only look the same.
- A pair counts for the texts of its own folder. A run is not told that a pair exists for another folder, for another person,
  or for your own work when it runs through a bot that others use. Such a bot uses only pairs that were proposed through it.
- Names lead to names: if invoices is billing and billing is accounts, a search for invoices finds all three. That ends after
  three steps and six names, the nearest first.
- Refused are common words, a word that stands in more than a tenth of your texts, a name inside the other one, names longer than
  60 characters, and characters that nobody sees or that turn the direction of the text. Some scripts, such as Persian, use one of
  those (the zero-width non-joiner) in ordinary words: write such a name without it.
- **If your texts have the name that was asked, a pair takes no line from it.** All that the search shows without the pair is still
  there. The other name gets what is left of the 2,000 tokens, often only two or three lines. So after a rename, search for the new
  name to see all of it.
- The same holds if a question has several names from your pairs and your texts know only one of them: the others get only what is
  left. In one of two sets of made-up questions that lost 6 to 9 of 70 answers. Asking for one thing at a time avoids it.
- If no text has the name that was asked, the other name gets four fifths of the room. Several other names share it, so a wrong pair
  then takes room from a right one.

In a simulated year, with half of the pairs stored, the search had the present value for 376 of 700 whole questions that used another
name, and for 162 without pairs. For short questions it was 423 and 217. **That half of the pairs are stored is an assumption**; nobody
has measured what people do. Our first test could not show what a wrong pair costs the name that was asked. A harder one did: 48 of
700 answers were lost when all pairs were wrong. The search was repaired as described above, and on new questions none was lost
([both runs](../bench/RESULTS-MEMORY-3.md)). How often a newer value stays hidden after a rename was not measured.

We also built that the asker gives other names with each question. In the same test that cost 5 to 6 of the 700 answers with the same
name, more than the rule allowed, so it was taken out. An agent or you can still search again with the other name.

## Write a note

```powershell
worker remember "the billing port is 4117"
```

The note belongs to this folder and has today's date. Use the name that you will ask for. A new note does not
replace an old one by itself: the search shows both, the newer first. If the old one holds no more, say so:

```powershell
worker remember "the billing port is 5200" --replaces note_5d
```

The old note stays. It is shown behind everything else, as "replaced on" that day and by which note. It must be a note of yours about the
same folder, and one note can be replaced once. When you forget the new note, the old one counts again. Other texts that say the same as
the old note are not touched.

Each note causes a notice, so that one that you did not write does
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

What goes: the rows in the database, with subtasks, runs, proofs, notices, pairs of names and the words in the index; and the files
that TheWorker made for it, such as its own worktrees and session files. Then the database is written anew, so that the old
bytes are gone from the file, and a search looks through the database, the index and the files for what is left. If it finds something, it
names the place.

It goes by ids. Another task with the same title or the same words stays as it is, and a text elsewhere that only repeats
the words is named and not deleted. A log that has a second name somewhere else is not written. A line of TheWorker's own
logs that holds the title and no id stays and is named, also after a crash; for that only a hash of the line is noted.

It says "It is forgotten" only when all of it is done. If a file is in use or another program reads the database, it says
"Not finished yet". What is left is stored and goes on by itself, also after a crash.

What stays, and is listed each time:

- Files in your own folders, and branches and commits in your repository, also what a failed model left there under
  `refs/worker/failed/`.
- Session files of Claude Code and Codex, which are theirs, and what a program that was cut off left in the computer's folder
  for temporary files. `worker ask` does not list a session whose work was forgotten; a hash of its id is kept for that.
- What was sent to a provider or a service. Only they can delete it.
- Backups, synced copies, and what the disk itself keeps of old files.
- `worker.db.version-N`, a copy of everything from before an update. You are asked about these apart.

It refuses, and changes nothing, while something of it is running, while a question about it is being answered, while an agent
that read it through a question or a service is at work, while another open task waits for it, for a single subtask,
and when a folder of ours is a link or holds one to somewhere else. Deleting never follows a link,
and no git command deletes for us. If a program makes a deleted work folder again, that is left and said, and stays: no
later clean-up deletes it. An entry in `.git/worktrees` goes only when it is provably ours: it has the name of our folder
and is still the one that was looked at. Another entry that names our folder is left and said. When nobody waits for the
answer, such things are told as a notice. A folder locked with `git worktree lock` is not forgotten. The admin of a
hosted server cannot be forgotten before another one is named with `worker web --hosted --admin NAME`.

- A pair of names goes with its folder and its person. One that an agent proposed also goes with the task or chat it came from,
  and with a connection that this work had used before, even if you had said yes to it: it holds that agent's words. Your no to it
  goes the same way. A pair belongs to no note, so forgetting a note leaves the pairs.
- "Project" is exactly that folder. Work about folders inside it is counted and stays.
- After `forget connection`, what agents wrote in the tasks that used it stays. Forget those tasks too if it must go. Each
  of them keeps a bare mark that it used some service, without its name, so that its words are still kept from other
  providers and out of the search.
- **Forgetting gives no money back.** What the forgotten runs and questions used is kept as bare amounts: tokens, cost,
  the engine, the day, and whose limit pays. No text and no id of what was forgotten. So the caps of a day, the limit for
  questions from outside, the daily limit of a person on a shared server, and the limit on what a trial of a cheaper
  model may lose hold as before. A schedule and a task take their own limits with them. If the project of a trial is forgotten,
  the trial goes too, and a new one needs your yes. Whether a trial saves money is then judged by the tasks that are left.
- A question about another task goes too when its answer quotes what you forget. The task that asked stays, but the
  built-in engine then starts it without its earlier conversation. An answer that repeats something in other words is not
  noticed, and what an agent wrote after it had asked stays.
- "Not found" means not found by these searches, and no more.
