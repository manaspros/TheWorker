"""Reads what a person was given to add a service: an address, JSON, TOML, or a command line.

Only text is read. Nothing is started and nobody is contacted. The result has two halves: the
`Candidate`s, which may be shown, and the values that may be secrets, by name. Those stay on this
side: the page gets the names, and sends the same text again when the person has said yes.

The text can come from anybody, so reading it must take linear time. A pattern may not start at
many places and look at the same characters again from each.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import tomllib
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from itertools import pairwise
from typing import Any, Literal
from urllib.parse import parse_qsl, quote, urlsplit, urlunsplit

from ..engines.redact import HIDDEN, Redactor
from ..store.db import canonical
from . import forms, packages
from .forms import SECRET_NAME
from .model import Refused
from .shown import shown_line, shown_text

LONGEST = 100_000
LONGEST_ON_A_SERVER = 10_000  # there others wait meanwhile
MOST = 100
MOST_WORDS = 200
MOST_CHARS = 20_000  # of one command
_LONGEST_S = 5.0
_MOST_PARTS = 100  # of the path of an address
_until: ContextVar[float] = ContextVar("until", default=float("inf"))
_PLACE = re.compile(r"\$\{([^${}]+)\}")
# What stands where a value should be: <your key>, YOUR_API_KEY, xxx, ..., ${input:x}
_NO_VALUE = re.compile(
    r"\s*|<[^<>]*>|\[[^\[\]]*\]|\.{3,}|x{3,}|\*{3,}|your[-_ ].*|.*[-_]here|replace[-_ ].*|changeme"
    r"|\$\{?[\w:.-]+\}?|\{\{?[\w :.-]+\}\}?|%\w+%",
    re.IGNORECASE,
)
_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,28}[a-z0-9])?")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_RUNNERS = {
    *("npx", "npm", "pnpm", "pnpx", "yarn", "bunx", "bun", "deno", "node", "uvx", "uv", "pipx"),
    *("python", "python3", "py", "docker", "podman", "java", "dotnet", "ruby", "go", "cmd"),
    *("claude", "codex", "code", "sh", "bash", "pwsh", "powershell", "cargo", "php"),
}
_PROGRAM_FILE = re.compile(r"\.(exe|cmd|bat|js|mjs|cjs|ts|py|jar|sh|rb|ps1)$", re.IGNORECASE)


@dataclass(frozen=True)
class Variable:
    name: str
    given: bool  # a value came with it, and is kept with the person's yes
    about: str = ""


@dataclass(frozen=True)
class Candidate:
    """A service that can be added. Nothing in here is a value that may be a secret."""

    kind: Literal["remote", "program"]
    name: str  # a proposal for the connection's name
    source: str  # who says this: the pasted text, the registry, or another program's settings
    title: str = ""
    url: str | None = None  # remote; {key} stands where its key goes
    key_in: str | None = None  # remote: bearer, header:<Name> or address; None without a key
    command: tuple[str, ...] = ()  # program, as it was written; ${NAME} stands for a value
    line: str = ""  # the same to look at: complete, and nothing in it hides or draws lines
    folder: str | None = None
    variables: tuple[Variable, ...] = ()  # what the program or the address needs
    asks: tuple[str, ...] = ()  # to be filled in before it can be added; not secret
    package: str | None = None
    version: str | None = None
    exact: bool = True  # False: tomorrow it could be another program
    proved: str | None = None  # what the registry checked about its maker
    notes: tuple[str, ...] = ()
    problem: str | None = None  # why it cannot be added as it is

    @property
    def mark(self) -> str:
        """Names exactly what a person was shown, so that nothing else is added in its place."""
        return hashlib.sha256(canonical(asdict(self)).encode()).hexdigest()[:24]


@dataclass(frozen=True)
class Item:
    candidate: Candidate
    values: Mapping[str, str] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class Reading:
    items: tuple[Item, ...] = ()
    search: str | None = None  # it looks like a name: look it up
    unread: tuple[str, ...] = ()  # what was not understood, in sentences

    @property
    def candidates(self) -> tuple[Candidate, ...]:
        return tuple(item.candidate for item in self.items)


def read(text: str, *, longest: int = LONGEST) -> Reading:
    if len(text) > longest:
        raise Refused("That is too long. Paste only the part about the service.")
    before = _until.set(time.monotonic() + _LONGEST_S)
    try:
        return _read_all(text)
    finally:
        _until.reset(before)  # what comes after may take longer, such as an installation


def _read_all(text: str) -> Reading:
    text = whole(text)
    text = "\n".join(
        line
        for line in text.replace("\r\n", "\n").split("\n")
        if not line.strip().startswith("```")
    ).strip()
    if not text:
        return Reading(unread=("Type a name, or paste what you were given.",))
    try:
        found = _read(text)
    except _Unread as error:
        return Reading(unread=(str(error),))
    if len(found.items) > MOST:
        raise Refused(f"That has more than {MOST} services. Paste fewer at a time.")
    return found


def whole(value: Any) -> Any:
    """The same without halves of characters, which JSON can hold and nothing can store or send."""
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode()
    if isinstance(value, dict):
        return {whole(k): whole(v) for k, v in value.items()}
    return [whole(v) for v in value] if isinstance(value, list) else value


def _in_time() -> None:
    if time.monotonic() > _until.get():
        raise Refused("Reading this takes too long. Paste only the part about the service.")


class _Unread(Exception):
    """A sentence for the person. It never quotes the text, which may hold a key."""


def _read(text: str) -> Reading:
    if re.match(r"\[\s*[\w.\"-]*mcp_servers", text) or "\n[mcp_servers." in text:
        try:
            return from_settings(tomllib.loads(text), "pasted text")
        except tomllib.TOMLDecodeError as error:
            raise _Unread(f"This TOML is broken at {_line(error)}. Copy it again.") from None
        except (RecursionError, ValueError):
            raise _Unread("This TOML has something in it that cannot be read.") from None
    at = _json_start(text)
    if at is not None:
        return from_settings(_json(text[at:]), "pasted text")
    lines = [
        re.sub(r"^(\$|>|PS [^>]*>)\s+", "", line.strip())
        for line in _joined(text)
        if line.strip() and not line.strip().startswith("#")
    ]
    items: list[Item] = []
    unread: list[str] = []
    if len(lines) == 1 and (words := _as_name(lines[0])):
        return Reading(search=words)
    for number, line in enumerate(lines, 1):
        try:
            items.append(_line_of(line))
        except _Unread as error:
            unread.append(f"Line {number}: {error}" if len(lines) > 1 else str(error))
    if not items and len(unread) > 3:
        raise _Unread(
            "No service was found in this. Paste an https address, the JSON, or the command."
        )
    return Reading(tuple(items), unread=tuple(unread[:20]))


def _joined(text: str) -> Iterator[str]:
    r"""Lines, where one that ends in \\, ^ or ` goes on in the next."""
    before: list[str] = []
    for line in text.split("\n"):
        stripped = line.rstrip(" \t")
        if stripped.endswith(("\\", "^", "`")):
            before.append(stripped[:-1].rstrip(" \t"))
        else:
            yield " ".join([*before, line])
            before = []
    if before:
        yield " ".join(before)


