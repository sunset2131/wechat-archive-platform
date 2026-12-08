"""PostgreSQL regex visibility across archive entry points."""

import json
import threading
from hashlib import sha256
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest
from sqlalchemy import select, text, update

from tests.archive.test_archive_queries import add_message, login, seed_channel
from wechat_mobile_office_archive.api import exports
from wechat_mobile_office_archive.api.channel_ports import _ChannelHandler, _ExclusiveHTTPServer
from wechat_mobile_office_archive.config import get_settings
from wechat_mobile_office_archive.db.models import (
    Channel,
    ChannelSource,
    MediaAsset,
    Message,
    MessageMedia,
)
from wechat_mobile_office_archive.db.session import session_scope
from wechat_mobile_office_archive.services import message_visibility
from wechat_mobile_office_archive.services.channel_db import create_channel_db, drop_channel_db


def test_regex_intersection_pagination_and_errors_across_http(db, client):
    channel, conversation, token = seed_channel(db)
    first = add_message(db, conversation, 1, "工单 AbC 123", 1)
    second = add_message(db, conversation, 2, "工单 abc 456", 1)
    add_message(db, conversation, 3, "other abc 789", 1)
    add_message(db, conversation, 4, "工单 xyz 789", 1)
    channel.content_regex_enabled = True
    channel.content_regex = "^工单"
    db.commit()
    headers = login(client)
    response = client.post("/api/v1/tokens", headers=headers, json={
        "name": "Regex test", "channel_id": channel.id, "scopes": ["read"],
    })
    bearer = {"Authorization": f"Bearer {response.json()['token']}"}
    for path, extra, auth in [
        (f"/api/v1/channels/{channel.id}/messages", {}, {}),
        ("/api/channel/v1/messages", {}, {"X-Channel-Token": token}),
        ("/api/v1/reader/messages", {"channel_id": channel.id}, bearer),
    ]:
        params = dict(conversation_id=conversation.id, content_regex="abc [[:digit:]]+", limit=1, **extra)
        page = client.get(path, params=params, headers=auth)
        assert page.status_code == 200, page.text
        value = page.json()
        assert [row["id"] for row in value["messages"]] == [second.id]
        older = client.get(path, headers=auth, params={
            **params, "before_id": value["next_before_id"], "before_time": value["next_before_time"],
        })
        assert [row["id"] for row in older.json()["messages"]] == [first.id]
        for invalid in ("[", "x" * 513, "a\0b"):
            assert client.get(path, params={**params, "content_regex": invalid}, headers=auth).status_code == 422
        assert client.get(path, params={**params, "content_regex": "😀" * 512}, headers=auth).status_code == 200


def test_regex_channel_updates_restore_history_and_clear_summary(db, client):
    channel, conversation, _ = seed_channel(db)
    add_message(db, conversation, 1, "Visible", 1)
    add_message(db, conversation, 2, "hidden secret", 2)
    conversation.last_message_preview = "hidden secret"
    db.commit()
    headers = login(client)
    path = f"/api/v1/channels/{channel.id}"
    initial = client.get(path).json()
    for payload in (
        {"content_regex_enabled": True},
        {"content_regex_enabled": None},
        {"content_regex": "["},
        {"content_regex": "a\0b"},
        {"content_regex_enabled": True, "content_regex": "\t\n "},
    ):
        assert client.put(path, headers=headers, json=payload).status_code == 422
    saved = client.put(path, headers=headers, json={"content_regex": "^visible$"})
    assert saved.status_code == 200, saved.text
    enabled = client.put(path, headers=headers, json={"content_regex_enabled": True})
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["visibility_version"] == initial["visibility_version"] + 2
    source = client.get(path + "/sources").json()[0]
    assert source["archived_count"] == 1
    assert source["last_message_preview"] == "Visible"
    assert client.put(path, headers=headers, json={"content_regex": "^no-match$"}).status_code == 200
    source = client.get(path + "/sources").json()[0]
    assert source["archived_count"] == 0
    assert source["last_message_preview"] == ""
    assert source["last_message_at"] is None
    assert client.put(path, headers=headers, json={"content_regex_enabled": False}).status_code == 200
    assert client.get(path + "/sources").json()[0]["archived_count"] == 2
    db.refresh(channel)
    assert channel.whitelist_version == initial["whitelist_version"]
    assert db.scalar(select(text("count(*)")).select_from(Message).where(Message.conversation_id == conversation.id)) == 2


