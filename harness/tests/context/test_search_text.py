"""`search_text`: a search that finds nothing must not hide a line that is there."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.context.look import look_tools, outcome
from theworker_harness.types import ToolContext, ToolError


@pytest.fixture(autouse=True)
def _settings(repo: Path) -> None:
    for name, size in (("ember", 31), ("fjord", 57)):
        folder = repo / "services" / name
        folder.mkdir(parents=True)
        (folder / "config.py").write_text(f"PAGE_SIZE = {size}\nmaxTries = 4\n", "utf-8")


def search(ctx: ToolContext, pattern: str, **more: Any) -> str:
    return look_tools()[0].handler(ctx, {"pattern": pattern, **more})


@pytest.mark.parametrize("pattern", ["page_size", "page.*size", r"^page\S+ =", r"(?P<n>page)_"])
def test_a_lower_case_pattern_matches_any_case(ctx: ToolContext, pattern: str) -> None:
    assert "PAGE_SIZE = 31" in search(ctx, pattern)


def test_a_pattern_with_a_capital_is_exact_unless_told(ctx: ToolContext) -> None:
    assert search(ctx, "Page_Size").startswith("No line matches")
    assert "1\tPAGE_SIZE = 31" in search(ctx, "Page_Size", ignore_case=True)
    assert search(ctx, "page_size", ignore_case=False).startswith("No line matches")


@pytest.mark.parametrize(
    ("pattern", "line"),
    [
        ("Page_Size", "services/ember/config.py:1: PAGE_SIZE = 31"),
        ("page-size", "services/ember/config.py:1: PAGE_SIZE = 31"),
        ("PageSize", "services/ember/config.py:1: PAGE_SIZE = 31"),
        ("nothing|page size", "services/ember/config.py:1: PAGE_SIZE = 31"),
        ("max_tries", "services/ember/config.py:2: maxTries = 4"),
        (r"max_tries\s*=", "services/ember/config.py:2: maxTries = 4"),
    ],
)
def test_no_match_names_what_came_close(ctx: ToolContext, pattern: str, line: str) -> None:
    text = search(ctx, pattern)
    assert text.startswith("No line matches")
    assert line in text
    # The record of what was done must not count these as matches.
    assert outcome("search_text", {"pattern": pattern}, text, True).endswith("0 matches")


@pytest.mark.parametrize("pattern", ["quota", "a_b", "[a-z]_q", "|", "Zz|.*"])
def test_no_match_and_nothing_close_says_only_that(ctx: ToolContext, pattern: str) -> None:
    text = search(ctx, pattern)
    assert "came close" not in text


def test_close_misses_are_few_and_short(ctx: ToolContext, repo: Path) -> None:
    (repo / "many.txt").write_text(("pageSize " * 200 + "\n") * 50, "utf-8")
    text = search(ctx, "Page_Size")
    assert text.count("\n") == 5
    assert len(text) < 2_500


@pytest.mark.parametrize("path", ["services/ember", "services/ember/", "services/ember/config.py"])
def test_a_search_can_be_kept_to_a_folder_or_file(ctx: ToolContext, path: str) -> None:
    text = search(ctx, "page_size", path=path)
    assert "PAGE_SIZE = 31" in text
    assert "57" not in text
    where = outcome("search_text", {"pattern": "page_size", "path": path}, text, True)
    assert where == f"search_text 'page_size' in {path}: 1 match"


def test_a_folder_given_as_glob_means_what_is_in_it(ctx: ToolContext) -> None:
    text = search(ctx, "page_size", glob="services/ember")
    assert "PAGE_SIZE = 31" in text
    assert "57" not in text


def test_the_whole_workspace_can_be_named(ctx: ToolContext) -> None:
    assert "PAGE_SIZE = 57" in search(ctx, "page_size", path=".")


@pytest.mark.parametrize("path", ["../other", "C:/Windows", "/etc", ".env", "no/such"])
def test_a_path_outside_secret_or_missing_is_refused(
    ctx: ToolContext, repo: Path, path: str
) -> None:
    (repo / ".env").write_text("PAGE_SIZE=1\n", "utf-8")
    with pytest.raises(ToolError):
        search(ctx, "page_size", path=path)


def test_an_argument_sent_as_null_counts_as_left_out(ctx: ToolContext) -> None:
    text = search(ctx, "page_size", path=None, glob=None, ignore_case=None)
    assert text.count("PAGE_SIZE") == 2


def test_looking_for_close_misses_takes_no_time_on_a_long_line(
    ctx: ToolContext, repo: Path
) -> None:
    (repo / "long.txt").write_text("ab" * 50_000, "utf-8")
    started = time.monotonic()
    assert search(ctx, "Ab " + "ab.ba " * 40 + "Zz") == "No line matches."
    assert time.monotonic() - started < 5
