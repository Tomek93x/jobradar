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
    # Demo accounts are shared, so their LLM quota is counted per client IP instead.
    llm_daily_limit_per_ip: int = 20
    llm_max_concurrency: int = 4
    # USD per million tokens, for the estimated-cost metric (gemini-2.5-flash list prices).
    llm_price_input_usd_per_mtok: float = 0.30
    llm_price_output_usd_per_mtok: float = 2.50

    # Guests (visitors who upload their own CV): data is deleted after this many hours,
    # and one IP may upload this many CVs per rolling 24 hours (each costs an embedding call).
    guest_cv_ttl_hours: int = 24
    guest_cv_daily_limit_per_ip: int = 5

    # "local" enables portal scrapers (private use only); anything else allows only sources
    # with an official API. Defaults to the safe value.
    environment: Literal["local", "production", "test"] = "production"
    # Comma-separated job sources to run (see docs/sources.md).
    fetch_sources: str = "nofluffjobs,arbeitnow,remotive,adzuna"
    # Contact (e-mail or URL) put in the User-Agent; portal scrapers refuse to run without it.
    fetch_contact: str | None = None
    fetch_delay_seconds: float = 5.0  # between requests to one portal
    fetch_max_requests: int = 20  # per source and run
    fetch_retries: int = 2  # transient failures (network, 5xx), with exponential backoff
    fetch_backoff_seconds: float = 10.0  # first retry wait; doubles with each retry
    # Arbeitnow: besides offers in Poland, also take remote IT offers from anywhere in Europe
    # (shown as "Zdalnie (UE)"). On for the public demo, where Polish offers there are rare.
    arbeitnow_remote_europe: bool = False
    adzuna_app_id: str | None = None
    adzuna_app_key: SecretStr | None = None

    # Signs the session cookie. If unset, a random key is generated at startup
    # (sessions then do not survive a restart). Set it in production.
    session_secret: SecretStr | None = None
    # Send the session cookie only over HTTPS (enable behind TLS in production).
    session_https_only: bool = False
    # Bearer token for write endpoints (offers CRUD). Unset = writes disabled.
    admin_api_token: SecretStr | None = None

    # Cosine similarity mapped to a 0-100 "match" scale shown in the UI. Calibrated for
    # gemini-embedding-001, where unrelated job texts score ~0.70 and near-duplicates ~0.90.
    similarity_scale_low: float = 0.70
    similarity_scale_high: float = 0.90

    # Daily report (new offers above the match threshold + tracker reminders).
    report_min_match: int = 70  # default threshold, 0-100 on the UI's match scale
    report_hour_utc: int = 6  # 7:00 in Warsaw in winter, 8:00 in summer
    report_dir: str = "reports"  # every report is also written here as an HTML file
    public_base_url: str = "http://localhost:8000"  # links in e-mails / Telegram
    # E-mail channel: all of host, from and to are needed; otherwise e-mail is skipped.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    report_email_from: str | None = None
    report_email_to: str | None = None
    # Telegram channel: a bot token from @BotFather and the chat id to write to.
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None

    # Logs: "json" (one object per line, with request_id) or "text" for reading by eye.
    log_format: Literal["json", "text"] = "json"
    log_level: str = "INFO"
    # /metrics requires `Authorization: Bearer <token>` when set (set it in production).
    metrics_token: SecretStr | None = None
    # The worker serves its own /metrics on this port (0 disables).
    worker_metrics_port: int = 9101
    # Set in Kubernetes: the API serves metrics on this separate port (reachable only inside
    # the cluster) and /metrics on the public port returns 404, so the Ingress never exposes it.
    api_metrics_port: int | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
