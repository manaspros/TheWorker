"""Set up and run the local parts: `python -m theworker.stack up|down|reset [--no-web]`.

`Stack` does the same from Python. Give it a `prefix` to run a private copy, with its own
databases, roles, keys, logs and free ports, beside one that is already running.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import ctypes
import functools
import hashlib
import hmac
import importlib.util
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from theworker.common import db
from theworker.common.signing import Keypair
from theworker.sarvam.settings import SarvamSettings

ROOT = Path(__file__).resolve().parents[2]
CITIZENS = ("asha", "ravi", "meena")
PORTS = {"office": 8100, "asha": 8101, "ravi": 8102, "meena": 8103, "web": 3100}
ADMIN_URL = "postgresql://postgres:local-dev-only@127.0.0.1:5544/postgres"
_OWNED = "theworker"  # comment on every database we create; we drop nothing else
OPS = "ops"  # the spending ledger, shared by every copy that spends; never dropped
_PREFIX = re.compile(r"^[a-z][a-z0-9_]{0,30}$")


class StackError(RuntimeError):
    pass


# --- processes ---------------------------------------------------------------------------


class _Tree:
    """A child and everything it starts, so that stopping it leaves nothing behind.

    Windows: a job object that dies with its last handle, so even a killed supervisor takes its
    children with it. Elsewhere: a process group.
    """

    def __init__(self, argv: Sequence[str], env: Mapping[str, str], log: IO[bytes]) -> None:
        options: dict[str, Any] = {
            "env": dict(env),
            "cwd": ROOT,
            "stdin": subprocess.DEVNULL,
            "stdout": log,
            "stderr": subprocess.STDOUT,
        }
        self._job = 0
        if sys.platform == "win32":
            suspended = 0x00000004  # so that nothing runs before it is inside the job
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | suspended
            self.proc: subprocess.Popen[bytes] = subprocess.Popen(  # noqa: S603
                list(argv), creationflags=flags, **options
            )
            self._job = _new_job(self.proc)
        else:
            self.proc = subprocess.Popen(list(argv), start_new_session=True, **options)  # noqa: S603

    def interrupt(self) -> None:
        """Ask nicely. A process without a console cannot be asked, only killed."""
        with contextlib.suppress(OSError):
            if sys.platform == "win32":
                self.proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                os.killpg(self.proc.pid, signal.SIGTERM)

    def kill(self) -> None:
        if sys.platform == "win32":
            if self._job:
                _kernel32().TerminateJobObject(self._job, 1)
                _kernel32().CloseHandle(self._job)
                self._job = 0
        else:
            with contextlib.suppress(OSError):
                os.killpg(self.proc.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.proc.wait(10)


if sys.platform == "win32":
    from ctypes import wintypes

    class _Basic(ctypes.Structure):
        _fields_ = (
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        )

    class _Extended(ctypes.Structure):
        _fields_ = (
            ("BasicLimitInformation", _Basic),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        )

    def _kernel32() -> ctypes.WinDLL:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        k.SetInformationJobObject.argtypes = (
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        )
        k.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        k.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        return k

    def _new_job(proc: subprocess.Popen[bytes]) -> int:
        k = _kernel32()
        job = k.CreateJobObjectW(None, None)
        limits = _Extended()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        handle = wintypes.HANDLE(int(proc._handle))  # type: ignore[attr-defined]
        ok = (
            job
            and k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and k.AssignProcessToJobObject(job, handle)
        )
        resume = ctypes.WinDLL("ntdll").NtResumeProcess
        resume.argtypes = (wintypes.HANDLE,)
        if not ok or resume(handle) != 0:
            proc.kill()
            raise StackError(f"could not contain a child process: {ctypes.get_last_error()}")
        return int(job)


@dataclass
class _Child:
    name: str
    argv: list[str]
    env: dict[str, str]
    log: Path
    healthy: Callable[[], bool] | None = None
    restarts: int = 0
    tree: _Tree | None = None
    due: float = 0.0
    started: float = field(default=0.0)

    def start(self) -> None:
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("ab") as out:
            self.tree = _Tree(self.argv, self.env, out)
        self.started = time.monotonic()

    def running(self) -> bool:
        return self.tree is not None and self.tree.proc.poll() is None

    def tail(self) -> str:
        return self.log.read_text("utf-8", "replace")[-2000:] if self.log.exists() else ""


# --- setup -------------------------------------------------------------------------------


def _system_tool(name: str, *args: str) -> str:
    """A Windows tool by its full path, so that nothing on PATH can stand in for it."""
    exe = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / f"{name}.exe"
    done = subprocess.run(  # noqa: S603
        [str(exe), *args], capture_output=True, text=True, errors="replace", timeout=30
    )
    if done.returncode != 0:
        raise StackError(f"{name} failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


@functools.cache
def _own_sid() -> str:
    [row] = csv.reader(_system_tool("whoami", "/user", "/fo", "csv", "/nh").strip().splitlines())
    return row[1]


def _restrict(path: Path) -> None:
    """Only the owner may read it. A file mode does that everywhere except on Windows."""
    if sys.platform == "win32":
        _system_tool("icacls", str(path), "/inheritance:r", "/grant:r", f"*{_own_sid()}:F")
    else:
        path.chmod(0o600)


def _private_temp(path: Path, data: Any) -> Path:
    """Restricted while still empty, so that the secrets are never readable by anyone else."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    temp.unlink(missing_ok=True)
    os.close(os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    _restrict(temp)
    temp.write_text(json.dumps(data, indent=2), "utf-8")
    return temp


def _write_private(path: Path, data: Any) -> None:
    os.replace(_private_temp(path, data), path)


def shared_ops_password() -> str:
    """Kept outside any one copy, so that two copies never reset each other's password."""
    path = ROOT / "var" / "ops.json"
    if not path.exists():
        temp = _private_temp(path, {"password": secrets.token_urlsafe(32)})
        with contextlib.suppress(FileExistsError):
            os.link(temp, path)  # unlike a rename, never replaces what another copy just made
        temp.unlink()
    _restrict(path)  # one written by an earlier version may still be open to others
    return str(json.loads(path.read_text("utf-8"))["password"])


def _spender_password(owner_password: str) -> str:
    """Derived, so copies agree without storing more; it does not reveal the owner's."""
    return hmac.new(owner_password.encode(), b"spend", hashlib.sha256).hexdigest()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _holder(port: int) -> str:
    """Who listens on the port, as far as the system will say."""
    try:
        if sys.platform != "win32":
            return ""
        for line in _system_tool("netstat", "-ano", "-p", "tcp").splitlines():
            cells = line.split()
            # A listener has no far end. The state column is translated on some systems.
            if len(cells) == 5 and cells[1].endswith(f":{port}") and cells[2] == "0.0.0.0:0":
                pid = cells[4]
                found = _system_tool("tasklist", "/fi", f"PID eq {pid}", "/fo", "csv", "/nh")
                name = next(csv.reader(found.strip().splitlines()), ["a process"])[0]
                return f" by {name} (pid {pid})"
    except (StackError, OSError, subprocess.TimeoutExpired):
        pass  # naming it is a courtesy; the refusal stands without it
    return ""


def _require_free(name: str, port: int) -> None:
    # Otherwise the health check would be answered by somebody else's process.
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError as error:
            hint = "; stop it or pass --web-port" if name == "web" else ""
            message = f"port {port} for {name} is already in use{_holder(port)}{hint}"
            raise StackError(message) from error


def _admin(admin_url: str) -> psycopg.Connection[db.Row]:
    return psycopg.connect(admin_url, autocommit=True, row_factory=dict_row)


def _comment(admin: psycopg.Connection[db.Row], name: str) -> db.Row | None:
    return admin.execute(
        "SELECT shobj_description(oid, 'pg_database') AS comment FROM pg_database"
        " WHERE datname = %s",
        (name,),
    ).fetchone()


def _ensure_role(admin: psycopg.Connection[db.Row], name: str, password: str) -> None:
    exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
    verb = sql.SQL("ALTER" if exists else "CREATE")
    admin.execute(
        sql.SQL(
            "{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}"
        ).format(verb, sql.Identifier(name), sql.Literal(password))
    )


def _allow_spending(admin_url: str, owner_url: str, spender_url: str) -> None:
    """The role the parts spend with: it adds and closes lines, and cannot delete one."""
    spender = conninfo_to_dict(spender_url)
    name, database = str(spender["user"]), str(spender["dbname"])
    with _admin(admin_url) as admin:
        _ensure_role(admin, name, str(spender["password"]))
        admin.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(database), sql.Identifier(name)
            )
        )
    with psycopg.connect(owner_url) as conn:
        conn.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE ON ledger TO {}").format(sql.Identifier(name))
        )


