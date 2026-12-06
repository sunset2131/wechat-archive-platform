"""Idempotent bootstrap rows."""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert

from ..config import get_settings
from ..db.models import AdminUser, NotificationSettings
from ..db.session import session_scope
from ..logging import get_logger
from ..security import hash_password

logger = get_logger(__name__)


def ensure_bootstrap_data() -> None:
    settings = get_settings()
    with session_scope() as db:
        admin_result = db.execute(
            insert(AdminUser)
            .values(
                username=settings.admin_username,
                password_hash=hash_password(settings.admin_password),
            )
            .on_conflict_do_nothing(index_elements=["username"])
        )
        if admin_result.rowcount:
            logger.info("已创建初始管理员账号 %s", settings.admin_username)

        notification_result = db.execute(
            insert(NotificationSettings)
            .values(
                id=1,
                enabled=False,
                smtp_host="",
                smtp_port=587,
                smtp_tls=True,
                smtp_username="",
                from_address="",
                recipients="",
                failure_threshold=3,
                cooldown_minutes=60,
                notify_on=["failed", "partial"],
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )
        if notification_result.rowcount:
            logger.info("已创建默认通知设置")

        from .accounts import sync_account_rows

        try:
            sync_account_rows(db)
        except Exception as exc:
            logger.warning("跳过微信账号发现：%s", exc)
