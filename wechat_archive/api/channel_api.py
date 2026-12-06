"""Read-only channel API (main port and optional per-channel listeners)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db.models import Channel, ChannelSource, Message
from ..db.session import get_db
from ..security import hash_token
from .schemas import MessageOut

router = APIRouter(prefix="/api/channel/v1")


def channel_from_token(
    db: Session = Depends(get_db),
    token: str | None = Header(default=None, alias="X-Channel-Token"),
) -> Channel:
    if not token:
        raise HTTPException(status_code=401, detail="channel token required")
    channel = db.scalar(
        select(Channel).where(Channel.api_token_hash == hash_token(token))
    )
    if channel is None:
        raise HTTPException(status_code=401, detail="invalid channel token")
    if not channel.share_main_port:
        raise HTTPException(status_code=403, detail="channel is not shared on the main port")
    return channel


@router.get("/health")
def health(
    request: Request,
    channel: Channel = Depends(channel_from_token),
    db: Session = Depends(get_db),
):
    token_hash = hash_token(request.headers.get("x-channel-token", ""))
    current = db.scalar(
        select(Channel).where(
            Channel.id == channel.id,
            Channel.api_token_hash == token_hash,
            Channel.share_main_port.is_(True),
        )
    )
    if current is None:
        raise HTTPException(status_code=401, detail="invalid channel token")
    return {"status": "ok", "channel_id": channel.id, "name": channel.name}


@router.get("/sources")
def sources(
    request: Request,
    channel: Channel = Depends(channel_from_token),
    db: Session = Depends(get_db),
):
    token_hash = hash_token(request.headers.get("x-channel-token", ""))
    rows = db.scalars(
        select(ChannelSource)
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .where(
            Channel.id == channel.id,
            Channel.api_token_hash == token_hash,
            Channel.share_main_port.is_(True),
            ChannelSource.channel_id == channel.id,
        )
    ).all()
    return [
        {
            "conversation_id": row.conversation_id,
            "last_known_name": row.last_known_name,
        }
        for row in rows
    ]


@router.get("/messages")
def messages(
    request: Request,
    conversation_id: int,
    before_id: int | None = None,
    before_time: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    channel: Channel = Depends(channel_from_token),
    db: Session = Depends(get_db),
):
    token_hash = hash_token(request.headers.get("x-channel-token", ""))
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
                Channel.id == channel.id,
                Channel.api_token_hash == token_hash,
                Channel.share_main_port.is_(True),
                ChannelSource.channel_id == channel.id,
                Message.id == before_id,
                Message.conversation_id == conversation_id,
            )
        )
        if before_time is None:
            raise HTTPException(status_code=400, detail="invalid pagination cursor")
    if before_time is not None and before_id is None:
        raise HTTPException(status_code=400, detail="before_id is required with before_time")
    query = (
        select(Message)
        .join(
            ChannelSource,
            (ChannelSource.conversation_id == Message.conversation_id)
            & (ChannelSource.account_id == Message.account_id),
        )
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .where(
            Channel.id == channel.id,
            Channel.api_token_hash == token_hash,
            Channel.share_main_port.is_(True),
            ChannelSource.channel_id == channel.id,
            Message.conversation_id == conversation_id,
        )
    )
    if before_id is not None and before_time is not None:
        query = query.where(
            (Message.create_time < before_time)
            | ((Message.create_time == before_time) & (Message.id < before_id))
        )
    elif before_id is not None:
        query = query.where(Message.id < before_id)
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
        "next_before_time": (
            rows[0].create_time.isoformat() if has_more and rows else None
        ),
    }
