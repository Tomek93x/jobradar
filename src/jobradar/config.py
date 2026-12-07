from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings read from environment variables (prefix JOBRADAR_) and `.env`."""

    model_config = SettingsConfigDict(
        env_prefix="JOBRADAR_",
        env_file=".env",
        extra="ignore",
        env_ignore_empty=True,  # `JOBRADAR_GEMINI_API_KEY=` in .env means "not set"
    )

    app_name: str = "JobRadar"
    database_url: str = "postgresql+asyncpg://jobradar:jobradar@localhost:5433/jobradar"
    redis_url: str = "redis://localhost:6380/0"

    # "fake" works offline (deterministic hashing); "gemini" calls the Gemini API.
    embedding_provider: Literal["fake", "gemini"] = "fake"
    gemini_api_key: SecretStr | None = None
    gemini_embedding_model: str = "gemini-embedding-001"

    # LLM assessment of matches: "fake" (offline) or "gemini".
    llm_provider: Literal["fake", "gemini"] = "fake"
    gemini_llm_model: str = "gemini-2.5-flash"
    # 0 disables "thinking" (much faster); empty/None leaves the model default.
    gemini_llm_thinking_budget: int | None = 0
    # LLM calls one user may trigger per rolling 24 hours (cached results are free).
    llm_daily_limit_per_user: int = 30
    llm_max_concurrency: int = 4


@lru_cache
def get_settings() -> Settings:
    return Settings()
