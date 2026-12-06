"""Management API."""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.models import (
    Account,
    ApiToken,
    Channel,
    ChannelRun,
    ChannelSource,
    Contact,
    Conversation,
    Message,
    NotificationSettings,
    RunLog,
)
from ..db.session import get_db
from ..security import encrypt_secret, generate_token, hash_token
from ..collector.snapshot import Snapshotter
from ..archive.metadata import sync_metadata
from ..archive.service import discover_account_paths, snapshot_metadata_sources
from ..config import BASE_DIR
from ..services.channel_db import (
    channel_db_lock,
    create_channel_db,
    drop_channel_db,
    lock_channel_db_access,
    rotate_channel_db,
    unlock_channel_db_access,
)
from ..worker.scheduler import compute_next_run as worker_next_run
from .schemas import (
    ApiTokenIn,
    ApiTokenOut,
    ChannelCreate,
    ChannelCreated,
    ChannelOut,
    ChannelRunOut,
    ChannelUpdate,
    ContactOut,
    ConversationOut,
    LoginIn,
    MessageOut,
    NotificationSettingsIn,
    NotificationSettingsOut,
    RunLogOut,
)
from .security import (
    authenticate,
    check_login_rate,
    clear_session_cookies,
    current_admin,
    record_login_failure,
    require_admin,
    set_session_cookies,
    validate_origin,
)

router = APIRouter(prefix="/api/v1")
settings = get_settings()


def _resolve_cursor(
    db: Session,
    before_id: int | None,
    before_time: datetime | None,
    conversation_id: int,
    channel_id: int,
) -> tuple[int | None, datetime | None]:
    if before_id is None and before_time is None:
        return None, None
    if before_time is not None and before_time.tzinfo is None:
        raise HTTPException(status_code=400, detail="before_time must include a timezone")
    if before_id is not None and before_time is None:
        anchor = db.scalar(
            select(Message.create_time)
            .join(
                ChannelSource,
                (ChannelSource.conversation_id == Message.conversation_id)
                & (ChannelSource.account_id == Message.account_id),
            )
            .where(
                Message.id == before_id,
                Message.conversation_id == conversation_id,
                ChannelSource.channel_id == channel_id,
            )
        )
        if anchor is None:
            raise HTTPException(status_code=400, detail="invalid pagination cursor")
        before_time = anchor
    if before_time is not None and before_id is None:
        raise HTTPException(status_code=400, detail="before_id is required with before_time")
    return before_id, before_time


def _channel_out(db: Session, channel: Channel) -> ChannelOut:
    count = db.scalar(
        select(func.count())
        .select_from(ChannelSource)
        .where(ChannelSource.channel_id == channel.id)
    )
    item = ChannelOut.model_validate(channel)
    return item.model_copy(update={"source_count": int(count or 0)})


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:96] or f"channel-{secrets.token_hex(4)}"


def _unique_slug(db: Session, base: str) -> str:
    slug = _slugify(base)
    candidate = slug
    index = 2
    while db.scalar(select(Channel.id).where(Channel.slug == candidate)):
        candidate = f"{slug}-{index}"
        index += 1
    return candidate


def _assign_port(db: Session, requested: int | None) -> int:
    if requested is not None:
        if db.scalar(select(Channel.id).where(Channel.api_port == requested)):
            raise HTTPException(status_code=409, detail="api_port already in use")
        return requested
    used = set(db.scalars(select(Channel.api_port).where(Channel.api_port.is_not(None))))
    for port in range(settings.channel_port_start, settings.channel_port_end + 1):
        if port not in used:
            return port
    raise HTTPException(status_code=409, detail="no channel port available")


