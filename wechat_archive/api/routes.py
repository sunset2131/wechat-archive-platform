"""Management API."""

from __future__ import annotations

import re
import secrets
from contextlib import nullcontext
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..archive.media import message_media_payloads, resolve_asset_path
from ..archive.metadata import sync_metadata
from ..archive.service import discover_account_paths, snapshot_metadata_sources
from ..collector.snapshot import Snapshotter
from ..config import get_settings, validate_admin_password
from ..db.models import (
    Account,
    AdminUser,
    ApiToken,
    Channel,
    ChannelDbRole,
    ChannelFavorite,
    ChannelRun,
    ChannelSource,
    Contact,
    Conversation,
    MediaAsset,
    MediaBackfill,
    MediaWarmupJob,
    Message,
    MessageMedia,
    NotificationSettings,
    RunLog,
)
from ..db.session import get_db
from ..security import (
    encrypt_secret,
    generate_token,
    hash_password,
    hash_token,
    verify_password,
)
from ..services.channel_db import (
    channel_db_lock,
    create_channel_db,
    drop_channel_db,
    pause_channel_db_access,
    rotate_channel_db,
)
from ..services.accounts import sync_mobile_office_account_rows
from ..services.mobile_office_accounts import sync_mobile_office_groups
from ..services.message_visibility import (
    channel_message_condition,
    prepare_regex_query,
    validate_channel_regex,
)
from ..services.snapshot_policy import (
    allow_partial_snapshot,
    set_allow_partial_snapshot,
)
from ..worker.scheduler import compute_next_run as worker_next_run
from .channel_access import ChannelApiAccessState, describe_channel_access
from .channel_ports import get_listener_state
from .message_filters import ArchiveFilters
from .schemas import (
    AdminPasswordChangeIn,
    ApiTokenIn,
    ApiTokenOut,
    ChannelApiAccess,
    ChannelCreate,
    ChannelCreated,
    ChannelDbAccess,
    ChannelFavoriteOut,
    ChannelOut,
    ChannelRunOut,
    ChannelUpdate,
    ContactOut,
    ConversationOut,
    LoginIn,
    MediaBackfillIn,
    MediaBackfillOut,
    MediaWarmupJobOut,
    MediaWarmupPlanOut,
    MediaWarmupStartIn,
    MessageOut,
    NotificationSettingsIn,
    NotificationSettingsOut,
    RunLogOut,
    SnapshotPolicyIn,
    SnapshotPolicyOut,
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


def _messages_with_media(db: Session, messages: list[Message], channel_id: int) -> list[dict]:
    media_by_message = message_media_payloads(db, [message.id for message in messages])
    results = []
    for message in messages:
        payload = MessageOut.model_validate(message).model_dump()
        entries = media_by_message.get(message.id, [])
        for entry in entries:
            entry["url"] = f"/api/v1/channels/{channel_id}/media/{entry['id']}" if entry.get("asset_id") else None
            entry.pop("asset_id", None)
        thumbnail = next((entry for entry in entries if entry.get("variant") == "thumbnail"), None)
        original = next((entry for entry in entries if entry.get("variant") == "original"), None)
        if thumbnail and original:
            original["thumbnail_url"] = thumbnail.get("url")
        payload["media"] = entries
        results.append(payload)
    return results


def _require_wechat_media_source(db: Session, channel_id: int) -> None:
    source_type = db.scalar(
        select(Account.source_type)
        .join(Channel, Channel.account_id == Account.id)
        .where(Channel.id == channel_id)
    )
    if source_type == "mobile_office":
        raise HTTPException(status_code=409, detail="media operations are unavailable for Mobile Office sources")


def _backfill_out(job: MediaBackfill) -> MediaBackfillOut:
    return MediaBackfillOut.model_validate(job)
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
            .join(Channel, Channel.id == ChannelSource.channel_id)
            .where(
                channel_message_condition(),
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


def _channel_out(db: Session, channel: Channel, *, is_favorite: bool = False) -> ChannelOut:
    count = db.scalar(
        select(func.count())
        .select_from(ChannelSource)
        .where(ChannelSource.channel_id == channel.id)
    )
    current_settings = get_settings()
    listener_bound, listener_error = get_listener_state(channel.id, channel.api_port)
    access: ChannelApiAccessState = describe_channel_access(
        share_main_port=channel.share_main_port,
        api_port=channel.api_port,
        api_status=channel.api_status,
        api_error=channel.api_error,
        channel_public_url=current_settings.channel_public_url,
        channel_public_host=current_settings.channel_public_host,
        channel_public_scheme=current_settings.channel_public_scheme,
        channel_bind_host=current_settings.channel_bind_host,
        enable_channel_ports=current_settings.enable_channel_ports,
        listener_bound=listener_bound,
        listener_error=listener_error,
    )
    db_role = db.get(ChannelDbRole, channel.id)
    item = ChannelOut.model_validate(channel)
    return item.model_copy(
        update={
            "source_count": int(count or 0),
            "is_favorite": is_favorite,
            "api_access": ChannelApiAccess.model_validate(access.as_dict()),
            "db_access": ChannelDbAccess(
                role=db_role.role_name if db_role else None,
                schema_name=db_role.schema_name if db_role else f"channel_{channel.id}",
            ),
        }
    )


def _channel_out_for_admin(db: Session, channel: Channel, admin: AdminUser) -> ChannelOut:
    favorite = db.get(ChannelFavorite, (admin.id, channel.id)) is not None
    return _channel_out(db, channel, is_favorite=favorite)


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


def _lock_port_allocation(db: Session) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('wechat-archive-channel-ports', 0))"))


def _check_port_available(
    db: Session, requested: int, channel_id: int | None = None
) -> None:
    if requested == settings.port:
        raise HTTPException(
            status_code=409, detail="api_port conflicts with the main web port"
        )
    _lock_port_allocation(db)
    query = select(Channel.id).where(Channel.api_port == requested)
    if channel_id is not None:
        query = query.where(Channel.id != channel_id)
    if db.scalar(query):
        raise HTTPException(status_code=409, detail="api_port already in use")


def _assign_port(db: Session, requested: int | None) -> int:
    if requested is not None:
        _check_port_available(db, requested)
        return requested
    _lock_port_allocation(db)
    used = set(
        db.scalars(select(Channel.api_port).where(Channel.api_port.is_not(None)))
    )
    for port in range(settings.channel_port_start, settings.channel_port_end + 1):
        if port not in used and port != settings.port:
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
    user: AdminUser = Depends(require_admin),
):
    _invalidate_admin_sessions(db, user)
    db.commit()
    clear_session_cookies(response)
    return {"ok": True}