def _line(error: Exception) -> str:
    found = re.search(r"line (\d+)", str(error))
    return f"line {found[1]}" if found else "its end"


# --- JSON and TOML --------------------------------------------------------------------------------


def _json_start(text: str) -> int | None:
    if text[0] in "{[":
        return 0
    if re.match(r'"[^"\n]+"\s*:\s*\{', text):
        return 0  # the inside of a JSON file, without the braces around it
    if re.match(r"(claude|codex)\s", text):
        return None
    found = re.search(r'\{\s*"', text)
    return found.start() if found and "\n" in text[: found.start()] else None


def _json(text: str) -> Any:
    plain = _without_comments(text)
    if plain.startswith('"'):
        plain = "{" + plain.rstrip().rstrip(",") + "}"
    try:
        value, _ = json.JSONDecoder().raw_decode(plain)
    except json.JSONDecodeError as error:
        if error.pos >= len(plain.rstrip()) or "Unterminated" in error.msg:
            raise _Unread("This JSON stops in the middle. Copy it to the last } again.") from None
        raise _Unread(f"This JSON is broken at line {error.lineno}. Copy it again.") from None
    except (RecursionError, ValueError):  # such as a number with thousands of digits
        raise _Unread("This JSON has something in it that cannot be read.") from None
    return whole(value)


_JSON_PART = re.compile(r'"|//[^\n]*+|/\*|,')
_JSON_STRING = re.compile(r'"(?:[^"\\\n]++|\\.)*+"', re.DOTALL)


def _without_comments(text: str) -> str:
    """As VS Code and others allow: `//` and `/* */` comments, and a comma too many."""
    out: list[str] = []
    at = 0
    comma = -1  # where in `out` a comma stands that nothing has followed yet
    while found := _JSON_PART.search(text, at):
        _keep_text(out, text[at : found.start()], comma)
        if text[at : found.start()].strip():
            comma = -1
        part, at = found.group(), found.end()
        if part == ",":
            comma = len(out)
        elif part == "/*":
            end = text.find("*/", at)
            if end < 0:
                at = found.start()
                break
            part, at = " ", end + 2
        elif part.startswith("//"):
            part = " "
        else:
            whole_string = _JSON_STRING.match(text, found.start())
            if whole_string is None:  # it is broken from here on, and the reader says where
                at = found.start()
                break
            comma, part, at = -1, whole_string.group(), whole_string.end()
        out.append(part)
    _keep_text(out, text[at:], comma)
    return "".join(out)


def _keep_text(out: list[str], between: str, comma: int) -> None:
    if comma >= 0 and between.lstrip().startswith(("}", "]")):
        out[comma] = ""
    out.append(between)


def from_settings(value: Any, source: str) -> Reading:
    """The tables of services in the settings of the known programs, or one service alone."""
    if not isinstance(value, dict):
        raise _Unread("This is JSON, but no service is described in it.")
    if "server" in value and isinstance(value["server"], dict):
        value = value["server"]  # an entry of the registry
    if ("packages" in value or "remotes" in value) and "name" in value:
        return Reading(tuple(from_registry(value, source)))
    tables = [
        value.get("mcpServers"),
        value.get("servers"),
        value.get("mcp_servers"),
        value["mcp"].get("servers", value["mcp"]) if isinstance(value.get("mcp"), dict) else None,
    ]
    found = next((t for t in tables if isinstance(t, dict)), None)
    if found is None:
        if _describes(value):
            found = {"": value}
        elif value and all(isinstance(v, dict) and _describes(v) for v in value.values()):
            found = value
        else:
            raise _Unread(
                "This is JSON, but no service is described in it. It should have mcpServers, or a"
                " command or url."
            )
    items, unread = [], []
    for name, entry in found.items():
        try:
            items.append(_entry(str(name), entry, source))
        except _Unread as error:
            unread.append(f"{Redactor().text(str(name))[:60]}: {error}" if name else str(error))
    if not items and not unread:
        unread.append("The list of services in this is empty.")
    return Reading(tuple(items), unread=tuple(unread))


