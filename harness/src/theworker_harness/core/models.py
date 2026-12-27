"""Which model an engine would use now, and which one answered.

An engine is asked for a model by a name, such as `haiku`, and may say which one it is, such as
`claude-haiku-5-5`. Both are kept: `run_models.asked` and `runs.model`. Codex does not say, so what
is known about it is only what was asked for.
"""

from __future__ import annotations

import json
import re
import sqlite3
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Literal
from urllib.parse import urlsplit

from ..connect.person import is_a_run
from ..engines.process import clean_env
from ..home import Home
from . import clock
from .errors import Refused

Kind = Literal["claude", "codex", "native", "command"]
# Why a run got its model: as always, as the cheaper one that tries first, as the usual one that a
# draw put first, or as the usual one after the cheaper one failed.
Pick = Literal["usual", "first", "drawn", "after"]
_KINDS: tuple[Kind, ...] = ("claude", "codex", "native")
_ADDRESS = {"claude": "ANTHROPIC_BASE_URL", "codex": "OPENAI_BASE_URL"}
_CLOUDS = {
    "CLAUDE_CODE_USE_BEDROCK": "Amazon Bedrock",
    "CLAUDE_CODE_USE_VERTEX": "Google Vertex AI",
    "CLAUDE_CODE_USE_FOUNDRY": "Microsoft Foundry",
}
_SIGN_IN = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}  # always passed on
# Variables whose value says where an engine goes or which model it takes: these are shown. Of all
# others that the config passes on a person sees only the name, because the value may be a key.
_OPEN = re.compile(
    r".*(_PROXY|_BASE_URL|_?ENDPOINT.*|_?REGION.*|_LOCATION|_PROFILE|_PROJECT|_PROJECT_ID)"
    r"|.*_(RESOURCE|MODEL)|CLAUDE_CODE_USE_\w+|CLAUDE_CONFIG_DIR|CODEX_HOME",
    re.IGNORECASE,
)
_PROXY = re.compile(r"\w+_PROXY", re.IGNORECASE)  # every engine gets these, without any config
# A cloud gives out new ones every few hours, so another one says nothing.
_RENEWED = re.compile(r"AWS_(ACCESS_KEY_ID|SECRET_ACCESS_KEY|SESSION_TOKEN)", re.IGNORECASE)
_NATIVE = {"anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com/v1"}
_NAME = re.compile(r"[\w.:/@\[\]-]{1,100}")
_DATED = re.compile(r"-\d{8}")
_PROVIDER = re.compile(r"^.*(/|\banthropic\.)")  # what stands in front of a model's own name

# Of a run `r`. The harness stopped it or died, or the provider refused before any answer, so the
# run says nothing about its engine.
CUT_OFF = (
    "({r}.status IN ('lost','cancelled') OR ({r}.status = 'error'"
    " AND coalesce({r}.cost_microusd, -1) = 0"
    " AND coalesce(json_extract({r}.usage, '$.output_tokens'), 0) = 0))"
)
# Of a run `r`: no earlier run of its task was a try. Whoever comes second gets the hard tasks and
# the work that is already there, so only a first try says something about a model.
FIRST_TRY = (
    "NOT EXISTS (SELECT 1 FROM runs e WHERE e.task_id = r.task_id AND e.rowid < r.rowid"  # noqa: S608
    f" AND NOT {CUT_OFF.format(r='e')})"
)
# Of a run `r`: what the engine said, once it had started. Until then `model` is what was asked.
SAID = "CASE WHEN r.engine_session IS NOT NULL THEN r.model END"


@dataclass(frozen=True)
class Known:
    """A model as the config names it, and where its words go."""

    engine: str
    name: str | None  # what is asked for; None is the engine's own default
    id: str | None  # what its provider calls it, if the config says
    address: str  # "" is the engine's own sign-in
    way: str = ""  # what else the config or a variable says about how it gets there
    hidden: str = ""  # a short hash of the values that are not shown, so that a change is noticed

    @property
    def kind(self) -> Kind:
        return kind(self.engine)

    @property
    def label(self) -> str:
        return f"{self.engine}/{self.name}" if self.name else self.engine


