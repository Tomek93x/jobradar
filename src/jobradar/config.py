from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings read from environment variables (prefix JOBRADAR_)."""

    model_config = SettingsConfigDict(env_prefix="JOBRADAR_", env_file=".env", extra="ignore")

    app_name: str = "JobRadar"
    database_url: str = "postgresql+asyncpg://jobradar:jobradar@localhost:5432/jobradar"
    redis_url: str = "redis://localhost:6379/0"


@lru_cache
def get_settings() -> Settings:
    return Settings()
