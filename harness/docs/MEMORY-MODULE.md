# Use your own memory

The part of TheWorker that finds what was said before can be swapped. You write one class in one file, check it with one
command, and switch to it. How the search is used is in [MEMORY.md](MEMORY.md).

```powershell
worker memory                                       # which one is used, how many texts it has, how many are to come
worker memory check docs/example_memory.py:Pieces   # does it keep the contract? With made-up texts only
worker memory use docs/example_memory.py:Pieces     # check it, ask you, then give it all texts
worker memory use words                             # back to the one that comes with TheWorker
```

A memory is named by its file, `C:/folder/file.py:Name`, or by an installed package, `package.module:Name`.

**A memory is a program that runs with your own rights, inside TheWorker. This is no sandbox.** Nothing keeps it from your files or
the network. `sends_out` is what it says about itself, and nobody checks that. Use one that you wrote or read.

## Who does what

A memory gets texts, each with a number, and later returns the numbers that fit a question, with a relevance. It never returns a text.

| The memory | TheWorker, whichever memory is used |
|---|---|
| finds texts | says what is stored, and takes keys and passwords out before a memory gets a text or a question |
| says how well each fits | looks every number up in its own database: whose text it is, in which folder, through which bot, by which engine |
| deletes what it is told to | drops numbers that the asker may not read, that are unknown or deleted, and doubles |
| | reads every shown text itself, puts it in order, with its age, and cuts at the room |

So a memory that is wrong finds badly, and shows nobody what they may not see.

## A whole memory

This is [example_memory.py](example_memory.py). The tests run it.

```python
"""A whole memory for TheWorker in one file. It compares pieces of words, three letters each, so it
also finds `biling` when the text says `billing`. It reads every text for each question, which is
fine for some thousands of them.

    worker memory check docs/example_memory.py:Pieces
    worker memory use docs/example_memory.py:Pieces
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from theworker_harness.memory.port import Answer, Match, Question, Text


class Pieces:
    name = "pieces"
    version = "1"  # with another one the person is asked again, and all texts are given to it anew
    sends_out = ""  # nobody else gets the texts
    uses_names = False  # TheWorker asks again for each other name that a person stored

    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        self.least = float(options.get("least", 0.3))  # of the pieces of the question
        self.db = sqlite3.connect(folder / "texts.db", isolation_level=None)
        self.db.execute("PRAGMA secure_delete=ON")  # what is deleted is overwritten
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS texts"
            " (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, text TEXT NOT NULL)"
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS texts_of ON texts(owner)")

    def add(self, owner: str, texts: Sequence[Text]) -> None:
        rows = [(one.id, owner, one.text) for one in texts]
        self.db.executemany("INSERT OR REPLACE INTO texts VALUES (?,?,?)", rows)

    def remove(self, owner: str, ids: Sequence[int]) -> None:
        rows = [(owner, one) for one in ids]
        self.db.executemany("DELETE FROM texts WHERE owner = ? AND id = ?", rows)

    def forget(self, owner: str) -> None:
        self.db.execute("DELETE FROM texts WHERE owner = ?", (owner,))

    def held(self, owner: str, ids: Sequence[int]) -> set[int]:
        rows = self.db.execute("SELECT id FROM texts WHERE owner = ?", (owner,))
        return {one for (one,) in rows} & set(ids)

    def search(self, owner: str, question: Question) -> Answer:
        asked = pieces(question.text)
        found = []
        for one, text in self.db.execute("SELECT id, text FROM texts WHERE owner = ?", (owner,)):
            share = len(asked & pieces(text)) / max(1, len(asked))
            if share and share >= self.least:
                found.append(Match(one, share))
        may_read = question.may_read([match.id for match in found])
        found = [match for match in found if match.id in may_read]
        found.sort(key=lambda match: (match.relevance, match.id), reverse=True)
        return Answer(found[: question.limit])

    def close(self) -> None:
        self.db.close()


def pieces(text: str) -> set[str]:
    words = "".join(c if c.isalnum() else " " for c in text.casefold()).split()
    return {f" {word} "[at : at + 3] for word in words for at in range(len(word))}
```

## The contract

The class is made with `Name(folder, options)`: a folder of its own that is there already, and what stands under `[memory.options]` in
`config.toml`. The types are in `theworker_harness.memory.port`.