@dataclass(frozen=True)
class Picked:
    """What a run starts."""

    engine: str
    model: str | None  # what the engine is told; None leaves it to its config
    asked: str | None  # the same, with what its config says
    pick: Pick = "usual"
    choice_id: str | None = None
    failed_run: str | None = None  # of another model, if this run comes right after it


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens, which is the same number as micro-dollars per token."""

    input: float
    cached: float
    output: float

    def cost(self, tokens: tuple[float, float, float]) -> float:
        """`tokens`: input, the part of it that came from the cache, and output."""
        whole, cached, output = tokens
        return (whole - cached) * self.input + cached * self.cached + output * self.output


def need_person(home: Home, owner: str) -> None:
    if owner != home.owner:
        raise Refused("Models are chosen on your own computer, not on a server.")
    if is_a_run():
        raise Refused("A process of a run or a job cannot do this. Only a person chooses models.")


def kind(engine: str) -> Kind:
    return next((k for k in _KINDS if k == engine), "command")


def config(home: Home) -> dict[str, Any]:
    """The config as it is, or nothing if it cannot be read: `load` says what is wrong with it."""
    try:
        return tomllib.loads(home.config_file.read_text("utf-8-sig"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def _table(within: dict[str, Any], *names: str) -> dict[str, Any]:
    for name in names:
        found = within.get(name)
        within = found if isinstance(found, dict) else {}
    return within


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def known(home: Home, engine: str, name: str | None = None) -> Known:
    """The model `name` of this engine, or the one it would use if none is named."""
    read = config(home)
    options = _table(read, "engines", engine)
    name = name or _text(options.get("model"))
    if kind(engine) == "native":
        spec = _table(read, "models", name or "")
        address = _text(spec.get("base_url")) or _NATIVE.get(str(spec.get("api")), "")
        given = _given(())
        shown = _in_words({n: _shown(n, value) for n, value in given.items()})
        return Known(engine, name, _text(spec.get("model")), address, shown, _hidden(given))
    if kind(engine) == "command":
        return Known(engine, name, None, "")
    passed = options.get("pass_env")
    names = [str(n) for n in passed] if isinstance(passed, list) else []
    given = _given((_SIGN_IN[engine], *names))
    seen = {n: _shown(n, value) for n, value in given.items()}
    cloud = next((c for n, c in _CLOUDS.items() if seen.get(n, "0").lower() not in _NO), "")
    address = cloud or seen.pop(_ADDRESS[engine], "")
    way = [f"started as `{command}`"] if (command := _command(engine, options)) else []
    way += [_in_words(seen)] if seen else []
    return Known(engine, name, None, address, ", ".join(way), _hidden(given))


def _given(names: Sequence[str]) -> dict[str, str]:
    """What the engine gets of these variables, and the proxies, which it gets in any case."""
    before = clean_env()
    return {
        n: value
        for n, value in clean_env(names).items()
        if value and (n not in before or _PROXY.fullmatch(n))
    }


def _in_words(seen: dict[str, str]) -> str:
    return ", ".join(f"{n}={value}" if value else n for n, value in sorted(seen.items()))


def _hidden(given: dict[str, str]) -> str:
    """Only this is stored of them. It is short, so that no value can be found from it for sure."""
    values = [
        [n, value]
        for n, value in sorted(given.items())
        if _shown(n, value) != value and not _RENEWED.fullmatch(n)
    ]
    return sha256(json.dumps(values).encode()).hexdigest()[:8] if values else ""


_NO = ("", "0", "false", "no", "off")


def _shown(name: str, value: str) -> str:
    """Nothing of what could be a key. An address may have one in it too."""
    if not _OPEN.fullmatch(name):
        return ""
    if "://" not in value:  # a proxy may be `name:password@host:port`
        return value.rpartition("@")[2] if _PROXY.fullmatch(name) else value
    try:
        parts = urlsplit(value)
        return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"
    except ValueError:
        return ""


def _command(engine: str, options: dict[str, Any]) -> str:
    """The program that the config starts in place of the engine's own."""
    found = options.get("command", engine)
    words: Sequence[object] = found if isinstance(found, list) else [found]
    return "" if list(words) == [engine] else " ".join(map(str, words))


def where(model: Known) -> str:
    """Who gets to read what this model reads."""
    own = {"claude": "your Claude Code sign-in", "codex": "your Codex sign-in"}
    place = model.address or own.get(model.kind, "an address that the config does not name")
    if model.way.startswith("started as"):
        return f"another program, which decides where it goes ({', '.join(_both(model))})"
    return f"{place} ({model.way})" if model.way else place


