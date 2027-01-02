"""Ed25519 signatures and pinned publisher keys.

A good signature says who made a thing and that it is unchanged. It does not say the thing is safe
or useful.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
from collections.abc import Mapping
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from ..connect.person import is_a_run
from ..home import Home
from ..store.db import canonical
from .package import SkillError, valid_name

_PIN = "skills.pin."


class UnknownPublisher(SkillError):
    def __init__(self, name: str, mark: str) -> None:
        super().__init__(
            f"{name!r} is a new publisher with key {mark}. Check that key with them by another "
            "route, then trust it by giving the key mark."
        )
        self.name = name
        self.fingerprint = mark


class KeyChanged(SkillError):
    pass


def fingerprint(public_key: str) -> str:
    return hashlib.sha256(public_key.encode()).hexdigest()[:32]


def private_key(home: Home) -> Ed25519PrivateKey:
    """This machine's publishing key, made on first need."""
    path = home.path / "publisher.key"
    if not path.exists():
        pem = Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(handle, "wb") as file:
            file.write(pem)
    key = serialization.load_pem_private_key(path.read_bytes(), None)
    if not isinstance(key, Ed25519PrivateKey):
        raise SkillError(f"{path} is not an Ed25519 key. Move it away and publish again.")
    return key


def public_text(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def signed(key: Ed25519PrivateKey, document: Mapping[str, Any]) -> dict[str, Any]:
    """The document with a `signature` over the canonical form of everything else."""
    body = {k: v for k, v in document.items() if k != "signature"}
    return {**body, "signature": base64.b64encode(key.sign(canonical(body).encode())).decode()}


def verify(public_key: str, document: Mapping[str, Any]) -> bool:
    body = {k: v for k, v in document.items() if k != "signature"}
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
        signature = base64.b64decode(str(document["signature"]), validate=True)
        key.verify(signature, canonical(body).encode())
    except (InvalidSignature, KeyError, ValueError, binascii.Error, RecursionError):
        return False
    return True


def check_pin(home: Home, name: str, public_key: str, trust: str | None = None) -> None:
    """The person pins a publisher by giving the key mark once. Any other key is then refused."""
    if not valid_name(name):
        raise SkillError("a publisher name uses lower-case letters, digits and '-'.")
    pinned = home.setting(_PIN + name)
    if pinned == public_key:
        return
    if pinned is not None:
        raise KeyChanged(
            f"WARNING: the key of publisher {name!r} changed. Pinned {fingerprint(pinned)}, got "
            f"{fingerprint(public_key)}. Nothing was taken. Someone may be posing as them. Ask "
            "them by another route; only if they replaced the key, remove the pin and trust again."
        )
    if trust != fingerprint(public_key):
        raise UnknownPublisher(name, fingerprint(public_key))
    # Whom the person believes is theirs to say: what a pinned key signs can be installed.
    if is_a_run():
        raise SkillError("A process of a run cannot do this. Only a person trusts a publisher.")
    home.set_setting(_PIN + name, public_key)


def unpin(home: Home, name: str) -> None:
    """The person's decision, after a publisher really did replace a key."""
    with home.db.tx() as conn:
        conn.execute("DELETE FROM settings WHERE key = ?", (_PIN + name,))
