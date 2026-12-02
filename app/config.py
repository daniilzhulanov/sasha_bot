from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables / .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str
    tutor_ids: list[int]
    timezone: str = "Europe/Moscow"
    database_url: str = "sqlite+aiosqlite:///./data/bot.db"

    @field_validator("tutor_ids", mode="before")
    @classmethod
    def parse_tutor_ids(cls, value: object) -> list[int]:
        if isinstance(value, int):
            return [value]
        if isinstance(value, str):
            return [int(item.strip()) for item in value.split(",") if item.strip()]
        if isinstance(value, (list, tuple, set)):
            return [int(item) for item in value]
        raise ValueError("TUTOR_IDS must be a comma-separated list of integers")

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def ensure_data_dir(self) -> None:
        """Create local data directory if using SQLite file storage."""
        if self.database_url.startswith("sqlite"):
            Path("data").mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    settings = Settings()  # type: ignore[call-arg]
    settings.ensure_data_dir()
    return settings

