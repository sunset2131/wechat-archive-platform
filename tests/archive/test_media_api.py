from __future__ import annotations

import hashlib
import io
import sqlite3
import struct
import threading
import uuid
from zipfile import ZipFile
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from sqlalchemy import select

from wechat_mobile_office_archive.api.channel_ports import _ChannelHandler
from wechat_mobile_office_archive.archive.media import process_temp_image_candidate
from wechat_mobile_office_archive.archive.temp_media import index_temp_images
from wechat_mobile_office_archive.collector.media import store_asset
from wechat_mobile_office_archive.config import get_settings
from wechat_mobile_office_archive.db.models import (
    Account,
    Channel,
    ChannelSource,
    Conversation,
    MediaAsset,
    MediaBackfill,
    Message,
    MessageMedia,
)
from wechat_mobile_office_archive.worker.media_backfill import claim_media_backfill, execute_media_backfill
from wechat_mobile_office_archive.worker.media_temp_scan import reset_temp_media_scan_state, scan_temp_media_once


def _login(client):
    settings = get_settings()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf"]


def _seed_image(db, source_type="wechat"):
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_media_{suffix}", display_name="Media Test", source_type=source_type)
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username=f"chat_{suffix}",
        display_name="Media Chat",
        kind="private",
        is_group=False,
        last_message_preview="[图片]",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()
    message = Message(
        account_id=account.id,
        conversation_id=conversation.id,
        server_id=123456789012345600 + int(suffix[:3], 16),
        source_db="message/message_0.db",
        source_table="Msg_image",
        source_generation="gen:t0",
        local_id=1,
        local_type=3,
        base_type=3,
        sub_type=0,
        create_time=datetime.now(timezone.utc),
        sender_username="peer",
        sender_display_name="Peer",
        is_self=False,
        msg_type="图片",
        content_text="[图片]",
        content_json={"media_type": "image"},
        content_hash=uuid.uuid4().hex,
    )
    db.add(message)
    db.commit()
    return account, conversation, message


@pytest.mark.parametrize("source_type", ["wechat", "mobile_office"])
def test_message_media_admin_and_channel_token_access(db, client, monkeypatch, tmp_path, source_type):
    media_dir = tmp_path / "media"
    monkeypatch.setattr(get_settings(), "media_dir", media_dir)
    image = b"\xff\xd8\xffmedia-fixture-" + uuid.uuid4().hex.encode("ascii")
    relative, mime, size, width, height = store_asset(
        image, media_dir, max_bytes=1024
    )
    account, conversation, message = _seed_image(db, source_type)
    digest = sha256(image).hexdigest()
    asset = MediaAsset(
        sha256=digest,
        relative_path=relative,
        mime_type=mime,
        size_bytes=size,
        width=width,
        height=height,
    )
    db.add(asset)
    db.flush()
    media = MessageMedia(
        message_id=message.id,
        asset_id=asset.id,
        variant="original",
        status="available",
    )
    db.add(media)
    db.commit()

    csrf = _login(client)
    admin_headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}
    created = client.post(
        "/api/v1/channels",
        json={
            "name": f"Media Channel {uuid.uuid4().hex[:6]}",
            "account_id": account.id,
            "conversation_ids": [conversation.id],
            "share_main_port": True,
        },
        headers=admin_headers,
    )
    assert created.status_code == 200, created.text
    channel = created.json()
    channel_id = channel["id"]
    media_url = f"/api/v1/channels/{channel_id}/media/{media.id}"

    messages = client.get(
        f"/api/v1/channels/{channel_id}/messages",
        params={"conversation_id": conversation.id},
    )
    assert messages.status_code == 200
    assert messages.json()["messages"][0]["media"][0]["url"] == media_url
    assert messages.json()["messages"][0]["media"][0]["source"] == "local"
    image_response = client.get(media_url)
    assert image_response.status_code == 200
    assert image_response.content == image
    assert image_response.headers["etag"] == f'"{digest}"'
    assert image_response.headers["x-content-type-options"] == "nosniff"
    assert client.get(media_url, headers={"If-None-Match": f'"{digest}"'}).status_code == 304

    channel_headers = {"X-Channel-Token": channel["api_token"]}
    token_messages = client.get(
        "/api/channel/v1/messages",
        params={"conversation_id": conversation.id},
        headers=channel_headers,
    )
    assert token_messages.status_code == 200
    token_media_url = token_messages.json()["messages"][0]["media"][0]["url"]
    assert client.get(token_media_url, headers=channel_headers).content == image
    assert client.get(token_media_url, headers={"X-Channel-Token": "invalid"}).status_code == 401

    if source_type == "mobile_office":
        exported = client.post(
            f"/api/v1/channels/{channel_id}/exports/download", headers=admin_headers,
            json={"conversation_ids": [conversation.id], "format": "json", "include_images": True},
        )
        assert exported.status_code == 200, exported.text if exported.status_code != 200 else ""
        with ZipFile(io.BytesIO(exported.content)) as bundle:
            assert bundle.read(f"images/{asset.id}.jpg") == image

        handler = type("DedicatedMobileMediaHandler", (_ChannelHandler,), {"channel_id": channel_id})
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            port = server.server_address[1]
            db.get(Channel, channel_id).api_port = port
            db.commit()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as connection:
                    connection.request("GET", f"/v1/media/{media.id}", headers=channel_headers)
                    response = connection.getresponse()
                    assert response.status == 200
                    assert response.read() == image
                changed = client.put(
                    f"/api/v1/channels/{channel_id}", headers=admin_headers,
                    json={"content_regex_enabled": True, "content_regex": "^unmatched$"},
                )
                assert changed.status_code == 200, changed.text
                cached_headers = {**channel_headers, "If-None-Match": f'"{digest}"'}
                assert client.get(media_url, headers=cached_headers).status_code == 404
                assert client.get(token_media_url, headers=cached_headers).status_code == 404
                with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as connection:
                    connection.request("GET", f"/v1/media/{media.id}", headers=cached_headers)
                    response = connection.getresponse()
                    assert response.status == 404
                    response.read()
            finally:
                server.shutdown()
                thread.join(timeout=3)
                db.refresh(db.get(Channel, channel_id))
                db.get(Channel, channel_id).api_port = None
                db.commit()

    removed = client.put(
        f"/api/v1/channels/{channel_id}",
        json={"conversation_ids": []},
        headers=admin_headers,
    )
    assert removed.status_code == 200, removed.text
    assert client.get(token_media_url, headers=channel_headers).status_code == 404

    backfill = client.post(
        f"/api/v1/channels/{channel_id}/media-backfill/start",
        json={},
        headers=admin_headers,
    )
    assert backfill.status_code == 200, backfill.text
    assert backfill.json()["status"] == "pending"
    assert client.get(f"/api/v1/channels/{channel_id}/media-backfill").json()["id"] == backfill.json()["id"]
    assert client.post(
        f"/api/v1/channels/{channel_id}/media-backfill/pause", headers=admin_headers
    ).status_code == 200
    assert client.post(
        f"/api/v1/channels/{channel_id}/media-backfill/resume", headers=admin_headers
    ).status_code == 200

    job = db.get(MediaBackfill, backfill.json()["id"])
    job.status = "completed"
    job.finished_at = datetime.now(timezone.utc)
    db.commit()


