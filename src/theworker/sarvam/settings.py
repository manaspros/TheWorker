"""Settings from the environment, then from the git-ignored .env at the root of the repository."""

from __future__ import annotations

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class SarvamSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore", hide_input_in_errors=True)

    sarvam_api_key: SecretStr | None = None
    tw_ops_database_url: SecretStr | None = None
    # One managed turn costs about 40 times a direct one, so it has to be asked for.
    tw_managed_agents: bool = False

    # Voice Agents: all empty until the owner has done the console steps in docs/research/sarvam.md.
    tw_voice_calls: bool = False
    voice_agents_api_key: SecretStr | None = None
    voice_agents_org_id: str = ""
    voice_agents_workspace_id: str = ""
    voice_agents_app_id: str = ""
    voice_agents_app_version: int = 0
    voice_agents_connection_id: str = ""
    voice_agents_number: str = ""

    def key(self) -> str | None:
        return self.sarvam_api_key.get_secret_value() if self.sarvam_api_key else None

    def ops_url(self) -> str | None:
        return self.tw_ops_database_url.get_secret_value() if self.tw_ops_database_url else None
