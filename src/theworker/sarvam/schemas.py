"""JSON schemas for models, made from our own types."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


def schema_for(model: type[BaseModel], *, all_required: bool = False) -> dict[str, Any]:
    """Without `$ref`, titles and defaults, which not every model service understands.

    `all_required` makes a model say null for what it does not know, instead of leaving it out.
    """
    raw = model.model_json_schema()
    simple: dict[str, Any] = _simplify(raw, raw.get("$defs", {}), all_required)
    return simple


def _simplify(node: Any, definitions: dict[str, Any], all_required: bool) -> Any:
    if isinstance(node, list):
        return [_simplify(n, definitions, all_required) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        node = {**definitions[node["$ref"].rsplit("/", 1)[1]], **node}
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in ("$ref", "$defs", "title", "default"):
            continue
        if key == "properties":  # names here are ours; one of them may be "title"
            out[key] = {k: _simplify(v, definitions, all_required) for k, v in value.items()}
        else:
            out[key] = _simplify(value, definitions, all_required)
    if all_required and "properties" in out:
        out["required"] = list(out["properties"])
    return out
