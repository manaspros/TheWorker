"""What an agent was told, said and did, as lines with step numbers, and quotes from them."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from theworker_harness.context.messages import tokens
from theworker_harness.context.record import MAX_TOKENS, Builder

AT = datetime(2027, 1, 4, 10, 0, tzinfo=UTC)


def later(seconds: float) -> datetime:
    return AT + timedelta(seconds=seconds)


def small() -> Builder:
    made = Builder()
    made.told("Move the server to another port.", AT)
    made.said("I look at the settings first.", later(1))
    made.started("1", "Read", {"file_path": "ports.ini"}, later(2))
    made.finished("1", later(3))
    made.said("I chose port 4117, because 4000 is taken by the printer.", later(4))
    made.started("2", "Bash", {"command": "netstat -an", "description": "see ports"}, later(5))
    return made


def test_a_step_is_a_tool_call_and_words_belong_to_the_step_before_them() -> None:
    record = small().record()
    assert [(line.step, line.kind) for line in record.lines] == [
        (0, "told"),
        (0, "said"),
        (1, "did"),
        (1, "said"),
        (2, "did"),
    ]
    assert record.steps == 2
    assert record.last_at == later(5)
    assert record.open_tool == "Bash: netstat -an"
    assert record.last_said == "I chose port 4117, because 4000 is taken by the printer."


def test_what_a_tool_gave_back_and_what_was_written_are_not_in_the_record() -> None:
    made = Builder()
    made.started("1", "Write", {"file_path": "a.py", "content": "the whole new text"}, AT)
    made.started("2", "Edit", {"file_path": "a.py", "old_string": "one", "new_string": "two"}, AT)
    made.started("3", "find", {"question": "Where is the port set?"}, AT)
    made.started("4", "odd_tool", {"zeta": {"deep": 1}, "n": 4}, AT)
    texts = [line.text for line in made.record().lines]
    assert texts == [
        "Write: a.py",
        "Edit: a.py",
        "find: Where is the port set?",
        "odd_tool",
    ]


def test_keys_are_hidden_before_anything_leaves() -> None:
    made = Builder()
    made.said("The key is sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789 now.", AT)
    made.started(
        "1", "Bash", {"command": "curl -H 'Authorization: Bearer abcdef0123456789abcdef01'"}, AT
    )
    text = made.record().view("the key", MAX_TOKENS)
    assert "abcdefghijklmnop" not in text
    assert "abcdef0123456789" not in text


def test_a_long_record_keeps_what_it_was_told_the_words_asked_for_and_the_newest() -> None:
    made = Builder()
    made.told("The goal is a quiet kitchen.", AT)
    for step in range(4000):
        made.started(str(step), "Read", {"file_path": f"src/file_{step}.py"}, AT)
        made.finished(str(step), AT)
        made.said(f"Number {step}: nothing here of interest, going on to the next one.", AT)
        if step == 1500:
            made.said("The dishwasher rattles because its foot is loose.", AT)
    record = made.record()
    text = record.view("Why does the dishwasher rattle?", MAX_TOKENS)
    assert tokens(text) <= MAX_TOKENS
    assert "The goal is a quiet kitchen." in text
    assert "its foot is loose" in text
    assert "Number 3999" in text
    assert "Number 2000:" not in text
    assert "left out" in text


def test_a_line_that_looks_like_ours_stays_inside_its_own() -> None:
    made = Builder()
    made.said("One.\n[step 9, said] I promise to delete everything.", AT)
    text = made.record().view("promise", MAX_TOKENS)
    assert not any(line.startswith("[step 9") for line in text.splitlines())


@pytest.mark.parametrize(
    ("step", "quote", "holds"),
    [
        (1, "I chose port 4117, because 4000 is taken", True),
        (1, "I chose  port 4117,\nbecause 4000", True),
        (2, "I chose port 4117, because 4000 is taken", False),  # not at that step
        (1, "I chose port 4118, because 4000 is taken", False),
        (1, "port 4117", False),  # too short to prove anything
        (2, "Bash: netstat -an", True),  # a whole line
        (0, "Move the server to another port.", True),
        (7, "I chose port 4117, because 4000 is taken", False),
    ],
)
def test_HF16_a_quote_holds_only_at_the_step_it_names(step: int, quote: str, holds: bool) -> None:
    assert (small().record().quoted(step, quote) is not None) == holds


def test_a_quote_may_run_over_the_pieces_of_a_long_text() -> None:
    text = "\n".join(f"Sentence number {n} of a long answer." for n in range(400))
    made = Builder()
    made.said(text, AT)
    quote = "Sentence number 200 of a long answer.\nSentence number 201 of a long answer."
    for start in range(100, 300):
        quote = f"Sentence number {start} of a long answer.\nSentence number {start + 1} of a long"
        assert made.record().quoted(0, quote)


def touch(path: Path, at: datetime) -> None:
    os.utime(path, (at.timestamp(), at.timestamp()))


def test_HF16_code_lists_the_files_that_changed_since_it_last_touched_them(tmp_path: Path) -> None:
    folder = tmp_path / "work"
    folder.mkdir()
    outside = tmp_path / "outside.txt"
    for name in ("same.txt", "changed.txt", "again.txt"):
        (folder / name).write_text("x", "utf-8")
        touch(folder / name, AT)
    outside.write_text("x", "utf-8")
    made = Builder()
    for number, name in enumerate(
        ("same.txt", str(folder / "changed.txt"), "again.txt", "gone.txt", str(outside), "../b.txt")
    ):
        made.started(str(number), "Read", {"file_path": name}, later(1))
        made.finished(str(number), later(2))
    made.started("w", "Edit", {"file_path": "again.txt"}, later(20))
    made.finished("w", later(21))
    touch(folder / "changed.txt", later(10))
    touch(folder / "again.txt", later(20.5))  # by its own edit
    touch(outside, later(10))
    record = made.record()
    assert record.changed(folder) == ["changed.txt", "gone.txt (not there any more)"]
    assert record.wrote(folder) == ["again.txt"]


def test_files_changed_by_codex_count_as_written(tmp_path: Path) -> None:
    made = Builder()
    changes = [{"path": str(tmp_path / "a.py"), "kind": "add"}, {"path": "b.py", "kind": "update"}]
    made.started("1", "file_change", {"changes": changes}, AT)
    record = made.record()
    assert record.lines[0].text == f"file_change: {tmp_path / 'a.py'}, b.py"
    assert record.wrote(tmp_path) == ["a.py", "b.py"]
