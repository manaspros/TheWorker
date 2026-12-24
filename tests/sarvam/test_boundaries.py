from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "theworker"


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found |= {node.module} | {f"{node.module}.{a.name}" for a in node.names}
    return found


def test_token_factory_is_not_on_the_product_path() -> None:
    users = [p.name for p in SRC.rglob("*.py") if "theworker.sarvam.token_factory" in _imports(p)]
    assert users == []


def test_only_the_transport_opens_connections_to_sarvam() -> None:
    users = {p.name for p in (SRC / "sarvam").glob("*.py") if "httpx" in _imports(p)}
    assert users == {"transport.py"}