def test_backfill_worker_processes_archived_image_from_checkpoint(db, monkeypatch, tmp_path):
    media_dir = tmp_path / "archive-media"
    monkeypatch.setattr(get_settings(), "media_dir", media_dir)
    account, conversation, _ = _seed_image(db)
    jpeg = b"\xff\xd8\xffbackfill-image"
    md5 = hashlib.md5(jpeg).hexdigest()
    account.db_dir = str(tmp_path / "wxid" / "db_storage")
    talker_hash = hashlib.md5(conversation.username.encode("utf-8")).hexdigest()
    image_dir = Path(account.db_dir).parent / "msg" / "attach" / talker_hash / "2026-11" / "Img"
    image_dir.mkdir(parents=True)
    (image_dir / "indexed_h.dat").write_bytes(jpeg)
    index_path = Path(account.db_dir) / "hardlink" / "hardlink.db"
    index_path.parent.mkdir(parents=True)
    with closing(sqlite3.connect(index_path)) as image_index, image_index:
        image_index.executescript(
            """CREATE TABLE dir2id(username TEXT PRIMARY KEY);
               CREATE TABLE image_hardlink_info_v4(md5 TEXT, file_name TEXT, dir1 INT, dir2 INT);"""
        )
        image_index.executemany(
            "INSERT INTO dir2id(rowid, username) VALUES (?, ?)",
            [(1, talker_hash), (2, "2026-11")],
        )
        image_index.execute(
            "INSERT INTO image_hardlink_info_v4 VALUES (?, 'indexed_h.dat', 1, 2)", (md5,)
        )
    db.add(account)
    db.flush()
    message = db.scalar(
        select(Message).where(Message.conversation_id == conversation.id)
    )
    message.content_json = {"media_type": "image", "md5": md5}
    message.create_time = datetime(2026, 12, 6, tzinfo=timezone.utc)
    channel = Channel(
        name=f"Backfill {uuid.uuid4().hex[:6]}",
        slug=f"backfill-{uuid.uuid4().hex[:8]}",
        account_id=account.id,
        enabled=False,
        interval_minutes=15,
        weekdays=[1, 2, 3, 4, 5, 6, 7],
        timezone="Asia/Shanghai",
        api_status="shared",
        share_main_port=True,
    )
    db.add(channel)
    db.flush()
    db.add(
        ChannelSource(
            channel_id=channel.id,
            conversation_id=conversation.id,
            account_id=account.id,
            last_known_name=conversation.display_name,
        )
    )
    job = MediaBackfill(
        channel_id=channel.id,
        status="pending",
        status_counts={},
        whitelist_version=channel.whitelist_version,
    )
    db.add(job)
    db.commit()
    job_id = job.id

    worker_id = f"test-worker-{uuid.uuid4().hex}"
    with db.begin():
        claimed = claim_media_backfill(db, worker_id)
    assert claimed == job_id
    execute_media_backfill(job_id, worker_id)

    db.expire_all()
    finished = db.get(MediaBackfill, job_id)
    assert finished.status == "completed"
    assert finished.processed_messages == 1
    assert finished.status_counts == {"available": 1}
    stored = db.scalar(
        select(MessageMedia).where(
            MessageMedia.message_id == message.id,
            MessageMedia.variant == "original",
        )
    )
    assert stored.status == "available"
    asset = db.get(MediaAsset, stored.asset_id)
    assert Path(media_dir, asset.relative_path).read_bytes() == jpeg