def _describes(value: Mapping[str, Any]) -> bool:
    return any(
        isinstance(value.get(k), str) for k in ("command", "url", "serverUrl", "httpUrl")
    ) or (isinstance(value.get("command"), list))


def _entry(name: str, entry: Any, source: str) -> Item:
    _in_time()
    if not isinstance(entry, dict):
        raise _Unread("this service is not described in a way that is known here.")
    url = next(
        (entry[k] for k in ("url", "serverUrl", "httpUrl") if isinstance(entry.get(k), str)), None
    )
    if url is not None:
        headers = _texts(entry.get("headers") or entry.get("http_headers") or {}, "headers")
        if variable := entry.get("bearer_token_env_var"):
            headers["Authorization"] = f"Bearer ${{{variable}}}"
        return _remote(name, url, headers, str(entry.get("type") or ""), source)
    command = entry.get("command")
    words = command if isinstance(command, list) else [command, *(entry.get("args") or [])]
    if not words or not all(isinstance(w, str | int | float) for w in words) or not words[0]:
        raise _Unread("it has no command and no url that can be read.")
    env = _texts(entry.get("env") or entry.get("environment") or {}, "env")
    folder = entry.get("cwd")
    return _program(
        name, [str(w) for w in words], env, folder if isinstance(folder, str) else None, source
    )


def _texts(value: Any, what: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise _Unread(f"its {what} is not a list of names and values.")
    return {str(k): "" if v is None else str(v) for k, v in value.items()}


# --- Lines ----------------------------------------------------------------------------------------


def _as_name(line: str) -> str | None:
    words = line.split()
    plain = re.fullmatch(r"[\w .&+'/@-]+", line) and len(line) <= 80 and len(words) <= 6
    if not plain or words[0].lower() in _RUNNERS or _PROGRAM_FILE.search(words[0]):
        return None
    if any(w.startswith("-") and len(w) > 1 for w in words) or not re.match(r"[@A-Za-z0-9]", line):
        return None
    host = re.fullmatch(r"[\w-]+(\.[\w-]+)+/\S*|[\w-]+(\.[\w-]+){2,}", line)
    return None if host else line


def _line_of(line: str) -> Item:
    _in_time()
    if re.match(r"https?://\S+$", line, re.IGNORECASE):
        return _remote("", line, {}, "", "pasted text")
    if re.fullmatch(r"[\w-]+(\.[\w-]+)+(:\d+)?(/\S*)?", line) and not _PROGRAM_FILE.search(line):
        return _remote("", f"https://{line}", {}, "", "pasted text")
    words = _split(line)
    env: dict[str, str] = {}
    while words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0], re.DOTALL):
        name, _, value = words.pop(0).partition("=")
        env[name] = value
    if not words:
        raise _Unread("there is no command in this.")
    head = [packages.plain(words[0]), *words[1:3]]
    if head[0] in ("claude", "codex") and head[1:2] == ["mcp"]:
        if head[2:3] == ["add-json"]:
            return _add_json(words[3:])
        if head[2:3] != ["add"]:
            raise _Unread(f"only `{head[0]} mcp add` says which service to add.")
        return _mcp_add(words[3:], env)
    if "://" in line and not env and len(words) > 1 and head[0] not in _RUNNERS:
        raise _Unread("this has an address with other words around it. Paste only the address.")
    if (
        head[0] not in _RUNNERS
        and not re.search(r"[\\/]", words[0])
        and not _PROGRAM_FILE.search(words[0])
    ):
        raise _Unread(
            "this is not an address, JSON or a command that is known here. For a program, give its"
            " full path."
        )
    return _program("", words, env, None, "pasted text")


def _split(line: str) -> list[str]:
    """Words as a shell would see them. A backslash stays, because Windows paths have them, unless
    it stands before a quote."""
    words: list[str] = []
    word, quote_, open_ = "", "", False
    at = 0
    while at < len(line):
        char = line[at]
        if char == "\\" and line[at + 1 : at + 2] in ('"', "'") and quote_ != "'":
            word, open_ = word + line[at + 1], True
            at += 1
        elif quote_:
            if char == quote_:
                quote_ = ""
            else:
                word += char
        elif char in "\"'":
            quote_, open_ = char, True
        elif char.isspace():
            if word or open_:
                words.append(word)
            word, open_ = "", False
        elif char in "|;<>&" and not word:
            raise _Unread(
                "this is more than one command. Paste only the one that starts the service."
            )
        else:
            word += char
        at += 1
    if quote_:
        raise _Unread("a quotation mark is not closed. Copy the whole line again.")
    return [*words, word] if word or open_ else words


