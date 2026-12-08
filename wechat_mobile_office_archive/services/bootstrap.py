"""Idempotent bootstrap rows."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.models import AdminUser, NotificationSettings
from ..db.session import session_scope
from ..logging import get_logger
from ..security import hash_password, verify_password

logger = get_logger(__name__)


def _sync_admin_password(db: Session, username: str, password: str) -> None:
    admin_query = select(AdminUser).where(AdminUser.username == username).with_for_update()
    admin = db.scalar(admin_query)
    if admin is None:
        password_hash = hash_password(password)
        created_id = db.scalar(
            insert(AdminUser)
            .values(
                username=username,
                password_hash=password_hash,
                configured_password_hash=password_hash,
            )
            .on_conflict_do_nothing(index_elements=["username"])
            .returning(AdminUser.id)
        )
        if created_id is not None:
            logger.info("已创建初始管理员账号 %s", username)
            return
        admin = db.scalars(admin_query).one()

    # A password changed in the panel survives startup with the same configuration.
    configured_hash = admin.configured_password_hash
    if configured_hash and verify_password(password, configured_hash):
        return
    if verify_password(password, admin.password_hash):
        admin.configured_password_hash = admin.password_hash
        return

    password_hash = hash_password(password)
    admin.password_hash = password_hash
    admin.configured_password_hash = password_hash
    admin.session_version += 1
    logger.info("已应用启动配置中的管理员密码变更，旧会话已失效")


def ensure_bootstrap_data() -> None:
    settings = get_settings()
    with session_scope() as db:
        _sync_admin_password(db, settings.admin_username, settings.admin_password)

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
            with db.begin_nested():
                sync_account_rows(db)
        except Exception as exc:
            logger.warning("跳过微信账号发现：%s", exc)
