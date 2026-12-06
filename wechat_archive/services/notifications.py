"""Failure notification settings and email delivery."""

from __future__ import annotations

import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from sqlalchemy.orm import Session

from ..db.models import Channel, ChannelRun, NotificationEvent, NotificationSettings
from ..logging import get_logger
from ..security import decrypt_secret

logger = get_logger(__name__)


def _recipients(value: str) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def notify_failure(
    db: Session,
    channel: Channel,
    run: ChannelRun,
    error: str | None,
    now: datetime | None = None,
) -> NotificationEvent | None:
    now = now or datetime.now(timezone.utc)
    settings = db.get(NotificationSettings, 1)
    if settings is None or not settings.enabled:
        return None
    if run.status not in (settings.notify_on or []):
        return None
    if (channel.consecutive_failures or 0) < settings.failure_threshold:
        return None
    if channel.last_notified_at is not None and now - channel.last_notified_at < timedelta(
        minutes=settings.cooldown_minutes
    ):
        return None

    recipients = _recipients(settings.recipients)
    event = NotificationEvent(
        channel_id=channel.id,
        run_id=run.id,
        kind="failure",
        status="skipped",
        recipients=", ".join(recipients),
        error=error,
    )
    db.add(event)
    db.flush()

    if not settings.smtp_host or not settings.from_address or not recipients:
        channel.last_notified_at = now
        db.flush()
        return event

    body = (
        f"通道: {channel.name}\n"
        f"运行: {run.id}\n"
        f"状态: {run.status}\n"
        f"时间: {now.isoformat()}\n"
        f"扫描: {run.messages_seen} 新增: {run.messages_inserted}\n"
        f"错误: {error or '无'}\n"
    )
    message = EmailMessage()
    message["Subject"] = f"[微信归档] 通道失败: {channel.name}"
    message["From"] = settings.from_address
    message["To"] = ", ".join(recipients)
    message.set_content(body)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_tls:
                smtp.starttls()
            if settings.smtp_username:
                smtp.login(settings.smtp_username, decrypt_secret(settings.smtp_password_encrypted))
            smtp.send_message(message)
        event.status = "sent"
        channel.last_notified_at = now
    except Exception as exc:
        event.status = "failed"
        event.error = str(exc)
        logger.warning("notification failed: %s", exc)
    db.flush()
    return event
