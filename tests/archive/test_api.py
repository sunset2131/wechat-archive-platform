from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import text

from wechat_mobile_office_archive.config import get_settings
from wechat_mobile_office_archive.db.models import Account, AppSetting, ChannelDbRole, Conversation, Message
from wechat_mobile_office_archive.db.session import get_engine
from wechat_mobile_office_archive.services.channel_db import channel_db_lock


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


def test_snapshot_policy_can_be_read_and_updated_by_admin(client, db):
    existing = db.get(AppSetting, "snapshot_policy")
    if existing is not None:
        db.delete(existing)
        db.commit()
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}

    initial = client.get("/api/v1/settings/snapshot-policy")
    assert initial.status_code == 200
    assert initial.json() == {"allow_partial_snapshot": get_settings().allow_partial_snapshot}

    updated = client.put(
        "/api/v1/settings/snapshot-policy",
        json={"allow_partial_snapshot": True},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json() == {"allow_partial_snapshot": True}
    row = db.get(AppSetting, "snapshot_policy")
    assert row is not None
    assert row.value == {"allow_partial_snapshot": True}

    disabled = client.put(
        "/api/v1/settings/snapshot-policy",
        json={"allow_partial_snapshot": False},
        headers=headers,
    )
    assert disabled.status_code == 200
    assert client.get("/api/v1/settings/snapshot-policy").json() == {
        "allow_partial_snapshot": False
    }
    db.delete(db.get(AppSetting, "snapshot_policy"))
    db.commit()


def test_channel_advisory_lock_keeps_one_backend_and_releases_it(db):
    engine = get_engine()
    with engine.connect() as first, engine.connect() as second:
        assert first.scalar(text("SELECT pg_backend_pid()")) != second.scalar(text("SELECT pg_backend_pid()"))

    channel_id = 8000000000
    probe = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))")
    params = {"key": f"wechat-channel-db:{channel_id}"}
    with channel_db_lock(db, channel_id) as locked:
        pid = locked.scalar(text("SELECT pg_backend_pid()"))
        locked.commit()
        assert locked.scalar(text("SELECT pg_backend_pid()")) == pid
        with engine.connect() as observer:
            assert observer.scalar(probe, params) is False

    with engine.connect() as observer:
        assert observer.scalar(probe, params) is True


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

    from wechat_mobile_office_archive.config import get_settings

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


def test_password_rotation_migrates_existing_login_to_database_scope(db, client):
    account, conversation = _seed(db)
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}
    response = client.post(
        "/api/v1/channels",
        json={"name": "Legacy role", "account_id": account.id, "conversation_ids": [conversation.id]},
        headers=headers,
    )
    assert response.status_code == 200
    payload = response.json()
    channel_id = payload["id"]
    scoped_role = payload["db_role"]
    legacy_role = f"wa_channel_{channel_id}"
    db.execute(text(f'ALTER ROLE "{scoped_role}" RENAME TO "{legacy_role}"'))
    record = db.get(ChannelDbRole, channel_id)
    record.role_name = legacy_role
    schema = record.schema_name
    db.commit()

    rotated = client.post(f"/api/v1/channels/{channel_id}/rotate-db-password", headers=headers)
    assert rotated.status_code == 200
    assert rotated.json()["db_role"] == scoped_role
    assert rotated.json()["db_password"] != payload["db_password"]
    assert db.scalar(
        text("SELECT has_schema_privilege(:role, :schema_name, 'USAGE')"),
        {"role": legacy_role, "schema_name": schema},
    ) is False
    assert db.scalar(text("SELECT rolcanlogin FROM pg_roles WHERE rolname = :role"), {"role": scoped_role}) is True
    db.execute(text(f'DROP ROLE "{legacy_role}"'))
    db.commit()
    assert client.delete(f"/api/v1/channels/{channel_id}", headers=headers).status_code == 200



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


