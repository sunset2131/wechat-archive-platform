from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from wechat_archive.config import BASE_DIR, get_settings, reset_settings_cache
from wechat_archive.db.session import reset_engine, session_scope

TEST_DB_URL = None


def _prepare_test_database() -> str:
    global TEST_DB_URL
    if TEST_DB_URL:
        return TEST_DB_URL

    settings = get_settings()
    url = settings.test_database_url
    if not url:
        raise RuntimeError("TEST_DATABASE_URL is not configured")

    os.environ["DATABASE_URL"] = url
    os.environ["ARCHIVE_ENABLE_CHANNEL_PORTS"] = "0"
    reset_settings_cache()
    reset_engine()

    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    TEST_DB_URL = url
    return url


@pytest.fixture(scope="session", autouse=True)
def test_database():
    _prepare_test_database()
    yield
    reset_engine()


@pytest.fixture()
def client():
    from wechat_archive.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture()
def db():
    with session_scope() as session:
        yield session
