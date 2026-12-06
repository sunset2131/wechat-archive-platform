from __future__ import annotations

import pytest
from pydantic import ValidationError

from wechat_archive.config import Settings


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


def test_rejects_template_credentials():
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(admin_password="CHANGE_ME"))
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(secret_key="CHANGE_ME_64_HEX"))
    with pytest.raises(ValidationError):
        Settings(**_valid_kwargs(database_url="postgresql+psycopg://CHANGE_ME/db"))


def test_missing_required_secret_raises():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="postgresql+psycopg://postgres:pw@127.0.0.1:5432/db",
            admin_password="password123",
        )
