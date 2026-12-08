from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from wechat_archive.config import get_settings
from wechat_archive.db.models import (
    Account,
    Channel,
    ChannelSource,
    Conversation,
    MediaWarmupJob,
    Message,
)
from wechat_archive.db.session import session_scope


def _login(client):
    settings = get_settings()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf"]


def _seed_pending_image(db):
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_warmup_{suffix}", display_name="Warmup")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username=f"warmup_{suffix}@chatroom",
        display_name="待补采群",
        kind="group",
        is_group=True,
        last_message_preview="",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()
    message = Message(
        account_id=account.id,
        conversation_id=conversation.id,
        server_id=1,
        source_db="message/message_0.db",
        source_table="Msg_x",
        source_generation="gen:warmup",
        local_id=1,
        local_type=3,
        base_type=3,
        sub_type=0,
        create_time=datetime(2026, 11, 20, 4, 0, tzinfo=timezone.utc),
        sender_username="other",
        sender_display_name="Other",
        is_self=False,
        msg_type="图片",
        content_text="[图片]",
        content_json={"md5": "a" * 32},
        content_hash="warmup-hash",
    )
    db.add(message)
    db.flush()
    channel = Channel(
        name=f"Warmup {suffix}",
        slug=f"warmup-{suffix}",
        account_id=account.id,
        enabled=True,
        interval_minutes=10,
        timezone="Asia/Shanghai",
        whitelist_version=1,
    )
    db.add(channel)
    db.flush()
    db.add(
        ChannelSource(
            channel_id=channel.id,
            conversation_id=conversation.id,
            account_id=account.id,
            last_known_name="待补采群",
        )
    )
    db.commit()
    return channel


def test_media_warmup_plan_and_job_lifecycle(db, client):
    channel = _seed_pending_image(db)
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}

    plan = client.get(f"/api/v1/channels/{channel.id}/media-warmup")
    assert plan.status_code == 200, plan.text
    body = plan.json()
    assert body["pending_total"] == 1
    assert body["job"] is None
    assert body["groups"][0]["month"] == "2026-11"

    started = client.post(
        f"/api/v1/channels/{channel.id}/media-warmup/start",
        json={"mode": "sweep"},
        headers=headers,
    )
    assert started.status_code == 200, started.text
    job = started.json()
    assert job["status"] == "pending"
    assert job["pending_total"] == 1

    conflict = client.post(
        f"/api/v1/channels/{channel.id}/media-warmup/start",
        json={"mode": "watch", "minutes": 5},
        headers=headers,
    )
    assert conflict.status_code == 409

    stopped = client.post(
        f"/api/v1/channels/{channel.id}/media-warmup/stop", headers=headers
    )
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["status"] == "cancelled"

    assert db.scalar(select(MediaWarmupJob).where(MediaWarmupJob.id == job["id"])) is not None


def test_media_warmup_requires_channel(db, client):
    csrf = _login(client)
    missing = client.get("/api/v1/channels/999999/media-warmup")
    assert missing.status_code == 404
    start_missing = client.post(
        "/api/v1/channels/999999/media-warmup/start",
        json={"mode": "sweep"},
        headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"},
    )
    assert start_missing.status_code == 404


def test_execute_warmup_completes_when_nothing_pending(db, client):
    from wechat_archive.worker.media_warmup import claim_media_warmup, execute_media_warmup

    channel = _seed_pending_image(db)
    job = MediaWarmupJob(
        channel_id=channel.id,
        mode="sweep",
        minutes=1,
        status="pending",
        pending_total=0,
        pending_remaining=0,
    )
    db.add(job)
    db.commit()
    with session_scope() as session:
        claimed = claim_media_warmup(session, "test-worker")
    assert claimed == job.id
    # The seeded message has no local file, so one sweep finishes with zero hits.
    execute_media_warmup(job.id, "test-worker")
    with session_scope() as session:
        finished = session.get(MediaWarmupJob, job.id)
        assert finished.status == "completed"
        assert finished.matched == 0
        assert finished.finished_at is not None
        assert finished.pending_remaining >= 0
