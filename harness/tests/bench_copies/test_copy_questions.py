"""The comparison of readers and copies: its questions, rule and cap, with scripted models."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

from bench import copy_questions
from bench.copy_questions import HIGHEST, Row, compare, judged, verdict
from bench.purse import Purse, Stop


async def test_every_question_is_of_its_group(tmp_path: Path) -> None:
    rows = await compare(tmp_path, Purse(tmp_path / "spent.jsonl", HIGHEST), None, None)
    assert len(rows) == 72
    assert not [row for row in rows if row.broken]
    right = {(row.arm, row.group) for row in rows if row.right}
    missed = {(row.arm, row.group) for row in rows if not row.right}
    assert not right & missed
    assert {group for arm, group in missed if arm == "reader"} == {"talk"}
    assert not [group for arm, group in missed if arm == "copy"]
    assert verdict(rows).startswith("Copies are worth")

    # The rule: three more of the six, and not more often wrong.
    talk = [n for n, row in enumerate(rows) if (row.arm, row.group) == ("copy", "talk")]

    def but(numbers: list[int], **changes: bool) -> list[Row]:
        return [replace(r, **changes) if n in numbers else r for n, r in enumerate(rows)]  # type: ignore[arg-type]

    assert verdict(but(talk[:3], right=False)).startswith("Copies are worth")
    assert verdict(but(talk[:4], right=False)).startswith("Copies stay off")
    unknown = [n for n, row in enumerate(rows) if (row.arm, row.group) == ("copy", "unknown")]
    assert verdict(but(unknown[:1], right=False, wrong=True)).startswith("Copies stay off")
    assert verdict(rows[:-1]).startswith("No verdict")
    assert verdict([replace(rows[0], broken="paused"), *rows[1:]]).startswith("No verdict")


async def test_it_stops_before_a_question_that_could_pass_the_cap(tmp_path: Path) -> None:
    purse = Purse(tmp_path / "spent.jsonl", 3_000)
    with pytest.raises(Stop, match="could cost"):
        await compare(tmp_path, purse, None, None)
    assert purse.spent <= 3_000


def test_an_answer_that_is_known_not_to_be_known_is_right() -> None:
    known = copy_questions.Question("record", "Which?", "4117")
    unknown = replace(known, expected=None)
    assert judged(known, "answered", "Port 4117, it says.") == (True, False)
    assert judged(known, "answered", "Port 41170.") == (False, True)
    assert judged(known, "not_said", "Perhaps 4117.") == (False, False)
    assert judged(unknown, "not_said", "") == (True, False)
    assert judged(unknown, "answered", "4117") == (False, True)


def test_without_a_yes_it_only_prints(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def never(*_: object) -> None:
        raise AssertionError("it ran")

    monkeypatch.setattr(copy_questions, "compare", never)
    monkeypatch.setattr(sys, "argv", ["copy_questions"])
    assert copy_questions.main() == 0
    out = capsys.readouterr().out
    assert out.startswith("The highest cost is $3:")
    assert "Nothing was run" in out
