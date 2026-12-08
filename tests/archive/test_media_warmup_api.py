from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from wechat_mobile_office_archive.config import get_settings
from wechat_mobile_office_archive.db.models import (
    Account,
    Channel,
    ChannelSource,
    Conversation,
    MediaWarmupJob,
    Message,
)
from wechat_mobile_office_archive.db.session import session_scope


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


def test_media_warmup_include_groups_false_skips_plan_parsing(db, client, monkeypatch):
    import wechat_mobile_office_archive.media_warmup.plan as warmup_plan

    channel = _seed_pending_image(db)

    def fail_if_called(*args, **kwargs):
        raise AssertionError("build_plan should be skipped")

    _login(client)
    monkeypatch.setattr(warmup_plan, "build_plan", fail_if_called)
    response = client.get(
        f"/api/v1/channels/{channel.id}/media-warmup?include_groups=false"
    )
    assert response.status_code == 200, response.text
    assert response.json()["pending_total"] == 1
    assert response.json()["groups"] == []


def test_media_maintenance_concurrent_starts_are_serialized(db, client):
    from concurrent.futures import ThreadPoolExecutor

    channel = _seed_pending_image(db)
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}

    def start_warmup():
        return client.post(
            f"/api/v1/channels/{channel.id}/media-warmup/start",
            json={"mode": "sweep"},
            headers=headers,
        )

    def start_backfill():
        return client.post(
            f"/api/v1/channels/{channel.id}/media-backfill/start",
            json={"retry_failed": False},
            headers=headers,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(start_warmup), pool.submit(start_backfill)]
        responses = [future.result() for future in futures]

    assert sorted(response.status_code for response in responses) == [200, 409]
    with session_scope() as session:
        for model in (MediaWarmupJob,):
            active = session.scalars(
                select(model).where(model.status.in_(("pending", "running")))
            ).all()
            for job in active:
                job.status = "cancelled"
        from wechat_mobile_office_archive.db.models import MediaBackfill

        active_backfills = session.scalars(
            select(MediaBackfill).where(
                MediaBackfill.status.in_(("pending", "running"))
            )
        ).all()
        for job in active_backfills:
            job.status = "cancelled"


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
    from wechat_mobile_office_archive.worker.media_warmup import claim_media_warmup, execute_media_warmup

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


def test_media_warmup_and_backfill_are_mutually_exclusive(db, client):
    from wechat_mobile_office_archive.db.models import MediaBackfill

    channel = _seed_pending_image(db)
    csrf = _login(client)
    headers = {"X-CSRF-Token": csrf, "Origin": "http://testserver"}

    backfill = MediaBackfill(
        channel_id=channel.id, status="pending", retry_failed=False, whitelist_version=1
    )
    db.add(backfill)
    db.commit()
    blocked = client.post(
        f"/api/v1/channels/{channel.id}/media-warmup/start",
        json={"mode": "sweep"},
        headers=headers,
    )
    assert blocked.status_code == 409
    db.delete(backfill)
    db.commit()

    started = client.post(
        f"/api/v1/channels/{channel.id}/media-warmup/start",
        json={"mode": "sweep"},
        headers=headers,
    )
    assert started.status_code == 200, started.text
    blocked_backfill = client.post(
        f"/api/v1/channels/{channel.id}/media-backfill/start",
        json={"retry_failed": False},
        headers=headers,
    )
    assert blocked_backfill.status_code == 409
    paused_backfill = MediaBackfill(
        channel_id=channel.id,
        status="paused",
        retry_failed=False,
        whitelist_version=1,
    )
    db.add(paused_backfill)
    db.commit()
    blocked_resume = client.post(
        f"/api/v1/channels/{channel.id}/media-backfill/resume", headers=headers
    )
    assert blocked_resume.status_code == 409

    client.post(f"/api/v1/channels/{channel.id}/media-warmup/stop", headers=headers)
    resumed = client.post(
        f"/api/v1/channels/{channel.id}/media-backfill/resume", headers=headers
    )
    assert resumed.status_code == 200, resumed.text
    db.refresh(paused_backfill)
    paused_backfill.status = "completed"
    db.commit()


