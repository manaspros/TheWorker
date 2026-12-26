"""Models named in config.toml. It holds the names of key variables, never a key.

[engines.native]
model = "sarvam"        # one of the models below

[context]
scout = "sarvam"        # reads files for `find`; leave it out to search without a model
limit_tokens = 60000    # when a conversation has to make room; see load_limit

[models.sarvam]
api = "openai"          # any server that speaks Chat Completions; or "anthropic"
model = "sarvam-105b"
base_url = "https://api.sarvam.ai/v2"
key_env = "SARVAM_API_KEY"
max_tokens = 4000
window = 128000         # the most tokens the model can read at once
extra = { reasoning_effort = "none" }
price = { input = 0.11, cached = 0.003, output = 0.28 }  # US dollars per million tokens
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationError

from ..home import Home
from ..types import Model
from .http import ModelError
from .models import Anthropic, ChatModel, OpenAICompatible, Price

WINDOW_SHARE = 0.75
MOST_LIMIT = 200_000  # every call sends the whole conversation again; chosen, not measured
UNKNOWN_WINDOW_LIMIT = 100_000


class PriceConfig(Model):
    input: float = Field(ge=0)
    cached: float = Field(ge=0)
    output: float = Field(ge=0)
    cache_write: float | None = Field(default=None, ge=0)


class ModelConfig(Model):
    api: Literal["openai", "anthropic"]
    model: str
    base_url: str | None = None
    key_env: str | None = None
    max_tokens: int | None = Field(default=None, ge=1)
    window: int | None = Field(default=None, ge=1)
    extra: dict[str, Any] = Field(default_factory=dict)
    price: PriceConfig | None = None


@dataclass(frozen=True)
class _Chosen:
    native: str | None
    scout: str | None
    models: dict[str, ModelConfig]
    limit_tokens: int | None = None


def _read(home: Home) -> _Chosen:
    try:
        raw = tomllib.loads(home.config_file.read_text("utf-8-sig"))
    except FileNotFoundError:
        return _Chosen(None, None, {})
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ModelError(f"{home.config_file} could not be read: {error}") from None
    try:
        limit = raw.get("context", {}).get("limit_tokens")
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ModelError(
                f"{home.config_file}: limit_tokens under [context] must be a whole number above 0."
                f" It is {limit!r}."
            )
        models = {name: ModelConfig(**spec) for name, spec in raw.get("models", {}).items()}
        return _Chosen(
            raw.get("engines", {}).get("native", {}).get("model"),
            raw.get("context", {}).get("scout"),
            models,
            limit,
        )
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise ModelError(
            f"{home.config_file} has a mistake under [models], at {where}: {first['msg']}"
        ) from None
    except (TypeError, AttributeError):
        raise ModelError(f"{home.config_file}: [models] holds one table per model.") from None


def load_model(home: Home, name: str | None = None) -> ChatModel:
    """The named model, or the default. Raises ModelError with what to do if there is none."""
    config = _read(home)
    wanted = name or config.native
    if wanted is None:
        raise ModelError(
            f"No model is set. In {home.config_file}, add one under [models] and name it as"
            " `model` under [engines.native]."
        )
    return _build(home, wanted, config.models)


def load_scout(home: Home) -> ChatModel | None:
    """The model that searches for `find`, or None when none is set or its key is missing."""
    config = _read(home)
    if config.scout is None:
        return None
    model = _build(home, config.scout, config.models)
    key = getattr(model, "key", None)
    return model if key is None or key.is_set else None


def load_limit(home: Home, model: ChatModel) -> int:
    """How many tokens a conversation may reach before it has to make room.

    `limit_tokens` in the config, or else three quarters of the model's window. Making room can
    cost the task (bench/RESULTS-4.md), so it waits until it is needed. The last quarter is for
    the next results and the answer.
    """
    if chosen := _read(home).limit_tokens:
        return chosen
    window = getattr(model, "window", None)
    return min(int(window * WINDOW_SHARE), MOST_LIMIT) if window else UNKNOWN_WINDOW_LIMIT


def key_names(home: Home) -> list[str]:
    """Environment variables that a process running harness tools needs for the scout."""
    config = _read(home)
    chosen = config.models.get(config.scout or "")
    if chosen is None:
        return []
    name = chosen.key_env or ("ANTHROPIC_API_KEY" if chosen.api == "anthropic" else None)
    return [name] if name else []


def _build(home: Home, name: str, models: dict[str, ModelConfig]) -> ChatModel:
    config = models.get(name)
    if config is None:
        known = ", ".join(sorted(models)) or "none"
        raise ModelError(f"There is no model {name!r} in {home.config_file}. It has: {known}.")
    price = Price(**config.price.model_dump()) if config.price else None
    if config.api == "anthropic":
        return Anthropic(
            config.model,
            key_env=config.key_env or "ANTHROPIC_API_KEY",
            base_url=config.base_url or "https://api.anthropic.com",
            price=price,
            max_tokens=config.max_tokens or 32_000,
            extra=config.extra,
            window=config.window,
        )
    return OpenAICompatible(
        config.model,
        config.base_url or "https://api.openai.com/v1",
        key_env=config.key_env,
        price=price,
        max_tokens=config.max_tokens or 4096,
        extra=config.extra,
        window=config.window,
    )


def provider_of(home: Home, name: str | None) -> str | None:
    """Who runs this model: the host of its address. `name` is as in the config or as the provider
    calls it; without one, the default. None if the config does not have it."""
    try:
        config = _read(home)
    except ModelError:
        return None
    wanted = name or config.native
    named = config.models.get(wanted or "")
    those = [named] if named else [m for m in config.models.values() if m.model == wanted]
    hosts = {_host(m) for m in those}
    return hosts.pop() if len(hosts) == 1 else None  # two that sell it: not known which


def _host(model: ModelConfig) -> str | None:
    default = "https://api.anthropic.com" if model.api == "anthropic" else "https://api.openai.com"
    return urlsplit(model.base_url or default).hostname


def cheap_first(home: Home) -> list[str]:
    """The names of the scout and of the default model, as far as they are set."""
    config = _read(home)
    return [name for name in dict.fromkeys((config.scout, config.native)) if name]