def _mcp_add(words: list[str], env: dict[str, str]) -> Item:
    """`claude mcp add` and `codex mcp add`. What stands after `--` is the command."""
    before, after = words, None
    if "--" in words:
        cut = words.index("--")
        before, after = words[:cut], words[cut + 1 :]
    headers: dict[str, str] = {}
    transport, url, plain = "", None, list[str]()
    at = 0
    while at < len(before):
        word = before[at]
        at += 1
        option, equals, value = word.partition("=") if word.startswith("--") else (word, "", "")
        own = len(plain) >= 2 and not _is_url(plain[1])  # options of the program itself
        if not word.startswith("-") or own:
            plain.append(word)
            continue
        if option in ("--client-secret", "--no-browser"):
            continue
        if not equals:
            if at == len(before):
                raise _Unread(f"after {option} something is missing.")
            value = before[at]
            at += 1
        if option in ("-t", "--transport", "--type"):
            transport = value
        elif option in ("-e", "--env"):
            pairs = [value]
            while at < len(before) and re.match(r"[A-Za-z_]\w*=", before[at]):
                pairs.append(before[at])
                at += 1
            for pair in pairs:
                name, _, given = pair.partition("=")
                env[name] = given
        elif option in ("-H", "--header"):
            name, colon, given = value.partition(":")
            if not colon:
                raise _Unread("a header needs a name and a value, with : between them.")
            headers[name.strip()] = given.strip()
        elif option == "--url":
            url = value
        elif option == "--bearer-token-env-var":
            headers["Authorization"] = f"Bearer ${{{value}}}"
        elif option not in ("-s", "--scope", "--client-id", "--callback-port"):
            said = option if re.fullmatch(r"--?[a-z-]{1,30}", option) else "in it"
            raise _Unread(f"the option {said} is not known here.")
    if not plain:
        raise _Unread("the name of the service is missing after `mcp add`.")
    name, *rest = plain
    rest += after or []
    if url is None and len(rest) == 1 and re.match(r"https?://", rest[0]):
        url = rest[0]
    if url is not None:
        return _remote(name, url, headers, transport, "pasted text")
    if not rest:
        raise _Unread("after the name there should be an address or a command.")
    return _program(name, rest, env, None, "pasted text")


def _add_json(words: list[str]) -> Item:
    plain = [w for w in words if not w.startswith("-") or w.lstrip().startswith("{")]
    at = next((n for n, w in enumerate(plain) if w.lstrip().startswith("{")), None)
    if not at:
        raise _Unread("after the name there should be JSON in quotation marks.")
    return _entry(plain[0], _json(plain[at]), "pasted text")


# --- The two kinds --------------------------------------------------------------------------------


# Words that many programs take as a setting, and that no person has as a password.
_HARMLESS = re.compile(
    r"true|false|on|off|yes|no|none|null|auto|default|enabled|disabled|all|\d{1,5}(\.\d{1,3})?"
    r"|oauth2?|basic|bearer|header|stdio|https?|sse|local|localhost|production|development|staging"
    r"|sandbox|test|debug|info|warn(ing)?|error|trace|json|text|utf-?8|[a-z]{2}([-_][a-z]{2})?"
    r"|[a-z]{2}-(gov-)?(north|south|east|west|central)[a-z]*-\d",
    re.IGNORECASE,
)


def harmless(value: str) -> bool:
    return len(value) < 4 or _HARMLESS.fullmatch(value) is not None


_KEY_LIKE = re.compile(r"[A-Za-z0-9_+=~-]{20,}+")


def _key_like(word: str) -> bool:
    return bool(re.search(r"\d", word) and re.search(r"[A-Za-z]", word))


def looks_secret(text: str) -> bool:
    """Whether a value alone looks like a key. Rather too often than not often enough."""
    if Redactor().text(text) != text:
        return True
    return any(_key_like(word) for word in _KEY_LIKE.findall(text))


Judged = Literal["quiet", "shown", "doubt"]
# With these a value decides what is run, or brings code or settings along.
_POWERFUL = re.compile(
    r"NODE_(OPTIONS|PATH|REPL_EXTERNAL_MODULE)|ELECTRON_RUN_AS_NODE"
    r"|PYTHON(STARTUP|PATH|HOME|USERBASE|PLATLIBDIR|EXECUTABLE|BREAKPOINT|WARNINGS|PYCACHEPREFIX)"
    r"|RUBY(OPT|LIB|SHELL)|GEM_(HOME|PATH)|BUNDLE_\w*|PERL(5?OPT|5?LIB|5DB)|PHPRC|PHP_INI_SCAN_DIR"
    r"|BASH_ENV|BASH_FUNC_.*|SHELLOPTS|ZDOTDIR|SHELL|EDITOR|VISUAL|PAGER|BROWSER|PROMPT_COMMAND"
    r"|(JAVA_TOOL|_JAVA|JDK_JAVA)_OPTIONS|JAVA_(HOME|OPTS)|CLASSPATH|LUA_(INIT|PATH|CPATH)\w*"
    r"|DOTNET_(STARTUP_HOOKS|ROOT\w*|ADDITIONAL_DEPS|SHARED_STORE)|COR(ECLR)?_(ENABLE_)?PROF\w*"
    r"|(UV|PIP|NPM_CONFIG|YARN|PNPM|BUN|DENO)_.*|DOCKER_(HOST|CONTEXT|CONFIG|CERT_PATH)"
    r"|CONTAINER_HOST|GIT_(SSH|SSH_COMMAND|EXEC_PATH|CONFIG\w*|EXTERNAL_DIFF|ASKPASS|EDITOR|PAGER"
    r"|PROXY_COMMAND|TEMPLATE_DIR)|GOFLAGS|CARGO_(HOME|BUILD_\w*|TARGET_\w*)|RUSTC_\w*|RUSTFLAGS"
    r"|OPENSSL_(CONF|MODULES|ENGINES)|LD_.*|DYLD_.*|PATH|PATHEXT|COMSPEC"
    r"|HOME|USERPROFILE|APPDATA|LOCALAPPDATA|XDG_CONFIG_HOME",
    re.IGNORECASE,
)
# At the end of a name these say that the value is a place, a program or settings.
_PLACES = {
    *("path", "paths", "file", "files", "dir", "folder", "config", "conf", "option", "options"),
    *("opts", "args", "flags", "url", "uri", "home", "root", "bin", "binary", "executable"),
    *("module", "modules", "plugin", "plugins", "import", "loader", "editor", "pager", "browser"),
    *("env", "rc", "prefix", "library", "init", "startup"),
}


