"""Message image lookup, decoding, and content-addressed archive storage."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..collector.image_index import indexed_image_paths
from ..collector.media import DecodeResult, decode_image, store_asset
from .temp_media import TempImageCandidate, is_stable_candidate
from ..config import get_settings
from ..db.models import Account, MediaAsset, Message, MessageMedia
from ..mobile_office.media import MobileOfficeMediaResult

_MD5 = re.compile(r"^[0-9a-fA-F]{32}$")


def _paths_for_message(
    account: Account, message: Message, conversation_username: str
) -> tuple[Path, Path, Path, Path]:
    md5_value = str((message.content_json or {}).get("md5") or "").strip().lower()
    if not _MD5.fullmatch(md5_value) or not account.db_dir:
        raise FileNotFoundError
    db_root = Path(account.db_dir)
    wechat_root = db_root.parent if db_root.name.lower() == "db_storage" else db_root
    month = message.create_time.strftime("%Y-%m")
    talker_hash = hashlib.md5(conversation_username.encode("utf-8")).hexdigest()
    image_dir = wechat_root / "msg" / "attach" / talker_hash / month / "Img"
    return (
        image_dir / f"{md5_value}.dat",
        image_dir / f"{md5_value}_h.dat",
        image_dir / f"{md5_value}_t.dat",
        wechat_root,
    )


def _account_config_path(account: Account) -> Path | None:
    if not account.db_dir:
        return None
    settings = get_settings()
    account_config = settings.wechat_cli_home / "accounts" / account.wxid / "config.json"
    if account_config.is_file():
        return account_config
    legacy_config = settings.wechat_cli_home / "config.json"
    return legacy_config if legacy_config.is_file() else None


def _account_keys_path(account: Account) -> Path:
    home = get_settings().wechat_cli_home
    keys = home / "accounts" / account.wxid / "keys.json"
    return keys if keys.is_file() else home / "all_keys.json"


def _attachment_is_local(path: Path, root: Path) -> bool:
    try:
        for current in (path, *path.parents):
            if current == root:
                return path.is_file()
            stat = current.lstat()
            if current.is_symlink() or getattr(stat, "st_file_attributes", 0) & 0x400:
                return False
    except OSError:
        pass
    return False


def _upsert_reference(
    db: Session,
    message_id: int,
    variant: str,
    status: str,
    *,
    asset: MediaAsset | None = None,
    error_summary: str | None = None,
    recovery_hint: str | None = None,
    source: str = "local",
    allow_downgrade: bool = False,
) -> MessageMedia:
    item = db.scalar(
        select(MessageMedia).where(
            MessageMedia.message_id == message_id,
            MessageMedia.variant == variant,
        )
    )
    if item is None:
        item = MessageMedia(message_id=message_id, variant=variant, status=status)
        db.add(item)
    elif item.status == "available" and status != "available" and not allow_downgrade:
        # A half-written or temporarily unreadable attachment must never erase
        # an image that was already archived and verified. Re-scanning the same
        # message later must keep the good copy.
        return item
    item.asset_id = asset.id if asset else None
    item.status = status
    item.source = source
    item.error_summary = error_summary[:500] if error_summary else None
    item.recovery_hint = recovery_hint[:500] if recovery_hint else None
    try:
        db.flush()
    except IntegrityError:
        # Another writer inserted the same (message, variant) row first.
        db.rollback()
        item = db.scalar(
            select(MessageMedia).where(
                MessageMedia.message_id == message_id,
                MessageMedia.variant == variant,
            )
        )
        if item is None:
            raise
        if item.status == "available" and status != "available" and not allow_downgrade:
            return item
        item.asset_id = asset.id if asset else None
        item.status = status
        item.source = source
        item.error_summary = error_summary[:500] if error_summary else None
        item.recovery_hint = recovery_hint[:500] if recovery_hint else None
        db.flush()
    return item


def _save_decoded(
    db: Session,
    message: Message,
    variant: str,
    result: DecodeResult,
) -> MediaAsset:
    if result.data is None or result.mime_type is None:
        raise ValueError("decoded media result is incomplete")
    settings = get_settings()
    relative, mime, size, width, height = store_asset(
        result.data, settings.media_dir, max_bytes=settings.max_image_bytes
    )
    digest = hashlib.sha256(result.data).hexdigest()
    asset = db.scalar(select(MediaAsset).where(MediaAsset.sha256 == digest))
    if asset is None:
        db.execute(
            insert(MediaAsset)
            .values(
                sha256=digest,
                relative_path=relative,
                mime_type=mime,
                size_bytes=size,
                width=width,
                height=height,
            )
            .on_conflict_do_nothing(index_elements=["sha256"])
        )
        db.flush()
        asset = db.scalar(select(MediaAsset).where(MediaAsset.sha256 == digest))
    if asset is None:
        raise RuntimeError("media asset could not be persisted")
    _upsert_reference(
        db, message.id, variant, "available", asset=asset, source=result.source
    )
    return asset


def process_message_image(
    db: Session,
    account: Account,
    message: Message,
    conversation_username: str,
) -> dict[str, int]:
    """Process one image message and return one status counter."""
    try:
        original, high_res, thumb, wechat_root = _paths_for_message(
            account, message, conversation_username
        )
    except FileNotFoundError:
        _upsert_reference(
            db,
            message.id,
            "original",
            "not_downloaded",
            error_summary="消息中没有可验证的本机图片标识",
            recovery_hint="仅处理能与消息标识精确关联的图片文件",
        )
        return {"not_downloaded": 1}

    settings = get_settings()
    account_config = _account_config_path(account)
    digest = original.stem
    attach = wechat_root / "msg" / "attach"
    db_root = Path(account.db_dir)
    if db_root == wechat_root:
        db_root = wechat_root / "db_storage"
    indexed = indexed_image_paths(db_root, _account_keys_path(account), original.parents[2].name, digest)
    candidates = {original: thumb, high_res: thumb}
    thumbnails = [thumb]
    # An indexed filename may use a different basename and month from the message.
    for relative in indexed:
        path = attach / relative
        sibling = path.with_name(f"{path.stem.removesuffix('_h').removesuffix('_t')}_t{path.suffix}")
        thumbnails.append(sibling)
        if path != sibling:
            candidates[path] = sibling

    result = DecodeResult(
        "not_downloaded",
        error_summary="归档器尚未在本机找到对应图片文件",
        recovery_hint="后台 Worker 会继续检查账号临时图片目录",
    )
    for source, thumbnail in candidates.items():
        if not _attachment_is_local(source, wechat_root):
            continue
        decoded = decode_image(
            source,
            max_bytes=settings.max_image_bytes,
            account_config=account_config,
            wechat_root=wechat_root,
            thumbnail=thumbnail if _attachment_is_local(thumbnail, wechat_root) else None,
            expected_md5=digest,
        )
        if decoded.status == "available":
            _save_decoded(db, message, "original", decoded)
            return {"available": 1}
        if result.status in ("not_downloaded", "decode_failed", "unsupported_format"):
            result = decoded

    for thumbnail in dict.fromkeys(thumbnails):
        if not _attachment_is_local(thumbnail, wechat_root):
            continue
        decoded = decode_image(
            thumbnail,
            max_bytes=settings.max_image_bytes,
            account_config=account_config,
            wechat_root=wechat_root,
        )
        if decoded.status == "available":
            _save_decoded(db, message, "thumbnail", decoded)
            _upsert_reference(
                db,
                message.id,
                "original",
                "thumbnail_only",
                error_summary=result.error_summary,
                recovery_hint=result.recovery_hint or "在微信中打开原图后重试",
            )
            return {"thumbnail_only": 1}

    _upsert_reference(
        db,
        message.id,
        "original",
        result.status,
        error_summary=result.error_summary,
        recovery_hint=result.recovery_hint,
    )
    return {result.status: 1}


def save_mobile_office_image(
    db: Session, message: Message, resolved: MobileOfficeMediaResult
) -> dict[str, int]:
    """Publish the verified variants after the worker has checked current access."""
    try:
        with db.begin_nested():
            if resolved.thumbnail is not None:
                _save_decoded(db, message, "thumbnail", resolved.thumbnail)
            if resolved.original.status == "available":
                _save_decoded(db, message, "original", resolved.original)
                return {"available": 1}

            has_thumbnail = resolved.thumbnail is not None or db.scalar(
                select(MessageMedia.id).where(
                    MessageMedia.message_id == message.id,
                    MessageMedia.variant == "thumbnail",
                    MessageMedia.status == "available",
                    MessageMedia.asset_id.is_not(None),
                )
            ) is not None
            original = _upsert_reference(
                db, message.id, "original", "thumbnail_only" if has_thumbnail else resolved.original.status,
                error_summary=resolved.original.error_summary,
                recovery_hint="可在图片回填中重试原图",
            )
    except Exception:
        # A persistent per-file error must not keep the automatic queue pointed
        # at this message. Roll back the asset association savepoint, then make
        # the failure visible and retryable with a generic diagnostic.
        original = _upsert_reference(
            db, message.id, "original", "decode_failed",
            error_summary="图片已获取，但未能保存到归档存储",
            recovery_hint="检查归档磁盘空间与媒体目录权限后重试",
        )
    return {original.status: 1}


def process_temp_image_candidate(
    db: Session,
    account: Account,
    message: Message,
    candidate: TempImageCandidate,
) -> dict[str, int]:
    """Archive a temp image only when its decoded content matches the message MD5."""
    expected_md5 = str((message.content_json or {}).get("md5") or "").strip().lower()
    if not _MD5.fullmatch(expected_md5) or not account.db_dir:
        return {}
    original = db.scalar(
        select(MessageMedia.id).where(
            MessageMedia.message_id == message.id,
            MessageMedia.variant == "original",
            MessageMedia.status == "available",
        )
    )
    if original:
        return {}

    db_dir = Path(account.db_dir)
    wechat_root = db_dir.parent if db_dir.name.lower() == "db_storage" else db_dir
    temp_root = wechat_root / "temp"
    if not is_stable_candidate(candidate, temp_root):
        return {}

    settings = get_settings()
    result = decode_image(
        candidate.path,
        max_bytes=settings.max_image_bytes,
        account_config=_account_config_path(account),
        wechat_root=wechat_root,
    )
    if result.status != "available" or result.data is None:
        return {}
    if hashlib.md5(result.data).hexdigest() != expected_md5:
        return {}
    if not is_stable_candidate(candidate, temp_root):
        return {}

    _save_decoded(db, message, "original", result)
    return {"available": 1}


def message_media_payloads(db: Session, message_ids: list[int]) -> dict[int, list[dict]]:
    if not message_ids:
        return {}
    rows = db.execute(
        select(MessageMedia, MediaAsset)
        .outerjoin(MediaAsset, MediaAsset.id == MessageMedia.asset_id)
        .where(MessageMedia.message_id.in_(message_ids))
        .order_by(MessageMedia.message_id, MessageMedia.variant)
    ).all()
    result: dict[int, list[dict]] = {}
    for media, asset in rows:
        record = {
            "id": media.id,
            "asset_id": media.asset_id,
            "kind": "image",
            "variant": media.variant,
            "status": media.status,
            "source": media.source,
            "mime_type": asset.mime_type if asset else None,
            "size_bytes": asset.size_bytes if asset else None,
            "width": asset.width if asset else None,
            "height": asset.height if asset else None,
            "sha256": asset.sha256 if asset else None,
            "error_summary": media.error_summary,
            "recovery_hint": media.recovery_hint,
        }
        result.setdefault(media.message_id, []).append(record)
    return result


def resolve_asset_path(asset: MediaAsset) -> Path | None:
    root = get_settings().media_dir.resolve()
    try:
        relative = Path(asset.relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            return None
        candidate = root / relative
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
        current = candidate
        while current != root:
            try:
                stat = current.lstat()
            except OSError:
                return None
            if current.is_symlink() or getattr(stat, "st_file_attributes", 0) & 0x400:
                return None
            current = current.parent
        if not resolved.is_file() or resolved.stat().st_size != asset.size_bytes:
            return None
        return resolved
    except (OSError, ValueError):
        return None
