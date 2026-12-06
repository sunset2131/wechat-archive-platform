"""Application configuration loaded from .env / environment."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = BASE_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
        hide_input_in_errors=True,
    )

    database_url: str = Field(
        ..., min_length=1, repr=False, validation_alias="DATABASE_URL"
    )
    test_database_url: str | None = Field(
        default=None, repr=False, validation_alias="TEST_DATABASE_URL"
    )

    secret_key: str = Field(
        ..., min_length=32, repr=False, validation_alias="ARCHIVE_SECRET_KEY"
    )
    admin_username: str = Field(default="admin", validation_alias="ARCHIVE_ADMIN_USERNAME")
    admin_password: str = Field(
        ..., min_length=8, repr=False, validation_alias="ARCHIVE_ADMIN_PASSWORD"
    )

    host: str = Field(default="127.0.0.1", validation_alias="ARCHIVE_HOST")
    port: int = Field(default=8787, validation_alias="ARCHIVE_PORT")
    channel_port_start: int = Field(default=8801, validation_alias="ARCHIVE_CHANNEL_PORT_START")
    channel_port_end: int = Field(default=8899, validation_alias="ARCHIVE_CHANNEL_PORT_END")
    timezone: str = Field(default="Asia/Shanghai", validation_alias="ARCHIVE_TIMEZONE")
    log_level: str = Field(default="INFO", validation_alias="ARCHIVE_LOG_LEVEL")
    allow_partial_snapshot: bool = Field(
        default=False, validation_alias="ARCHIVE_ALLOW_PARTIAL_SNAPSHOT"
    )
    enable_channel_ports: bool = Field(
        default=True, validation_alias="ARCHIVE_ENABLE_CHANNEL_PORTS"
    )
    channel_bind_host: str = Field(
        default="127.0.0.1", validation_alias="ARCHIVE_CHANNEL_BIND_HOST"
    )
    cookie_secure: bool = Field(
        default=False, validation_alias="ARCHIVE_COOKIE_SECURE"
    )
    max_messages_per_run: int | None = Field(
        default=None, validation_alias="ARCHIVE_MAX_MESSAGES_PER_RUN"
    )
    shard_filter: str | None = Field(
        default=None, validation_alias="ARCHIVE_SHARD_FILTER"
    )

    wechat_cli_home: Path = Field(
        default_factory=lambda: Path.home() / ".wechat-cli",
        validation_alias="WECHAT_CLI_HOME",
    )
    log_dir: Path = Field(
        default_factory=lambda: BASE_DIR / "logs",
        validation_alias="ARCHIVE_LOG_DIR",
    )

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _validate_database_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if "CHANGE_ME" in value:
            raise ValueError("DATABASE_URL still contains the template placeholder")
        if not value.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must use postgresql+psycopg://")
        return value

    @field_validator("secret_key")
    @classmethod
    def _validate_secret_key(cls, value: str) -> str:
        if "CHANGE_ME" in value:
            raise ValueError("ARCHIVE_SECRET_KEY still contains the template placeholder")
        if len(set(value)) < 8:
            raise ValueError("ARCHIVE_SECRET_KEY is too weak")
        return value

    @field_validator("admin_password")
    @classmethod
    def _validate_admin_password(cls, value: str) -> str:
        if "CHANGE_ME" in value:
            raise ValueError("ARCHIVE_ADMIN_PASSWORD still contains the template placeholder")
        if value.lower() in {"password", "admin", "admin123", "12345678"}:
            raise ValueError("ARCHIVE_ADMIN_PASSWORD is too weak")
        return value

    @field_validator("wechat_cli_home", "log_dir", mode="before")
    @classmethod
    def _expand_path(cls, value: str | os.PathLike[str]) -> Path:
        return Path(os.path.expandvars(os.path.expanduser(str(value)))).resolve()

    @model_validator(mode="after")
    def _validate_ports(self) -> "Settings":
        if not (1 <= self.port <= 65535):
            raise ValueError("ARCHIVE_PORT must be between 1 and 65535")
        if not (1 <= self.channel_port_start <= self.channel_port_end <= 65535):
            raise ValueError("invalid channel port range")
        if self.channel_port_start <= self.port <= self.channel_port_end:
            raise ValueError("ARCHIVE_PORT must not be inside the channel port range")
        return self

    @property
    def sync_database_url(self) -> str:
        return self.database_url

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
