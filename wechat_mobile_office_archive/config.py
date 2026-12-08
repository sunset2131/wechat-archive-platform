"""Application configuration loaded from .env / environment."""

from __future__ import annotations

import os
import re
from functools import lru_cache
from ipaddress import IPv6Address
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = BASE_DIR / ".env"


def _state_data_dir() -> Path | None:
    """Fall back to the value written by `mobile-office-cli init`."""

    from .mobile_office.discovery import read_state

    value = read_state().get("data_dir")
    return Path(value).expanduser() if value else None


def _state_dll() -> Path | None:
    """Fall back to the init state file or the DLL shipped with the package."""

    from .mobile_office.discovery import default_dll

    return default_dll()


def validate_admin_password(value: str) -> str:
    try:
        byte_length = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise ValueError("密码必须是有效的 Unicode 文本") from None
    if len(value) < 8 or byte_length > 72:
        raise ValueError("密码至少需要 8 个字符，且不能超过 72 个 UTF-8 字节")
    if "CHANGE_ME" in value or value.lower() in {"password", "admin", "admin123", "12345678"}:
        raise ValueError("请使用强密码，避免默认值和模板占位符")
    return value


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
    channel_public_url: str | None = Field(
        default=None, validation_alias="ARCHIVE_CHANNEL_PUBLIC_URL"
    )
    channel_public_host: str | None = Field(
        default=None, validation_alias="ARCHIVE_CHANNEL_PUBLIC_HOST"
    )
    channel_public_scheme: Literal["http", "https"] = Field(
        default="http", validation_alias="ARCHIVE_CHANNEL_PUBLIC_SCHEME"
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
    mobile_office_data_dir: Path | None = Field(
        default_factory=_state_data_dir,
        validation_alias="MOBILE_OFFICE_DATA_DIR",
    )
    mobile_office_sqlcipher_dll: Path | None = Field(
        default_factory=_state_dll,
        validation_alias="MOBILE_OFFICE_SQLCIPHER_DLL",
        repr=False,
    )
    mobile_office_keys_file: Path | None = Field(
        default=None, validation_alias="MOBILE_OFFICE_KEYS_FILE", repr=False,
    )
    log_dir: Path = Field(
        default_factory=lambda: BASE_DIR / ".runtime" / "logs",
        validation_alias="ARCHIVE_LOG_DIR",
    )
    media_dir: Path = Field(
        default_factory=lambda: _default_media_dir(),
        validation_alias="ARCHIVE_MEDIA_DIR",
    )
    max_image_bytes: int = Field(
        default=50 * 1024 * 1024,
        ge=1 * 1024 * 1024,
        le=500 * 1024 * 1024,
        validation_alias="ARCHIVE_MAX_IMAGE_BYTES",
    )

    @field_validator("max_messages_per_run", "test_database_url", mode="before")
    @classmethod
    def _blank_optional_value(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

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
        return validate_admin_password(value)

    @field_validator("channel_public_url")
    @classmethod
    def _validate_channel_public_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        candidate = value.strip().rstrip("/")
        parsed = urlsplit(candidate)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or any(char.isspace() or char == "\\" for char in candidate)
        ):
            raise ValueError("ARCHIVE_CHANNEL_PUBLIC_URL must be an http(s) URL")
        if parsed.port == 0:
            raise ValueError("ARCHIVE_CHANNEL_PUBLIC_URL must use a positive port")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError(
                "ARCHIVE_CHANNEL_PUBLIC_URL must not contain credentials, query or fragment"
            )
        return candidate

    @field_validator("channel_public_host")
    @classmethod
    def _validate_channel_public_host(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        candidate = value.strip()
        if ":" in candidate:
            host = candidate[1:-1] if candidate.startswith("[") and candidate.endswith("]") else candidate
            if "%" not in host:
                try:
                    return str(IPv6Address(host)) if host == candidate else f"[{IPv6Address(host)}]"
                except ValueError:
                    pass
        elif re.fullmatch(r"[A-Za-z0-9.-]+", candidate) and candidate.strip("."):
            return candidate
        raise ValueError("ARCHIVE_CHANNEL_PUBLIC_HOST must be a bare host name or IP")

    @field_validator(
        "wechat_cli_home", "log_dir", "mobile_office_data_dir",
        "mobile_office_sqlcipher_dll", "mobile_office_keys_file", mode="before",
    )
    @classmethod
    def _expand_path(
        cls, value: str | os.PathLike[str] | None, info: ValidationInfo
    ) -> Path | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            if info.field_name in {
                "mobile_office_sqlcipher_dll",
                "mobile_office_keys_file",
                "mobile_office_data_dir",
            }:
                return None
            if info.field_name == "wechat_cli_home":
                return Path.home() / ".wechat-cli"
            return Path.cwd()
        if info.field_name == "wechat_cli_home" and (
            not str(value).strip() or str(value) == r"C:\Users\<you>\.wechat-cli"
        ):
            return Path.home() / ".wechat-cli"
        return Path(os.path.expandvars(os.path.expanduser(str(value)))).resolve()

    @field_validator("media_dir", mode="before")
    @classmethod
    def _expand_media_path(cls, value: str | os.PathLike[str]) -> Path:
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

    @model_validator(mode="after")
    def _validate_mobile_office_paths(self) -> "Settings":
        if (
            self.mobile_office_data_dir is not None
            and self.mobile_office_data_dir.exists()
            and not self.mobile_office_data_dir.is_dir()
        ):
            raise ValueError("MOBILE_OFFICE_DATA_DIR must point to a directory")
        if self.mobile_office_sqlcipher_dll is not None and self.mobile_office_sqlcipher_dll.exists():
            if not self.mobile_office_sqlcipher_dll.is_file():
                raise ValueError("MOBILE_OFFICE_SQLCIPHER_DLL must point to a file")
            from .mobile_office.reader import is_x64_pe_dll

            if not is_x64_pe_dll(self.mobile_office_sqlcipher_dll):
                raise ValueError("MOBILE_OFFICE_SQLCIPHER_DLL must be a 64-bit Windows DLL")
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


def _default_media_dir() -> Path:
    local_data = os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
    if local_data:
        return Path(local_data) / "WeChatArchive" / "media"
    return Path.home() / ".local" / "share" / "wechat-archive" / "media"
