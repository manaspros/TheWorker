"""HF27: with the words alone, a search says byte for byte what it said before."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from pathlib import Path

from bench import memory_names_2 as bench
from bench.memory import fill
from bench.memory_world import MONTHS, make, month_end
from theworker_harness.context.place import Reach, project_of
from theworker_harness.context.records import Records, render
from theworker_harness.core import names

SEED = 7
OFF = '[memory]\nuse = "words"\nhalf_life_days = 0\nneighbours = false\n'
# Made with the code of commit 9e1d29e, before the search was moved behind a contract.
BEFORE = {
    "a tenth false, a run, 2000": "59653bcede814740",
    "a tenth false, a run, 400": "be0c539b9ca947bd",
    "a tenth false, all, 2000": "e56aae210e374cb7",
    "a tenth false, all, 400": "29a4a51300730a57",
    "a tenth false, elsewhere, 2000": "932bb200ab3ea3f6",
    "a tenth false, elsewhere, 400": "932bb200ab3ea3f6",
    "alone, a run, 2000": "ba451c20fddb2484",
    "alone, a run, 400": "a441f90f4202582a",
    "alone, all, 2000": "e15512fc9b1f4066",
    "alone, all, 400": "df385e258e5ca2cd",
    "alone, elsewhere, 2000": "932bb200ab3ea3f6",
    "alone, elsewhere, 400": "932bb200ab3ea3f6",
    "right 50, a run, 2000": "687240517d9a1891",
    "right 50, a run, 400": "2b664f72fa32a269",
    "right 50, all, 2000": "771d437edca4e0cf",
    "right 50, all, 400": "30b9ed9efa7d3e19",
    "right 50, elsewhere, 2000": "932bb200ab3ea3f6",
    "right 50, elsewhere, 400": "932bb200ab3ea3f6",
}


def said(folder: Path, every: int = 7) -> Iterator[tuple[str, str]]:
    """The answers to questions of a made-up year, as one hash for each way to ask. With all 200
    questions (`every=1`) it was the same too, which takes three minutes."""
    world = make(SEED)
    (folder / "home").mkdir(parents=True)
    (folder / "home" / "config.toml").write_text(OFF, "utf-8")
    home = fill(folder / "home", world, month_end(MONTHS))
    here = project_of(home.db, home.owner, folder / "home")
    reaches = {
        "all": Reach(),
        "a run": Reach(here, ("",), "codex"),
        "elsewhere": Reach(str(folder)),
    }
    try:
        for arm in ("alone", "right 50", "a tenth false"):
            for one, other in bench.pairs(SEED, arm):
                names.add(home, home.owner, folder / "home", one, other)
            for who, reach in reaches.items():
                for limit in (400, 2_000):
                    whole = hashlib.sha256()
                    for question in world.questions[::every]:
                        for _, asked in bench.forms(question, SEED):
                            found = Records(home.db).search(home.owner, asked, reach, limit=limit)
                            text = re.sub(r"\(chat_\w{8}\)", "(chat)", render(found))
                            whole.update(text.encode() + b"\0")
                    yield f"{arm}, {who}, {limit}", whole.hexdigest()[:16]
            bench._none(home)
    finally:
        home.db.close()


def test_HF27_the_words_alone_answer_as_before(tmp_path: Path) -> None:
    assert dict(said(tmp_path)) == BEFORE
