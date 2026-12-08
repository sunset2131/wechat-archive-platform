from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text

from wechat_mobile_office_archive.config import reset_settings_cache
from wechat_mobile_office_archive.db.models import AdminUser
from wechat_mobile_office_archive.db.session import session_scope
from wechat_mobile_office_archive.security import hash_password, verify_password
from wechat_mobile_office_archive.services.bootstrap import ensure_bootstrap_data

ORIGIN = {"Origin": "http://testserver"}
PASSWORD_ENDPOINT = "/api/v1/auth/password"
CONFIG_PASSWORD = "Config-initial-pass"
PANEL_PASSWORD = "Panel-updated-pass"
RESET_PASSWORD = "Config-recovery-pass"


@pytest.fixture
def configured_admin(monkeypatch):
    username = f"password_test_{uuid4().hex}"
    try:
        with monkeypatch.context() as environment:
            environment.setenv("ARCHIVE_ADMIN_USERNAME", username)

            def configure(password):
                environment.setenv("ARCHIVE_ADMIN_PASSWORD", password)
                reset_settings_cache()
                ensure_bootstrap_data()

            yield username, configure
    finally:
        reset_settings_cache()
        with session_scope() as db:
            db.execute(delete(AdminUser).where(AdminUser.username == username))


def _login(client, username, password):
    return client.post(
        "/api/v1/auth/login", headers=ORIGIN, json={"username": username, "password": password}
    )


def _update_password(client, csrf, current_password, new_password):
    return client.put(
        PASSWORD_ENDPOINT,
        json={"current_password": current_password, "new_password": new_password},
        headers={**ORIGIN, "X-CSRF-Token": csrf},
    )


def test_panel_password_survives_restarts_until_config_changes(client, configured_admin):
    username, configure = configured_admin
    configure(CONFIG_PASSWORD)
    first = _login(client, username, CONFIG_PASSWORD)
    assert first.status_code == 200, first.text
    first_session = client.cookies["wa_session"]

    changed = _update_password(client, first.json()["csrf"], CONFIG_PASSWORD, PANEL_PASSWORD)
    assert changed.status_code == 200, changed.text
    assert changed.json() == {"ok": True}
    assert "wa_session" not in client.cookies
    assert "wa_csrf" not in client.cookies
    old_session_result = client.get(
        "/api/v1/auth/me", headers={"Cookie": f"wa_session={first_session}"}
    )
    assert old_session_result.status_code == 401

    configure(CONFIG_PASSWORD)
    assert _login(client, username, CONFIG_PASSWORD).status_code == 401
    assert _login(client, username, PANEL_PASSWORD).status_code == 200
    configure(CONFIG_PASSWORD)
    assert client.get("/api/v1/auth/me").status_code == 200

    configure(RESET_PASSWORD)
    assert client.get("/api/v1/auth/me").status_code == 401
    assert _login(client, username, PANEL_PASSWORD).status_code == 401
    assert _login(client, username, RESET_PASSWORD).status_code == 200


def test_changed_config_applies_to_existing_admin_without_configured_hash(configured_admin):
    username, configure = configured_admin
    with session_scope() as db:
        admin = AdminUser(username=username, password_hash=hash_password(CONFIG_PASSWORD))
        db.add(admin)
        db.flush()
        admin_id = admin.id

    configure(RESET_PASSWORD)
    configure(RESET_PASSWORD)
    with session_scope() as db:
        user = db.get(AdminUser, admin_id)
        assert user.session_version == 1
        assert verify_password(RESET_PASSWORD, user.password_hash)
        assert verify_password(RESET_PASSWORD, user.configured_password_hash)


def test_config_password_applies_even_when_account_discovery_fails(configured_admin, monkeypatch):
    username, configure = configured_admin
    configure(CONFIG_PASSWORD)

    def failed_account_discovery(db):
        db.execute(text("SELECT 1 / 0"))

    monkeypatch.setattr("wechat_mobile_office_archive.services.accounts.sync_account_rows", failed_account_discovery)
    configure(RESET_PASSWORD)
    with session_scope() as db:
        user = db.scalar(select(AdminUser).where(AdminUser.username == username))
        assert verify_password(RESET_PASSWORD, user.password_hash)


def test_password_update_requires_session_csrf_and_current_password(client, configured_admin):
    username, configure = configured_admin
    configure(CONFIG_PASSWORD)
    payload = {"current_password": CONFIG_PASSWORD, "new_password": PANEL_PASSWORD}
    assert client.put(PASSWORD_ENDPOINT, json=payload, headers=ORIGIN).status_code == 401

    logged_in = _login(client, username, CONFIG_PASSWORD)
    assert logged_in.status_code == 200
    csrf = logged_in.json()["csrf"]
    assert client.put(PASSWORD_ENDPOINT, json=payload, headers=ORIGIN).status_code == 403

    rejected = _update_password(client, csrf, "incorrect-password", PANEL_PASSWORD)
    assert rejected.status_code == 400
    assert rejected.json()["detail"] == "当前密码不正确"
    for invalid in (CONFIG_PASSWORD, "12345678", "一" * 25):
        assert _update_password(client, csrf, CONFIG_PASSWORD, invalid).status_code == 400

    malformed = client.put(
        PASSWORD_ENDPOINT,
        json={"current_password": CONFIG_PASSWORD},
        headers={**ORIGIN, "X-CSRF-Token": csrf},
    )
    assert malformed.status_code == 422
    assert CONFIG_PASSWORD not in malformed.text
    with session_scope() as db:
        user = db.scalar(select(AdminUser).where(AdminUser.username == username))
        assert user.session_version == 0
        assert verify_password(CONFIG_PASSWORD, user.password_hash)
