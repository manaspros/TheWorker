"""Who is asking. Sessions are kept as hashes; local mode trades a start token for one."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from collections import deque
from datetime import UTC, datetime, timedelta

from ..home import LOCAL_OWNER, Home
from ..store.db import new_id, now, parse_time, stamp

SESSION_DAYS = 14
INVITE_DAYS = 14
MIN_PASSWORD = 10
MAX_PASSWORD = 200
NAME_PATTERN = re.compile(r"[\w.\- ]{2,40}")

_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**15, 8, 3
_SCRYPT_MEMORY = 64 * 1024 * 1024
# Each hash takes 32 MiB; this bounds what a burst of logins can allocate.
_hashing = threading.BoundedSemaphore(4)


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    with _hashing:
        return hashlib.scrypt(
            unicodedata.normalize("NFKC", password).encode(),
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=_SCRYPT_MEMORY,
        )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = _scrypt(password, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    fields = (_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _b64(salt), _b64(key))
    return "scrypt$" + "$".join(str(f) for f in fields)


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, key = stored.split("$")
        expected = base64.b64decode(key)
        found = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    except ValueError:
        return False
    return hmac.compare_digest(found, expected)


def _b64(value: bytes) -> str:
    return base64.b64encode(value).decode()


def _nobodys_hash() -> str:
    """Looks like a stored password and matches none: its key is random, so nothing is computed at
    the start."""
    salt, key = _b64(secrets.token_bytes(16)), _b64(secrets.token_bytes(64))
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt}${key}"


# A login for a name nobody has still costs one hash, so timing does not tell which names exist.
_DUMMY_HASH = _nobodys_hash()


class RateLimit:
    """At most `limit` hits per key within `window_s`. Kept in memory: a restart clears it."""

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str) -> deque[float]:
        hits = self._hits.setdefault(key, deque())
        horizon = time.monotonic() - self.window_s
        while hits and hits[0] < horizon:
            hits.popleft()
        return hits

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key)) >= self.limit

    def hit(self, key: str) -> None:
        with self._lock:
            if len(self._hits) > 10_000:
                self._hits.clear()
            self._recent(key).append(time.monotonic())

    def forget(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


# --- Sessions -------------------------------------------------------------------------------------


def open_session(home: Home, owner: str, days: float = SESSION_DAYS) -> str:
    token = secrets.token_urlsafe(32)
    expires = stamp(datetime.now(UTC) + timedelta(days=days))
    with home.db.tx() as tx:
        # Expired sessions are removed here so that the table does not grow without end.
        tx.execute(
            "DELETE FROM settings WHERE key LIKE 'web.session:%'"
            " AND json_extract(value, '$.expires') < ?",
            (now(),),
        )
        tx.execute(
            "INSERT INTO settings(key, value) VALUES (?,?)",
            (f"web.session:{digest(token)}", json.dumps({"owner": owner, "expires": expires})),
        )
    return token


def session_owner(home: Home, token: str | None) -> str | None:
    if not token:
        return None
    stored = home.setting(f"web.session:{digest(token)}")
    if stored is None:
        return None
    session = json.loads(stored)
    if parse_time(session["expires"]) <= datetime.now(UTC):
        return None
    owner = str(session["owner"])
    # A login that was under way while the account was disabled ends here.
    return None if disabled(home, owner) else owner


def close_session(home: Home, token: str | None) -> None:
    if token:
        with home.db.tx() as tx:
            tx.execute("DELETE FROM settings WHERE key = ?", (f"web.session:{digest(token)}",))


# --- Accounts (hosted) ----------------------------------------------------------------------------


def create_invite(home: Home, days: float = INVITE_DAYS) -> str:
    """A code that makes one account. Only its hash is stored."""
    code = secrets.token_urlsafe(12)
    home.set_setting(f"web.invite:{digest(code)}", stamp(datetime.now(UTC) + timedelta(days=days)))
    return code


def server_admin(home: Home) -> str | None:
    """Who manages accounts on a hosted server. The first account is made with the operator's first
    invite and becomes it. After that only the operator gives it to another one."""
    found = home.db.read().execute("SELECT id FROM people WHERE server_admin = 1").fetchone()
    return str(found["id"]) if found else None


def make_admin(home: Home, name: str) -> str:
    """Give it to this account, and take it from the one that has it. Returns the name."""
    with home.db.tx() as tx:
        person = person_named(home, name)
        if person is None:
            raise AuthError(f"There is no account called {name!r}.")
        if disabled(home, person):
            raise AuthError("That account was disabled, so nobody can sign in to it.")
        tx.execute("UPDATE people SET server_admin = 0 WHERE server_admin = 1")
        tx.execute("UPDATE people SET server_admin = 1 WHERE id = ?", (person,))
        found = tx.execute("SELECT name FROM people WHERE id = ?", (person,)).fetchone()
        return str(found["name"])


def accounts(home: Home) -> list[tuple[str, str, bool]]:
    """Every account as (id, name, disabled)."""
    rows = home.db.read().execute(
        "SELECT id, name, password_hash IS NULL AS off FROM people WHERE id <> ? ORDER BY name",
        (LOCAL_OWNER,),
    )
    return [(r["id"], r["name"], bool(r["off"])) for r in rows.fetchall()]


def disabled(home: Home, person: str) -> bool:
    """An account without a password cannot sign in. The local person never has one."""
    if person == LOCAL_OWNER:
        return False
    row = home.db.read().execute("SELECT password_hash FROM people WHERE id = ?", (person,))
    found = row.fetchone()
    return found is not None and found["password_hash"] is None


def disable(home: Home, person: str) -> None:
    """Ends every session of the account and lets nobody sign in to it again."""
    with home.db.tx() as tx:
        tx.execute("UPDATE people SET password_hash = NULL WHERE id = ?", (person,))
        tx.execute(
            "DELETE FROM settings WHERE key LIKE 'web.session:%'"
            " AND json_extract(value, '$.owner') = ?",
            (person,),
        )


def person_named(home: Home, name: str) -> str | None:
    return home.setting(_login_key(normal_name(name)))


def normal_name(name: str) -> str:
    """The form a name is stored and looked up in, apart from case."""
    return " ".join(unicodedata.normalize("NFKC", name).split())


def signup(home: Home, invite: str, name: str, password: str) -> str:
    name = normal_name(name)
    if not NAME_PATTERN.fullmatch(name):
        raise AuthError("Use 2 to 40 letters, digits, spaces, dots or dashes for the name.")
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise AuthError(f"Use a password of {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    hashed = hash_password(password)
    owner = new_id("p")
    with home.db.tx() as tx:
        key = f"web.invite:{digest(invite.strip())}"
        row = tx.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None or row["value"] <= now():
            raise AuthError("That invite code is not valid. Ask for a new one.", 403)
        tx.execute("DELETE FROM settings WHERE key = ?", (key,))
        tx.execute(
            "INSERT INTO people(id, name, password_hash, created_at, server_admin)"
            " SELECT ?,?,?,?, NOT EXISTS (SELECT 1 FROM people WHERE id <> ?)",
            (owner, name, hashed, now(), LOCAL_OWNER),
        )
        try:
            tx.execute("INSERT INTO settings(key, value) VALUES (?,?)", (_login_key(name), owner))
        except sqlite3.IntegrityError:
            raise AuthError("That name is taken. Choose another one.", 409) from None
    return owner


def authenticate(home: Home, name: str, password: str) -> str | None:
    owner = home.setting(_login_key(normal_name(name)))
    stored = None
    if owner is not None:
        row = home.db.read().execute("SELECT password_hash FROM people WHERE id = ?", (owner,))
        found = row.fetchone()
        stored = found["password_hash"] if found else None
    correct = check_password(password[:MAX_PASSWORD], stored or _DUMMY_HASH)
    return owner if stored is not None and correct else None


def _login_key(name: str) -> str:
    return f"web.login:{name.casefold()}"
