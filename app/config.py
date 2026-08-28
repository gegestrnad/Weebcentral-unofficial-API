"""Application configuration loaded from environment variables.

All values have sensible defaults so the app can boot with no .env file,
but production deployments should override the upstream-facing ones
(timeouts, concurrency, rate limits) explicitly.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Reads from environment variables or a `.env` file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App listen config ─────────────────────────────────────────
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    debug: bool = False

    # ── Upstream ──────────────────────────────────────────────────
    weebcentral_base_url: str = "https://weebcentral.com"
    upstream_timeout: float = Field(default=20.0, gt=0)
    upstream_max_concurrency: int = Field(default=4, gt=0)
    upstream_max_retries: int = Field(default=2, ge=0)

    # ── Cache ─────────────────────────────────────────────────────
    cache_db_path: str = "./data/cache.db"
    cache_enabled: bool = True
    cache_search_ttl: int = Field(default=600, gt=0)
    cache_series_ttl: int = Field(default=86400, gt=0)
    cache_chapter_ttl: int = Field(default=1800, gt=0)

    # ── Rate limiting ─────────────────────────────────────────────
    rate_limit_per_minute: int = Field(default=60, gt=0)

    # ── Optional fallback fetcher ─────────────────────────────────
    enable_fallback_fetcher: bool = False

    # ── API stability ─────────────────────────────────────────────
    parser_version: str = "1.0.0"

    @field_validator("weebcentral_base_url")
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @property
    def cache_db_resolved(self) -> Path:
        """Absolute path to the SQLite cache database. Parent dirs are auto-created."""
        p = Path(self.cache_db_path).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor — single instance per process."""
    return Settings()
