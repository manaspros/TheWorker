"""Ed25519 over canonical JSON. Keys and signatures travel as unpadded base64url."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from theworker.common import canonical


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def unb64(text: str) -> bytes:
    raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    if b64(raw) != text:
        raise ValueError("not canonical base64url")
    return raw


@dataclass(frozen=True)
class Keypair:
    _private: Ed25519PrivateKey

    @classmethod
    def generate(cls) -> Keypair:
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def from_secret(cls, secret: str) -> Keypair:
        return cls(Ed25519PrivateKey.from_private_bytes(unb64(secret)))

    def secret(self) -> str:
        return b64(self._private.private_bytes_raw())

    @property
    def public_key(self) -> str:
        return b64(self._private.public_key().public_bytes_raw())

    def sign(self, obj: Any) -> str:
        return b64(self._private.sign(canonical.dumps(obj)))


def verify(public_key: str, obj: Any, signature: str) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(unb64(public_key))
        key.verify(unb64(signature), canonical.dumps(obj))
    except (InvalidSignature, ValueError, binascii.Error):
        return False
    return True
