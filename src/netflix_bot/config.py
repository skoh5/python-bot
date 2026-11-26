"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from netflix_bot.exceptions import ConfigError


class Settings(BaseSettings):
    """Runtime settings for netflix_bot."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    duckdb_path: Path = Field(default=Path("data/netflix_bot.duckdb"))
    timezone: str = Field(default="Asia/Seoul")
    log_level: str = Field(default="INFO")
    log_file: str = Field(default="")

    http_timeout_seconds: float = Field(default=60.0, gt=0.0)
    http_max_retries: int = Field(default=3, ge=1)

    tudum_tsv_url: str = Field(
        default="https://www.netflix.com/tudum/top10/data/all-weeks-countries.tsv"
    )
    tudum_country_iso2: str = Field(default="KR")

    flixpatrol_url_template: str = Field(
        default="https://flixpatrol.com/top10/netflix/south-korea/{target_date:%Y-%m-%d}/"
    )

    # Slack settings (validated at runtime in Phase 2~3)
    slack_bot_token: SecretStr | None = Field(default=None)
    slack_app_token: SecretStr | None = Field(default=None)
    slack_signing_secret: SecretStr | None = Field(default=None)
    slack_channel_id: str | None = Field(default=None)

    def get_timezone(self) -> ZoneInfo:
        """Return the configured ZoneInfo instance."""
        try:
            return ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ConfigError(f"Invalid timezone configured: {self.timezone}") from exc

    def default_target_date(self) -> date:
        """Return yesterday's date in the configured timezone."""
        now_local = datetime.now(self.get_timezone())
        return (now_local - timedelta(days=1)).date()