def test_regex_media_reauthorization_and_sql_views(db, client, monkeypatch, tmp_path):
    channel, conversation, token = seed_channel(db)
    message = add_message(db, conversation, 1, "picture", 1, base_type=3)
    other = Channel(account_id=channel.account_id, name="Other", slug="regex-" + token, enabled=False)
    db.add(other)
    db.flush()
    db.add(ChannelSource(channel_id=other.id, account_id=channel.account_id, conversation_id=conversation.id))
    image = b"\xff\xd8\xffregex example" + token.encode()
    digest = sha256(image).hexdigest()
    monkeypatch.setattr(get_settings(), "media_dir", tmp_path)
    filename = digest + ".jpg"
    (tmp_path / filename).write_bytes(image)
    asset = MediaAsset(sha256=digest, relative_path=filename, mime_type="image/jpeg", size_bytes=len(image))
    db.add(asset)
    db.flush()
    media = MessageMedia(message_id=message.id, variant="original", status="available", asset_id=asset.id)
    db.add(media)
    db.commit()
    headers = login(client)
    role, _ = create_channel_db(db, channel)
    db.commit()
    try:
        admin_path = f"/api/v1/channels/{channel.id}/media/{media.id}"
        shared_path = f"/api/channel/v1/media/{media.id}"
        shared = {"X-Channel-Token": token}
        initial = client.get(admin_path)
        assert initial.status_code == 200
        assert "no-cache" in initial.headers["cache-control"]
        etag = initial.headers["etag"]
        assert client.get(admin_path, headers={"If-None-Match": etag}).status_code == 304
        response = client.put(f"/api/v1/channels/{channel.id}", headers=headers, json={
            "content_regex_enabled": True, "content_regex": "^secret$",
        })
        assert response.status_code == 200, response.text
        assert client.get(admin_path, headers={"If-None-Match": etag}).status_code == 404
        assert client.get(shared_path, headers={**shared, "If-None-Match": etag}).status_code == 404
        assert client.get(f"/api/v1/channels/{other.id}/media/{media.id}").status_code == 200
        db.execute(text(f'SET LOCAL ROLE "{role}"'))
        assert db.scalar(text(f"SELECT count(*) FROM channel_{channel.id}.v_messages")) == 0
        assert db.scalar(text(f"SELECT count(*) FROM channel_{channel.id}.v_message_media")) == 0
        db.execute(text("RESET ROLE"))
        assert db.scalar(text("SELECT count(*) FROM v_messages WHERE channel_id=:id"), {"id": other.id}) == 1
        summary = db.execute(text("SELECT archived_count, last_message_preview FROM v_conversations WHERE channel_id=:id"), {"id": channel.id}).one()
        assert tuple(summary) == (0, "")
    finally:
        db.rollback()
        drop_channel_db(db, channel)
        db.commit()


def test_regex_exports_and_visibility_change_during_generation(db, client, monkeypatch):
    channel, conversation, _ = seed_channel(db)
    selected = add_message(db, conversation, 1, "allowed abc", 1)
    add_message(db, conversation, 2, "allowed xyz", 1)
    add_message(db, conversation, 3, "hidden abc", 1)
    channel.content_regex_enabled = True
    channel.content_regex = "^allowed"
    db.commit()
    path = f"/api/v1/channels/{channel.id}/exports"
    headers = login(client)
    payload = {"conversation_ids": [conversation.id], "format": "json", "content_regex": "abc$"}
    assert client.post(path + "/preview", headers=headers, json=payload).json()["message_count"] == 1
    download = client.post(path + "/download", headers=headers, json=payload)
    assert [row["message_id"] for row in download.json()] == [selected.id]
    assert client.post(path + "/preview", headers=headers, json={**payload, "content_regex": "["}).status_code == 422
    write = exports._write_export

    def write_and_change(*args):
        write(*args)
        with session_scope() as other:
            other.execute(update(Channel).where(Channel.id == channel.id).values(
                visibility_version=Channel.visibility_version + 1,
                content_regex="^hidden",
            ))

    monkeypatch.setattr(exports, "_write_export", write_and_change)
    response = client.post(path + "/download", headers=headers, json=payload)
    assert response.status_code == 409
    assert "content-disposition" not in response.headers


def test_regex_timeout_rolls_back_and_connection_remains_usable(db, client, monkeypatch):
    channel, conversation, _ = seed_channel(db)
    db.commit()
    login(client)
    prepare = message_visibility.prepare_regex_query

    def slow_query(session, *args, **kwargs):
        prepare(session, *args, **kwargs)
        session.execute(text("SELECT pg_sleep(0.05)"))

    monkeypatch.setattr(message_visibility, "REGEX_TIMEOUT_MS", 1)
    monkeypatch.setattr("wechat_mobile_office_archive.api.routes.prepare_regex_query", slow_query)
    path = f"/api/v1/channels/{channel.id}/messages"
    assert client.get(path, params={"conversation_id": conversation.id, "content_regex": "abc"}).status_code == 504
    monkeypatch.setattr("wechat_mobile_office_archive.api.routes.prepare_regex_query", prepare)
    monkeypatch.setattr(message_visibility, "REGEX_TIMEOUT_MS", 2000)
    assert client.get(path, params={"conversation_id": conversation.id}).status_code == 200


def test_dedicated_port_regex_and_media_scope(db, monkeypatch, tmp_path):
    channel, conversation, token = seed_channel(db)
    selected = add_message(db, conversation, 1, "allowed ABC", 1)
    add_message(db, conversation, 2, "hidden abc", 1)
    channel.content_regex_enabled = True
    channel.content_regex = "^allowed"
    handler = type("RegexChannelHandler", (_ChannelHandler,), {"channel_id": channel.id})
    with _ExclusiveHTTPServer(("127.0.0.1", 0), handler) as server:
        channel.api_port = server.server_address[1]
        db.commit()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{channel.api_port}/v1/messages"

        def fetch(pattern):
            query = urlencode({"conversation_id": conversation.id, "content_regex": pattern})
            return urlopen(Request(base + "?" + query, headers={"X-Channel-Token": token}), timeout=5)

        try:
            with fetch("abc$") as response:
                assert [row["id"] for row in json.load(response)["messages"]] == [selected.id]
            with pytest.raises(HTTPError) as error:
                fetch("[")
            assert error.value.code == 422
            assert "正则表达式无效" in json.loads(error.value.read())["detail"]
            with pytest.raises(HTTPError) as too_long:
                fetch("x" * 513)
            assert too_long.value.code == 422
            assert "正则表达式" in json.loads(too_long.value.read())["detail"]
        finally:
            server.shutdown()
            thread.join(timeout=3)
            channel.api_port = None
            db.commit()