def shared_ledger_url(admin_url: str = ADMIN_URL) -> str:
    """The shared ledger for a script that spends, made here if no stack has run yet."""
    password = shared_ops_password()
    ensure_database(admin_url, OPS, password)
    server = conninfo_to_dict(admin_url)
    address = f"{server.get('host', '127.0.0.1')}:{server.get('port', '5432')}/{OPS}"
    owner = f"postgresql://{OPS}:{password}@{address}"
    spender = f"postgresql://{OPS}_spend:{_spender_password(password)}@{address}"
    with psycopg.connect(owner, row_factory=dict_row) as conn:
        db.migrate(conn, ROOT / "src" / "theworker" / "sarvam" / "schema.sql")
    _allow_spending(admin_url, owner, spender)
    return spender


def ensure_database(admin_url: str, name: str, password: str) -> None:
    """A database and a role of the same name that only that role may connect to."""
    ident = sql.Identifier(name)
    with _admin(admin_url) as admin:
        found = _comment(admin, name)
        if found is not None and found["comment"] != _OWNED:
            raise StackError(f"database {name} exists and was not created by this stack")
        _ensure_role(admin, name, password)
        if found is None:
            admin.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(ident, ident))
            admin.execute(
                sql.SQL("COMMENT ON DATABASE {} IS {}").format(ident, sql.Literal(_OWNED))
            )
        admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
        admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(ident, ident))