def decides(name: str) -> bool:
    """Whether the value of a variable with this name is run, or says what is."""
    return _POWERFUL.fullmatch(name) is not None or forms.runs(name)


def powerful(name: str) -> bool:
    """The same, and names of places, settings and addresses: their values are always shown."""
    return decides(name) or bool(_PLACES.intersection(forms.words_of(name)[-1:]))


_KEY_NOUN = re.compile(
    r"\w*(key|token|secret|password|passwd|passphrase|passcode|pwd)s?"
    r"|pass|pat|jwt|pin|otp|sig|signature|bearer|auth|authorization"
)


def names_a_key(name: str) -> bool:
    """Whether the name says that its value itself is the key. In TOKEN_PROVIDER, CREDENTIAL_PROCESS
    or AUTH_SERVER the word for a key only says what for, and the value could be a program or a
    place. So the last word counts."""
    words = [w for w in (w.rstrip("0123456789") for w in forms.words_of(name)) if w]
    if words[-2:] == ["key", "id"]:
        words.pop()
    return bool(SECRET_NAME.search(name) and words and _KEY_NOUN.fullmatch(words[-1]))


def judged(name: str, value: str) -> Judged:
    """What a person sees of a value before they say yes.

    quiet: surely a plain key, so its name is enough, and a new key needs no new yes. shown: it
    may name a program, a file, options or an address. doubt: it is hidden, the person is told so,
    and another value needs a new yes."""
    one = re.fullmatch(r"[\w.~+=:@/!#%^*,-]+", value) is not None
    place = forms.is_path(value) or forms.far(value) or value.startswith("-") or "://" in value
    plain = one and not place
    if value.lstrip().startswith("-----BEGIN"):
        return "quiet" if names_a_key(name) and not powerful(name) else "doubt"
    if powerful(name):
        return "doubt" if re.fullmatch(r"[\w.~+=-]+", value) and _alone_a_key(value) else "shown"
    if names_a_key(name) and plain:
        return "quiet"
    if harmless(value) or runs_something(value):
        return "shown"
    if place and (one or re.match(r"[A-Za-z]:[\\/]|\.{0,2}[\\/]|~", value)):
        return "shown"
    return "doubt"


def _alone_a_key(value: str) -> bool:
    return not value.startswith("-") and looks_secret(value)


def runs_something(value: str) -> bool:
    """Whether it is written as a command or as code."""
    first = packages.plain(value.split(maxsplit=1)[0]) if value.strip() else ""
    spaced = re.search(r"\s", value.strip()) is not None
    return (
        value.lstrip().startswith("!")
        or re.search(r"\$\(|`|\w\(", value) is not None
        or (spaced and (re.search(r"[|;&<>]", value) is not None or first in _RUNNERS))
    )


def opened(name: str, value: str) -> str:
    """A value to be read before the yes, without the keys that are parts of it."""
    if not powerful(name):
        value = _parts_taken_out(value, lambda *_: HIDDEN)
    for _, start, end in sorted(_logins(value), key=lambda s: -s[1]):
        value = value[:start] + HIDDEN + value[end:]
    return shown_line(Redactor().text(value))


def looks_open(word: str) -> bool:
    """Whether something in it still has to be filled in. ${NAME} with a plain name is a value."""
    return any(not _VARIABLE.fullmatch(name) for name in _PLACE.findall(word))


def without_key(url: str) -> tuple[str, bool]:
    """An address with {key} where it had a key, and whether it had one. `Refused` if it has more
    than can be taken out."""
    clean, secrets = _address(url.replace("{key}", "${key}"))
    if len(secrets) > 1:
        raise Refused("This address has more than one key in it.")
    return clean, bool(secrets)


def slug(text: str) -> str:
    found = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:30].strip("-")
    return found if _NAME.fullmatch(found) else "service"


def _remote(name: str, url: str, headers: Mapping[str, str], transport: str, source: str) -> Item:
    from . import site

    notes: list[str] = []
    values: dict[str, str] = {}
    variables: list[Variable] = []
    key_in: str | None = None
    problem = None
    clean, secrets = _address(url)
    if len(secrets) == 1:
        (label, value), key_in = secrets[0], "address"
        variables.append(_variable(label, value, values))
    elif secrets:
        problem = "This address has more than one key in it, which is not possible here."
    for header, value in headers.items():
        if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", header):
            continue
        wanted = "bearer" if header.lower() == "authorization" else f"header:{header}"
        bearer = re.fullmatch(r"[Bb]earer\s+(.*)", value, re.DOTALL)
        if wanted == "bearer" and not bearer:
            wanted = f"header:{header}"  # such as Basic
        if key_in is not None or header.lower() in ("accept", "content-type", "user-agent"):
            notes.append(f"The header {header} is left out. One key for each service is possible.")
            continue
        key_in = wanted
        variables.append(_variable(header, bearer[1] if bearer else value, values))
    if transport.lower() == "sse":
        problem = problem or (
            "This address uses the older SSE way, which is not possible here. Look whether the"
            " service has an address that ends in /mcp."
        )
    try:
        site.check_url(clean.replace("{key}", "key"), hosted=False)
    except Refused as error:
        problem = problem or str(error)
    host = urlsplit(clean).hostname or ""
    return Item(
        Candidate(
            kind="remote",
            name=slug(name or _of_host(host)),
            source=source,
            title=shown_text(Redactor().text(name))[:100],
            url=clean,
            key_in=key_in,
            variables=tuple(variables),
            notes=tuple(notes),
            problem=problem,
        ),
        values,
    )