def test_stop_cancels_a_watch_waiting_for_next_pass(db, client):
    from datetime import timedelta

    channel = _seed_pending_image(db)
    job = MediaWarmupJob(
        channel_id=channel.id,
        mode="watch",
        minutes=10,
        status="pending",
        next_pass_at=datetime.now(timezone.utc) + timedelta(minutes=1),
    )
    db.add(job)
    db.commit()
    csrf = _login(client)
    response = client.post(
        f"/api/v1/channels/{channel.id}/media-warmup/stop",
        headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"
    with session_scope() as session:
        current = session.get(MediaWarmupJob, job.id)
        assert current.next_pass_at is None
        assert current.worker_id is None
        assert current.lease_expires_at is None


def test_stop_cancels_a_job_whose_lease_expired(db, client):
    from datetime import timedelta

    channel = _seed_pending_image(db)
    job = MediaWarmupJob(
        channel_id=channel.id,
        mode="sweep",
        minutes=1,
        status="running",
        worker_id="gone-worker",
        lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=5),
    )
    db.add(job)
    db.commit()
    csrf = _login(client)
    response = client.post(
        f"/api/v1/channels/{channel.id}/media-warmup/stop",
        headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["stop_requested"] is False


def test_try_advisory_session_does_not_block(db):
    from wechat_mobile_office_archive.db.session import advisory_session, try_advisory_session

    with advisory_session("warmup-test-lock"):
        with try_advisory_session("warmup-test-lock") as (session, acquired):
            assert acquired is False
            assert session is None
    with try_advisory_session("warmup-test-lock") as (session, acquired):
        assert acquired is True
        assert session is not None


def test_expired_lease_is_reclaimed_and_old_worker_stops(db):
    from datetime import timedelta

    from wechat_mobile_office_archive.worker.media_warmup import _renew, _should_stop, claim_media_warmup

    channel = _seed_pending_image(db)
    job = MediaWarmupJob(
        channel_id=channel.id,
        mode="watch",
        minutes=5,
        status="running",
        worker_id="old-worker",
        lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=30),
    )
    db.add(job)
    db.commit()
    with session_scope() as session:
        assert claim_media_warmup(session, "new-worker") == job.id
    assert _should_stop(job.id, "old-worker", None) is True
    assert _should_stop(job.id, "new-worker", None) is False
    assert _renew(job.id, "old-worker") is False
    with session_scope() as session:
        current = session.get(MediaWarmupJob, job.id)
        assert current.worker_id == "new-worker"
        current.status = "cancelled"


def test_renew_extends_an_expired_scan_lease_while_owner_matches(db):
    from datetime import timedelta

    from wechat_mobile_office_archive.worker.media_warmup import LEASE, _renew

    channel = _seed_pending_image(db)
    job = MediaWarmupJob(
        channel_id=channel.id,
        mode="sweep",
        minutes=1,
        status="running",
        worker_id="scan-worker",
        lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add(job)
    db.commit()

    assert _renew(job.id, "scan-worker") is True
    with session_scope() as session:
        renewed = session.get(MediaWarmupJob, job.id)
        assert renewed.lease_expires_at > datetime.now(timezone.utc) + LEASE - timedelta(seconds=5)
        renewed.status = "cancelled"


def test_stop_requests_stop_for_a_live_job(db, client):
    from datetime import timedelta

    channel = _seed_pending_image(db)
    job = MediaWarmupJob(
        channel_id=channel.id,
        mode="watch",
        minutes=5,
        status="running",
        worker_id="live-worker",
        lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=60),
    )
    db.add(job)
    db.commit()
    csrf = _login(client)
    response = client.post(
        f"/api/v1/channels/{channel.id}/media-warmup/stop",
        headers={"X-CSRF-Token": csrf, "Origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "running"
    assert body["stop_requested"] is True
    with session_scope() as session:
        current = session.get(MediaWarmupJob, job.id)
        current.status = "cancelled"


def test_claim_waits_for_next_pass_at(db):
    from datetime import timedelta

    from wechat_mobile_office_archive.worker.media_warmup import claim_media_warmup

    channel = _seed_pending_image(db)
    job = MediaWarmupJob(
        channel_id=channel.id,
        mode="watch",
        minutes=5,
        status="pending",
        next_pass_at=datetime.now(timezone.utc) + timedelta(seconds=60),
    )
    db.add(job)
    db.commit()
    with session_scope() as session:
        assert claim_media_warmup(session, "worker-a") is None
    with session_scope() as session:
        current = session.get(MediaWarmupJob, job.id)
        current.next_pass_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    with session_scope() as session:
        assert claim_media_warmup(session, "worker-a") == job.id
        current = session.get(MediaWarmupJob, job.id)
        current.status = "cancelled"


def test_watch_pass_rearms_and_scans_incrementally(db, monkeypatch):
    from types import SimpleNamespace

    import wechat_mobile_office_archive.worker.media_warmup as warmup_worker
    from wechat_mobile_office_archive.worker.media_warmup import claim_media_warmup, execute_media_warmup

    channel = _seed_pending_image(db)
    job = MediaWarmupJob(
        channel_id=channel.id,
        mode="watch",
        minutes=30,
        status="pending",
        pending_total=1,
        pending_remaining=1,
    )
    db.add(job)
    db.commit()
    scan_since = []

    def scan(_session, _account, _targets, **kwargs):
        scan_since.append(kwargs["since"])
        return SimpleNamespace(
            scanned_files=0,
            decoded_files=0,
            matched=[],
            matched_messages=0,
        )

    monkeypatch.setattr(warmup_worker, "ensure_xor_key", lambda *_args: None)
    monkeypatch.setattr(warmup_worker, "sweep_missing", scan)
    with session_scope() as session:
        assert claim_media_warmup(session, "worker-watch") == job.id
    execute_media_warmup(job.id, "worker-watch")
    with session_scope() as session:
        current = session.get(MediaWarmupJob, job.id)
        assert current.status == "pending"
        assert current.worker_id is None
        assert current.lease_expires_at is None
        assert current.next_pass_at is not None
        assert current.last_scan_at is not None
        current.next_pass_at = datetime.now(timezone.utc)
    with session_scope() as session:
        assert claim_media_warmup(session, "worker-watch-2") == job.id
    execute_media_warmup(job.id, "worker-watch-2")
    with session_scope() as session:
        current = session.get(MediaWarmupJob, job.id)
        assert current.status == "pending"
        current.status = "cancelled"

    assert scan_since[0] is None
    assert scan_since[1] is not None
