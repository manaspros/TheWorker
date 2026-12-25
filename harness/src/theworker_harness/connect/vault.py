"""Secrets, encrypted in the `secrets` table. The key that opens them is never in the database.

The key comes from WORKER_SECRET_KEY, or else from a file beside the database that only its owner
can read. It is made on the first secret. Each value is bound to its row's id, so a value moved to
another row does not open.

`worker mcp` runs as a child of the engine and must not hold the key. It can only `seal` a value:
that needs the public half of a key pair whose other half comes from the vault's key.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import secrets
import sqlite3
import stat
import subprocess
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import anyio.to_thread
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from ..engines.process import SECRET_KEY_VARS, clean_env
from ..home import Home
from ..store.db import canonical, now, stamp
from .model import ConnectError

if TYPE_CHECKING:
    from mcp.client.oauth import StoreKey

KEY_VAR, OLD_KEY_VAR = SECRET_KEY_VARS  # the old one is set beside the new one while `rotate` runs
FILE = "connect.key"
_SHORTEST = 32
_SEALED = "sealed:"
_SEAL_KEY = "connect.seal"
RENEWED = "renewed/"  # + a token row's id: what a refresh gave, until the SDK has stored it
_NONCE = 12
_DRAFT_S = 3600  # a new key file that is older than this was left by a process that died
_PUBLIC = 32


class VaultError(ConnectError):
    pass


@dataclass(frozen=True)
class _Key:
    id: str
    cipher: AESGCM
    pair: X25519PrivateKey

    @classmethod
    def of(cls, text: str) -> _Key:
        raw = _derive(text.encode(), b"worker/connect/v1/values")
        pair = _derive(text.encode(), b"worker/connect/v1/seal")
        mark = hashlib.sha256(b"worker/connect/v1/id" + raw).hexdigest()[:16]
        return cls(mark, AESGCM(raw), X25519PrivateKey.from_private_bytes(pair))

    @property
    def public(self) -> bytes:
        return self.pair.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


class Vault:
    """Cheap to make. The key is read again at each use, so that a rotation is seen at once."""

    def __init__(self, home: Home) -> None:
        self._home = home

    @property
    def file(self) -> Path:
        return self._home.path / FILE

    def put(
        self, tx: sqlite3.Connection, id_: str, text: str, *, expires_at: str | None = None
    ) -> None:
        """Inside a transaction, which is also what keeps a rotation from passing by unseen."""
        key = self._current(tx)
        nonce = secrets.token_bytes(_NONCE)
        data = key.cipher.encrypt(nonce, text.encode(), id_.encode())
        _store(tx, id_, key.id, nonce, data, expires_at)

    def get(self, conn: sqlite3.Connection, id_: str) -> str | None:
        """None when there is no such value, or it has expired."""
        row = conn.execute(
            "SELECT * FROM secrets WHERE id = ? AND (expires_at IS NULL OR expires_at > ?)",
            (id_, now()),
        ).fetchone()
        return None if row is None else self._open(row, self._keys())

    def ready(self) -> None:
        """Make the key if there is none, so that calls can be sealed. Not in a transaction: on
        Windows it takes two programs to make the file private."""
        made = None if self._keys() else self._draft([_fresh()])
        try:
            with self._home.db.tx() as tx:
                self._current(tx, made)
        finally:
            if made:
                made.unlink(missing_ok=True)  # someone else was faster

    def rotate(self) -> int:
        """Encrypt everything again under a new key, and forget the old one.

        With WORKER_SECRET_KEY the operator sets the new key there and the old one in
        WORKER_SECRET_KEY_OLD. Returns how many values were encrypted again.
        """
        if KEY_VAR not in os.environ:
            self.ready()
            # Both keys are on disk before any value uses the new one.
            before = self._from_file()
            self._replace(before, [_fresh(), *before])
        with self._home.db.tx() as tx:
            keys = self._keys()
            rows = tx.execute("SELECT * FROM secrets").fetchall()
            for row in rows:
                text = self._open(row, keys)
                self.put(tx, row["id"], text, expires_at=row["expires_at"])
            self._offer_seal(tx, next(iter(keys.values())))
        if KEY_VAR not in os.environ:
            before = self._from_file()
            self._replace(before, before[:1])
        return len(rows)

    # --- Keys ---------------------------------------------------------------------------------

    def _current(self, tx: sqlite3.Connection, made: Path | None = None) -> _Key:
        """`made` is a file with a new key, to use if there is none."""
        keys = self._keys()
        if not keys:
            if tx.execute("SELECT 1 FROM secrets LIMIT 1").fetchone():
                raise VaultError(
                    f"The key that opens the stored sign-ins is missing. Put {self.file} back, or"
                    f" set {KEY_VAR} as it was."
                )
            # Without `made`, someone took the file away after `ready`.
            (made or self._draft([_fresh()])).replace(self.file)
            keys = self._keys()
        key = next(iter(keys.values()))
        self._offer_seal(tx, key)
        return key

    def _keys(self) -> dict[str, _Key]:
        """By id, the one to encrypt with first."""
        given = [os.environ[name] for name in (KEY_VAR, OLD_KEY_VAR) if os.environ.get(name)]
        if KEY_VAR in os.environ:
            if any(len(text) < _SHORTEST for text in given) or not os.environ[KEY_VAR]:
                raise VaultError(
                    f"{KEY_VAR} must have at least {_SHORTEST} characters. Make one with:"
                    ' python -c "import secrets; print(secrets.token_urlsafe(32))"'
                )
        else:
            given = self._from_file()
        return {key.id: key for key in map(_Key.of, given)}

    def _from_file(self) -> list[str]:
        try:
            if sys.platform != "win32" and stat.S_IMODE(self.file.stat().st_mode) & 0o077:
                raise VaultError(f"Others can read {self.file}. Run: chmod 600 {self.file}")
            return self.file.read_text("ascii").split()
        except FileNotFoundError:
            return []

    def _replace(self, before: list[str], keys: list[str]) -> None:
        """The database's lock is also this file's lock, and is held for the last step only."""
        new = self._draft(keys)
        try:
            with self._home.db.tx():
                if self._from_file() != before:
                    raise VaultError("The key was changed by someone else just now. Try again.")
                new.replace(self.file)
        finally:
            new.unlink(missing_ok=True)

    def _draft(self, keys: list[str]) -> Path:
        """A private file with these keys, to put in the place of the real one."""
        for left in self.file.parent.glob(f"{self.file.name}.*.new"):
            with contextlib.suppress(OSError):  # by a process that died
                if time.time() - left.stat().st_mtime > _DRAFT_S:
                    left.unlink()
        new = self.file.with_name(f"{self.file.name}.{secrets.token_hex(8)}.new")
        handle = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(handle, "w", encoding="ascii") as file:
                _only_owner(new)  # before the key is in it
                file.write("\n".join(keys) + "\n")
                file.flush()
                os.fsync(file.fileno())
        except BaseException:
            new.unlink(missing_ok=True)
            raise
        return new

    def _open(self, row: sqlite3.Row, keys: Mapping[str, _Key]) -> str:
        sealed = str(row["key_id"]).startswith(_SEALED)
        key = keys.get(str(row["key_id"]).removeprefix(_SEALED))
        if key is None:
            raise VaultError(
                f"A stored sign-in was encrypted with another key. Set {KEY_VAR} as it was, or"
                " sign in again."
            )
        cipher, data = key.cipher, bytes(row["data"])
        if sealed:
            theirs, data = data[:_PUBLIC], data[_PUBLIC:]
            shared = key.pair.exchange(X25519PublicKey.from_public_bytes(theirs))
            cipher = _seal_cipher(shared, theirs, key.public)
        try:
            return cipher.decrypt(bytes(row["nonce"]), data, str(row["id"]).encode()).decode()
        except InvalidTag:
            raise VaultError("A stored sign-in was changed or damaged. Sign in again.") from None

    def _offer_seal(self, tx: sqlite3.Connection, key: _Key) -> None:
        offer = canonical({"key_id": key.id, "public": base64.b64encode(key.public).decode()})
        tx.execute(
            "INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE"
            " SET value = excluded.value WHERE value <> excluded.value",
            (_SEAL_KEY, offer),
        )


def seal(tx: sqlite3.Connection, id_: str, text: str) -> None:
    """Store a value that this process cannot open again."""
    row = tx.execute("SELECT value FROM settings WHERE key = ?", (_SEAL_KEY,)).fetchone()
    if row is None:
        raise VaultError("No connection has been set up here yet.")
    offer = json.loads(row["value"])
    theirs = base64.b64decode(offer["public"])
    pair = X25519PrivateKey.generate()
    ours = pair.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    cipher = _seal_cipher(pair.exchange(X25519PublicKey.from_public_bytes(theirs)), ours, theirs)
    nonce = secrets.token_bytes(_NONCE)
    data = ours + cipher.encrypt(nonce, text.encode(), id_.encode())
    _store(tx, id_, _SEALED + offer["key_id"], nonce, data, None)


def drop(tx: sqlite3.Connection, id_: str) -> None:
    tx.execute("DELETE FROM secrets WHERE id = ?", (id_,))


def oauth_id(key: StoreKey) -> str:
    if key.kind == "tokens" and (at := key.context):
        return tokens_id(at.user_id, at.server_url, at.account or "")
    return f"oauth/{key}"


def tokens_id(principal: str, url: str, account: str) -> str:
    """The row of a principal's tokens at one server. `account` is the client's id, or while they
    are signing in, the name of that attempt."""
    whose = hashlib.sha256(principal.encode()).hexdigest()[:32]
    where = hashlib.sha256(canonical([principal, url, account]).encode()).hexdigest()
    return f"oauth/{whose}/tokens/{where}"


def for_account(record: str, account: str) -> str:
    """A token row as it has to be under another `account`: the SDK wants it to say where it is."""
    value = json.loads(record)
    value["context"]["account"] = account or None
    return json.dumps(value)


class OAuthRecords:
    """The `mcp` package's `OAuthStore`, in the vault."""

    def __init__(self, home: Home) -> None:
        self._home = home
        self._vault = Vault(home)

    async def get(self, key: StoreKey, /) -> str | None:
        def read() -> str | None:
            return self._vault.get(self._home.db.read(), oauth_id(key))

        return await anyio.to_thread.run_sync(read)

    async def compare_and_set(
        self, key: StoreKey, expected: str | None, value: str | None, ttl: int | None, /
    ) -> bool:
        def write() -> bool:
            id_ = oauth_id(key)
            with self._home.db.tx() as tx:
                if self._vault.get(tx, id_) != expected:
                    return False
                if value is None:
                    drop(tx, id_)
                    return True
                ends = None if ttl is None else stamp(datetime.now(UTC) + timedelta(seconds=ttl))
                self._vault.put(tx, id_, value, expires_at=ends)
                drop(tx, RENEWED + id_)
                tx.execute("DELETE FROM secrets WHERE expires_at <= ?", (now(),))
                return True

        return await anyio.to_thread.run_sync(write)