def drop_database(admin_url: str, name: str) -> None:
    ident = sql.Identifier(name)
    with _admin(admin_url) as admin:
        found = _comment(admin, name)
        if found is None or found["comment"] != _OWNED:
            return
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(ident))
        admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(ident))
        spender = sql.Identifier(f"{name}_spend")
        admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(spender))


def _installed(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        return False


def _default_brain() -> str:
    # Asked of the Sarvam settings, which know where a key may come from.
    return "sarvam" if SarvamSettings().key() else "rules"


def agent_is_built() -> bool:
    return _installed("theworker.agent.api") and _installed("theworker.agent.worker")


def web_is_built() -> bool:
    web = ROOT / "web"
    return (web / "package.json").exists() and any(
        (web / d).is_dir() for d in ("app", "src/app", "pages")
    )


# --- the stack ---------------------------------------------------------------------------


class Stack:
    """Databases, keys, tokens and processes for one copy of the local parts.

    `parts` picks from office, asha, ravi, meena and web; the default is all that are built.
    `ports` overrides the ports by part name; a private copy otherwise takes free ones.
    A private copy drops its databases when it exits unless `keep` is set.
    """

    def __init__(
        self,
        *,
        prefix: str = "",
        ports: Mapping[str, int] | None = None,
        parts: Sequence[str] | None = None,
        web: bool = True,
        var_dir: Path | None = None,
        brain: str | None = None,
        lab: bool = True,
        keep: bool | None = None,
        admin_url: str | None = None,
        ops_database_url: str | None = None,
    ) -> None:
        if prefix and not _PREFIX.match(prefix):
            raise ValueError("prefix: lowercase letters, digits and _, starting with a letter")
        self.prefix = prefix
        self.var = var_dir or (ROOT / "var" / "copies" / prefix if prefix else ROOT / "var")
        self.admin_url = admin_url or os.environ.get("TW_ADMIN_URL", ADMIN_URL)
        self.lab = lab
        self.keep = keep if keep is not None else not prefix
        # A private copy never spends money unless it is told to.
        self.brain = brain or (
            "rules" if prefix else os.environ.get("TW_BRAIN") or _default_brain()
        )
        self._ops_url = ops_database_url
        self._requested_ports = dict(ports or {})
        if parts is None:
            parts = ["office"]
            if agent_is_built():
                parts += CITIZENS
            if web and web_is_built():
                parts.append("web")
        if unknown := set(parts) - set(PORTS):
            raise ValueError(f"unknown parts: {sorted(unknown)}")
        self.parts = tuple(parts)
        self.config: dict[str, Any] = {}
        self._children: dict[str, _Child] = {}
        self._lock = threading.RLock()
        self._stopping = threading.Event()
        self._watcher: threading.Thread | None = None

    # --- public ----------------------------------------------------------------------------

    @property
    def local_file(self) -> Path:
        return self.var / "local.json"

    def url(self, part: str) -> str:
        return f"http://127.0.0.1:{self._port_of[part]}"

    def pid(self, process: str) -> int:
        """Of the process we started. On Windows a venv starts Python as its child."""
        tree = self._children[process].tree
        assert tree is not None  # noqa: S101
        return tree.proc.pid

    def restarts(self, process: str) -> int:
        return self._children[process].restarts

    def processes(self) -> list[str]:
        return list(self._children)

    def kill(self, process: str) -> None:
        """End a process tree the hard way. The supervisor will start it again."""
        with self._lock:
            tree = self._children[process].tree
            if tree is not None:
                tree.kill()

    def setup(self) -> None:
        """Roles, databases, keys, tokens and schemas. Safe to run again."""
        self._configure()
        for base, url in self._databases().items():
            name = conninfo_to_dict(url)["dbname"]
            ensure_database(self.admin_url, str(name), str(conninfo_to_dict(url)["password"]))
            schema = ROOT / "src" / "theworker" / _schema_part(base) / "schema.sql"
            if schema.exists():
                with psycopg.connect(url, row_factory=dict_row) as conn:
                    db.migrate(conn, schema)
            if base == "ops":
                _allow_spending(self.admin_url, url, self.config["ops_database_url"])

    def start(self, timeout: float = 90.0) -> None:
        for part in self.parts:
            fixed = self._requested_ports.get(part, 0 if self.prefix else PORTS[part])
            if fixed:
                _require_free(part, fixed)
        try:
            self.setup()
            self._stopping.clear()
            self._children = {c.name: c for c in self._plan()}
            for child in self._children.values():
                child.start()
            self._await_health(timeout)
            self._watcher = threading.Thread(target=self._supervise, daemon=True)
            self._watcher.start()
        except BaseException:
            self.stop()
            raise

    def stop(self, grace: float = 8.0) -> None:
        self._stopping.set()
        if self._watcher is not None:
            self._watcher.join(10)
            self._watcher = None
        with self._lock:
            trees = [c.tree for c in self._children.values() if c.tree is not None]
            for tree in trees:
                tree.interrupt()
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline and any(t.proc.poll() is None for t in trees):
                time.sleep(0.05)
            for tree in trees:
                tree.kill()

    def drop(self) -> None:
        """Delete this copy's databases, roles, keys and logs. The shared ledger stays."""
        if not self.local_file.exists():
            return
        self.config = json.loads(self.local_file.read_text("utf-8"))
        for url in self.config["databases"].values():
            name = str(conninfo_to_dict(url)["dbname"])
            if name != OPS:
                drop_database(self.admin_url, name)
        self.local_file.unlink()
        shutil.rmtree(self.var / "log", ignore_errors=True)
        if self.prefix:
            for left in ("stack.pid", "stack.stop"):  # from a supervisor that was killed
                (self.var / left).unlink(missing_ok=True)
            with contextlib.suppress(OSError):  # only if nothing else was put there
                self.var.rmdir()

    def __enter__(self) -> Stack:
        try:
            self.start()
        except BaseException:
            if not self.keep:
                self.drop()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()
        if not self.keep:
            self.drop()

    # --- configuration ---------------------------------------------------------------------

    def _configure(self) -> None:
        """Keys, tokens and passwords are made once and kept; ports and URLs follow this run."""
        old: dict[str, Any] = {}
        if self.local_file.exists():
            old = json.loads(self.local_file.read_text("utf-8"))
        ports: dict[str, int] = {}
        for part in PORTS:
            if part in self._requested_ports:
                ports[part] = self._requested_ports[part] or _free_port()
            else:
                ports[part] = _free_port() if self.prefix else PORTS[part]
        self._port_of = ports

        secrets_ = old.get("secrets", {})

        def secret(name: str, make: Callable[[], str] = lambda: secrets.token_urlsafe(32)) -> str:
            if name not in secrets_:
                secrets_[name] = make()
            return str(secrets_[name])

        def signing_key(name: str) -> Keypair:
            return Keypair.from_secret(secret(name, lambda: Keypair.generate().secret()))

        server = conninfo_to_dict(self.admin_url)
        host, port = server.get("host", "127.0.0.1"), server.get("port", "5432")

        def database_url(base: str) -> str:
            name = f"{self.prefix}_{base}" if self.prefix else base
            return f"postgresql://{name}:{secret('db_' + base)}@{host}:{port}/{name}"

        databases = {"office": database_url("office")}
        databases |= {f"agent_{c}": database_url(f"agent_{c}") for c in CITIZENS}
        # One ledger caps all spending, so only a copy that cannot spend gets its own.
        # `databases` holds the owner of each, for setup; the parts are handed the spender's URL.
        ops_url = self._ops_url
        if ops_url is None:
            if self.prefix and self.brain != "sarvam":
                databases["ops"] = database_url("ops")
                name, password = f"{self.prefix}_ops", secret("db_ops_spend")
            else:
                owner = shared_ops_password()
                databases["ops"] = f"postgresql://{OPS}:{owner}@{host}:{port}/{OPS}"
                name, password = OPS, _spender_password(owner)
            ops_url = f"postgresql://{name}_spend:{password}@{host}:{port}/{name}"

        office_key = signing_key("office_key")
        agents = {
            c: {
                "url": self.url(c),
                "database_url": databases[f"agent_{c}"],
                "owner_token": secret(f"owner_{c}"),
                "office_token": secret(f"office_{c}"),
                "signing_secret": secret(f"key_{c}", lambda: Keypair.generate().secret()),
                "public_key": signing_key(f"key_{c}").public_key,
            }
            for c in CITIZENS
        }
        self.config = {
            "simulated": True,
            "office": {
                "url": self.url("office"),
                "database_url": databases["office"],
                "public_key": office_key.public_key,
                "secret_key": office_key.secret(),
                "tokens": {
                    "officer": secret("officer"),
                    "clerk": secret("clerk"),
                    "agents": {c: agents[c]["office_token"] for c in CITIZENS},
                },
            },
            "agents": agents,
            "web": {"url": self.url("web")},
            "ops_database_url": ops_url,
            "databases": databases,
            "secrets": secrets_,
        }
        _write_private(self.local_file, self.config)

    def _databases(self) -> dict[str, str]:
        return dict(self.config["databases"])

    # --- processes ---------------------------------------------------------------------------

    def _env(self, role: str, **extra: str) -> dict[str, str]:
        """An agent is told only its own secrets; the office and web also read `TW_LOCAL`."""
        env = {
            k: v for k, v in os.environ.items() if not k.startswith("TW_") and k != "SARVAM_API_KEY"
        }
        env |= {
            "TW_ROLE": role,
            "PYTHONUTF8": "1",
            "PYTHONUNBUFFERED": "1",
        }
        if self.lab:
            env["TW_LAB"] = "1"
        return env | extra

    def _plan(self) -> list[_Child]:
        logs = self.var / "log"
        office = self.config["office"]
        agents = self.config["agents"]
        children: list[_Child] = []

        def uvicorn(target: str, part: str) -> list[str]:
            return [
                sys.executable,
                *("-m", "uvicorn", target, "--factory"),
                *("--host", "127.0.0.1", "--port", str(self._port_of[part])),
            ]

        if "office" in self.parts:
            env = self._env(
                "office",
                TW_LOCAL=str(self.local_file),
                TW_DATABASE_URL=office["database_url"],
                TW_PORT=str(self._port_of["office"]),
            )
            children.append(
                _Child(
                    "office",
                    uvicorn("theworker.office.app:app_from_env", "office"),
                    env,
                    logs / "office.log",
                    self._office_healthy,
                )
            )
        for c in CITIZENS:
            if c not in self.parts:
                continue
            me = agents[c]
            peers = {
                p: {"url": agents[p]["url"], "public_key": agents[p]["public_key"]}
                for p in CITIZENS
                if p != c
            }
            shared = {
                "TW_CITIZEN": c,
                "TW_DATABASE_URL": me["database_url"],
                "TW_PORT": str(self._port_of[c]),
                "TW_BRAIN": self.brain,
                "TW_OWNER_TOKEN": me["owner_token"],
                "TW_SIGNING_SECRET": me["signing_secret"],
                "TW_OFFICE_URL": office["url"],
                "TW_OFFICE_TOKEN": me["office_token"],
                "TW_OFFICE_PUBLIC_KEY": office["public_key"],
                "TW_PEERS": json.dumps(peers),
                "TW_OPS_DATABASE_URL": self.config["ops_database_url"],
            }
            if flag := os.environ.get("TW_MANAGED_AGENTS"):  # off unless asked for
                shared["TW_MANAGED_AGENTS"] = flag
            if self.brain == "sarvam" and (key := os.environ.get("SARVAM_API_KEY")):
                shared["SARVAM_API_KEY"] = key
            children.append(
                _Child(
                    c,
                    uvicorn("theworker.agent.api:app_from_env", c),
                    self._env("api", **shared),
                    logs / f"{c}.log",
                    _responds(self.url(c) + "/public/profile"),
                )
            )
            children.append(
                _Child(
                    f"{c}-worker",
                    [sys.executable, "-m", "theworker.agent.worker"],
                    self._env("worker", **shared),
                    logs / f"{c}-worker.log",
                )
            )
        if "web" in self.parts:
            children.append(self._web(logs / "web.log"))
        return children

    def _web(self, log: Path) -> _Child:
        node = shutil.which("node")
        next_js = ROOT / "web" / "node_modules" / "next" / "dist" / "bin" / "next"
        if node is None or not next_js.exists():
            raise StackError("the web app needs node and `pnpm install` in web/")
        # The package scripts fix the port, so Next is started directly.
        argv = [node, str(next_js), "dev", str(ROOT / "web")]
        argv += ["-H", "127.0.0.1", "-p", str(self._port_of["web"])]
        local = str(self.local_file)
        env = self._env("web", TW_LOCAL=local, TW_PORT=str(self._port_of["web"]))
        return _Child("web", argv, env, log, _responds(self.url("web")))

    def _office_healthy(self) -> bool:
        info = httpx.get(self.url("office") + "/public/info", timeout=2).json()
        return bool(info["public_key"] == self.config["office"]["public_key"])

    # --- health and supervision --------------------------------------------------------------

    def _await_health(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        waiting = list(self._children.values())
        while waiting:
            for child in list(waiting):
                if not child.running():
                    raise StackError(f"{child.name} stopped while starting:\n{child.tail()}")
                ok = False
                if child.healthy is None:
                    # A worker has no port; surviving its first seconds is the sign of life.
                    ok = time.monotonic() - child.started > 2
                else:
                    with contextlib.suppress(httpx.HTTPError, ValueError, KeyError):
                        ok = child.healthy()
                if ok:
                    waiting.remove(child)
            if waiting:
                if time.monotonic() > deadline:
                    names = ", ".join(c.name for c in waiting)
                    raise StackError(f"not healthy after {timeout:.0f}s: {names}")
                time.sleep(0.1)

    def _supervise(self) -> None:
        while not self._stopping.wait(0.1):
            with self._lock:
                for child in self._children.values():
                    if child.running() or self._stopping.is_set():
                        continue
                    now = time.monotonic()
                    if child.tree is not None:
                        code = child.tree.proc.returncode
                        child.tree.kill()  # anything it left behind
                        child.tree = None
                        # Back off only when it keeps dying young.
                        quick = now - child.started < 5
                        child.due = now + (
                            min(2.0 ** min(child.restarts, 5) / 4, 8) if quick else 0
                        )
                        print(f"{child.name} exited with {code}; restarting", flush=True)
                    if now >= child.due:
                        child.restarts += 1
                        try:
                            child.start()
                        except (OSError, StackError) as error:
                            child.due = now + 5
                            print(f"could not restart {child.name}: {error}", flush=True)


def _schema_part(base: str) -> str:
    return {"office": "office", "ops": "sarvam"}.get(base, "agent")


def _responds(url: str) -> Callable[[], bool]:
    return lambda: httpx.get(url, timeout=30).status_code < 500


# --- command line ------------------------------------------------------------------------

_STALE = 5.0


def _running(var: Path) -> int | None:
    """The supervisor's pid, if its heartbeat is fresh."""
    beat = var / "stack.pid"
    try:
        if time.time() - beat.stat().st_mtime > _STALE:
            return None
        return int(beat.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def up(stack: Stack) -> None:
    if _running(stack.var):
        raise StackError("already running; use `down` first")
    stack.var.mkdir(parents=True, exist_ok=True)
    beat, stop = stack.var / "stack.pid", stack.var / "stack.stop"
    stop.unlink(missing_ok=True)
    wanted = threading.Event()
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if number := getattr(signal, name, None):
            signal.signal(number, lambda *_: wanted.set())
    beat.write_text(str(os.getpid()), "utf-8")
    pulse = threading.Event()

    def keep_beating() -> None:
        while not pulse.wait(0.5):
            with contextlib.suppress(OSError):
                os.utime(beat)

    threading.Thread(target=keep_beating, daemon=True).start()
    try:
        stack.start()
        print("ready (simulated):", flush=True)
        for part in stack.parts:
            print(f"  {part}: {stack.url(part)}", flush=True)
        print(f"  tokens and keys: {stack.local_file}", flush=True)
        while not wanted.is_set() and not stop.exists():
            wanted.wait(0.3)
    finally:
        stack.stop()
        pulse.set()
        beat.unlink(missing_ok=True)
        stop.unlink(missing_ok=True)


def down(var: Path) -> None:
    pid = _running(var)
    if pid is None:
        print("not running")
        (var / "stack.pid").unlink(missing_ok=True)
        return
    (var / "stack.stop").write_text("stop", "utf-8")
    deadline = time.monotonic() + 30
    while (var / "stack.pid").exists() and time.monotonic() < deadline:
        time.sleep(0.2)
    if _running(var) == pid:
        os.kill(pid, signal.SIGTERM)  # its job objects take the children with it
    print("stopped")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m theworker.stack")
    parser.add_argument("command", choices=("up", "down", "reset"))
    parser.add_argument("--no-web", action="store_true")
    parser.add_argument("--prefix", default="", help="name a private copy")
    parser.add_argument("--web-port", type=int, help=f"default {PORTS['web']}")
    args = parser.parse_args(argv)
    if args.web_port is not None and not 0 < args.web_port < 65536:
        parser.error("--web-port must be between 1 and 65535")
    ports = {} if args.web_port is None else {"web": args.web_port}
    try:
        stack = Stack(prefix=args.prefix, web=not args.no_web, keep=True, ports=ports)
        if args.command == "up":
            up(stack)
        else:
            down(stack.var)
            if args.command == "reset":
                stack.drop()
                print("reset: databases, keys, tokens and logs removed")
    except (StackError, psycopg.OperationalError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