def _create_channel(client, csrf, account, conversation, **overrides):
    payload = {
        "name": f"Access {uuid.uuid4().hex[:6]}",
        "account_id": account.id,
        "enabled": False,
        "conversation_ids": [conversation.id],
    }
    payload.update(overrides)
    response = client.post(
        "/api/v1/channels",
        json=payload,
        headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _free_port() -> int:
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_default_channel_shares_main_port_without_allocating_a_port(db, client):
    account, conversation = _seed(db)
    csrf = _login(client)
    created = _create_channel(client, csrf, account, conversation)

    assert created["share_main_port"] is True
    assert created["api_port"] is None
    assert created["api_status"] == "shared"
    assert created["api_access"]["main_port_ready"] is True
    assert created["api_access"]["main_port_uses_current_origin"] is (
        get_settings().channel_public_url is None
    )
    assert created["api_access"]["dedicated_enabled"] is False
    assert created["api_access"]["dedicated_state"] == "disabled"

    token = created["api_token"]
    health = client.get("/api/channel/v1/health", headers={"X-Channel-Token": token})
    assert health.status_code == 200
    sources = client.get(
        "/api/channel/v1/sources", headers={"X-Channel-Token": token}
    )
    assert sources.status_code == 200
    assert [item["conversation_id"] for item in sources.json()] == [conversation.id]

    detail = client.get(f"/api/v1/channels/{created['id']}").json()
    assert detail["api_access"] == created["api_access"]
    assert detail["db_access"]["schema_name"] == f"channel_{created['id']}"
    assert detail["db_access"]["views"] == [
        "v_messages",
        "v_sources",
        "v_message_media",
    ]


def test_main_port_tokens_only_expose_their_own_sources(db, client):
    account_a, conversation_a = _seed(db)
    account_b, conversation_b = _seed(db)
    first_message = Message(
        account_id=account_a.id,
        conversation_id=conversation_a.id,
        server_id=900001,
        source_db="message/message_0.db",
        source_table="Msg_a",
        source_generation="gen:a",
        local_id=1,
        local_type=1,
        base_type=1,
        sub_type=0,
        create_time=datetime.now(timezone.utc),
        sender_username="a",
        sender_display_name="A",
        is_self=False,
        msg_type="文本",
        content_text="only-a",
        content_json={},
        content_hash="hash-a",
    )
    db.add(first_message)
    db.commit()

    csrf = _login(client)
    first = _create_channel(client, csrf, account_a, conversation_a)
    second = _create_channel(client, csrf, account_b, conversation_b)

    sources_first = client.get(
        "/api/channel/v1/sources",
        headers={"X-Channel-Token": first["api_token"]},
    ).json()
    sources_second = client.get(
        "/api/channel/v1/sources",
        headers={"X-Channel-Token": second["api_token"]},
    ).json()
    assert [row["conversation_id"] for row in sources_first] == [conversation_a.id]
    assert [row["conversation_id"] for row in sources_second] == [conversation_b.id]

    foreign = client.get(
        "/api/channel/v1/messages",
        params={"conversation_id": conversation_b.id},
        headers={"X-Channel-Token": first["api_token"]},
    )
    assert foreign.status_code == 200
    assert foreign.json()["messages"] == []


def test_dedicated_port_requires_an_explicit_request_and_rejects_conflicts(db, client):
    account, conversation = _seed(db)
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}
    port = _free_port()
    created = _create_channel(client, csrf, account, conversation, api_port=port)

    assert created["api_port"] == port
    assert created["share_main_port"] is False
    assert client.get(
        "/api/channel/v1/health", headers={"X-Channel-Token": created["api_token"]}
    ).status_code == 403
    assert created["api_status"] == "restart_required"
    assert created["api_access"]["dedicated_enabled"] is True
    assert created["api_access"]["dedicated_port"] == port
    settings = get_settings()
    assert created["api_access"]["bind_host"] == settings.channel_bind_host
    assert created["api_access"]["loopback_only"] is (
        settings.channel_bind_host in {"127.0.0.1", "localhost", "::1"}
    )
    # The test process does not start dedicated listeners.
    assert created["api_access"]["dedicated_state"] in {
        "listener_disabled",
        "restart_required",
    }

    conflict = client.post(
        "/api/v1/channels",
        json={
            "name": "conflict",
            "account_id": account.id,
            "conversation_ids": [conversation.id],
            "api_port": port,
        },
        headers=headers,
    )
    assert conflict.status_code == 409

    main_port_conflict = client.post(
        "/api/v1/channels",
        json={
            "name": "main port conflict",
            "account_id": account.id,
            "conversation_ids": [conversation.id],
            "api_port": get_settings().port,
        },
        headers=headers,
    )
    assert main_port_conflict.status_code == 409

    auto = client.post(
        "/api/v1/channels",
        json={
            "name": "auto port",
            "account_id": account.id,
            "conversation_ids": [conversation.id],
            "api_auto_port": True,
        },
        headers=headers,
    )
    assert auto.status_code == 200, auto.text
    auto_port = auto.json()["api_port"]
    assert auto_port is not None
    assert settings.channel_port_start <= auto_port <= settings.channel_port_end