| | |
|---|---|
| `name`, `version` | with another one the person is asked again, and then all texts are given to it anew, in a new folder. Give it another version when it keeps the texts in another way |
| `sends_out` | `""`, or a sentence that says who else gets the texts. The person is asked, and asked again when it changes |
| `uses_names` | `False`: for a [stored pair of names](MEMORY.md#when-a-thing-has-two-names) it is asked once more, with the other name in the question |
| `add(owner, texts)` | keep these. One with the same number takes the place of the first |
| `remove(owner, ids)` | delete these for good, also from the files. Some may not be there |
| `forget(owner)` | delete everything of this person |
| `held(owner, ids)` | which of these are still there. A person is told "forgotten" only when this is empty |
| `search(owner, question)` | an `Answer` with matches: a number, and a relevance above 0, where twice as much is twice as good |
| `close()` | can be left out. Close what is open: files, connections. It is called when TheWorker lets go of the memory, and not when a program just ends. After it nothing of yours may write any more, also no thread that you started |

What a memory has to keep to:

- **Ask before you cut.** `question.may_read(ids)` says which of these numbers the asker may read. Ask it before you cut at
  `question.limit`. Otherwise the best matches may all be some that the asker does not get.
- **Keep people apart.** What one person's texts say must not change what another one finds, or how good it is.
- **Give only real matches.** What has less than 0.15 of the relevance of the best is dropped.
- All methods are called by one thread, one after the other. You need no locks inside one program. Several programs can have the memory
  open at once; only one of them changes it at a time.
- An answer may take 10 seconds, and the first start 60. `add` gets at most 20 texts at once.

An `Answer` can say more, and need not: `too_common` and `missing` are words of the question, `looked_for` decides which part of a long
text is shown, and `knows_name` whether a text has a name as it was asked.

## What you agree to

With `worker memory use NAME` you agree to four things: the name and the version that the memory says, who else gets the texts, and the
options that stand under `[memory.options]` then. **If one of them is another one later, the memory gets no text and no question**, and nothing
is deleted. A search says what has changed, and that you can agree again with the same command. Then all texts are given to it anew. So
another address in the options needs your yes.

- Of the options only a hash is stored. No message and no log repeats what they are.
- TheWorker does not notice when the code of a memory changes and its version does not.
- A program that already runs has loaded the memory as it was. If a search still names the old version after your yes, start TheWorker again.

## When something goes wrong

- **It fails, hangs or cannot be loaded.** Work goes on. A search says which memory did not answer and how to go back. Nothing changes to
  another memory by itself. A call that hangs cannot be ended, only left: until it returns, every other search is told so at once.
  The log has the kind of an error and never its words, which may repeat a text.
- **config.toml names a memory that nobody agreed to.** A search says so. Only `worker memory use`, by a person at a terminal, starts one.
  `use = "words"` counts at once, also when it is written by hand.
- **`worker memory use words` always works**, with one exception: if config.toml cannot be read, or has these settings in another form than
  `[memory]` with a line for each, you have to change it by hand first, and it says what. What is no setting under `[memory]` becomes a comment. A wrong value stays for you, and it says so.
- **It does not delete.** `worker forget` says "not finished yet" for as long as `held` names a deleted text, and goes on by itself. If a memory
  says that a text is gone and keeps it, the last look of `worker forget` through the files finds plain words, and not packed or encoded
  ones.
- **You change to another one.** All texts are given to the new one little by little, while TheWorker runs and with each search. The data of the
  old one is deleted when nothing of it runs any more, in no program: a late call could write the texts again. Until then `worker forget` says
  "not finished yet" and TheWorker tries again by itself. One that hangs goes with the program that it hangs in. The new one does not wait for it. **The old one gets no text after the change, with one exception:** an `add` that
  runs at that moment, with at most 20 texts, cannot be called back. If that memory sends texts away, they are sent. No text is lost for the
  new one by it.

`worker memory check` looks at eleven points: that a text is found, that people are kept apart, that a deleted text is gone from its files, and
more. A passed point says that it went well once. It does not say that the memory finds well.

## Settings

```toml
[memory]
use = "words"           # or "package.module:Name", or "C:/folder/file.py:Name"
[memory.options]        # for your own memory, as it wants them
least = 0.3
```

`half_life_days` and `least` ([older texts](MEMORY.md#older-texts-count-less)) hold for every memory, since TheWorker applies them to
what the memory answers. So do not count age in yours. `neighbours` is only for `words`.

There is no switch for this on the Settings page. A memory with embeddings is not included; the contract has room for one.