def _invalidate_admin_sessions(db: Session, user: AdminUser, **changes: str) -> bool:
    updated = db.execute(
        update(AdminUser)
        .where(AdminUser.id == user.id, AdminUser.session_version == user.session_version)
        .values(session_version=AdminUser.session_version + 1, **changes)
        .returning(AdminUser.id)
    ).scalar_one_or_none()
    return updated is not None


@router.put("/auth/password")
def change_admin_password(
    payload: AdminPasswordChangeIn,
    response: Response,
    db: Session = Depends(get_db),
    user: AdminUser = Depends(require_admin),
):
    if not verify_password(payload.current_password.get_secret_value(), user.password_hash):
        raise HTTPException(status_code=400, detail="当前密码不正确")

    try:
        new_password = validate_admin_password(payload.new_password.get_secret_value())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if verify_password(new_password, user.password_hash):
        raise HTTPException(status_code=400, detail="新密码必须与当前密码不同")

    if not _invalidate_admin_sessions(db, user, password_hash=hash_password(new_password)):
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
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
    sync_mobile_office_account_rows(db)
    db.commit()
    return [
        {
            "id": item.id,
            "wxid": item.wxid,
            "display_name": item.display_name,
            "source_type": item.source_type,
        }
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
    if account.source_type == "mobile_office":
        try:
            result = sync_mobile_office_groups(db, account)
            db.commit()
        except Exception as exc:
            db.rollback()
            raise HTTPException(
                status_code=400,
                detail=f"Mobile Office metadata sync failed: {type(exc).__name__}",
            ) from None
        return result
    paths = next(
        (item for item in discover_account_paths() if item.wxid == account.wxid),
        None,
    )
    if paths is None:
        raise HTTPException(status_code=400, detail="account config/keys not found")
    with Snapshotter() as snapshotter:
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
def list_channels(
    db: Session = Depends(get_db), admin: AdminUser = Depends(current_admin)
):
    favorites = set(db.scalars(
        select(ChannelFavorite.channel_id).where(ChannelFavorite.admin_user_id == admin.id)
    ))
    return [
        _channel_out(db, item, is_favorite=item.id in favorites)
        for item in db.scalars(select(Channel).order_by(Channel.id))
    ]


@router.post("/channels", response_model=ChannelCreated)
def create_channel(
    payload: ChannelCreate,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    account = db.get(Account, payload.account_id)
    if account is None:
        raise HTTPException(status_code=400, detail="account not found")
    validate_channel_regex(db, payload.content_regex_enabled, payload.content_regex)
    token = generate_token("wac")
    dedicated_port = payload.api_port
    share_main_port = payload.share_main_port
    if "share_main_port" not in payload.model_fields_set and dedicated_port is not None:
        # Existing clients that request a port have opted into dedicated access.
        share_main_port = False
    if dedicated_port is not None:
        _check_port_available(db, dedicated_port)
    elif payload.api_auto_port or not share_main_port:
        dedicated_port = _assign_port(db, None)
    channel = Channel(
        name=payload.name,
        slug=_unique_slug(db, payload.slug or payload.name),
        description=payload.description,
        content_regex_enabled=payload.content_regex_enabled,
        content_regex=payload.content_regex,
        account_id=account.id,
        enabled=payload.enabled,
        interval_minutes=payload.interval_minutes,
        window_start=payload.window_start,
        window_end=payload.window_end,
        weekdays=payload.weekdays,
        timezone=payload.timezone,
        notify_override=payload.notify_override,
        share_main_port=share_main_port,
        api_port=dedicated_port,
        api_token_hash=hash_token(token),
        api_status="shared" if dedicated_port is None else "restart_required",
        api_error=None,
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
def get_channel(
    channel_id: int, db: Session = Depends(get_db), admin: AdminUser = Depends(current_admin)
):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    return _channel_out_for_admin(db, channel, admin)


@router.put("/channels/{channel_id}/favorite", response_model=ChannelFavoriteOut)
@router.delete("/channels/{channel_id}/favorite", response_model=ChannelFavoriteOut)
def set_channel_favorite(
    channel_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    channel = db.get(Channel, channel_id, with_for_update={"read": True, "key_share": True})
    if channel is None:
        raise HTTPException(status_code=404, detail="未找到通道")
    favorite = request.method == "PUT"
    if favorite:
        db.execute(
            insert(ChannelFavorite)
            .values(admin_user_id=admin.id, channel_id=channel_id)
            .on_conflict_do_nothing()
        )
    else:
        db.execute(delete(ChannelFavorite).where(
            ChannelFavorite.admin_user_id == admin.id,
            ChannelFavorite.channel_id == channel_id,
        ))
    return ChannelFavoriteOut(is_favorite=favorite)


@router.put("/channels/{channel_id}", response_model=ChannelOut)
def update_channel(
    channel_id: int,
    payload: ChannelUpdate,
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    with channel_db_lock(db, channel_id) as db:
        existing = db.get(Channel, channel_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="channel not found")
        data = payload.model_dump(exclude_unset=True)
        rule_enabled = data.get("content_regex_enabled", existing.content_regex_enabled)
        rule = data.get("content_regex", existing.content_regex)
        validate_channel_regex(db, rule_enabled, rule)
        visibility_changed = (rule_enabled, rule) != (existing.content_regex_enabled, existing.content_regex)
        conversation_ids = data.pop("conversation_ids", None)
        access = pause_channel_db_access(db, channel_id) if conversation_ids is not None or visibility_changed else nullcontext()
        with access:
            channel = db.get(Channel, channel_id, populate_existing=True, with_for_update=True)
            if visibility_changed:
                channel.visibility_version += 1
            requested_port = data.pop("api_port", "__missing__")
            auto_port = bool(data.pop("api_auto_port", False))
            share_changed = "share_main_port" in data
            if requested_port != "__missing__" and requested_port != channel.api_port:
                previous_port = channel.api_port
                if requested_port is not None:
                    _check_port_available(db, requested_port, channel.id)

                channel.api_port = requested_port
                listener_bound, _ = get_listener_state(channel.id, previous_port)
                channel.api_status = "restart_required" if requested_port is not None or listener_bound else "unbound"
                channel.api_error = None
                if requested_port is None and listener_bound:
                    channel.api_error = f"独立端口 {previous_port} 已移除；重启 Web 后释放端口"
            if auto_port and channel.api_port is None:
                channel.api_port = _assign_port(db, None)
                channel.api_status = "restart_required"
                channel.api_error = None
            for key, value in data.items():
                setattr(channel, key, value)
            if (
                share_changed
                and channel.share_main_port is False
                and channel.api_port is None
                and requested_port == "__missing__"
                and not auto_port
            ):
                channel.api_port = _assign_port(db, None)
                channel.api_status = "restart_required"
                channel.api_error = None
            if not channel.share_main_port and channel.api_port is None:
                raise HTTPException(
                    status_code=400,
                    detail="channel must share the main port or use a dedicated port",
                )
            if channel.api_port is None and channel.api_status != "restart_required":
                channel.api_status = "shared" if channel.share_main_port else "unbound"
                channel.api_error = None
            if conversation_ids is not None:
                _set_sources(db, channel, conversation_ids)
            if channel.enabled:
                channel.next_run_at = worker_next_run(
                    channel, datetime.now(timezone.utc)
                )
            else:
                channel.next_run_at = None
            db.commit()
        return _channel_out_for_admin(db, channel, admin)


@router.delete("/channels/{channel_id}")
def delete_channel(
    channel_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    with channel_db_lock(db, channel_id) as db:
        channel = db.get(Channel, channel_id)
        if channel is None:
            raise HTTPException(status_code=404, detail="channel not found")
        with pause_channel_db_access(db, channel_id):
            channel = db.get(Channel, channel_id, populate_existing=True, with_for_update=True)
            drop_channel_db(db, channel)
            db.delete(channel)
        return {"ok": True}


@router.post("/channels/{channel_id}/run", response_model=ChannelRunOut)
def run_channel(
    channel_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    channel = db.get(Channel, channel_id, with_for_update=True)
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
def pause_channel(
    channel_id: int, db: Session = Depends(get_db), admin: AdminUser = Depends(require_admin)
):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    channel.enabled = False
    channel.next_run_at = None
    db.commit()
    return _channel_out_for_admin(db, channel, admin)


@router.post("/channels/{channel_id}/resume", response_model=ChannelOut)
def resume_channel(
    channel_id: int, db: Session = Depends(get_db), admin: AdminUser = Depends(require_admin)
):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    channel.enabled = True
    channel.next_run_at = worker_next_run(channel, datetime.now(timezone.utc))
    db.commit()
    return _channel_out_for_admin(db, channel, admin)


@router.post("/channels/{channel_id}/rotate-db-password")
def rotate_db_password(
    channel_id: int, db: Session = Depends(get_db), _=Depends(require_admin)
):
    with channel_db_lock(db, channel_id) as db:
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
    prepare_regex_query(db, channel_id=channel_id)
    visible = (
        select(
            Message.conversation_id,
            func.count().over(partition_by=Message.conversation_id).label("visible_count"),
            Message.create_time,
            Message.content_text,
            func.row_number().over(
                partition_by=Message.conversation_id,
                order_by=(Message.create_time.desc(), Message.id.desc()),
            ).label("position"),
        )
        .join(ChannelSource, (ChannelSource.conversation_id == Message.conversation_id)
              & (ChannelSource.account_id == Message.account_id))
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .where(ChannelSource.channel_id == channel_id, channel_message_condition())
        .subquery()
    )
    # Read the policy and its summaries from the same statement snapshot.
    rows = db.execute(
        select(
            ChannelSource, Conversation, Channel.content_regex_enabled,
            visible.c.visible_count, visible.c.create_time, visible.c.content_text,
        )
        .join(Conversation, Conversation.id == ChannelSource.conversation_id)
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .outerjoin(
            visible,
            (visible.c.conversation_id == Conversation.id) & (visible.c.position == 1),
        )
        .where(ChannelSource.channel_id == channel_id)
        .order_by(Conversation.display_name)
    ).all()
    result = []
    for source, conversation, regex_enabled, count, latest_at, preview in rows:
        details = ConversationOut.model_validate(conversation).model_dump()
        if regex_enabled:
            details.update(
                last_message_at=latest_at,
                last_message_preview=preview[:200] if preview else "",
                unread_count=0,
            )
        result.append({
            **details,
            "conversation_id": conversation.id,
            "channel_id": channel_id,
            "archived_count": int(count or 0),
            "last_known_name": source.last_known_name,
        })
    return result


@router.get("/channels/{channel_id}/messages")
def channel_messages(
    channel_id: int,
    conversation_id: int,
    filters: ArchiveFilters,
    before_id: int | None = None,
    before_time: datetime | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    prepare_regex_query(db, filters.content_regex, channel_id=channel_id)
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
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .where(
            ChannelSource.channel_id == channel_id,
            Message.conversation_id == conversation_id,
            channel_message_condition(),
            *filters.conditions(),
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
        "messages": _messages_with_media(db, rows, channel_id),
        "has_more": has_more,
        "next_before_id": rows[0].id if has_more and rows else None,
        "next_before_time": (
            rows[0].create_time.isoformat() if has_more and rows else None
        ),
    }


@router.get("/channels/{channel_id}/media/{media_id}")
def channel_media(
    channel_id: int,
    media_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    _require_wechat_media_source(db, channel_id)
    prepare_regex_query(db, channel_id=channel_id)
    row = db.execute(
        select(MediaAsset)
        .join(MessageMedia, MessageMedia.asset_id == MediaAsset.id)
        .join(Message, Message.id == MessageMedia.message_id)
        .join(
            ChannelSource,
            (ChannelSource.conversation_id == Message.conversation_id)
            & (ChannelSource.account_id == Message.account_id),
        )
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .where(ChannelSource.channel_id == channel_id, MessageMedia.id == media_id, channel_message_condition())
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="media not found")
    path = resolve_asset_path(row)
    if path is None:
        raise HTTPException(status_code=404, detail="media not found")
    etag = f'"{row.sha256}"'
    headers = {
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-cache, must-revalidate",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return FileResponse(
        path,
        media_type=row.mime_type,
        headers=headers,
    )


@router.get("/channels/{channel_id}/media-backfill", response_model=MediaBackfillOut | None)
def get_media_backfill(
    channel_id: int,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    _require_wechat_media_source(db, channel_id)
    if db.get(Channel, channel_id) is None:
        raise HTTPException(status_code=404, detail="channel not found")
    job = db.scalar(
        select(MediaBackfill)
        .where(MediaBackfill.channel_id == channel_id)
        .order_by(MediaBackfill.id.desc())
        .limit(1)
    )
    return _backfill_out(job) if job else None


@router.post("/channels/{channel_id}/media-backfill/start", response_model=MediaBackfillOut)
def start_media_backfill(
    channel_id: int,
    payload: MediaBackfillIn = MediaBackfillIn(),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="channel not found")
    _require_wechat_media_source(db, channel_id)
    db.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended('wechat-media-maintenance', 0))"
        )
    )
    active = db.scalar(
        select(MediaBackfill.id).where(
            MediaBackfill.status.in_(("pending", "running"))
        )
    )
    paused_channel_job = db.scalar(
        select(MediaBackfill.id).where(
            MediaBackfill.channel_id == channel_id,
            MediaBackfill.status == "paused",
        )
    )
    if active or paused_channel_job:
        raise HTTPException(status_code=409, detail="another media backfill is active")
    warmup = db.scalar(
        select(MediaWarmupJob.id).where(
            MediaWarmupJob.status.in_(("pending", "running"))
        )
    )
    if warmup:
        raise HTTPException(status_code=409, detail="an image warm-up is active")
    job = MediaBackfill(
        channel_id=channel_id,
        status="pending",
        retry_failed=payload.retry_failed,
        whitelist_version=channel.whitelist_version,
        status_counts={},
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="another media backfill is active")
    db.refresh(job)
    return _backfill_out(job)


def _set_backfill_state(channel_id: int, state: str, db: Session) -> MediaBackfillOut:
    _require_wechat_media_source(db, channel_id)
    if state == "pending":
        db.execute(
            text(
                "SELECT pg_advisory_xact_lock(hashtextextended('wechat-media-maintenance', 0))"
            )
        )
        active_warmup = db.scalar(
            select(MediaWarmupJob.id).where(
                MediaWarmupJob.status.in_(("pending", "running"))
            )
        )
        if active_warmup:
            raise HTTPException(status_code=409, detail="an image warm-up is active")
    job = db.scalar(
        select(MediaBackfill)
        .where(
            MediaBackfill.channel_id == channel_id,
            MediaBackfill.status.in_(("pending", "running", "paused")),
        )
        .order_by(MediaBackfill.id.desc())
        .with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="active media backfill not found")
    if state == "paused":
        job.status = "paused"
        job.paused_at = datetime.now(timezone.utc)
        job.worker_id = None
        job.lease_expires_at = None
    else:
        other_active = db.scalar(
            select(MediaBackfill.id).where(
                MediaBackfill.id != job.id,
                MediaBackfill.status.in_(("pending", "running")),
            )
        )
        if other_active:
            raise HTTPException(status_code=409, detail="another media backfill is active")
        job.status = "pending"
        job.paused_at = None
        job.worker_id = None
        job.lease_expires_at = None
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="another media backfill is active")
    db.refresh(job)
    return _backfill_out(job)


@router.post("/channels/{channel_id}/media-backfill/pause", response_model=MediaBackfillOut)
def pause_media_backfill(
    channel_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    return _set_backfill_state(channel_id, "paused", db)


@router.post("/channels/{channel_id}/media-backfill/resume", response_model=MediaBackfillOut)
def resume_media_backfill(
    channel_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    return _set_backfill_state(channel_id, "pending", db)


def _warmup_plan_out(
    db: Session, channel_id: int, *, include_groups: bool = True
) -> MediaWarmupPlanOut:
    _require_wechat_media_source(db, channel_id)
    from ..media_warmup.plan import build_plan

    if include_groups:
        plan = build_plan(db, channel_id=channel_id)
        pending_total = len(plan.targets)
        rows = [
            {
                "conversation": row["conversation"],
                "username": row["username"],
                "month": row["month"],
                "count": row["count"],
            }
            for row in plan.summary()
        ]
    else:
        pending_total = db.scalar(
            select(func.count(Message.id))
            .join(Conversation, Conversation.id == Message.conversation_id)
            .join(Account, Account.id == Message.account_id)
            .join(
                ChannelSource,
                (ChannelSource.conversation_id == Message.conversation_id)
                & (ChannelSource.account_id == Message.account_id),
            )
            .where(
                ChannelSource.channel_id == channel_id,
                Message.base_type == 3,
                Message.content_json["md5"].as_string().op("~*")(r"^[0-9a-f]{32}$"),
                ~select(MessageMedia.id)
                .where(
                    MessageMedia.message_id == Message.id,
                    MessageMedia.variant == "original",
                    MessageMedia.status == "available",
                )
                .exists(),
            )
        ) or 0
        rows = []
    job = db.scalar(
        select(MediaWarmupJob)
        .where(MediaWarmupJob.channel_id == channel_id)
        .order_by(MediaWarmupJob.id.desc())
        .limit(1)
    )
    return MediaWarmupPlanOut(
        pending_total=pending_total,
        groups=rows,
        job=MediaWarmupJobOut.model_validate(job) if job else None,
    )


@router.get("/channels/{channel_id}/media-warmup", response_model=MediaWarmupPlanOut)
def get_media_warmup(
    channel_id: int,
    include_groups: bool = True,
    db: Session = Depends(get_db),
    _=Depends(current_admin),
):
    if db.get(Channel, channel_id) is None:
        raise HTTPException(status_code=404, detail="channel not found")
    _require_wechat_media_source(db, channel_id)
    return _warmup_plan_out(db, channel_id, include_groups=include_groups)


@router.post("/channels/{channel_id}/media-warmup/start", response_model=MediaWarmupJobOut)
def start_media_warmup(
    channel_id: int,
    payload: MediaWarmupStartIn = MediaWarmupStartIn(),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    if db.get(Channel, channel_id) is None:
        raise HTTPException(status_code=404, detail="channel not found")
    _require_wechat_media_source(db, channel_id)
    db.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended('wechat-media-maintenance', 0))"
        )
    )
    active = db.scalar(
        select(MediaWarmupJob.id).where(
            MediaWarmupJob.status.in_(("pending", "running"))
        )
    )
    if active:
        raise HTTPException(status_code=409, detail="another image warm-up is active")
    backfill = db.scalar(
        select(MediaBackfill.id).where(MediaBackfill.status.in_(("pending", "running")))
    )
    if backfill:
        raise HTTPException(status_code=409, detail="a media backfill is active")
    plan = _warmup_plan_out(db, channel_id, include_groups=False)
    job = MediaWarmupJob(
        channel_id=channel_id,
        mode=payload.mode,
        minutes=payload.minutes,
        status="pending",
        pending_total=plan.pending_total,
        pending_remaining=plan.pending_total,
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="another image warm-up is active")
    db.refresh(job)
    return MediaWarmupJobOut.model_validate(job)


@router.post("/channels/{channel_id}/media-warmup/stop", response_model=MediaWarmupJobOut)
def stop_media_warmup(
    channel_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    _require_wechat_media_source(db, channel_id)
    job = db.scalar(
        select(MediaWarmupJob)
        .where(
            MediaWarmupJob.channel_id == channel_id,
            MediaWarmupJob.status.in_(("pending", "running")),
        )
        .order_by(MediaWarmupJob.id.desc())
        .with_for_update()
    )
    if job is None:
        raise HTTPException(status_code=404, detail="active image warm-up not found")
    expired = job.lease_expires_at is not None and job.lease_expires_at < datetime.now(
        timezone.utc
    )
    if job.status == "pending" or expired:
        # No worker owns the job any more: cancel it instead of leaving a stale
        # active row that would block every future warm-up with 409.
        job.status = "cancelled"
        job.finished_at = datetime.now(timezone.utc)
        job.worker_id = None
        job.lease_expires_at = None
        job.next_pass_at = None
    else:
        job.stop_requested = True
    db.commit()
    db.refresh(job)
    return MediaWarmupJobOut.model_validate(job)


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


@router.get("/settings/snapshot-policy", response_model=SnapshotPolicyOut)
def get_snapshot_policy(
    db: Session = Depends(get_db), _=Depends(current_admin)
):
    return SnapshotPolicyOut(allow_partial_snapshot=allow_partial_snapshot(db))


@router.put("/settings/snapshot-policy", response_model=SnapshotPolicyOut)
def update_snapshot_policy(
    payload: SnapshotPolicyIn,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    enabled = set_allow_partial_snapshot(db, payload.allow_partial_snapshot)
    return SnapshotPolicyOut(allow_partial_snapshot=enabled)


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
