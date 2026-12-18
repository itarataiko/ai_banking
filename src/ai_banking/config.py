"""Settings from the environment (and `.env` locally). Secrets never live in code."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://ai_banking:ai_banking@localhost:5432/ai_banking"
    # /health must answer quickly even when the database is down; libpq's minimum is 2 s.
    db_connect_timeout_s: int = 2


@lru_cache
def get_settings() -> Settings:
    return Settings()
