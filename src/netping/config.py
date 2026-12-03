"""Runtime settings, loaded from environment with ``PING_`` prefix.

Examples::

    PING_PORT=8000 PING_DB_PATH=/var/lib/ping-app/ping.db netping ...
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .access import is_loopback, parse_origin
from .check_ready import readiness_host


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PING_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    # Network
    bind_host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: list[str] = Field(default_factory=list)
    proxy_token: SecretStr | None = None

    # Storage
    db_path: Path = Path("data/ping.db")
    sample_retention_days: int = 7
    event_retention_days: int = 30

    # Pinger
    max_concurrent_pings: int = 64
    default_interval_s: float = 1.0
    ping_timeout_s: float = 2.0
    slow_threshold_ms: float = 100.0

    # Writer
    write_flush_interval_s: float = 0.5
    write_flush_max_batch: int = Field(default=1000, ge=1)

    # Monitoring lifecycle
    # The server boots PAUSED. API clients without a packet limit keep the
    # legacy duration-based auto-stop; the web UI normally sends packet_limit.
    monitoring_duration_s: int = 1800  # 30 minutes

    # Frontend defaults
    language_default: str = "en"

    @model_validator(mode="after")
    def enforce_access_boundary(self) -> Settings:
        readiness_host(self.bind_host)
        if any(parse_origin(origin) is None for origin in self.cors_origins):
            raise ValueError("PING_CORS_ORIGINS requires explicit HTTP(S) origins")
        if self.proxy_token is None or not self.proxy_token.get_secret_value():
            if not is_loopback(self.bind_host):
                raise ValueError("a non-loopback bind requires PING_PROXY_TOKEN")
        else:
            token = self.proxy_token.get_secret_value()
            url_safe = all(char.isascii() and (char.isalnum() or char in "-_") for char in token)
            if len(token) < 32 or not url_safe:
                raise ValueError("PING_PROXY_TOKEN requires 32 or more URL-safe ASCII characters")
            if not self.cors_origins:
                raise ValueError("proxy mode requires explicit PING_CORS_ORIGINS")
        return self


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> None:
    """Test helper: drop cached singleton so env changes are picked up."""
    global _settings
    _settings = None