def _of_host(host: str) -> str:
    parts = [p for p in host.split(".") if p not in ("www", "mcp", "api", "app")]
    return parts[0] if len(parts) != 2 or parts[0] != "" else host


def _variable(name: str, value: str, values: dict[str, str]) -> Variable:
    given = not _NO_VALUE.fullmatch(value)
    if given:
        values[name] = value
    return Variable(name, given)


def _address(url: str) -> tuple[str, list[tuple[str, str]]]:
    """The address with {key} where a key was, and the keys with a name for each."""
    try:
        parts = urlsplit(url.strip())
        host = parts.netloc.rpartition("@")
        port = parts.port
    except ValueError:
        raise _Unread("this is not a web address.") from None
    secrets: list[tuple[str, str]] = []
    if host[0]:
        secrets += [("name and password", host[0]), ("password", host[0])]  # never supported
    path = []
    places = parts.path.split("/")
    if len(places) > _MOST_PARTS:
        raise _Unread("this address has too many parts.")
    for part in places:
        _in_time()
        if looks_secret(part) or (part and _PLACE.fullmatch(part)):
            secrets.append(("key in the address", part))
            path.append("{key}")
        else:
            path.append(part.replace("{", "%7B").replace("}", "%7D"))
    query = []
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        if SECRET_NAME.search(name) or looks_secret(value) or _PLACE.fullmatch(value):
            secrets.append((quote(name, safe="-_.")[:60], value))
            query.append(f"{quote(name)}={{key}}")
        else:
            query.append(f"{quote(name)}={quote(value)}")
    netloc = (parts.hostname or "") if ":" not in (parts.hostname or "") else f"[{parts.hostname}]"
    netloc += f":{port}" if port else ""
    return urlunsplit((parts.scheme, netloc, "/".join(path), "&".join(query), "")), secrets


def _program(
    name: str, words: list[str], env: Mapping[str, str], folder: str | None, source: str
) -> Item:
    if packages.plain(words[0]) == "cmd" and [w.lower() for w in words[1:2]] == ["/c"]:
        words = words[2:]
    if not words:
        raise _Unread("there is no command in this.")
    if len(words) > MOST_WORDS or sum(map(len, words)) > MOST_CHARS:
        raise _Unread(
            f"a command has at most {MOST_WORDS} words, and {MOST_CHARS} characters in all."
        )
    values: dict[str, str] = {}
    variables = []
    for variable, value in env.items():
        if not _VARIABLE.fullmatch(variable):
            raise _Unread("one of its variables has a name that is not possible.")
        variables.append(_variable(variable, value, values))
    if bridge := _bridge(words):
        url, headers = bridge
        for header, text in headers.items():  # it takes them from its variables
            headers[header] = _PLACE.sub(lambda m: values.get(m[1], m[0]), text)
        item = _remote(name, url, headers, "", source)
        note = "The command only leads to this address, so the address is used without it."
        return Item(replace(item.candidate, notes=(*item.candidate.notes, note)), item.values)
    shown, secrets, asks = hide(words)
    for label, value in secrets.items():
        variables.append(_variable(label, value, values))
    form = forms.look(shown)
    package = form.package
    notes = []
    if form.why:
        notes.append(form.why)
    if package is not None:
        name = name or _of_package(package.name)
    else:
        scripts = [w for w in words if _PROGRAM_FILE.search(w)]
        name = name or _of_package(re.split(r"[\\/]", (scripts or words)[-1 if scripts else 0])[-1])
    return Item(
        Candidate(
            kind="program",
            name=slug(name),
            source=source,
            title=shown_text(Redactor().text(name))[:100],
            command=tuple(shown),
            line=as_line(shown),
            folder=folder,
            variables=tuple(variables),
            asks=tuple(asks),
            package=package.name if package else None,
            version=package.version if package else None,
            exact=form.known,
            notes=tuple(notes),
            problem=KEY_IN_THE_OPEN if any(HIDDEN in w for w in shown) else None,
        ),
        values,
    )


def _of_package(name: str) -> str:
    last = re.sub(r"\.\w{1,4}$", "", name.rpartition("/")[2])
    scope = name.rpartition("/")[0].lstrip("@")
    short = re.sub(r"(^|[-_.])(mcp|server|modelcontextprotocol)(?=$|[-_.])", "", last).strip("-_.")
    return short or scope or last


def _bridge(words: Sequence[str]) -> tuple[str, dict[str, str]] | None:
    """`mcp-remote` and the like: programs that only pass on to an address."""
    package = packages.of(words)
    if package is None or package.name not in ("mcp-remote", "@playwright/mcp-remote"):
        return None
    url = next((w for w in package.args if re.match(r"https?://", w)), None)
    if url is None:
        return None
    headers = {}
    for at, word in enumerate(package.args[:-1]):
        if word == "--header":
            header, _, value = package.args[at + 1].partition(":")
            headers[header.strip()] = value.strip()
    return url, headers


KEY_IN_THE_OPEN = (
    "A key stands in this command where no name can stand in its place, such as in code. Give it to"
    " the program as a variable."
)


