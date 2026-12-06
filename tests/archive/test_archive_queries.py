from __future__ import annotations

import csv
import io
import json
import threading
from datetime import datetime, timezone
from hashlib import sha256
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
from zipfile import ZipFile

from sqlalchemy import update

from wechat_archive.api import exports
from wechat_archive.api.channel_ports import _ChannelHandler, _ExclusiveHTTPServer
from wechat_archive.config import get_settings
from wechat_archive.db.models import (
    Account, AdminUser, Channel, ChannelSource, Conversation, MediaAsset, Message, MessageMedia,
)
from wechat_archive.db.session import session_scope
from wechat_archive.security import hash_password, hash_token


def login(client, username=None, password=None):
    settings = get_settings()
    origin = {"Origin": "http://testserver"}
    response = client.post("/api/v1/auth/login", headers=origin, json={
        "username": username or settings.admin_username,
        "password": password or settings.admin_password,
    })
    assert response.status_code == 200, response.text
    return {**origin, "X-CSRF-Token": response.json()["csrf"]}


def seed_channel(db):
    suffix = uuid4().hex
    account = Account(wxid="test_archive_" + suffix)
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id, username="chat_" + suffix, display_name="Archive test", kind="private",
    )
    channel = Channel(
        account_id=account.id, name="Archive test", slug=suffix, enabled=False,
        share_main_port=True, api_token_hash=hash_token(suffix),
    )
    db.add_all([conversation, channel])
    db.flush()
    db.add(ChannelSource(
        channel_id=channel.id, account_id=account.id, conversation_id=conversation.id,
    ))
    db.commit()
    return channel, conversation, suffix


def add_message(db, conversation, local_id, content, hour, *, base_type=1, sender="alice"):
    message = Message(
        account_id=conversation.account_id, conversation_id=conversation.id,
        source_db="message/message_0.db", source_table="Msg_archive_test",
        source_generation="test", local_id=local_id, local_type=base_type, base_type=base_type,
        create_time=datetime(2026, 10, 1, hour, tzinfo=timezone.utc),
        sender_username=sender, sender_display_name=sender, msg_type="图片" if base_type == 3 else "文本",
        content_text=content,
    )
    db.add(message)
    db.flush()
    return message


def test_favorite_is_idempotent_private_and_requires_csrf(db, client):
    channel, _, _ = seed_channel(db)
    path = f"/api/v1/channels/{channel.id}"
    headers = login(client)
    assert client.put(path + "/favorite").status_code == 403
    for _ in range(2):
        assert client.put(path + "/favorite", headers=headers).json() == {"is_favorite": True}
    assert client.get(path).json()["is_favorite"] is True
    assert client.post(path + "/pause", headers=headers).json()["is_favorite"] is True
    assert next(row for row in client.get("/api/v1/channels").json() if row["id"] == channel.id)["is_favorite"]

    name, password = uuid4().hex, "Second-test-user!"
    another = AdminUser(username=name, password_hash=hash_password(password))
    db.add(another)
    db.commit()
    try:
        login(client, name, password)
        assert client.get(path).json()["is_favorite"] is False
    finally:
        db.delete(another)
        db.commit()
    headers = login(client)
    for _ in range(2):
        assert client.delete(path + "/favorite", headers=headers).json() == {"is_favorite": False}


def test_message_filters_share_scope_and_cursor(db, client):
    channel, conversation, channel_token = seed_channel(db)
    channel2, other, _ = seed_channel(db)
    first = add_message(db, conversation, 1, "Actual %_", 1)
    second = add_message(db, conversation, 2, "ACTUAL %_", 1)
    add_message(db, conversation, 3, "Actual xz", 1)
    add_message(db, conversation, 4, "Actual %_", 1, sender="bob")
    add_message(db, conversation, 5, "Actual %_", 2)
    add_message(db, conversation, 6, "Actual %_", 1, base_type=3)
    add_message(db, other, 1, "%_", 1)
    db.commit()
    admin_headers = login(client)
    response = client.post("/api/v1/tokens", headers=admin_headers, json={
        "name": "Archive-filter test", "channel_id": channel.id, "scopes": ["read"],
    })
    assert response.status_code == 200, response.text
    bearer = {"Authorization": f"Bearer {response.json()['token']}"}
    shared = {"X-Channel-Token": channel_token}
    reader = "/api/v1/reader"
    assert client.get(reader + "/sources", headers=bearer, params={"channel_id": channel2.id}).status_code == 403
    sources = client.get(reader + "/sources", headers=bearer, params={"channel_id": channel.id})
    assert [item["conversation_id"] for item in sources.json()] == [conversation.id]

    criteria = dict(
        conversation_id=conversation.id, q="%_", sender_username="alice", base_type=1,
        start_time="2026-10-01T01:00:00Z", end_time="2026-10-01T02:00:00Z", limit=1,
    )
    for path, extra, auth in [
        (f"/api/v1/channels/{channel.id}/messages", {}, {}),
        ("/api/channel/v1/messages", {}, shared),
        (reader + "/messages", {"channel_id": channel.id}, bearer),
    ]:
        params = {**criteria, **extra}
        page = client.get(path, params=params, headers=auth)
        assert page.status_code == 200, page.text
        value = page.json()
        assert [row["id"] for row in value["messages"]] == [second.id]
        older = client.get(path, headers=auth, params={
            **params, "before_id": value["next_before_id"], "before_time": value["next_before_time"],
        })
        assert [row["id"] for row in older.json()["messages"]] == [first.id]
        assert client.get(path, headers=auth, params={**params, "end_time": "2026-10-01T02:00:00"}).status_code == 422


