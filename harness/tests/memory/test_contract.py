"""HF23: the contract of a memory, as checks that run against any of them."""

from __future__ import annotations

import inspect
import shutil
import time
from pathlib import Path

import pytest

from theworker_harness.memory import check, load

ROOT = Path(__file__).parents[2]
EXAMPLE = f"{(ROOT / 'docs' / 'example_memory.py').as_posix()}:Pieces"
BAD = (Path(__file__).parent / "bad_memories.py").as_posix()


@pytest.mark.parametrize("use", ["words", EXAMPLE])
def test_HF23_the_words_and_the_example_keep_the_contract(tmp_path: Path, use: str) -> None:
    points = check.run(use, tmp_path)
    assert [(p.what, p.why) for p in points if not p.passed] == []
    assert len(points) == len(check.POINTS)


def test_HF23_the_page_shows_the_example_as_it_is() -> None:
    page = (ROOT / "docs" / "MEMORY-MODULE.md").read_text("utf-8")
    example = (ROOT / "docs" / "example_memory.py").read_text("utf-8")
    assert f"```python\n{example}```" in page


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("Liar", "AttributeError"),
        ("Infinite", "a relevance is inf"),
        ("Raises", "ValueError"),
        ("CutsFirst", "the only text that may be read was not found"),
        ("KeepsAll", "KeyError"),
        ("Broken", "RuntimeError: no model here"),
        ("NotThere", "AttributeError"),
        ("Good", "`held` says something else than before"),  # it writes nothing down
    ],
)
def test_HF23_a_memory_that_breaks_it_is_found_out(tmp_path: Path, name: str, why: str) -> None:
    wrong = [p for p in check.run(f"{BAD}:{name}", tmp_path) if not p.passed]
    assert wrong
    assert any(why in p.why for p in wrong), wrong


def test_HF23_after_one_that_hangs_the_rest_is_not_tried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(load, "ANSWER_S", 0.2)
    began = time.monotonic()
    points = check.run(f"{BAD}:Hangs", tmp_path, {"seconds": 5})
    assert time.monotonic() - began < 4
    assert len(points) < len(check.POINTS)
    assert "did not answer within 0.2 seconds" in points[-1].why


@pytest.mark.parametrize("use", ["memory", "C:/x.py", "a.b:", "some/where.py:Name", "no.such:Name"])
def test_HF23_what_is_no_memory_is_said(tmp_path: Path, use: str) -> None:
    assert not any(point.passed for point in check.run(use, tmp_path))


def test_HF23_what_a_memory_has_open_is_closed_after_the_check(tmp_path: Path) -> None:
    for use in ("words", EXAMPLE, f"{BAD}:ClosesNothing"):
        folder = tmp_path / str(len(list(tmp_path.iterdir())))
        check.run(use, folder)
        shutil.rmtree(folder)  # on Windows no file in it may be open


def test_HF23_every_method_of_the_contract_says_what_it_does() -> None:
    from theworker_harness.memory.port import Memory

    methods = [m for n, m in inspect.getmembers(Memory, inspect.isfunction) if n[0] != "_"]
    assert sorted(m.__name__ for m in methods) == ["add", "forget", "held", "remove", "search"]
    assert all(m.__doc__ for m in methods)