def hide(
    words: Sequence[str], taken: Collection[str] = ()
) -> tuple[list[str], dict[str, str], list[str]]:
    """Values that may be secrets leave the command, and ${NAME} stands in their place. Only the
    value: the rest of its word stays to be read. `taken` are names that mean something else.

    Where a name could stand for code, an option, a file or a folder, nothing is taken out. If
    there is a key in such a place, `HIDDEN` stands there, and the command cannot be used."""
    shown: list[str] = []
    secrets: dict[str, str] = {}
    asks: list[str] = []
    used = {*taken, *(n for w in words for n in _PLACE.findall(w))}

    def put(label: str, value: str) -> str:
        label = re.sub(r"[^A-Za-z0-9_]+", "_", label).strip("_").upper()[:60] or "VALUE"
        name, number = label, 2
        while name in used or (name in secrets and secrets[name] != value):
            name, number = f"{label}_{number}", number + 1
        secrets[name] = value
        return f"${{{name}}}"

    form = forms.look(words)
    for at, word in enumerate(words):
        _in_time()
        text = _PLACE.sub(
            lambda m: m[0] if _VARIABLE.fullmatch(m[1]) else "${" + slug(m[1]) + "}", word
        )
        for name in _PLACE.findall(text):  # to be filled in: openly, or kept if it may be a key
            if SECRET_NAME.search(name) and _VARIABLE.fullmatch(name):
                secrets.setdefault(name, "")
            else:
                asks.append(name)
        start = forms.value_start(form, text, at)
        if forms.may_hide(form, words, at, start):
            text = _taken_out(text, forms.option_of(words, at), start, at in form.values, put)
        elif at > 0 and at not in form.code and _is_only_a_key(form, text, at):
            text = HIDDEN
        shown.append(Redactor().text(text))
    return shown, secrets, list(dict.fromkeys(asks))


def _is_only_a_key(form: forms.Form, text: str, at: int) -> bool:
    """In a place where no name can stand: a word that nobody can explain, or one like -pKEY."""
    found = re.fullmatch(r"(-[A-Za-z])?([A-Za-z0-9_+=~][A-Za-z0-9_+=~-]{19,})", text)
    if found is None or not _key_like(found[2]):
        return False
    return at >= form.own or forms.unclear(form)


def _taken_out(
    text: str, option: str, start: int, variable: bool, put: Callable[[str, str], str]
) -> str:
    """One word with ${NAME} for each value in it that may be a secret. It begins at `start`."""
    before, value = text[:start], text[start:]
    if variable and value and not _PLACE.search(value):  # NAME=value
        return before + put(before[:-1].rpartition("=")[2], value)
    if option in ("--header", "-H") and ":" in value:
        name, _, given = value.partition(":")
        if given.strip() and not _PLACE.search(given):
            return f"{before}{name}: {put(name, given.strip())}"
    if value.startswith("${") and _PLACE.fullmatch(value):
        return text
    single = bool(value) and not re.search(r"\s", value)
    # A path is shown. But a key can begin with / too.
    path = _is_file(value) and not (
        value.startswith("/") and SECRET_NAME.search(option) and looks_secret(value)
    )
    if path or harmless(value) or not value.strip():
        return text
    if SECRET_NAME.search(option) and "://" not in value and (before or value[0] != "-"):
        # Behind such a name there can be a command too. That is for the person to read.
        return text if runs_something(value) else before + put(option, value)
    if single and "://" not in value and not re.search(r"[;&?,{}'\"<>()$]", value):
        name, equals, given = value.partition("=")
        if equals and given and not option and (SECRET_NAME.search(name) or looks_secret(given)):
            return f"{before}{name}={put(name, given)}"
        if looks_secret(value):
            return before + put(option or "VALUE", value)
    return before + _parts_taken_out(value, put)


_NAMED = re.compile(r"(?<![\w.-])([\w.-]{1,80})[\"']?[ \t]{0,3}[=:][ \t]{0,3}[\"']?")
_GIVEN = re.compile(r"[^\s;&,\"'}$]++")


def _named_values(text: str) -> Iterator[tuple[str, int, int]]:
    """What stands behind a name that says it is a secret: password=..., "apiKey": "..."."""
    after = 0
    for found in _NAMED.finditer(text):
        if found.start() < after or not SECRET_NAME.search(found[1]):
            continue
        given = _GIVEN.match(text, found.end())
        if given and not given.group().startswith("//"):
            after = given.end()
            yield found[1], given.start(), after


def _logins(text: str) -> Iterator[tuple[str, int, int]]:
    """The password in scheme://name:password@server."""
    at = text.find("://")
    while at >= 0:
        start = at + 3
        stop = re.compile(r"[/?#\s\"']|$").search(text, start)
        end = stop.start() if stop else len(text)
        sign = text.rfind("@", start, end)
        colon = text.find(":", start, sign) if sign >= 0 else -1
        if colon >= 0 and sign > colon + 1 and text[colon + 1] != "$":
            yield "PASSWORD", colon + 1, sign
        at = text.find("://", max(end, start))


def _known_keys(text: str) -> Iterator[tuple[str, int, int]]:
    """Where the kinds of keys stand that the redactor knows by their form."""
    pieces = Redactor().text(text).split(HIDDEN)
    at = 0
    for piece, after in pairwise(pieces):
        start = at + len(piece)
        end = text.find(after, start + 1) if after else -1
        at = end if end >= 0 else len(text)
        yield "VALUE", start, at


def _parts_taken_out(text: str, put: Callable[[str, str], str]) -> str:
    spans = [*_logins(text), *_named_values(text), *_known_keys(text)]
    for found in _KEY_LIKE.finditer(text):
        if _key_like(found.group()):
            named = re.match(r"([A-Za-z_][\w-]*)=(?=[^=])", found.group())
            start = found.start() + (named.end() if named else 0)
            spans.append((named[1] if named else "VALUE", start, found.end()))
    out: list[str] = []
    at = 0
    for label, start, end in sorted(spans, key=lambda s: (s[1], -s[2])):
        if start >= at and not harmless(text[start:end]):
            out += [text[at:start], put(label, text[start:end])]
            at = end
    return "".join([*out, text[at:]])