def test_temp_image_candidate_is_archived_for_matching_message_md5(
    db, monkeypatch, tmp_path
):
    media_dir = tmp_path / "archive-media"
    monkeypatch.setattr(get_settings(), "media_dir", media_dir)
    account, conversation, message = _seed_image(db)
    db_root = tmp_path / "wechat-account" / "db_storage"
    account.db_dir = str(db_root)
    image = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
        + struct.pack(">II", 1, 1)
        + b"matching-image-payload"
    )
    message.content_json = {
        "media_type": "image",
        "md5": hashlib.md5(image).hexdigest(),
    }
    image_path = db_root.parent / "temp" / "InputTemp" / "random-name.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(image)
    db.commit()

    indexed = index_temp_images(
        image_path.parents[1],
        account_config=None,
        wechat_root=db_root.parent,
        max_file_bytes=1024,
        max_files=20,
        max_read_bytes=4096,
    )
    candidate = indexed.by_md5[message.content_json["md5"]][0]
    status_counts = process_temp_image_candidate(db, account, message, candidate)

    assert status_counts == {"available": 1}
    stored = db.scalar(
        select(MessageMedia).where(
            MessageMedia.message_id == message.id,
            MessageMedia.variant == "original",
        )
    )
    assert stored is not None and stored.status == "available"
    asset = db.get(MediaAsset, stored.asset_id)
    assert Path(media_dir, asset.relative_path).read_bytes() == image


def test_worker_temp_scan_archives_whitelisted_message(db, monkeypatch, tmp_path):
    reset_temp_media_scan_state()
    media_dir = tmp_path / "archive-media"
    monkeypatch.setattr(get_settings(), "media_dir", media_dir)
    account, conversation, message = _seed_image(db)
    db_root = tmp_path / "wechat-account" / "db_storage"
    account.db_dir = str(db_root)
    image = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
        + struct.pack(">II", 1, 1)
        + b"worker-temp-image"
    )
    message.content_json = {
        "media_type": "image",
        "md5": hashlib.md5(image).hexdigest(),
    }
    image_path = db_root.parent / "temp" / "InputTemp" / "unrelated-filename.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(image)
    channel = Channel(
        name=f"Temp Media {uuid.uuid4().hex[:6]}",
        slug=f"temp-media-{uuid.uuid4().hex[:8]}",
        account_id=account.id,
        enabled=False,
        interval_minutes=15,
        weekdays=[1, 2, 3, 4, 5, 6, 7],
        timezone="Asia/Shanghai",
        api_status="shared",
        share_main_port=True,
    )
    db.add(channel)
    db.flush()
    db.add(
        ChannelSource(
            channel_id=channel.id,
            conversation_id=conversation.id,
            account_id=account.id,
            last_known_name=conversation.display_name,
        )
    )
    unlisted_conversation = Conversation(
        account_id=account.id,
        username=f"unlisted_{uuid.uuid4().hex[:8]}",
        display_name="Unlisted Chat",
        kind="private",
        is_group=False,
        last_message_preview="[图片]",
        unread_count=0,
    )
    db.add(unlisted_conversation)
    db.flush()
    unlisted_message = Message(
        account_id=account.id,
        conversation_id=unlisted_conversation.id,
        server_id=223456789012345600,
        source_db="message/message_0.db",
        source_table="Msg_image",
        source_generation="gen:unlisted",
        local_id=2,
        local_type=3,
        base_type=3,
        sub_type=0,
        create_time=datetime.now(timezone.utc),
        sender_username="peer",
        sender_display_name="Peer",
        is_self=False,
        msg_type="图片",
        content_text="[图片]",
        content_json=message.content_json,
        content_hash=uuid.uuid4().hex,
    )
    db.add(unlisted_message)
    db.commit()

    assert scan_temp_media_once(account.id, force=True) == 1
    stored = db.scalar(
        select(MessageMedia).where(
            MessageMedia.message_id == message.id,
            MessageMedia.variant == "original",
        )
    )
    assert stored is not None and stored.status == "available"
    asset = db.get(MediaAsset, stored.asset_id)
    assert Path(media_dir, asset.relative_path).read_bytes() == image
    assert db.scalar(
        select(MessageMedia.id).where(MessageMedia.message_id == unlisted_message.id)
    ) is None
    assert scan_temp_media_once(account.id, force=True) == 0
    reset_temp_media_scan_state()
