"""Settings from the environment (and `.env` locally). Secrets never live in code."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from ai_banking.paths import ROOT

Provider = Literal["openai", "anthropic", "fake"]


class Settings(BaseSettings):
    # The repo's .env is found from any working directory (Claude Desktop starts the MCP server
    # elsewhere); a .env in the working directory, if any, wins.
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", ".env"), extra="ignore")

    database_url: str = "postgresql://ai_banking:ai_banking@localhost:5432/ai_banking"
    # /health must answer quickly even when the database is down; libpq's minimum is 2 s.
    db_connect_timeout_s: int = 2

    # Keys come from the environment only. None means the provider is not configured.
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None

    # The model that answers. "fake" is for tests and offline demos.
    llm_provider: Provider = "anthropic"
    llm_model: str = "claude-haiku-5-5"
    # OpenAI reasoning models think before answering; "low" keeps latency down for RAG.
    openai_reasoning_effort: str = "low"
    llm_max_output_tokens: int = 800
    llm_timeout_s: float = 30.0

    # Embeddings are shared by both chat providers (a decision in the spec).
    embedding_provider: Provider = "openai"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536  # must match vector(1536) in db/migrations/0003_rag.sql

    # Retrieval: candidates from each search, how many go to the model, and the reranker.
    rag_candidates: int = 20
    rag_top_k: int = 5
    rag_reranker: Literal["llm", "none"] = "llm"

    # The judge in evaluations must be a different model from the one that answers.
    judge_provider: Provider = "openai"
    judge_model: str = "gpt-6.1-terra"

    # The agent: its model (the answer model unless set) and a cap on its steps per request.
    agent_provider: Provider | None = None
    agent_model: str | None = None
    agent_max_steps: int = 8

    # The core banking service. Writes need the shared secret that signs approvals.
    core_banking_url: str = "http://localhost:8001"
    core_banking_secret: SecretStr | None = None

    # Limits per user: requests that reach a model per minute, and model tokens per UTC day
    # (a user's own daily_token_limit in the users table wins).
    requests_per_minute: int = 10
    daily_token_limit: int = 300_000


@lru_cache
def get_settings() -> Settings:
    return Settings()
