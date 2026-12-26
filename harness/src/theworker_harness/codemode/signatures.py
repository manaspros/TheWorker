"""Python names and signatures made from the tools' schemas.

Names, schemas and descriptions come from services and are not trusted: only known type words and
checked names appear outside quotes, and every text is cut to one line.
"""

from __future__ import annotations

import hashlib
import json
import keyword
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

_TYPES = {
    "string": "str",
    "integer": "int",
    "number": "float",
    "boolean": "bool",
    "array": "list",
    "object": "dict",
    "null": "None",
}
_WORDS = 300  # of one description
_PARAMS = 30
_SHOWN = 8  # signatures for one search
_NAMES = 200
_MARK = 12
_MARKED = re.compile(rf"_[0-9a-f]{{{_MARK}}}$")


def python_name(connection: str, tool: str) -> str:
    """The identifier of one tool. It is made from this tool alone, so it never comes to mean
    another: `<connection>__<tool>`, with a hyphen of the connection as `_`, where that says which
    tool it is, and otherwise it ends in a mark of the two. A connection's name has no `_` of its
    own, and a tool that is named plainly has no `__`, so a name without a mark reads one way."""
    server = connection.replace("-", "_")
    kept = re.sub(r"[^A-Za-z0-9_]", "_", tool)
    plain = f"{server}__{kept}"
    if (
        kept == tool
        and "__" not in tool
        and not tool.startswith("_")
        and server[:1].isalpha()
        and not _MARKED.search(plain)
    ):
        return plain
    mark = hashlib.sha256(json.dumps([connection, tool]).encode()).hexdigest()[:_MARK]
    return f"{plain if server[:1].isalpha() else f't_{plain}'}_{mark}"


def signature(name: str, schema: Mapping[str, Any]) -> str:
    properties = schema.get("properties")
    properties = properties if isinstance(properties, Mapping) else {}
    required = schema.get("required")
    required = [r for r in required if isinstance(r, str)] if isinstance(required, list) else []
    order = sorted(properties, key=lambda key: key not in required)
    plain, odd = [], []
    for key in order[:_PARAMS]:
        kind = _kind(properties[key])
        if _identifier(key):
            plain.append(f"{key}: {kind}" + ("" if key in required else " = None"))
        else:
            odd.append(f"{_quoted(key)}: {kind}")
    if odd:
        plain.append("**{" + ", ".join(odd) + "}")
    if len(order) > _PARAMS:
        plain.append(f"**more_{len(order) - _PARAMS}_parameters")
    return f"{name}({', '.join(plain)})"


def describe(name: str, schema: Mapping[str, Any], description: str) -> str:
    return f"{signature(name, schema)}\n  # {one_line(description, _WORDS)}"


def find(tools: Sequence[tuple[str, Mapping[str, Any], str]], words: str) -> str:
    """`tools` are (name, schema, description). The best matches, and the names of the others."""
    wanted = {w for w in re.split(r"[^a-z0-9]+", words.lower()) if len(w) > 1}

    def score(tool: tuple[str, Mapping[str, Any], str]) -> int:
        name, _, description = tool
        in_name, text = name.lower(), description.lower()
        return sum(3 * (w in in_name) + (w in text) for w in wanted)

    if len(tools) <= _SHOWN:
        shown, rest = list(tools), []
    else:
        ranked = sorted(tools, key=score, reverse=True)
        shown = [t for t in ranked[:_SHOWN] if score(t) > 0]
        rest = [t for t in ranked if t not in shown]
    parts = [describe(*tool) for tool in shown]
    if rest:
        names = ", ".join(t[0] for t in rest[:_NAMES])
        more = f" and {len(rest) - _NAMES} more" if len(rest) > _NAMES else ""
        parts.append(f"Other tools (search for them to see their parameters): {names}{more}")
    return "\n".join(parts) or "This bot has no tool that is on."


def one_line(text: str, most: int) -> str:
    """Without line breaks or anything invisible, so that a description stays in its comment."""
    kept = "".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in text)
    kept = " ".join(kept.split())
    return kept if len(kept) <= most else kept[:most] + "..."


def _kind(schema: Any) -> str:
    if not isinstance(schema, Mapping):
        return "Any"
    values = schema.get("enum")
    short = values if isinstance(values, list) and len(values) <= 8 else []
    if short and all(isinstance(v, str | int) and len(str(v)) <= 40 for v in short):
        return "Literal[" + ", ".join(_quoted(v) for v in short) + "]"
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind]
    known = [_TYPES[k] for k in kinds if isinstance(k, str) and k in _TYPES]
    return " | ".join(dict.fromkeys(known)) or "Any"


def _identifier(key: str) -> bool:
    return key.isascii() and key.isidentifier() and not keyword.iskeyword(key) and len(key) <= 64


def _quoted(value: str | int) -> str:
    if isinstance(value, int):
        return str(int(value))
    return json.dumps(one_line(value, 64))
