from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from wechat_mobile_office_archive.config import Settings


def _valid_kwargs(**overrides):
    data = {
        "database_url": "postgresql+psycopg://postgres:pw@127.0.0.1:5432/wechat_message",
        "secret_key": "0123456789abcdef" * 4,
        "admin_password": "password123",
    }
    data.update(overrides)
    return data


def test_rejects_non_psycopg_url():
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(database_url="postgresql://postgres:pw@127.0.0.1/db"))


def test_rejects_web_port_inside_channel_range():
    with pytest.raises(ValidationError):
        Settings(
            **_valid_kwargs(
                port=8805,
                channel_port_start=8801,
                channel_port_end=8899,
            )
        )


def test_accepts_valid_ports():
    settings = Settings(**_valid_kwargs(port=8787))
    assert settings.port == 8787


def test_optional_settings_accept_empty_dotenv_values(tmp_path, monkeypatch):
    monkeypatch.delenv("ARCHIVE_MAX_MESSAGES_PER_RUN", raising=False)
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text('ARCHIVE_MAX_MESSAGES_PER_RUN="  "\nTEST_DATABASE_URL=\n', encoding="utf-8")
    settings = Settings(_env_file=env_file, **_valid_kwargs())
    assert settings.max_messages_per_run is None
    assert settings.test_database_url is None

    env_file.write_text("ARCHIVE_MAX_MESSAGES_PER_RUN=25\n", encoding="utf-8")
    assert Settings(_env_file=env_file, **_valid_kwargs()).max_messages_per_run == 25

    env_file.write_text("ARCHIVE_MAX_MESSAGES_PER_RUN=invalid\n", encoding="utf-8")
    with pytest.raises(ValidationError, match="ARCHIVE_MAX_MESSAGES_PER_RUN"):
        Settings(_env_file=env_file, **_valid_kwargs())


def test_media_limits_and_directory_are_configurable(tmp_path):
    settings = Settings(
        **_valid_kwargs(media_dir=tmp_path / "media", max_image_bytes=64 * 1024 * 1024)
    )
    assert settings.media_dir == (tmp_path / "media").resolve()
    assert settings.max_image_bytes == 64 * 1024 * 1024
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(max_image_bytes=0))


def test_rejects_template_credentials():
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(admin_password="CHANGE_ME"))
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(secret_key="CHANGE_ME_64_HEX"))
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(database_url="postgresql+psycopg://CHANGE_ME/db"))


def test_missing_required_secret_raises(monkeypatch):
    monkeypatch.delenv("ARCHIVE_SECRET_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="postgresql+psycopg://postgres:pw@127.0.0.1:5432/db",
            admin_password="password123",
        )


def test_legacy_wechat_home_template_uses_default():
    settings = Settings(**_valid_kwargs(wechat_cli_home=r"C:\Users\<you>\.wechat-cli"))
    assert settings.wechat_cli_home == Path.home() / ".wechat-cli"


def test_channel_public_url_is_normalized_and_must_be_http():
    settings = Settings(
        **_valid_kwargs(channel_public_url="https://archive.example.test/prefix/")
    )
    assert settings.channel_public_url == "https://archive.example.test/prefix"
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(channel_public_url="ftp://archive.example.test"))
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(channel_public_url="https://user:pw@archive.example.test"))


def test_channel_public_host_rejects_paths_and_schemes():
    assert Settings(**_valid_kwargs(channel_public_host="archive.example.test")).channel_public_host == "archive.example.test"
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(channel_public_host="http://archive.example.test"))
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(channel_public_host="archive.example.test:8443"))
    assert Settings(**_valid_kwargs(channel_public_host="[::1]")).channel_public_host == "[::1]"
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(channel_public_scheme="ftp"))
