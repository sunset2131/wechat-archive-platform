"""Compute which archived images still need a client-side download."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Account, ChannelSource, Conversation, Message, MessageMedia

_MD5_LEN = 32


def _settings_timezone() -> ZoneInfo:
    from ..config import get_settings

    try:
        return ZoneInfo(get_settings().timezone)
    except Exception:
        return ZoneInfo("UTC")


def _local(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).astimezone(_settings_timezone())
    return value.astimezone(_settings_timezone())


@dataclass(frozen=True)
class WarmupTarget:
    message_id: int
    md5: str
    conversation_username: str
    conversation_name: str
    created_at: datetime
    account_wxid: str

    @property
    def month(self) -> str:
        return _local(self.created_at).strftime("%Y-%m")


@dataclass
class WarmupPlan:
    targets: list[WarmupTarget] = field(default_factory=list)

    def grouped(self) -> dict[tuple[str, str], list[WarmupTarget]]:
        """Group by (conversation username, month), newest conversation first."""
        groups: dict[tuple[str, str], list[WarmupTarget]] = {}
        for target in self.targets:
            groups.setdefault((target.conversation_username, target.month), []).append(target)
        return groups

    def summary(self) -> list[dict[str, object]]:
        rows = []
        for (username, month), items in self.grouped().items():
            rows.append(
                {
                    "conversation": items[0].conversation_name or username,
                    "username": username,
                    "month": month,
                    "count": len(items),
                    "earliest": min(item.created_at for item in items).isoformat(),
                    "latest": max(item.created_at for item in items).isoformat(),
                }
            )
        rows.sort(key=lambda row: (row["count"], row["month"]), reverse=True)
        return rows


def _valid_md5(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    digest = value.strip().lower()
    if len(digest) != _MD5_LEN:
        return None
    if any(ch not in "0123456789abcdef" for ch in digest):
        return None
    return digest


def build_plan(
    db: Session,
    *,
    channel_id: int | None = None,
    conversation_username: str | None = None,
    month: str | None = None,
) -> WarmupPlan:
    """Select image messages whose original is not yet archived.

    Only messages with a verifiable MD5 can be warmed up, because that digest is
    the only trustworthy way to tell whether the landed file is the right image.
    """
    original = (
        select(MessageMedia.id)
        .where(
            MessageMedia.message_id == Message.id,
            MessageMedia.variant == "original",
            MessageMedia.status == "available",
        )
        .exists()
    )
    query = (
        select(
            Message.id,
            Message.content_json,
            Message.create_time,
            Conversation.username,
            Conversation.display_name,
            Account.wxid,
        )
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(Account, Account.id == Message.account_id)
        .where(Message.base_type == 3, ~original)
    )
    if channel_id is not None:
        query = query.join(
            ChannelSource,
            (ChannelSource.conversation_id == Message.conversation_id)
            & (ChannelSource.account_id == Message.account_id),
        ).where(ChannelSource.channel_id == channel_id)
    if conversation_username:
        query = query.where(Conversation.username == conversation_username)
    query = query.order_by(Message.create_time)
    if month:
        start = datetime.fromisoformat(f"{month}-01").replace(tzinfo=_settings_timezone())
        query = query.where(Message.create_time >= start).where(
            Message.create_time < _next_month(month)
        )

    plan = WarmupPlan()
    for message_id, content_json, created_at, username, display_name, wxid in db.execute(query):
        digest = _valid_md5((content_json or {}).get("md5"))
        if digest is None:
            continue
        plan.targets.append(
            WarmupTarget(
                message_id=int(message_id),
                md5=digest,
                conversation_username=str(username),
                conversation_name=str(display_name or username),
                created_at=created_at,
                account_wxid=str(wxid),
            )
        )
    return plan


def _next_month(month: str) -> datetime:
    year, number = (int(part) for part in month.split("-", 1))
    tz = _settings_timezone()
    if number >= 12:
        return datetime(year + 1, 1, 1, tzinfo=tz)
    return datetime(year, number + 1, 1, tzinfo=tz)


def filter_targets(
    targets: Iterable[WarmupTarget],
    *,
    conversation_username: str | None = None,
    month: str | None = None,
    limit: int | None = None,
) -> list[WarmupTarget]:
    selected = [
        target
        for target in targets
        if (conversation_username is None or target.conversation_username == conversation_username)
        and (month is None or target.month == month)
    ]
    selected.sort(key=lambda target: target.created_at)
    if limit is not None:
        selected = selected[:limit]
    return selected
