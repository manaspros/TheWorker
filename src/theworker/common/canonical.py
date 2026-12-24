"""Canonical JSON (RFC 8785). Hashes and signatures are always taken over these bytes."""

from __future__ import annotations

import hashlib
from typing import Any

import rfc8785
from pydantic import BaseModel


def to_jsonable(obj: Any) -> Any:
    return obj.model_dump(mode="json") if isinstance(obj, BaseModel) else obj


def dumps(obj: Any) -> bytes:
    return rfc8785.dumps(to_jsonable(obj))


def sha256_hex(obj: Any) -> str:
    return hashlib.sha256(dumps(obj)).hexdigest()