def _set_sources(db: Session, channel: Channel, conversation_ids: list[int]) -> None:
    existing = {
        item.conversation_id
        for item in db.scalars(
            select(ChannelSource).where(ChannelSource.channel_id == channel.id)
        )
    }
    wanted = set(conversation_ids)
    if existing == wanted:
        return
    for item in db.scalars(
        select(ChannelSource).where(ChannelSource.channel_id == channel.id)
    ):
        if item.conversation_id not in wanted:
            db.delete(item)
    for conversation_id in wanted - existing:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None or conversation.account_id != channel.account_id:
            raise HTTPException(status_code=400, detail="conversation/account mismatch")
        db.add(
            ChannelSource(
                channel_id=channel.id,
                conversation_id=conversation.id,
                account_id=channel.account_id,
                last_known_name=conversation.display_name,
            )
        )
    channel.whitelist_version = (channel.whitelist_version or 0) + 1


@router.post("/auth/login")
def login(payload: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    validate_origin(request)
    check_login_rate(request)
    user = authenticate(db, payload.username, payload.password)
    if user is None:
        record_login_failure(request)
        raise HTTPException(status_code=401, detail="invalid username or password")
    csrf = set_session_cookies(response, user)
    return {"user": {"id": user.id, "username": user.username}, "csrf": csrf}


@router.post("/auth/logout")
def logout(
    response: Response,
    db: Session = Depends(get_db),
    user=Depends(require_admin),
):
    user.session_version = (user.session_version or 0) + 1
    db.commit()
    clear_session_cookies(response)
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request, user=Depends(current_admin)):
    return {
        "user": {"id": user.id, "username": user.username},
        "csrf": request.cookies.get("wa_csrf", ""),
    }


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), _=Depends(current_admin)):
    return {
        "channels": db.scalar(select(func.count()).select_from(Channel)) or 0,
        "enabled_channels": db.scalar(
            select(func.count()).select_from(Channel).where(Channel.enabled.is_(True))
        )
        or 0,
        "messages": db.scalar(select(func.count()).select_from(Message)) or 0,
        "running_runs": db.scalar(
            select(func.count())
            .select_from(ChannelRun)
            .where(ChannelRun.status == "running")
        )
        or 0,
        "recent_failures": db.scalar(
            select(func.count())
            .select_from(ChannelRun)
            .where(ChannelRun.status.in_(("failed", "partial")))
        )
        or 0,
    }


@router.get("/accounts")
def accounts(db: Session = Depends(get_db), _=Depends(current_admin)):
    return [
        {"id": item.id, "wxid": item.wxid, "display_name": item.display_name}
        for item in db.scalars(select(Account))
    ]


@router.post("/accounts/{account_id}/sync-metadata")
def sync_account_metadata(
    account_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="account not found")
    paths = next(
        (item for item in discover_account_paths() if item.wxid == account.wxid),
        None,
    )
    if paths is None:
        raise HTTPException(status_code=400, detail="account config/keys not found")
    temp_root = BASE_DIR / ".archive-tmp"
    temp_root.mkdir(parents=True, exist_ok=True)
    with Snapshotter(temp_root=temp_root) as snapshotter:
        sources = snapshot_metadata_sources(paths, snapshotter)
        if not sources.session_db or not sources.contact_db:
            raise HTTPException(
                status_code=400,
                detail="session/contact snapshot unavailable",
            )
        stats = sync_metadata(db, account.id, sources.session_db, sources.contact_db)
        self_username = account.wxid
        suffix = re.fullmatch(r"(.+)_[0-9a-fA-F]{4,}", account.wxid)
        if suffix:
            self_username = suffix.group(1)
        self_contact = db.scalar(
            select(Contact).where(
                Contact.account_id == account.id,
                Contact.username == self_username,
            )
        )
        if self_contact is not None:
            account.display_name = self_contact.display_name
        db.commit()
    return {
        "contacts": stats.contacts,
        "conversations": stats.conversations,
        "contact_source_ok": stats.contact_source_ok,
        "session_source_ok": stats.session_source_ok,
    }


