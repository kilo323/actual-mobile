from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache
from typing import Optional
import secrets


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    secret_key: str = "dev-secret-change-in-production-min-32-chars"
    environment: str = "development"
    tz: str = "America/New_York"

    # Database
    database_url: str = "sqlite:///./data/app.db"

    # Redis
    redis_url: str = "redis://redis:6379/0"

    # Actual Budget API
    actual_api_url: str = "http://actual-server:5006"
    actual_budget_id: Optional[str] = None  # Budget file ID from Actual server

    # Security
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    algorithm: str = "HS256"

    # Sync
    full_sync_interval_minutes: int = 5
    incremental_sync_interval_minutes: int = 1
    offline_push_interval_seconds: int = 30

    # Pagination
    default_page_size: int = 50
    max_page_size: int = 200


@lru_cache
def get_settings() -> Settings:
    return Settings()
