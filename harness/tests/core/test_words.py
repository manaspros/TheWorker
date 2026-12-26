"""People know the product by its name. "The harness" is a word of its builders."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

import theworker_harness
from theworker_harness.core.stream import for_reader

SOURCE = Path(theworker_harness.__file__).parent
FOR_ENGINES = {"prompts.py", "trials.py"}  # what an agent reads


def said(tree: ast.Module) -> Iterator[ast.Constant]:
    """Every text of the code, without docstrings and what goes to the log."""
    quiet: set[ast.AST] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            quiet.add(node.value)
        if isinstance(node, ast.Call) and ast.unparse(node.func).lower().startswith("_log."):
            quiet |= set(ast.walk(node))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in quiet:
            yield node


@pytest.mark.parametrize("part", ["core", "web", "autostart", "cli", "context", "store"])
def test_what_people_read_names_the_product(part: str) -> None:
    files = [f for f in (SOURCE / part).glob("*.py") if f.name not in FOR_ENGINES]
    assert files
    found = [
        f"{file.name}:{text.lineno}"
        for file in files
        for text in said(ast.parse(file.read_text("utf-8")))
        if "the harness" in str(text.value).lower() and text.value != "The harness"
    ]
    assert found == []


def test_a_message_that_an_older_version_stored_is_still_told() -> None:
    old = "claude did not finish: The provider does not answer. The harness tries again by itself."
    told = for_reader("message", {"role": "harness", "text": old})["text"]
    assert told == old.replace("The harness", "TheWorker")
    quoting = "claude did not finish: secret words of a provider"
    assert "secret" not in for_reader("message", {"role": "harness", "text": quoting})["text"]
