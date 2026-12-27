"""The published table of code mode is the stored measurement, with the rows where it is worse."""

from __future__ import annotations

import json
from pathlib import Path

from bench import codemode

ROOT = Path(__file__).parents[2]


def test_HM08_the_table_is_the_stored_one_and_shows_where_code_mode_is_worse() -> None:
    stored = json.loads((ROOT / "bench" / "results" / "codemode.json").read_text("utf-8"))
    rows = stored["rows"]
    published = (ROOT / "docs" / "CODE-MODE.md").read_text("utf-8")
    assert codemode.published(rows) in published
    assert all(row["right"] for row in rows), "every run made the right writes"

    arms = {(row["task"], row["tools"], row["arm"]): row for row in rows}
    pairs = [(arms[t, n, "direct"], arms[t, n, "code"]) for t, n, arm in arms if arm == "code"]
    assert len(pairs) == 10
    for column in ("requests", "input", "output", "seconds"):
        worse = [code for direct, code in pairs if code[column] > direct[column]]
        assert worse, f"the measurement has no row that is worse in {column}"
        for code in worse:
            line = codemode.line(arms[code["task"], code["tools"], "direct"], code)
            assert f"**{codemode.shown(column, code[column])}**" in line
            assert line in published
