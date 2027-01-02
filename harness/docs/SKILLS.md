# Skills

A skill is a folder with a `SKILL.md`. It is used only after you approve its exact bytes, and a
changed byte needs a new approval. A signature on a skill says who made it, not that it is safe.

The **Skills** page shows what is installed: its state, the version, where it came from, how many
tasks passed and failed with it here, when it expires, and what the safety scan flagged. A script
that a run saved for one of your jobs is marked "A saved script" ([saved work](SAVED-WORK.md)).
Pressing a skill opens its sheet. There you read its text, and approve under it; suspend, restore, go
back a version, set an expiry, publish and ask whether it helps. An empty page adds one from a folder
or GitHub, adds a place or adds the starter skills. Everything here also has a command.

On a hosted server the page only shows the skills. Places, publishing, updates and measuring belong
to whoever runs the server, at the command line. A process of a run can list, show and search what is
installed and run an approved skill's script. Every other skills command and route refuses it, so it
cannot trust a publisher's key either.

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
an index with another key or another publisher is refused. An https place is read-only. Two places can
hold the same publisher name: `worker skills places` shows an id for each, and commands take it. A
token or password in a place's address is not shown again. A bare word that is no place is refused;
give `./name` for a new folder here.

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
file, and the yes is for exactly that. The command lists the files and asks too; `--yes` answers for a
script, and is refused to a run. Before anything is written, both look for these, and refuse with the
file and line:

- keys and passwords of common shapes, and addresses with a password in them;
- files of a kind that holds secrets, such as `.env`;
- the full path of your user folder, or its name, in a file or in a file's name;
- full paths that exist on this computer, with a drive letter or under folders such as `/home`, spaces
  included;
- network shares written as `\\server\share`.

Nothing else is found. A key in another shape, another person's name, or anything private in plain
words gets through: read the files.

Taking back adds the version to the place's list of revoked ones. Whoever reads the place afterwards
stops using it. **The files stay in the place**, and in its history if it is git. A key that was in
them is out: replace the key. Publishing and taking back at the same moment cannot undo each other: a
folder is locked, and a git push that comes second starts over.

## Updates

```powershell
worker skills updates              # what is newer, and what was revoked
worker skills update tidy-notes    # bring the new version and show what differs
worker skills updates --daily on   # look once a day by itself
```

Looking installs nothing. A revocation applies at once: you are told, and open tasks that use the
skill are woken. A place that does not answer is told of once, as what is withdrawn there is not seen.
A new version comes as a
candidate, and the old one stays in use until you approve the new one. A newer version is one that
the same publisher, with the same key, or the same GitHub repository offers, that was not approved
here before and does not have a lower version. A skill that states no version is ordered by when its
place first listed it. `update` shows only the first lines that differ and says so; `worker skills
show` has the whole text. The daily look is off until you switch it on. It uses no model.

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
- Only the measured skill is installed in it, and not in the runs without it. A copy of that name in
  the folder's `.claude/skills` or `.agents/skills` is taken out of the copy, and the runs with it get
  the measured version there. If your user folder holds it, measuring with Claude or Codex is refused
  until you `unplace` it. This says nothing about how it does beside your other skills.
- A run that the limit of tokens cut counts for nothing, and the result says so.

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

Results belong to the exact bytes: a new version has none. All measurements of the same bytes are
shown and their pairs added up, so that one cannot keep only the one that came out well. Looking after
each new measurement still raises the chance of a wrong word above the numbers here. When the word is `hurts`, you may stop the
skill being offered to that model (`worker skills leave-out tidy-notes --model claude:sonnet`, and
`--back` to undo it). Nothing does this or suspends a skill by itself.

Measuring runs show in `worker usage` as "measuring skills". They are not runs of your tasks: they do
not change a task, a skill's counts or an engine's record. Forgetting a task removes its measuring
runs. One measurement runs at a time.

## What a run is told of

A run is told the name and description of the skills it may use. Up to 20, all are listed. Of more
than 20, at most 5 whose words fit the goal are listed, and the run is told how many others there
are and that `skill_search` finds them. A bot's own skills are listed besides those. When no skill fits well, for example often a goal in another
language, the run gets the first 20.

This was chosen and then checked on invented skills and goals
([protocol](../bench/PROTOCOL-SKILLS.md), part C, `python -m bench.skill_offer many-held`), not on
real runs. Each row has one of 40 new goals among that many skills:

| Skills | Right skill listed | Listed on average | Right skill in the first 20 |
| --- | --- | --- | --- |
| 21 | 96% | 3.4 | 95% |
| 30 | 93% | 3.4 | 67% |
| 50 | 90% | 3.7 | 39% |
| 80 | 88% | 4.2 | 25% |
| 120 | 87% | 4.5 | 17% |

So above 20 the right one is sometimes not listed and has to be searched for. For 10 goals in other
languages it was 95%, 72%, 52%, 39% and 29%, against 96%, 67%, 42%, 25% and 16% for the first 20: at
21 skills slightly worse, and with many skills bad either way. An earlier rule listed 3 of more than
5 skills, and was dropped: below 21 it could only leave a skill out.

## Use in other tools

`worker skills place` puts a skill where Claude Code or Codex reads it. When a run of **this**
harness loads a placed copy that is still unchanged, it counts as a use, as a load through the
harness's own tools does: Claude's `Skill` tool, or a read of that `SKILL.md`, as the engine reports
it. What an engine does not report is not counted, and nothing is guessed. Codex does not report
loading a skill, so such loads do not count. Claude Code is started without your project and user
settings here, and whether it then loads placed skills was not tried with a real Claude. Use outside
this harness is never counted.