def _both(model: Known) -> list[str]:
    return [part for part in (model.way, model.address) if part]


def tells_cost(home: Home, model: Known) -> bool:
    """Whether a run with this model ends with a known cost (R12)."""
    if model.kind == "native":
        return bool(_table(config(home), "models", model.name or "", "price"))
    return model.kind == "claude"


def price(home: Home, model: Known) -> Price | None:
    """What the config or the person says it costs."""
    if model.kind == "native":
        spec = _table(config(home), "models", model.name or "", "price")
        found = [spec.get(part) for part in ("input", "cached", "output")]
    else:
        row = home.db.read().execute(
            "SELECT input, cached, output FROM model_list WHERE engine = ? AND model = ?",
            (model.engine, model.name),
        )
        found = list(row.fetchone() or ())
    numbers = [float(part) for part in found if isinstance(part, int | float)]
    return Price(*numbers) if len(numbers) == 3 else None


def listed(home: Home) -> list[Known]:
    """The models that could be tried: those of the config, and those that the person added."""
    inside = [known(home, "native", name) for name in _table(config(home), "models")]
    rows = home.db.read().execute("SELECT engine, model FROM model_list ORDER BY engine, model")
    return [*inside, *(known(home, r["engine"], r["model"]) for r in rows)]


def add(home: Home, engine: str, name: str, price: Price | None) -> None:
    """Only so that it can be suggested. Nothing starts because of this."""
    need_person(home, home.owner)
    if kind(engine) == "native":
        raise Refused(f"The models of the built-in engine are in {home.config_file}. Add it there.")
    if kind(engine) != "claude":
        raise Refused(
            f"{engine} does not say what a run costs, so its models are never suggested. You can"
            " still let one try first, with a limit in tokens or tries."
        )
    if not _NAME.fullmatch(name):
        raise Refused("Give the model's name as the engine knows it, for example claude/haiku.")
    parts = (price.input, price.cached, price.output) if price else (None, None, None)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT OR REPLACE INTO model_list(engine, model, input, cached, output, added_at)"
            " VALUES (?,?,?,?,?,?)",
            (engine, name, *parts, clock.stamp()),
        )


def forget(home: Home, engine: str, name: str) -> bool:
    need_person(home, home.owner)
    with home.db.tx() as tx:
        gone = tx.execute("DELETE FROM model_list WHERE engine = ? AND model = ?", (engine, name))
    return gone.rowcount == 1


def may_run_commands(home: Home) -> bool:
    """Whether the built-in engine is allowed any command, and not only those of the checks."""
    return _table(config(home), "engines", "native").get("commands") is True


def readable(home: Home) -> bool:
    """Whether the config can be read now. Somebody may be in the middle of changing it."""
    try:
        tomllib.loads(home.config_file.read_text("utf-8-sig"))
    except FileNotFoundError:
        return True
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    return True


def same(asked: str | None, said: str | None) -> bool:
    """Whether the model that answered is the one that was asked for. A family name, such as
    `haiku`, stands for any of its versions."""
    if asked is None or said is None:
        return True
    a, s = (_PROVIDER.sub("", re.sub(r"\[.*?\]$", "", n.strip().lower())) for n in (asked, said))
    if a == s or (s.startswith(a) and _DATED.fullmatch(s[len(a) :])):
        return True
    return a.isalpha() and a in re.split(r"[-./:]", s)


def version(conn: sqlite3.Connection, model: Known) -> str | None:
    """What this model is called now: as it said of itself the last time it answered. A new version
    under an old name is another model, with counts of its own."""
    if model.id:
        return model.id
    rows = conn.execute(
        f"SELECT {SAID} AS said, max(r.rowid) AS n FROM runs r"  # noqa: S608
        " LEFT JOIN run_models m ON m.run_id = r.id"
        " LEFT JOIN tasks t ON t.id = r.task_id LEFT JOIN chats c ON c.id = r.chat_id"
        " WHERE r.engine = ? AND r.engine_session IS NOT NULL AND r.model IS NOT NULL"
        " AND (? IS NOT NULL OR coalesce(m.asked, t.model, c.model) IS NULL)"
        " GROUP BY 1 ORDER BY n DESC",
        (model.engine, model.name),
    )
    return next((r["said"] for r in rows if same(model.name, r["said"])), model.name)


def arm(engine: str, model: str | None) -> str:
    return f"{engine}/{model}" if model else engine
