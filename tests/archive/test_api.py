from __future__ import annotations

import uuid
from datetime import datetime, timezone

from wechat_archive.config import get_settings
from wechat_archive.db.models import Account, Conversation, Message


def _login(client):
    settings = get_settings()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf"]


def _seed(db):
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_api_{suffix}", display_name="API Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username=f"chat_{suffix}",
        display_name="API Chat",
        kind="private",
        is_group=False,
        last_message_preview="",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()
    db.commit()
    return account, conversation


def test_auth_required(client):
    response = client.get("/api/v1/channels")
    assert response.status_code == 401


def test_login_and_csrf(client):
    csrf = _login(client)
    assert client.get("/api/v1/auth/me").status_code == 200

    seed_db = None
    # Missing CSRF on a state-changing call must fail.
    response = client.post(
        "/api/v1/channels", json={}, headers={"Origin": "http://testserver"}
    )
    assert response.status_code in (401, 403, 422)

    response = client.post(
        "/api/v1/channels",
        json={"name": "x", "account_id": 0, "conversation_ids": []},
        headers={"X-CSRF-Token": "wrong", "Origin": "http://testserver"},
    )
    assert response.status_code == 403

    logout = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"},
    )
    assert logout.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_channel_flow_and_channel_api(db, client):
    account, conversation = _seed(db)
    message = Message(
        account_id=account.id,
        conversation_id=conversation.id,
        server_id=123456789012345678,
        source_db="message/message_0.db",
        source_table="Msg_x",
        source_generation="gen:t0",
        local_id=1,
        local_type=1,
        base_type=1,
        sub_type=0,
        create_time=datetime.now(timezone.utc),
        sender_username="other",
        sender_display_name="Other",
        is_self=False,
        msg_type="文本",
        content_text="hello",
        content_json={},
        content_hash="hash",
    )
    db.add(message)
    db.commit()

    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}
    response = client.post(
        "/api/v1/channels",
        json={
            "name": "API Channel",
            "account_id": account.id,
            "interval_minutes": 10,
            "enabled": True,
            "share_main_port": True,
            "conversation_ids": [conversation.id],
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    created = response.json()
    channel_id = created["id"]
    token = created["api_token"]
    assert created["source_count"] == 1

    listed = client.get("/api/v1/channels").json()
    assert any(item["id"] == channel_id for item in listed)

    sources = client.get(f"/api/v1/channels/{channel_id}/sources").json()
    assert sources[0]["conversation_id"] == conversation.id

    messages = client.get(
        f"/api/v1/channels/{channel_id}/messages",
        params={"conversation_id": conversation.id},
    ).json()
    assert messages["messages"][0]["content_text"] == "hello"
    assert messages["messages"][0]["server_id"] == "123456789012345678"

    run = client.post(f"/api/v1/channels/{channel_id}/run", headers=headers)
    assert run.status_code == 200, run.text
    assert run.json()["status"] == "pending"

    health = client.get(
        "/api/channel/v1/health", headers={"X-Channel-Token": token}
    )
    assert health.status_code == 200
    sources_api = client.get(
        "/api/channel/v1/sources", headers={"X-Channel-Token": token}
    )
    assert sources_api.status_code == 200
    messages_api = client.get(
        "/api/channel/v1/messages",
        params={"conversation_id": conversation.id},
        headers={"X-Channel-Token": token},
    )
    assert messages_api.status_code == 200
    assert messages_api.json()["messages"][0]["content_text"] == "hello"

    invalid = client.get(
        "/api/channel/v1/health", headers={"X-Channel-Token": "bad"}
    )
    assert invalid.status_code == 401

    paused = client.post(f"/api/v1/channels/{channel_id}/pause", headers=headers)
    assert paused.status_code == 200
    assert paused.json()["enabled"] is False



def test_per_channel_pg_role_is_isolated(db, client):
    import psycopg
    from sqlalchemy.engine import make_url

    from wechat_archive.config import get_settings

    account, conversation = _seed(db)
    message = Message(
        account_id=account.id,
        conversation_id=conversation.id,
        server_id=42,
        source_db="message/message_0.db",
        source_table="Msg_x",
        source_generation="gen:t0",
        local_id=1,
        local_type=1,
        base_type=1,
        sub_type=0,
        create_time=datetime.now(timezone.utc),
        sender_username="other",
        sender_display_name="Other",
        is_self=False,
        msg_type="文本",
        content_text="role hello",
        content_json={},
        content_hash="hash",
    )
    db.add(message)
    db.commit()
    csrf = _login(client)
    response = client.post(
        "/api/v1/channels",
        json={
            "name": "Role Channel",
            "account_id": account.id,
            "enabled": False,
            "conversation_ids": [conversation.id],
        },
        headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["db_role"]
    assert payload["db_password"]

    url = make_url(get_settings().test_database_url)
    conninfo = (
        f"postgresql://{payload['db_role']}:{payload['db_password']}"
        f"@{url.host}:{url.port}/{url.database}"
    )
    with psycopg.connect(conninfo) as conn:
        rows = conn.execute(
            f"SELECT content_text FROM channel_{payload['id']}.v_messages"
        ).fetchall()
    assert [row[0] for row in rows] == ["role hello"]



def test_message_pagination_same_timestamp(db, client):
    account, conversation = _seed(db)
    same = datetime.now(timezone.utc)
    for local_id, text in ((1, "first"), (2, "second")):
        db.add(
            Message(
                account_id=account.id,
                conversation_id=conversation.id,
                server_id=1000 + local_id,
                source_db="message/message_0.db",
                source_table="Msg_x",
                source_generation="gen:t0",
                local_id=local_id,
                local_type=1,
                base_type=1,
                sub_type=0,
                create_time=same,
                sender_username="other",
                sender_display_name="Other",
                is_self=False,
                msg_type="文本",
                content_text=text,
                content_json={},
                content_hash=f"hash-{local_id}",
            )
        )
    db.commit()
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}
    response = client.post(
        "/api/v1/channels",
        json={
            "name": "Paging Channel",
            "account_id": account.id,
            "enabled": False,
            "share_main_port": True,
            "conversation_ids": [conversation.id],
        },
        headers=headers,
    )
    channel_id = response.json()["id"]
    first = client.get(
        f"/api/v1/channels/{channel_id}/messages",
        params={"conversation_id": conversation.id, "limit": 1},
    ).json()
    assert len(first["messages"]) == 1
    assert first["has_more"] is True
    second = client.get(
        f"/api/v1/channels/{channel_id}/messages",
        params={
            "conversation_id": conversation.id,
            "limit": 1,
            "before_id": first["next_before_id"],
            "before_time": first["next_before_time"],
        },
    ).json()
    assert len(second["messages"]) == 1
    assert second["messages"][0]["id"] != first["messages"][0]["id"]



def test_api_token_reader(db, client):
    _seed(db)
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}
    response = client.post(
        "/api/v1/tokens",
        json={"name": "reader-test", "scopes": ["read"]},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    token = response.json()["token"]
    reader = client.get(
        "/api/v1/reader/channels",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert reader.status_code == 200
    assert isinstance(reader.json(), list)