@router.get("/channels", response_model=list[ChannelOut])
def list_channels(db: Session = Depends(get_db), _=Depends(current_admin)):
    return [_channel_out(db, item) for item in db.scalars(select(Channel).order_by(Channel.id))]


@router.post("/channels", response_model=ChannelCreated)
def create_channel(
    payload: ChannelCreate,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    account = db.get(Account, payload.account_id)
    if account is None:
        raise HTTPException(status_code=400, detail="account not found")
    token = generate_token("wac")
    channel = Channel(
        name=payload.name,
        slug=_unique_slug(db, payload.slug or payload.name),
        description=payload.description,
        account_id=account.id,
        enabled=payload.enabled,
        interval_minutes=payload.interval_minutes,
        window_start=payload.window_start,
        window_end=payload.window_end,
        weekdays=payload.weekdays,
        timezone=payload.timezone,
        notify_override=payload.notify_override,
        share_main_port=payload.share_main_port,
        api_port=_assign_port(db, payload.api_port),
        api_token_hash=hash_token(token),
        api_status="unbound",
    )
    if channel.enabled:
        channel.next_run_at = worker_next_run(channel, datetime.now(timezone.utc))
    db.add(channel)
    db.flush()
    _set_sources(db, channel, payload.conversation_ids)
    db_role, db_password = create_channel_db(db, channel)
    db.commit()
    return ChannelCreated(
        **_channel_out(db, channel).model_dump(),
        api_token=token,
        db_role=db_role,
        db_password=db_password,
    )


@router.get("/channels/{channel_id}", response_model=ChannelOut)
def get_channel(channel_id: int, db: Session = Depends(get_db), _=Depends(current_admin)):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    return _channel_out(db, channel)


@router.put("/channels/{channel_id}", response_model=ChannelOut)
def update_channel(
    channel_id: int,
    payload: ChannelUpdate,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    with channel_db_lock(db, channel_id):
        channel = db.scalar(
            select(Channel)
            .where(Channel.id == channel_id)
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if channel is None:
            raise HTTPException(status_code=404, detail="channel not found")
        data = payload.model_dump(exclude_unset=True)
        conversation_ids = data.pop("conversation_ids", None)
        locked = None
        try:
            if conversation_ids is not None:
                locked = lock_channel_db_access(db, channel.id)
                channel = db.scalar(
                    select(Channel)
                    .where(Channel.id == channel_id)
                    .execution_options(populate_existing=True)
                    .with_for_update()
                )
            requested_port = data.pop("api_port", "__missing__")
            if requested_port != "__missing__" and requested_port != channel.api_port:
                if requested_port is not None and db.scalar(
                    select(Channel.id).where(
                        Channel.api_port == requested_port, Channel.id != channel.id
                    )
                ):
                    raise HTTPException(status_code=409, detail="api_port already in use")
                channel.api_port = requested_port
                channel.api_status = "unbound"
                channel.api_error = None
            for key, value in data.items():
                setattr(channel, key, value)
            if conversation_ids is not None:
                _set_sources(db, channel, conversation_ids)
            if channel.enabled:
                channel.next_run_at = worker_next_run(
                    channel, datetime.now(timezone.utc)
                )
            else:
                channel.next_run_at = None
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            if locked is not None:
                unlock_channel_db_access(db, channel_id)
                db.commit()
        return _channel_out(db, channel)


@router.delete("/channels/{channel_id}")
def delete_channel(
    channel_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    with channel_db_lock(db, channel_id):
        channel = db.scalar(
            select(Channel)
            .where(Channel.id == channel_id)
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if channel is None:
            raise HTTPException(status_code=404, detail="channel not found")
        drop_channel_db(db, channel)
        db.delete(channel)
        db.commit()
        return {"ok": True}


@router.post("/channels/{channel_id}/run", response_model=ChannelRunOut)
def run_channel(
    channel_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    active = db.scalar(
        select(ChannelRun.id).where(
            ChannelRun.channel_id == channel_id,
            ChannelRun.status.in_(("pending", "running")),
        )
    )
    if active:
        raise HTTPException(status_code=409, detail="channel already has an active run")
    run = ChannelRun(
        channel_id=channel.id,
        trigger_type="manual",
        status="pending",
        whitelist_version=channel.whitelist_version,
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="channel already has an active run")
    db.refresh(run)
    return run


@router.post("/channels/{channel_id}/pause", response_model=ChannelOut)
def pause_channel(channel_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    channel.enabled = False
    channel.next_run_at = None
    db.commit()
    return _channel_out(db, channel)


@router.post("/channels/{channel_id}/resume", response_model=ChannelOut)
def resume_channel(channel_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    channel.enabled = True
    channel.next_run_at = worker_next_run(channel, datetime.now(timezone.utc))
    db.commit()
    return _channel_out(db, channel)


@router.post("/channels/{channel_id}/rotate-db-password")
def rotate_db_password(
    channel_id: int, db: Session = Depends(get_db), _=Depends(require_admin)
):
    with channel_db_lock(db, channel_id):
        channel = db.scalar(
            select(Channel)
            .where(Channel.id == channel_id)
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if channel is None:
            raise HTTPException(status_code=404, detail="channel not found")
        role_name, password = rotate_channel_db(db, channel)
        db.commit()
        return {"db_role": role_name, "db_password": password}


@router.post("/channels/{channel_id}/rotate-token")
def rotate_token(channel_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    token = generate_token("wac")
    channel.api_token_hash = hash_token(token)
    db.commit()
    return {"api_token": token}


@router.get("/channels/{channel_id}/sources")
def channel_sources(channel_id: int, db: Session = Depends(get_db), _=Depends(current_admin)):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    rows = db.execute(
        select(ChannelSource, Conversation)
        .join(Conversation, Conversation.id == ChannelSource.conversation_id)
        .where(ChannelSource.channel_id == channel_id)
        .order_by(Conversation.display_name)
    ).all()
    result = []
    for source, conversation in rows:
        count = db.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.conversation_id == conversation.id)
        )
        result.append(
            {
                **ConversationOut.model_validate(conversation).model_dump(),
                "conversation_id": conversation.id,
                "channel_id": channel_id,
                "archived_count": int(count or 0),
                "last_known_name": source.last_known_name,
            }
        )
    return result


@router.get("/channels/{channel_id}/messages")
def channel_messages(
    channel_id: int,
    conversation_id: int,
    before_id: int | None = None,
    before_time: datetime | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    limit = max(1, min(limit, 200))
    before_id, before_time = _resolve_cursor(
        db, before_id, before_time, conversation_id, channel_id
    )
    query = (
        select(Message)
        .join(
            ChannelSource,
            (ChannelSource.conversation_id == Message.conversation_id)
            & (ChannelSource.account_id == Message.account_id),
        )
        .where(
            ChannelSource.channel_id == channel_id,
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


@router.get("/channels/{channel_id}/runs", response_model=list[ChannelRunOut])
def channel_runs(
    channel_id: int,
    limit: int = 50,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    return list(
        db.scalars(
            select(ChannelRun)
            .where(ChannelRun.channel_id == channel_id)
            .order_by(ChannelRun.id.desc())
            .limit(max(1, min(limit, 200)))
        )
    )


@router.get("/runs", response_model=list[ChannelRunOut])
def list_runs(
    channel_id: int | None = None,
    status: str | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    query = select(ChannelRun)
    if channel_id is not None:
        query = query.where(ChannelRun.channel_id == channel_id)
    if status:
        query = query.where(ChannelRun.status == status)
    return list(
        db.scalars(
            query.order_by(ChannelRun.id.desc()).limit(max(1, min(limit, 200)))
        )
    )


@router.get("/runs/{run_id}/logs", response_model=list[RunLogOut])
def run_logs(
    run_id: int,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    return list(
        db.scalars(
            select(RunLog).where(RunLog.run_id == run_id).order_by(RunLog.id)
        )
    )


@router.get("/contacts", response_model=list[ContactOut])
def list_contacts(
    kind: str | None = None,
    q: str | None = None,
    limit: int = 100,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    query = select(Contact)
    if kind:
        query = query.where(Contact.kind == kind)
    if q:
        query = query.where(
            Contact.display_name.ilike(f"%{q}%") | Contact.username.ilike(f"%{q}%")
        )
    return list(
        db.scalars(query.order_by(Contact.display_name).limit(max(1, min(limit, 500))))
    )


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    account_id: int | None = None,
    q: str | None = None,
    kind: str | None = None,
    offset: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    query = select(Conversation)
    if account_id is not None:
        query = query.where(Conversation.account_id == account_id)
    if kind:
        query = query.where(Conversation.kind == kind)
    if q:
        query = query.where(
            Conversation.display_name.ilike(f"%{q}%")
            | Conversation.username.ilike(f"%{q}%")
        )
    return list(
        db.scalars(
            query.order_by(Conversation.last_message_at.desc().nullslast())
            .offset(max(0, offset))
            .limit(max(1, min(limit, 500)))
        )
    )


@router.get("/settings/notifications", response_model=NotificationSettingsOut)
def get_notification_settings(
    db: Session = Depends(get_db), _=Depends(current_admin)
):
    row = db.get(NotificationSettings, 1)
    if row is None:
        row = NotificationSettings(id=1)
        db.add(row)
        db.commit()
    return NotificationSettingsOut(
        enabled=row.enabled,
        smtp_host=row.smtp_host,
        smtp_port=row.smtp_port,
        smtp_tls=row.smtp_tls,
        smtp_username=row.smtp_username,
        has_password=bool(row.smtp_password_encrypted),
        from_address=row.from_address,
        recipients=row.recipients,
        failure_threshold=row.failure_threshold,
        cooldown_minutes=row.cooldown_minutes,
        notify_on=row.notify_on,
    )


@router.put("/settings/notifications", response_model=NotificationSettingsOut)
def update_notification_settings(
    payload: NotificationSettingsIn,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    row = db.get(NotificationSettings, 1)
    if row is None:
        row = NotificationSettings(id=1)
        db.add(row)
    row.enabled = payload.enabled
    row.smtp_host = payload.smtp_host
    row.smtp_port = payload.smtp_port
    row.smtp_tls = payload.smtp_tls
    row.smtp_username = payload.smtp_username
    if payload.smtp_password is not None:
        row.smtp_password_encrypted = (
            encrypt_secret(payload.smtp_password) if payload.smtp_password else None
        )
    row.from_address = payload.from_address
    row.recipients = payload.recipients
    row.failure_threshold = payload.failure_threshold
    row.cooldown_minutes = payload.cooldown_minutes
    row.notify_on = payload.notify_on
    db.commit()
    return get_notification_settings(db, _)


@router.get("/tokens", response_model=list[ApiTokenOut])
def list_tokens(db: Session = Depends(get_db), _=Depends(current_admin)):
    return list(
        db.scalars(select(ApiToken).where(ApiToken.revoked_at.is_(None)).order_by(ApiToken.id))
    )


@router.post("/tokens")
def create_token(payload: ApiTokenIn, db: Session = Depends(get_db), _=Depends(require_admin)):
    token = generate_token("wat")
    row = ApiToken(
        name=payload.name,
        token_hash=hash_token(token),
        scopes=payload.scopes,
        channel_id=payload.channel_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "name": row.name,
        "token": token,
        "scopes": row.scopes,
        "channel_id": row.channel_id,
    }


@router.delete("/tokens/{token_id}")
def revoke_token(token_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    row = db.get(ApiToken, token_id)
    if row is None:
        raise HTTPException(status_code=404, detail="token not found")
    row.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}
