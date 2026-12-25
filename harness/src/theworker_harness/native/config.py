"""Models named in config.toml. It holds the names of key variables, never a key.

[engines.native]
model = "sarvam"        # one of the models below

[context]
scout = "sarvam"        # reads files for `find`; leave it out to search without a model
cut_over_tokens = 2000  # a reported search smaller than this stays in the conversation

[models.sarvam]
api = "openai"          # any server that speaks Chat Completions; or "anthropic"
model = "sarvam-105b"
base_url = "https://api.sarvam.ai/v2"
key_env = "SARVAM_API_KEY"
max_tokens = 4000
extra = { reasoning_effort = "none" }
price = { input = 0.11, cached = 0.003, output = 0.28 }  # US dollars per million tokens
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import Field, ValidationError

from ..home import Home
from ..types import Model
from .http import ModelError
from .models import Anthropic, ChatModel, OpenAICompatible, Price

# Round 1 of the benchmark cut searches of up to 1,210 tokens and of 3,325 and more, with nothing
# in between. The small cuts could not pay for the call that reports them (bench/PROTOCOL-2.md).
CUT_OVER_TOKENS = 2_000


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
    extra: dict[str, Any] = Field(default_factory=dict)
    price: PriceConfig | None = None


@dataclass(frozen=True)
class _Chosen:
    native: str | None
    scout: str | None
    models: dict[str, ModelConfig]
    cut_over_tokens: int = CUT_OVER_TOKENS


def _read(home: Home) -> _Chosen:
    try:
        raw = tomllib.loads(home.config_file.read_text("utf-8-sig"))
    except FileNotFoundError:
        return _Chosen(None, None, {})
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ModelError(f"{home.config_file} could not be read: {error}") from None
    try:
        cut_over = raw.get("context", {}).get("cut_over_tokens", CUT_OVER_TOKENS)
        if type(cut_over) is not int or cut_over < 0:
            raise ModelError(
                f"{home.config_file}: cut_over_tokens under [context] must be a whole number,"
                f" 0 or more. It is {cut_over!r}."
            )
        models = {name: ModelConfig(**spec) for name, spec in raw.get("models", {}).items()}
        return _Chosen(
            raw.get("engines", {}).get("native", {}).get("model"),
            raw.get("context", {}).get("scout"),
            models,
            cut_over,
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


def load_cut_over(home: Home) -> int:
    """How large a search must be, in estimated tokens, before a report cuts it out."""
    return _read(home).cut_over_tokens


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
        )
    return OpenAICompatible(
        config.model,
        config.base_url or "https://api.openai.com/v1",
        key_env=config.key_env,
        price=price,
        max_tokens=config.max_tokens or 4096,
        extra=config.extra,
    )