def _store(
    tx: sqlite3.Connection, id_: str, key_id: str, nonce: bytes, data: bytes, expires_at: str | None
) -> None:
    tx.execute(
        "INSERT INTO secrets(id, key_id, nonce, data, expires_at) VALUES (?,?,?,?,?)"
        " ON CONFLICT(id) DO UPDATE SET key_id = excluded.key_id, nonce = excluded.nonce,"
        " data = excluded.data, expires_at = excluded.expires_at",
        (id_, key_id, nonce, data, expires_at),
    )


def _fresh() -> str:
    return secrets.token_urlsafe(32)


def _derive(secret: bytes, purpose: bytes) -> bytes:
    return HKDF(algorithm=SHA256(), length=32, salt=None, info=purpose).derive(secret)


def _seal_cipher(shared: bytes, ours: bytes, theirs: bytes) -> AESGCM:
    return AESGCM(_derive(shared, b"worker/connect/v1/sealed" + ours + theirs))


def _only_owner(path: Path) -> None:
    """Windows ignores the mode given to `open`, so the file gets an access list with one entry."""
    if sys.platform != "win32":
        return
    system = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32"
    quiet, env = subprocess.CREATE_NO_WINDOW, clean_env()
    try:
        who = subprocess.run(
            [system / "whoami.exe", "/user", "/fo", "csv", "/nh"],
            capture_output=True, text=True, check=True, timeout=20, creationflags=quiet, env=env,
        ).stdout  # fmt: skip
        sid = who.strip().rsplit(",", 1)[-1].strip('"')
        subprocess.run(
            [system / "icacls.exe", path, "/inheritance:r", "/grant:r", f"*{sid}:F"],
            capture_output=True, check=True, timeout=20, creationflags=quiet, env=env,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError) as error:
        raise VaultError(f"Could not make {path} private, so no key was written.") from error