def test_update_preserves_or_removes_dedicated_port(db, client):
    account, conversation = _seed(db)
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}
    port = _free_port()
    created = _create_channel(client, csrf, account, conversation, api_port=port, share_main_port=True)
    channel_id = created["id"]

    renamed = client.put(
        f"/api/v1/channels/{channel_id}",
        json={"name": "renamed"},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["api_port"] == port

    other = _free_port()
    while other == port:
        other = _free_port()
    changed = client.put(
        f"/api/v1/channels/{channel_id}",
        json={"api_port": other},
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["api_port"] == other
    assert changed.json()["api_status"] == "restart_required"

    removed = client.put(
        f"/api/v1/channels/{channel_id}",
        json={"api_port": None},
        headers=headers,
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["api_port"] is None
    assert removed.json()["api_status"] == "shared"
    assert removed.json()["api_access"]["restart_required"] is False

    no_access = client.put(
        f"/api/v1/channels/{channel_id}",
        json={"share_main_port": False, "api_port": None},
        headers=headers,
    )
    assert no_access.status_code == 400

    auto = client.put(
        f"/api/v1/channels/{channel_id}",
        json={"share_main_port": False},
        headers=headers,
    )
    assert auto.status_code == 200, auto.text
    assert auto.json()["api_port"] is not None
    assert auto.json()["share_main_port"] is False

    client.delete(f"/api/v1/channels/{channel_id}", headers=headers)


def test_composite_cursor_handles_midnight_and_same_second(db, client):
    account, conversation = _seed(db)
    times = [
        datetime(2026, 12, 5, 23, 59, 59, tzinfo=timezone.utc),
        datetime(2026, 12, 6, 0, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 6, 0, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 6, 0, 0, 1, tzinfo=timezone.utc),
        datetime(2026, 12, 6, 0, 0, 1, tzinfo=timezone.utc),
    ]
    expected = []
    for index, create_time in enumerate(times, start=1):
        row = Message(
            account_id=account.id,
            conversation_id=conversation.id,
            server_id=910000 + index,
            source_db="message/message_0.db",
            source_table="Msg_cursor",
            source_generation="gen:cursor",
            local_id=index,
            local_type=1,
            base_type=1,
            sub_type=0,
            create_time=create_time,
            sender_username="cursor",
            sender_display_name="Cursor",
            is_self=False,
            msg_type="文本",
            content_text=f"cursor-{index}",
            content_json={},
            content_hash=f"cursor-{index}",
        )
        db.add(row)
        expected.append(row)
    db.commit()
    expected_ids = sorted((row.id, row.create_time) for row in expected)

    csrf = _login(client)
    created = _create_channel(client, csrf, account, conversation)
    channel_id = created["id"]
    collected = []
    cursor = {}
    for _ in range(10):
        response = client.get(
            f"/api/v1/channels/{channel_id}/messages",
            params={"conversation_id": conversation.id, "limit": 2, **cursor},
        )
        assert response.status_code == 200, response.text
        page = response.json()
        collected = [item["id"] for item in page["messages"]] + collected
        if not page["has_more"]:
            break
        cursor = {
            "before_id": page["next_before_id"],
            "before_time": page["next_before_time"],
        }
    assert len(collected) == len(set(collected)) == len(expected)
    assert collected == [item_id for item_id, _ in expected_ids]


def test_rotate_token_invalidates_the_previous_credential(db, client):
    account, conversation = _seed(db)
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}
    created = _create_channel(client, csrf, account, conversation)
    old_token = created["api_token"]
    assert client.get(
        "/api/channel/v1/sources", headers={"X-Channel-Token": old_token}
    ).status_code == 200

    rotated = client.post(
        f"/api/v1/channels/{created['id']}/rotate-token", headers=headers
    )
    assert rotated.status_code == 200, rotated.text
    new_token = rotated.json()["api_token"]
    assert new_token != old_token

    assert client.get(
        "/api/channel/v1/sources", headers={"X-Channel-Token": old_token}
    ).status_code == 401
    refreshed = client.get(
        "/api/channel/v1/sources", headers={"X-Channel-Token": new_token}
    )
    assert refreshed.status_code == 200
    assert [row["conversation_id"] for row in refreshed.json()] == [conversation.id]