def test_export_filters_files_and_limits(db, client, monkeypatch, tmp_path):
    channel, conversation, _ = seed_channel(db)
    _, outsider, _ = seed_channel(db)
    text = add_message(db, conversation, 1, "  =SUM(1) <script>alert(1)</script>", 1)
    picture = add_message(db, conversation, 2, "[图片]", 1, base_type=3)
    missing = add_message(db, conversation, 3, "[图片]", 1, base_type=3)
    add_message(db, conversation, 4, "after end", 2)
    monkeypatch.setattr(get_settings(), "media_dir", tmp_path)
    image_bytes = b"\xff\xd8\xff example test image " + uuid4().bytes
    digest = sha256(image_bytes).hexdigest()
    filename = f"{digest}.jpg"
    (tmp_path / filename).write_bytes(image_bytes)
    asset = MediaAsset(
        sha256=digest, relative_path=filename,
        mime_type="image/jpeg", size_bytes=len(image_bytes),
    )
    db.add(asset)
    db.flush()
    db.add(MessageMedia(message_id=picture.id, variant="original", status="available", asset_id=asset.id))
    db.commit()
    headers = login(client)
    path = f"/api/v1/channels/{channel.id}/exports"
    payload = {"conversation_ids": [conversation.id], "end_time": "2026-10-01T02:00:00Z", "format": "json"}

    denied = client.post(path + "/preview", headers=headers, json={
        **payload, "conversation_ids": [conversation.id, outsider.id],
    })
    assert denied.status_code == 403
    preview = client.post(path + "/preview", headers=headers, json=payload)
    assert preview.json() == {"message_count": 3, "row_limit": exports.ROW_LIMIT, "over_limit": False}
    assert client.post(path + "/download", json=payload).status_code == 403
    download = client.post(path + "/download", headers=headers, json=payload)
    assert download.status_code == 200, download.text
    assert [row["message_id"] for row in download.json()] == [text.id, picture.id, missing.id]
    assert download.headers["cache-control"] == "no-store"

    csv_download = client.post(path + "/download", headers=headers, json={**payload, "format": "csv"})
    assert csv_download.status_code == 200
    first = next(csv.DictReader(io.StringIO(csv_download.content.decode("utf-8-sig"))))
    assert first["content_text"].startswith("'  =")

    zip_download = client.post(path + "/download", headers=headers, json={
        **payload, "format": "html", "include_images": True,
    })
    assert zip_download.status_code == 200, zip_download.text
    with ZipFile(io.BytesIO(zip_download.content)) as archive:
        assert archive.read(f"images/{asset.id}.jpg") == image_bytes
        assert b"&lt;script&gt;" in archive.read("messages.html")
        manifest = json.loads(archive.read("media-manifest.json"))
        assert any(item["status"] == "not_archived" and item["message_id"] == missing.id for item in manifest)

    monkeypatch.setattr(exports, "IMAGE_BYTE_LIMIT", 1)
    assert client.post(path + "/download", headers=headers, json={
        **payload, "include_images": True,
    }).status_code == 413
    monkeypatch.setattr(exports, "ROW_LIMIT", 1)
    assert client.post(path + "/preview", headers=headers, json=payload).json()["over_limit"] is True
    assert client.post(path + "/download", headers=headers, json=payload).status_code == 413


def test_dedicated_port_applies_filters(db):
    channel, conversation, token = seed_channel(db)
    selected = add_message(db, conversation, 1, "Match %_", 1)
    add_message(db, conversation, 2, "Match xz", 1)
    handler = type("TestChannelHandler", (_ChannelHandler,), {"channel_id": channel.id})
    with _ExclusiveHTTPServer(("127.0.0.1", 0), handler) as server:
        port = server.server_address[1]
        channel.api_port = port
        db.commit()
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base = f"http://127.0.0.1:{port}/v1/messages"
            headers = {"X-Channel-Token": token}
            params = urlencode({"conversation_id": conversation.id, "q": "%_"})
            with urlopen(Request(f"{base}?{params}", headers=headers), timeout=3) as response:
                assert [row["id"] for row in json.load(response)["messages"]] == [selected.id]
            try:
                urlopen(Request(f"{base}?{params}&base_type=-1", headers=headers), timeout=3)
            except HTTPError as exc:
                assert exc.code == 422
            else:
                raise AssertionError("Invalid filter unexpectedly worked")
        finally:
            server.shutdown()
            worker.join(timeout=3)
            channel.api_port = None
            db.commit()


def test_export_rejects_whitelist_changes_during_generation(db, client, monkeypatch):
    channel, conversation, _ = seed_channel(db)
    add_message(db, conversation, 1, "original scope", 1)
    db.commit()
    original_write = exports._write_export

    def write_then_change_scope(*args):
        original_write(*args)
        with session_scope() as other:
            other.execute(update(Channel).where(Channel.id == channel.id).values(
                whitelist_version=Channel.whitelist_version + 1,
            ))

    monkeypatch.setattr(exports, "_write_export", write_then_change_scope)
    response = client.post(
        f"/api/v1/channels/{channel.id}/exports/download",
        headers=login(client),
        json={"conversation_ids": [conversation.id], "format": "json"},
    )
    assert response.status_code == 409
    assert "content-disposition" not in response.headers
