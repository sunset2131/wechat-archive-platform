"""Channel message visibility and bounded PostgreSQL regular expressions."""

from fastapi import HTTPException
from sqlalchemy import or_, text
from sqlalchemy.exc import DBAPIError

from ..db.models import Channel, Message

REGEX_TIMEOUT_MS = 2000


def channel_message_condition():
    return or_(
        Channel.content_regex_enabled.is_(False),
        Message.content_text.op("~*")(Channel.content_regex),
    )


def regex_http_error(exc: DBAPIError) -> HTTPException | None:
    code = getattr(exc.orig, "sqlstate", None)
    if code == "2201B":
        return HTTPException(422, "正则表达式无效，请检查 PostgreSQL 正则语法")
    if code == "57014":
        return HTTPException(504, "消息筛选查询超时，请缩小时间范围或简化正则表达式")
    return None


def prepare_regex_query(db, pattern: str | None = None, *, channel_id: int | None = None) -> None:
    """Bound this transaction, including cursor fetches and export iteration."""
    if not pattern and channel_id is None:
        return
    db.execute(
        text("SELECT set_config('statement_timeout', :timeout, true)"),
        {"timeout": f"{REGEX_TIMEOUT_MS}ms"},
    )
    if pattern:
        db.execute(text("SELECT '' ~* :pattern"), {"pattern": pattern})


def validate_channel_regex(db, enabled: bool, pattern: str | None) -> None:
    if enabled is None:
        raise HTTPException(422, "正则规则开关必须为布尔值")
    if enabled and (not pattern or not pattern.strip()):
        raise HTTPException(422, "开启正则规则时请输入表达式")
    if pattern:
        prepare_regex_query(db, pattern)
