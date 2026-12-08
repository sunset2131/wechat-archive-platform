"""Read-only API authenticated by management API tokens."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import ApiToken, Channel, ChannelSource, Message
from ..db.session import get_db
from ..security import hash_token
from ..services.message_visibility import channel_message_condition, prepare_regex_query
from .message_filters import ArchiveFilters
from .schemas import MessageOut

router = APIRouter(prefix="/api/v1/reader")


def reader_token(
    request: Request, db: Session = Depends(get_db)
) -> ApiToken:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="bearer token required")
    token = db.scalar(
        select(ApiToken).where(ApiToken.token_hash == hash_token(header[7:].strip()))
    )
    now = datetime.now(timezone.utc)
    if (
        token is None
        or token.revoked_at is not None
        or (token.expires_at is not None and token.expires_at <= now)
        or "read" not in (token.scopes or [])
    ):
        raise HTTPException(status_code=401, detail="invalid token")
    token.last_used_at = now
    return token


@router.get("/channels")
def channels(
    token: ApiToken = Depends(reader_token),
    db: Session = Depends(get_db),
):
    query = select(Channel)
    if token.channel_id is not None:
        query = query.where(Channel.id == token.channel_id)
    return [
        {
            "id": item.id,
            "name": item.name,
            "enabled": item.enabled,
            "api_port": item.api_port,
        }
        for item in db.scalars(query.order_by(Channel.id))
    ]


@router.get("/sources")
def sources(
    channel_id: int,
    token: ApiToken = Depends(reader_token),
    db: Session = Depends(get_db),
):
    if token.channel_id is not None and token.channel_id != channel_id:
        raise HTTPException(status_code=403, detail="token is scoped to another channel")
    if db.get(Channel, channel_id) is None:
        raise HTTPException(status_code=404, detail="未找到通道")
    return [
        {"conversation_id": conversation_id, "last_known_name": name}
        for conversation_id, name in db.execute(
            select(ChannelSource.conversation_id, ChannelSource.last_known_name)
            .where(ChannelSource.channel_id == channel_id)
            .order_by(ChannelSource.conversation_id)
        )
    ]


@router.get("/messages")
def messages(
    channel_id: int,
    conversation_id: int,
    filters: ArchiveFilters,
    before_id: int | None = None,
    before_time: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    token: ApiToken = Depends(reader_token),
    db: Session = Depends(get_db),
):
    if token.channel_id is not None and token.channel_id != channel_id:
        raise HTTPException(status_code=403, detail="token is scoped to another channel")
    prepare_regex_query(db, filters.content_regex, channel_id=channel_id)
    if before_time is not None and before_id is None:
        raise HTTPException(400, "before_id is required with before_time")
    if before_time is not None and before_time.tzinfo is None:
        raise HTTPException(status_code=400, detail="before_time must include a timezone")
    if before_id is not None and before_time is None:
        before_time = db.scalar(
            select(Message.create_time)
            .join(
                ChannelSource,
                (ChannelSource.conversation_id == Message.conversation_id)
                & (ChannelSource.account_id == Message.account_id),
            )
            .join(Channel, Channel.id == ChannelSource.channel_id)
            .where(
                channel_message_condition(),
                Message.id == before_id,
                Message.conversation_id == conversation_id,
                ChannelSource.channel_id == channel_id,
            )
        )
        if before_time is None:
            raise HTTPException(status_code=400, detail="invalid pagination cursor")
    query = (
        select(Message)
        .join(
            ChannelSource,
            (ChannelSource.conversation_id == Message.conversation_id)
            & (ChannelSource.account_id == Message.account_id),
        )
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .where(
            channel_message_condition(),
            ChannelSource.channel_id == channel_id,
            Message.conversation_id == conversation_id,
            *filters.conditions(),
        )
    )
    if before_id is not None and before_time is not None:
        query = query.where(
            (Message.create_time < before_time)
            | ((Message.create_time == before_time) & (Message.id < before_id))
        )
    rows = list(
        db.scalars(
            query.order_by(Message.create_time.desc(), Message.id.desc()).limit(limit + 1)
        )
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()
    return {
        "messages": [MessageOut.model_validate(row) for row in rows],
        "has_more": has_more,
        "next_before_id": rows[0].id if has_more and rows else None,
        "next_before_time": rows[0].create_time.isoformat() if has_more and rows else None,
    }
