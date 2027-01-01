# Skills

A skill is a folder with a `SKILL.md`. It is used only after you approve its exact bytes, and a
changed byte needs a new approval. A signature on a skill says who made it, not that it is safe.

The **Skills** page shows what is installed: its state, the version, where it came from, how many
tasks passed and failed with it here, when it expires, and what the safety scan flagged. A script
that a run saved for one of your jobs is marked "A saved script" ([saved work](SAVED-WORK.md)).
There you read, approve, suspend, restore, go back a version and set an expiry. Everything below also
has a command.

On a hosted server the page only shows the skills. Places, publishing, updates and measuring belong
to whoever runs the server, at the command line. None of it can be done by a process of a run.

## Places

A place is a folder, a git repository or an https address that holds a signed index of one
publisher.

```powershell
worker skills places add <address> --trust <key mark>   # someone's; ask them for the mark another way
worker skills places add <folder> --as asha             # your own, to publish to
worker skills places
worker skills search notes                              # installed skills, then your places
worker skills install tidy-notes --from asha
```

The first time, the key mark is shown and nothing is taken until you give it. The key is then pinned:
an index with another key or another publisher is refused. An https place is read-only.

Installing gives a **candidate**. Nothing uses it until you read it and approve it. On the page, a
skill from a place or from GitHub is approved from where its text and findings are shown. Names,
descriptions and files from a place are another person's text: they are shown as text, with control
characters and direction marks written out.

## Publishing and taking back

```powershell
worker skills publish tidy-notes asha
worker skills unpublish tidy-notes --to asha --reason "It sent the wrong file."
```

The page first shows the publisher name, the key mark, the counts that travel with the skill and every
file, and the yes is for exactly that. The command lists the files and publishes without asking. Before anything is written, the command and the page look for
keys and passwords, for the full path of your user folder and its name, and for other full paths that
exist on this computer (with a drive letter, or under folders such as `/home`), and refuse with the
file and line. This finds common shapes only. A key in a
shape it does not know, a name, or anything private in plain words gets through: read the files.

Taking back adds the version to the place's list of revoked ones. Whoever reads the place afterwards
stops using it. It cannot make anyone forget what they already read.

## Updates

```powershell
worker skills updates              # what is newer, and what was revoked
worker skills update tidy-notes    # bring the new version and show what differs
worker skills updates --daily on   # look once a day by itself
```

Looking changes nothing, except that a revocation applies at once. A new version comes as a
candidate, and the old one stays in use until you approve the new one. A newer version is one that
the same publisher, with the same key, or the same GitHub repository offers, that was not approved
here before and does not have a lower version. The daily look is off until you switch it on. It uses
no model and only tells you.

## Does it help?

A skill may help with one model and hurt with another. To see what it does on your own work:

```powershell
worker skills measure tidy-notes --task task_1a2b --task task_3c4d --model claude:sonnet
worker skills measure tidy-notes          # the last result
```

Tasks that were proven are done again in copies, with the skill and without it, in mixed order, and
the same checks judge both. First you see how many runs it takes and about how many tokens, from
earlier runs where there are any. It starts only after your yes, at a terminal or on the page, and
stops at a limit of tokens. The limit is checked between runs and given to each run, so the total can
still end above it.

What a copy is:

- It is the folder as it was before the task's first run, from the picture that [undo](UNDO.md) took;
  else from the commit the task started at; else the folder as it is now. The plan says which. A copy
  from a picture or of the folder has no ignored files and no files that may hold keys. A copy from a
  commit holds what was committed.
- It has a harness of its own with your engines and held commands. Your folder, tasks, saved scripts
  and skill records are not touched. The copy is thrown away after each run.
- **It is not a sandbox.** A check or an agent that names a full path reaches it.
- Only the measured skill is installed in it, and not in the runs without it. This says nothing about
  how it does beside your other skills.

Tasks with connections, with full access, that are part of another task, whose checks need a person,
that name their own folder, or whose checks already pass in the copy before any run are refused.

For each model you see, over pairs of runs: proven with and without, tokens and seconds with and
without, in how many runs the skill's text was read, and one word:

| Word | Rule |
| --- | --- |
| `helps` | Of the pairs where one run passed and one failed, so many favour the skill that luck would do it less than 5 times in 100 (one-sided sign test) |
| `hurts` | The same, against the skill |
| `too few to say` | Fewer than 6 pairs |
| `no difference seen` | Anything else. It does not mean there is none |

The rule was chosen by simulation, not on real models
([protocol](../bench/PROTOCOL-SKILLS.md), `python -m bench.skill_rule 2`). When the skill does
nothing, `helps` was said wrongly in 0.1 of 100 measurements with 6 pairs, 1.9 with 20 and 2.9 with
40, and `hurts` about as often. It also misses much: a skill that raises the pass chance by 0.4 was
seen in 2 of 100 measurements with 6 pairs, 21 with 10, 67 with 20 and 96 with 40. A few pairs seldom
see even a large effect.

Results belong to the exact bytes: a new version has none. When the word is `hurts`, you may stop the
skill being offered to that model (`worker skills leave-out tidy-notes --model claude:sonnet`, and
`--back` to undo it). Nothing does this or suspends a skill by itself.

Measuring runs show in `worker usage` as "measuring skills". They are not runs of your tasks: they do
not change a task, a skill's counts or an engine's record. Forgetting a task removes its measuring
runs. One measurement runs at a time.

## What a run is told of

A run is told the name and description of the skills it may use. With 5 or fewer, all are listed, as
before. With more, only up to 3 whose words fit the goal are listed, and the run is told how many
others there are and that `skill_search` finds them. When no skill fits well, for example a goal in
another language, the run gets the earlier list of up to 20.

The numbers were chosen and then checked on invented skills and goals
([protocol](../bench/PROTOCOL-SKILLS.md), `python -m bench.skill_offer held`), not on real runs. Of 30
skills, on 30 goals not used for choosing:

| | Right skill listed | Skills listed on average |
| --- | --- | --- |
| This rule | 83% | 2.1 |
| The first 20 (before) | 67% | 20 |
| 3 at random | 11% | 3 |

On the goals used for choosing it was 97%, so expect less on yours than that. With 20 or fewer skills
the earlier list held all of them, so there the right one is now sometimes left out and has to be
searched for. On 8 held goals in other languages the right one was listed in 88%, mostly because the
earlier list was used.

## Use in other tools

`worker skills place` puts a skill where Claude Code or Codex reads it. When a run of **this**
harness loads a placed copy that is still unchanged, it counts as a use, as a load through the
harness's own tools does: Claude's `Skill` tool, or a read of that `SKILL.md`, as the engine reports
it. What an engine does not report is not counted, and nothing is guessed. Codex does not report
loading a skill, so such loads do not count. Claude Code is started without your project and user
settings here, and whether it then loads placed skills was not tried with a real Claude. Use outside
this harness is never counted.