def key_in_the_open(words: Sequence[str]) -> bool:
    """Whether something may be a key in a place where `hide` leaves it to be read."""
    form = forms.look(words)
    named = form.package.name if form.package else ""
    return any(
        looks_secret(word)
        for at, word in enumerate(words)
        if not forms.may_hide(form, words, at, forms.value_start(form, word, at))
        and not _is_file(word)
        and not (named and word.startswith(named))
    )


def secret_parts(value: str) -> set[str]:
    """What a program may say alone out of a value that it was given, such as only the password."""
    found = {value[start:end] for _, start, end in (*_logins(value), *_named_values(value))}
    name, colon, rest = value.partition(":")
    if colon and re.fullmatch(r"[\w.@+-]+", name) and not re.match(r"//|[\\/]", rest):
        found.add(rest)
    return found


def as_line(words: Sequence[str]) -> str:
    """For a person to judge, so nothing is left out, and what cannot be seen is written out."""

    def word(text: str) -> str:
        if '"' in text or "'" in text:
            return json.dumps(text, ensure_ascii=False)
        return text if text and not re.search(r"\s", text) else f'"{text}"'

    return " ".join(word(shown_line(w)) for w in words)


def _is_url(text: str) -> bool:
    return bool(re.match(r"https?://", text))


def _is_file(text: str) -> bool:
    return bool(re.match(r"[A-Za-z]:[\\/]|\.{0,2}[\\/]|~", text)) or bool(
        _PROGRAM_FILE.search(text)
    )


# --- The registry's own form ----------------------------------------------------------------------


def from_registry(server: Mapping[str, Any], source: str) -> Iterator[Item]:
    """https://static.modelcontextprotocol.io/schemas: `remotes` and `packages` of one entry."""
    server = whole(dict(server))
    full = str(server.get("name") or "")
    title = shown_text(str(server.get("title") or full))[:100]
    proved = proof(full) if source == "registry" else None
    name = _of_package(full.replace("io.github.", "", 1)) if full else ""
    made: list[Item] = []
    for remote in _dicts(server.get("remotes")):
        headers = {
            str(h.get("name")): str(h.get("value") or "") for h in _dicts(remote.get("headers"))
        }
        try:
            made.append(_remote(name, str(remote.get("url") or ""), headers, _way(remote), source))
        except _Unread:
            continue
    for entry in _dicts(server.get("packages")):
        words = _registry_words(entry)
        if words is None:
            continue
        needed = _dicts(entry.get("environmentVariables"))
        env = {str(v.get("name")): str(v.get("value") or "") for v in needed}
        try:
            item = _program(name, words, env, None, source)
        except _Unread:
            continue
        about = {
            str(v.get("name")): shown_text(str(v.get("description") or ""))[:200] for v in needed
        }
        with_words = tuple(
            replace(v, about=about.get(v.name, "")) for v in item.candidate.variables
        )
        made.append(Item(replace(item.candidate, variables=with_words), item.values))
    for item in made:
        about_it = replace(item.candidate, title=title, proved=proved)
        yield Item(about_it, item.values)


def _way(remote: Mapping[str, Any]) -> str:
    return "sse" if remote.get("type") == "sse" else ""


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _registry_words(entry: Mapping[str, Any]) -> list[str] | None:
    name, version = str(entry.get("identifier") or ""), str(entry.get("version") or "")
    transport = entry.get("transport")
    if not isinstance(transport, dict) or transport.get("type") != "stdio" or not name:
        return None  # it would open a port here
    before = _registry_args(entry.get("runtimeArguments"))
    after = _registry_args(entry.get("packageArguments"))
    match entry.get("registryType"):
        case "npm":
            start = ["npx", *before, f"{name}@{version}" if version else name]
        case "pypi":
            start = ["uvx", *before, f"{name}=={version}" if version else name]
        case "oci":
            names = [str(v.get("name")) for v in _dicts(entry.get("environmentVariables"))]
            passed = [w for n in names for w in ("-e", n)]
            tagged = (
                name
                if not version or "@" in name or ":" in name.rpartition("/")[2]
                else f"{name}:{version}"
            )
            start = ["docker", "run", "-i", "--rm", *passed, *before, tagged]
        case _:
            return None
    return [*start, *after]


def _registry_args(value: Any) -> list[str]:
    words = []
    for arg in _dicts(value):
        text = str(arg.get("value") or arg.get("default") or "")
        hint = slug(str(arg.get("valueHint") or arg.get("name") or "value"))
        if arg.get("type") == "named":
            words.append(str(arg.get("name") or ""))
            if text or arg.get("isRequired"):
                words.append(text or f"${{{hint}}}")
        elif text or arg.get("isRequired"):
            words.append(text or f"${{{hint}}}")
    return [w for w in words if w]


def proof(name: str) -> str | None:
    """What the registry checked before it took this name. It says nothing about the program."""
    owner = name.partition("/")[0]
    if owner.startswith("io.github."):
        who = f"the GitHub account {owner.removeprefix('io.github.')}"
    elif re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", owner, re.IGNORECASE):
        who = ".".join(reversed(owner.split(".")))
    else:
        return None
    return f"Its maker proved that {who} is theirs. That does not prove that it is safe."
